"""Le cycle de vie d'un tour de conversation, porté par le backend.

## Pourquoi (2026-10-14)

Jusqu'ici la génération d'un tour vivait **dans le générateur de la
réponse HTTP**. Conséquences mesurables :

- fermer l'onglet, changer de conversation ou perdre le réseau arrêtait le
  chemin direct au premier `yield` suivant — une déconnexion valait
  annulation, sans que personne l'ait demandée ;
- revenir sur une conversation pendant qu'elle générait ne montrait rien :
  aucun identifiant de tour, aucun moyen de se rattacher au flux ;
- un redémarrage du backend laissait la session `PROCESSING` et la réponse
  partielle perdue, sans trace d'interruption ;
- le chemin direct n'avait aucune annulation côté serveur.

Ici, la génération tourne dans une **tâche** du backend. La requête HTTP
n'en est qu'un abonné : elle peut partir, un autre abonné peut reprendre
au curseur (`seq`) sans recevoir deux fois le même événement.

## Ce que ce module ne fait pas

Il ne génère rien et ne décide rien : il consomme le flux NDJSON que
`routes.py` produisait déjà (chemin direct et harnais), numérote ses
événements, les conserve, les rediffuse. La clôture d'historique
(`finish_stream`), l'audit et la vérification sur disque restent dans les
générateurs, qui les exécutent dans leur `finally` — désormais quand le
tour finit, et non quand le client raccroche.

## États

``en_cours`` → ``termine`` | ``erreur`` | ``annule`` | ``interrompu``.
``interrompu`` n'est posé qu'à la réconciliation du démarrage : le
processus qui portait le tour a disparu, la réponse partielle est
enregistrée telle quelle et marquée comme telle.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any, Optional

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, delete, select, update
from sqlalchemy.orm import Mapped, mapped_column

from backend.memory.db import Base

from . import pannes
from .ephemere import est_ephemere
from .metriques_tour import MetriquesTour

logger = logging.getLogger(__name__)

#: Un tour fini reste rejouable depuis la mémoire ce temps-là ; au-delà,
#: depuis la base.
RETENTION_MEMOIRE_S = 600.0
#: Les événements des tours plus anciens sont purgés au démarrage : ils ne
#: servent qu'à la reprise d'un flux, la réponse vit dans l'historique.
RETENTION_BASE_JOURS = 14
#: Écriture groupée : un fragment par ligne SQLite, mais pas une
#: transaction par fragment.
PERIODE_S = 1.0
#: Le harnais reçoit d'abord `session/cancel` (ACP) : mesuré, l'agent
#: s'arrête en ~12 s et rend sa fin propre. Au-delà, la tâche est annulée.
ATTENTE_ANNULATION_HARNAIS_S = 15.0
#: Ne jamais servir aux abonnés : sondes internes entre `routes.py` et ici.
PREFIXE_INTERNE = "_"
#: Transitoires : utiles en direct, rien à rejouer.
NON_PERSISTES = frozenset({"metriques"})

STATUTS_FINAUX = frozenset({"termine", "erreur", "annule", "interrompu"})


class TourRow(Base):
    __tablename__ = "conversation_tour"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    statut: Mapped[str] = mapped_column(String(16), index=True)
    runtime: Mapped[str] = mapped_column(String(32), default="")
    modele: Mapped[str] = mapped_column(String, default="")
    debut: Mapped[datetime] = mapped_column(DateTime)
    fin: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    raison_fin: Mapped[str] = mapped_column(Text, default="")
    message_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    dernier_seq: Mapped[int] = mapped_column(Integer, default=0)
    #: Ce que les en-têtes `X-Hermes-*` disaient : un abonné qui se
    #: rattache n'a pas reçu la réponse HTTP d'origine.
    routage: Mapped[str] = mapped_column(Text, default="{}")
    metriques: Mapped[str] = mapped_column(Text, default="{}")


class TourEvenementRow(Base):
    __tablename__ = "conversation_tour_evenement"
    __table_args__ = (UniqueConstraint("tour_id", "seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tour_id: Mapped[str] = mapped_column(String(40), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    charge: Mapped[str] = mapped_column(Text)


CHAT_EVENTS = {"prete": "chat.reponse.prete"}
#: En dessous, l'opérateur attend encore devant l'écran : le prévenir le dérangerait.
DUREE_A_SIGNALER_S = 60.0


class TourOccupe(RuntimeError):
    """Un tour génère déjà dans cette conversation."""

    def __init__(self, tour_id: str):
        super().__init__(f"un tour est déjà en cours dans cette conversation ({tour_id})")
        self.tour_id = tour_id


# ── persistance ──────────────────────────────────────────────────────

_moteurs: dict[str, Any] = {}


def _session_db():
    from backend.core.config import get_settings
    from backend.memory.db import init_db, make_engine, make_session_factory

    chemin = get_settings().sqlite_path
    moteur = _moteurs.get(chemin)
    if moteur is None:
        moteur = make_engine(chemin)
        init_db(moteur)
        _moteurs[chemin] = moteur
    return make_session_factory(moteur)()


def _routage_depuis_entetes(entetes: dict[str, str]) -> dict[str, str]:
    return {k.lower(): v for k, v in entetes.items() if k.lower().startswith("x-hermes-")}


# ── le tour vivant ───────────────────────────────────────────────────

class Tour:
    def __init__(self, session_id: str, routage: dict[str, str], t0: float):
        self.id = "tour_" + uuid.uuid4().hex[:24]
        self.session_id = session_id
        self.routage = routage
        self.runtime = routage.get("x-hermes-runtime") or "direct"
        self.modele = routage.get("x-hermes-model", "")
        self.statut = "en_cours"
        self.raison_fin = ""
        self.message_index: Optional[int] = None
        self.debut = datetime.now(UTC)
        self.fin: Optional[datetime] = None
        self.fini_a: Optional[float] = None
        self.evenements: list[dict[str, Any]] = []
        self.persistes = 0
        self.metriques = MetriquesTour(debut=t0)
        self.cle_relais: Optional[str] = None
        self.appels_relais_vus = 0
        self.annulation_demandee = False
        self.erreur_vue = False
        self.demarre = False
        self.discret = False
        self.tache: Optional[asyncio.Task] = None
        self._abonnes: set[asyncio.Queue] = set()
        self._dernier_instantane: Optional[str] = None

    @property
    def seq(self) -> int:
        return self.evenements[-1]["seq"] if self.evenements else 0

    @property
    def attend_accord(self) -> bool:
        """Ce tour attend-il l'opérateur, pour un accord ou une question ? La dernière annonce le dit."""
        return next((e["kind"] in ("approval_required", "question_asked") for e in reversed(self.evenements)
                     if e.get("kind") in ("approval_required", "approval_resolved", "question_asked", "question_answered")), False)

    @property
    def demande_ouverte(self) -> dict[str, Any]:
        """La question ou l'accord que ce tour attend, tel que l'écran l'a reçu. `{}` : il travaille."""
        if not self.attend_accord:
            return {}
        e = next(e for e in reversed(self.evenements) if e.get("kind") in ("approval_required", "question_asked"))
        return {"question": e.get("question")} if e["kind"] == "question_asked" else {"accord": e.get("approval")}

    def a_pose(self, question_id: str) -> bool:
        return any(e.get("kind") == "question_asked" and (e.get("question") or {}).get("id") == question_id for e in self.evenements)

    def resume(self) -> dict[str, Any]:
        return {"tour_id": self.id, "session_id": self.session_id, "statut": self.statut,
                "runtime": self.runtime, "modele": self.modele, "seq": self.seq,
                "debut": self.debut.isoformat(), "fin": self.fin.isoformat() if self.fin else None,
                "raison_fin": self.raison_fin, "message_index": self.message_index,
                "routage": self.routage}

    def publier(self, evt: dict[str, Any]) -> None:
        evt = {**evt, "seq": self.seq + 1}
        self.evenements.append(evt)
        for q in list(self._abonnes):
            q.put_nowait(evt)

    def _fermer_abonnes(self) -> None:
        for q in list(self._abonnes):
            q.put_nowait(None)

    async def abonner(self, depuis: int = 0) -> AsyncIterator[dict[str, Any]]:
        """Les événements après `depuis`, puis les suivants à mesure. Le
        rejeu et l'inscription se font sans `await` entre eux : aucun
        événement ne tombe dans l'intervalle, aucun n'est reçu deux fois."""
        q: asyncio.Queue = asyncio.Queue()
        deja = [e for e in self.evenements if e["seq"] > depuis]
        termine = self.statut in STATUTS_FINAUX
        if not termine:
            self._abonnes.add(q)
        try:
            for e in deja:
                yield e
            if termine:
                return
            while True:
                e = await q.get()
                if e is None:
                    return
                yield e
        finally:
            self._abonnes.discard(q)


class RegistreTours:
    def __init__(self) -> None:
        self._tours: dict[str, Tour] = {}
        self._actifs: dict[str, str] = {}      # session_id → tour_id
        self._reservees: set[str] = set()

    # ── occupation d'une conversation ────────────────────────────────

    def tous_les_actifs(self) -> list[Tour]:
        return sorted((self._tours[t] for t in self._actifs.values() if t in self._tours), key=lambda t: t.debut)

    def actif(self, session_id: str) -> Optional[Tour]:
        tid = self._actifs.get(session_id)
        return self._tours.get(tid) if tid else None

    def reserver(self, session_id: str) -> None:
        """Réserve la conversation *avant* le routage (qui attend) : deux
        envois simultanés passeraient sinon tous deux le contrôle."""
        if not session_id:
            return
        tour = self.actif(session_id)
        if tour is not None:
            raise TourOccupe(tour.id)
        if session_id in self._reservees:
            raise TourOccupe("réservé")
        self._reservees.add(session_id)

    def liberer(self, session_id: str) -> None:
        self._reservees.discard(session_id)

    # ── démarrage ────────────────────────────────────────────────────

    def servir(self, session_id: str, corps: AsyncIterator[Any], entetes: dict[str, str],
               t0: float) -> Tour:
        self._purger_memoire()
        tour = Tour(session_id, _routage_depuis_entetes(entetes), t0)
        self._tours[tour.id] = tour
        self._actifs[session_id] = tour.id
        self.liberer(session_id)
        tour.metriques.precedente, tour.metriques.fenetre_precedente = self._occupation(session_id)
        self._inserer(tour)
        tour.publier({"kind": "tour", **tour.resume()})
        tour.tache = asyncio.create_task(self._pomper(tour, corps), name=f"conversation-{tour.id}")
        return tour

    async def _pomper(self, tour: Tour, corps: AsyncIterator[Any]) -> None:
        tour.demarre = True
        horloge = asyncio.create_task(self._battre(tour))
        erreur = ""
        try:
            async for morceau in corps:
                texte = morceau.decode() if isinstance(morceau, bytes) else str(morceau)
                for ligne in texte.splitlines():
                    if ligne.strip():
                        self._recevoir(tour, ligne)
        except asyncio.CancelledError:
            tour.statut = "annule"
            tour.raison_fin = tour.raison_fin or "annulé"
        except Exception as exc:  # le flux casse : dit, jamais avalé
            logger.warning("tour %s : flux interrompu", tour.id, exc_info=True)
            erreur = pannes.dire(exc)
        finally:
            horloge.cancel()
            aclose = getattr(corps, "aclose", None)
            if aclose is not None:
                try:
                    # Le `finally` du générateur (historique, audit) doit
                    # avoir tourné avant que le tour se dise fini.
                    await asyncio.shield(aclose())
                except BaseException:  # noqa: BLE001
                    logger.debug("fermeture du flux du tour %s", tour.id, exc_info=True)
            await self._clore(tour, erreur)

    def _recevoir(self, tour: Tour, ligne: str) -> None:
        try:
            evt = json.loads(ligne)
        except ValueError:
            return
        kind = str(evt.get("kind") or "")
        if kind.startswith(PREFIXE_INTERNE):
            if evt.get("cle"):
                tour.cle_relais = str(evt["cle"])
            if evt.get("fenetre"):
                tour.metriques.fenetre = int(evt["fenetre"])
            if evt.get("estimation_prompt") is not None:
                tour.metriques.estimation_prompt = int(evt["estimation_prompt"])
            if evt.get("modele"):
                tour.modele = str(evt["modele"])
            if isinstance(evt.get("seuil_compaction"), dict):
                tour.metriques.seuil_compaction = evt["seuil_compaction"]
            return
        tour.metriques.noter(kind, evt)
        if kind == "error" and evt.get("error"):
            tour.raison_fin = str(evt["error"])[:500]
            tour.erreur_vue = True
        if kind == "routage" and isinstance(evt.get("routage"), dict):
            tour.modele = str(evt["routage"].get("model") or tour.modele)
        if kind == "done":
            self._lire_relais(tour)
            tour.metriques.fin = time.monotonic()
            evt["metriques"] = tour.metriques.final()
            if isinstance(evt.get("message_index"), int):
                tour.message_index = evt["message_index"]
        tour.publier(evt)

    def _lire_relais(self, tour: Tour) -> None:
        """Les appels de modèle du harnais, comptés par le relais
        (`relais_agent.appels_depuis`) : l'ACP ne les transporte pas."""
        if not tour.cle_relais:
            return
        try:
            from backend.runtime import relais_agent

            appels = relais_agent.appels_depuis(tour.cle_relais, tour.metriques.debut)
        except Exception:  # noqa: BLE001
            return
        for a in appels[tour.appels_relais_vus:]:
            tour.metriques.ajouter_appel(a)
            if a.get("nature") == "compaction":
                tour.publier({"kind": "compaction", "etat": "terminee",
                              **{k: a[k] for k in ("entree", "sortie", "duree_s") if k in a}})
        tour.appels_relais_vus = max(tour.appels_relais_vus, len(appels))
        debut = relais_agent.compaction_en_cours(tour.cle_relais)
        if debut is not None and tour.metriques.compaction_depuis is None:
            tour.publier({"kind": "compaction", "etat": "en_cours"})
        tour.metriques.compaction_depuis = debut
        tour.metriques.ecriture_outil_octets = relais_agent.ecriture_outil_en_cours(tour.cle_relais)
        tour.metriques.relecture = relais_agent.relecture_en_cours(tour.cle_relais)
        annonce = relais_agent.prompt_en_cours(tour.cle_relais)
        if annonce:
            tour.metriques.prompt_annonce = annonce
        elif tour.metriques.estimation_prompt is None and not tour.metriques.fenetre_precedente \
                and not tour.metriques.compactions:
            # Première réponse d'une conversation, serveur muet sur sa relecture : une estimation, dite comme telle.
            tour.metriques.estimation_prompt = relais_agent.pression_estimee(tour.cle_relais) or None

    async def _battre(self, tour: Tour) -> None:
        """Chaque seconde : appels du relais, métriques vives, écriture."""
        while True:
            await asyncio.sleep(PERIODE_S)
            self._lire_relais(tour)
            inst = tour.metriques.instantane()
            cle = json.dumps(inst, sort_keys=True, default=str)
            if cle != tour._dernier_instantane:
                tour._dernier_instantane = cle
                tour.publier({"kind": "metriques", **inst})
            await self._ecrire(tour)

    async def _clore(self, tour: Tour, erreur: str) -> None:
        if tour.statut == "en_cours":
            if erreur:
                tour.statut, tour.raison_fin = "erreur", erreur[:500]
            elif tour.erreur_vue:
                tour.statut = "erreur"
            elif tour.annulation_demandee:
                tour.statut, tour.raison_fin = "annule", tour.raison_fin or "annulé par l'opérateur"
            else:
                tour.statut = "termine"
        tour.fin = datetime.now(UTC)
        tour.fini_a = time.monotonic()
        if tour.metriques.fin is None:
            self._lire_relais(tour)
            tour.metriques.fin = time.monotonic()
        tour.publier({"kind": "tour_fin", "statut": tour.statut, "raison": tour.raison_fin,
                      "metriques": tour.metriques.final(), "message_index": tour.message_index})
        if self._actifs.get(tour.session_id) == tour.id:
            del self._actifs[tour.session_id]
        self._prevenir(tour)
        try:
            await self._ecrire(tour, final=True)
        except Exception:  # noqa: BLE001 - la réponse est déjà dans l'historique
            logger.warning("tour %s : état final non écrit", tour.id, exc_info=True)
        tour._fermer_abonnes()

    def _prevenir(self, tour: Tour) -> None:
        """Une réponse longue est prête : l'opérateur a pu partir faire autre chose (2026-12-24).

        Rien sous une minute, ni pour un tour qu'il a arrêté lui-même. `seul` : plus aucun écran ne suit ce tour ; c'est
        ce qui décide de déranger le téléphone, avec une attente vraiment longue."""
        duree = time.monotonic() - tour.metriques.debut
        # `discret` : un travail de fond (`travaux.py`) annonce lui-même sa fin, avec ce qu'il a trouvé.
        if duree < DUREE_A_SIGNALER_S or tour.statut == "annule" or tour.discret:
            return
        try:
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish(CHAT_EVENTS["prete"], {
                "session_id": tour.session_id, "tour_id": tour.id, "statut": tour.statut, "duree_s": round(duree),
                "seul": not tour._abonnes})
        except Exception:  # noqa: BLE001 - un avis ne casse pas la clôture d'un tour
            logger.debug("fin de réponse non signalée", exc_info=True)

    # ── écriture ─────────────────────────────────────────────────────

    def _occupation(self, session_id: str) -> tuple[Optional[int], int]:
        """Ce que la conversation occupait à la fin de sa dernière réponse, et sa fenêtre."""
        try:
            with _session_db() as s:
                brut = s.execute(select(TourRow.metriques).where(TourRow.session_id == session_id)
                                 .order_by(TourRow.debut.desc()).limit(1)).scalar()
            m = json.loads(brut or "{}")
            return (m.get("contexte") or {}).get("valeur"), int(m.get("fenetre") or 0)
        except Exception:  # noqa: BLE001 - une jauge ne coûte jamais la réponse
            logger.debug("occupation précédente illisible", exc_info=True)
            return None, 0

    def _inserer(self, tour: Tour) -> None:
        if est_ephemere(tour.session_id):
            return
        try:
            with _session_db() as s:
                s.add(TourRow(id=tour.id, session_id=tour.session_id, statut=tour.statut,
                              runtime=tour.runtime, modele=tour.modele, debut=tour.debut,
                              routage=json.dumps(tour.routage, ensure_ascii=False)))
                s.commit()
        except Exception:  # noqa: BLE001 - la persistance ne coûte jamais la réponse
            logger.warning("tour %s non inscrit en base", tour.id, exc_info=True)

    async def _ecrire(self, tour: Tour, final: bool = False) -> None:
        if est_ephemere(tour.session_id):
            return
        nouveaux = tour.evenements[tour.persistes:]
        tour.persistes = len(tour.evenements)
        lignes = [(e["seq"], e["kind"], json.dumps(e, ensure_ascii=False, default=str))
                  for e in nouveaux if e["kind"] not in NON_PERSISTES]
        etat = {"statut": tour.statut, "dernier_seq": tour.seq, "modele": tour.modele,
                "message_index": tour.message_index}
        if final:
            etat.update(fin=tour.fin, raison_fin=tour.raison_fin,
                        metriques=json.dumps(tour.metriques.final(), ensure_ascii=False, default=str))

        def _ecrire_sync() -> None:
            with _session_db() as s:
                for seq, kind, charge in lignes:
                    s.add(TourEvenementRow(tour_id=tour.id, seq=seq, kind=kind, charge=charge))
                s.execute(update(TourRow).where(TourRow.id == tour.id).values(**etat))
                s.commit()

        await asyncio.to_thread(_ecrire_sync)

    def _purger_memoire(self) -> None:
        maintenant = time.monotonic()
        for tid, t in list(self._tours.items()):
            if t.fini_a is not None and maintenant - t.fini_a > RETENTION_MEMOIRE_S:
                del self._tours[tid]

    # ── lecture ──────────────────────────────────────────────────────

    def tour(self, tour_id: str) -> Optional[Tour]:
        return self._tours.get(tour_id)

    def lire(self, tour_id: str) -> Optional[dict[str, Any]]:
        vif = self._tours.get(tour_id)
        if vif is not None:
            return vif.resume()
        with _session_db() as s:
            r = s.get(TourRow, tour_id)
            if r is None:
                return None
            return _resume_row(r)

    def rejouer_base(self, tour_id: str, depuis: int) -> list[dict[str, Any]]:
        with _session_db() as s:
            rows = s.execute(select(TourEvenementRow.charge).where(
                TourEvenementRow.tour_id == tour_id, TourEvenementRow.seq > depuis)
                .order_by(TourEvenementRow.seq)).scalars().all()
        return [json.loads(c) for c in rows]

    def de_la_session(self, session_id: str, limite: int = 50) -> list[dict[str, Any]]:
        """Les tours d'une conversation, avec leurs métriques finales —
        l'inspecteur du tour les relit après rechargement."""
        with _session_db() as s:
            rows = s.execute(select(TourRow).where(TourRow.session_id == session_id)
                             .order_by(TourRow.debut.desc()).limit(limite)).scalars().all()
            sortie = [_resume_row(r, avec_metriques=True) for r in rows]
        for r in sortie:
            vif = self._tours.get(r["tour_id"])
            if vif is not None and vif.statut == "en_cours":
                r.update(vif.resume())
                r["metriques"] = vif.metriques.instantane()
        return sortie

    def derniers_modeles(self, session_ids: list[str]) -> dict[str, str]:
        """Le modèle qui a répondu en dernier dans chaque conversation, pour la liste."""
        if not session_ids:
            return {}
        with _session_db() as db:
            lignes = db.execute(select(TourRow.session_id, TourRow.modele).where(
                TourRow.session_id.in_(session_ids), TourRow.modele != "").order_by(TourRow.debut)).all()
        return {sid: modele for sid, modele in lignes}

    def oublier_session(self, session_id: str) -> None:
        """Une conversation effacée emporte ses tours et leurs événements."""
        for tid, t in list(self._tours.items()):
            if t.session_id == session_id and t.statut in STATUTS_FINAUX:
                del self._tours[tid]
        with _session_db() as s:
            ids = s.execute(select(TourRow.id).where(TourRow.session_id == session_id)).scalars().all()
            if ids:
                s.execute(delete(TourEvenementRow).where(TourEvenementRow.tour_id.in_(ids)))
                s.execute(delete(TourRow).where(TourRow.id.in_(ids)))
            s.commit()

    # ── annulation ───────────────────────────────────────────────────

    async def annuler(self, tour: Tour, *, attente_naturelle_s: float = 0.0) -> str:
        """Idempotent : un tour fini rend son statut, rien d'autre.
        `attente_naturelle_s` laisse au harnais le temps de rendre sa fin
        propre après `session/cancel` avant d'annuler la tâche."""
        if tour.statut in STATUTS_FINAUX or tour.tache is None:
            return tour.statut
        tour.annulation_demandee = True
        tour.raison_fin = "annulé par l'opérateur"
        # Une tâche annulée avant son premier pas ne s'exécute jamais : ni
        # le `finally` du générateur (historique), ni `_clore` — le tour
        # resterait actif pour toujours. On la laisse démarrer d'abord.
        while not tour.demarre and not tour.tache.done():
            await asyncio.sleep(0)
        if attente_naturelle_s > 0:
            try:
                await asyncio.wait_for(asyncio.shield(tour.tache), attente_naturelle_s)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            except Exception:  # noqa: BLE001
                pass
        if not tour.tache.done():
            tour.tache.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(tour.tache), 10.0)
            except BaseException:  # noqa: BLE001
                pass
        if tour.statut == "termine" and tour.annulation_demandee:
            # Le harnais a rendu la main proprement après `session/cancel` :
            # c'est une annulation, pas une fin normale.
            tour.statut = "annule"
        return tour.statut

    # ── démarrage du backend ────────────────────────────────────────

    def reconcilier(self, finir_historique: Callable[[str, str, dict], Any]) -> list[str]:
        """Tout tour `en_cours` en base au démarrage a perdu son processus :
        posé `interrompu`, et sa réponse partielle — reconstituée de ses
        événements — enregistrée dans l'historique, marquée comme telle."""
        interrompus: list[str] = []
        with _session_db() as s:
            rows = s.execute(select(TourRow).where(TourRow.statut == "en_cours")).scalars().all()
            for r in rows:
                if r.id in self._tours:
                    continue
                charges = s.execute(select(TourEvenementRow.kind, TourEvenementRow.charge).where(
                    TourEvenementRow.tour_id == r.id).order_by(TourEvenementRow.seq)).all()
                partiel = "".join(json.loads(c).get("text", "") for k, c in charges if k == "content")
                deja_clos = any(k == "done" for k, _ in charges)
                r.statut, r.fin = "interrompu", datetime.now(UTC)
                r.raison_fin = "le backend s'est arrêté pendant la génération"
                fin = {"kind": "tour_fin", "statut": "interrompu", "raison": r.raison_fin,
                       "seq": r.dernier_seq + 1, "metriques": None, "message_index": None}
                s.add(TourEvenementRow(tour_id=r.id, seq=r.dernier_seq + 1, kind="tour_fin",
                                       charge=json.dumps(fin, ensure_ascii=False)))
                r.dernier_seq += 1
                if not deja_clos:
                    try:
                        finir_historique(r.session_id, partiel, {
                            "runtime": r.runtime or "direct", "model": r.modele,
                            "interrompu": True, "tour_id": r.id})
                    except Exception:  # noqa: BLE001
                        logger.warning("historique du tour %s non clos", r.id, exc_info=True)
                interrompus.append(r.id)
            limite = datetime.now(UTC).timestamp() - RETENTION_BASE_JOURS * 86400
            vieux = s.execute(select(TourRow.id).where(
                TourRow.fin.is_not(None),
                TourRow.fin < datetime.fromtimestamp(limite, UTC))).scalars().all()
            if vieux:
                s.execute(delete(TourEvenementRow).where(TourEvenementRow.tour_id.in_(vieux)))
            s.commit()
        return interrompus


def _resume_row(r: TourRow, avec_metriques: bool = False) -> dict[str, Any]:
    out = {"tour_id": r.id, "session_id": r.session_id, "statut": r.statut,
           "runtime": r.runtime, "modele": r.modele, "seq": r.dernier_seq,
           "debut": r.debut.isoformat() if r.debut else None,
           "fin": r.fin.isoformat() if r.fin else None, "raison_fin": r.raison_fin,
           "message_index": r.message_index, "routage": json.loads(r.routage or "{}")}
    if avec_metriques:
        out["metriques"] = json.loads(r.metriques or "{}") or None
    return out


_registre: Optional[RegistreTours] = None


def registre() -> RegistreTours:
    global _registre
    if _registre is None:
        _registre = RegistreTours()
    return _registre


def reset_pour_tests() -> None:
    global _registre
    _registre = None
    _moteurs.clear()
