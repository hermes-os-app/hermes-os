"""Persistance canonique des travaux de la Factory.

Le backend est la seule source de vérité : le frontend lit ces tables par
l'API, aucun fichier Markdown ne fait foi à leur place. Trois tables dans la
base SQLite commune (motif de `benchmark_suite/qualif/store.py`) :

- `factory_travail` — l'état global d'un travail ;
- `factory_transition` — chaque changement d'état, avec une clé
  d'idempotence : un événement rejoué ne fait pas avancer deux fois ;
- `factory_execution_role` — chaque intervention d'un rôle, par cycle, avec
  sa sortie, son verdict, ses findings et le contexte réellement préparé.
  Les cycles précédents restent lisibles : rien n'est écrasé.

**Reprise après interruption.** Un travail actif porte l'empreinte du
processus qui l'orchestre. `reconcilier()` ne bloque (`interrompu`) que les
travaux dont le propriétaire est **prouvé mort** — jamais ceux d'un processus
vivant. C'est l'inverse de `qualif/store.marquer_interrompues`, qui ferme tout
ce qui est en cours sans regarder qui le porte (incident du 2026-10-15).
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Optional

from sqlalchemy import Float, Integer, String, Text, UniqueConstraint, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from backend.factory.etats import ACTIFS, TERMINAUX, Etat, verifier
from backend.memory.db import Base

MAX_SORTIE = 65536


class TravailIntrouvable(KeyError):
    pass


class SuppressionRefusee(RuntimeError):
    """Un travail non terminé, ou tenu par un programme encore ouvert, ne se supprime pas."""


class ArchivageRefuse(RuntimeError):
    """Un travail qui avance, attend un accord ou est déjà clos ne se range pas dans les archives."""


#: Ce qui est arrêté et peut reprendre : un travail en marche doit rester visible, un travail clos a déjà l'Historique.
ARCHIVABLES = frozenset({Etat.BLOCKED, Etat.PAUSED})


def archive_de(t: dict[str, Any]) -> dict[str, Any] | None:
    """La marque d'archivage encore valable : rien n'a bougé dans le travail depuis. Comparer les dates plutôt que l'état :
    un travail débloqué puis bloqué de nouveau doit réapparaître, son second blocage n'a été vu par personne."""
    marque = (t.get("changements") or {}).get("archive")
    return marque if isinstance(marque, dict) and float(marque.get("le") or 0) >= float(t.get("modifie_le") or 0) else None


class ConflitDeVersion(RuntimeError):
    """Le travail a changé depuis la lecture : la modification est refusée."""


class FactoryTravailRow(Base):
    __tablename__ = "factory_travail"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    titre: Mapped[str] = mapped_column(String(200), default="")
    demande: Mapped[str] = mapped_column(Text, default="")
    projet_id: Mapped[str] = mapped_column(String(80), index=True, default="")
    workspace: Mapped[str] = mapped_column(Text, default="")
    statut: Mapped[str] = mapped_column(String(24), index=True)
    etat_avant_blocage: Mapped[str] = mapped_column(String(24), default="")
    raison_blocage: Mapped[str] = mapped_column(String(40), default="")
    detail_blocage: Mapped[str] = mapped_column(Text, default="")
    cycle: Mapped[int] = mapped_column(Integer, default=0)
    reprises: Mapped[int] = mapped_column(Integer, default=0)
    max_reprises: Mapped[int] = mapped_column(Integer, default=2)
    criteres_json: Mapped[str] = mapped_column(Text, default="[]")
    contraintes_json: Mapped[str] = mapped_column(Text, default="[]")
    specification: Mapped[str] = mapped_column(Text, default="")
    plan_json: Mapped[str] = mapped_column(Text, default="[]")
    validations_json: Mapped[str] = mapped_column(Text, default="[]")
    applicabilite_json: Mapped[str] = mapped_column(Text, default="{}")
    changements_json: Mapped[str] = mapped_column(Text, default="{}")
    decision_json: Mapped[str] = mapped_column(Text, default="{}")
    approbation_id: Mapped[str] = mapped_column(String(80), default="")
    checkpoint: Mapped[str] = mapped_column(String(80), default="")
    proprietaire: Mapped[str] = mapped_column(String(80), default="")
    version: Mapped[int] = mapped_column(Integer, default=0)
    cree_le: Mapped[float] = mapped_column(Float, default=0.0)
    modifie_le: Mapped[float] = mapped_column(Float, default=0.0)
    fini_le: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class FactoryTransitionRow(Base):
    __tablename__ = "factory_transition"
    __table_args__ = (UniqueConstraint("travail_id", "cle", name="uq_factory_transition_cle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    travail_id: Mapped[str] = mapped_column(String(40), index=True)
    de: Mapped[str] = mapped_column(String(24))
    vers: Mapped[str] = mapped_column(String(24))
    raison: Mapped[str] = mapped_column(String(40), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    cle: Mapped[str] = mapped_column(String(120))
    le: Mapped[float] = mapped_column(Float, default=0.0)


class FactoryExecutionRoleRow(Base):
    __tablename__ = "factory_execution_role"
    __table_args__ = (UniqueConstraint("travail_id", "cycle", "role", "tentative",
                                       name="uq_factory_execution_role"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    travail_id: Mapped[str] = mapped_column(String(40), index=True)
    cycle: Mapped[int] = mapped_column(Integer, default=0)
    role: Mapped[str] = mapped_column(String(48), index=True)
    tentative: Mapped[int] = mapped_column(Integer, default=1)
    #: en_attente | en_cours | termine | erreur | non_applicable | bloque | reporte (verdict repris)
    statut: Mapped[str] = mapped_column(String(16), index=True)
    #: PASS | CHANGES | INVALIDE (sortie illisible) — vide hors revue
    verdict: Mapped[str] = mapped_column(String(12), default="")
    findings_json: Mapped[str] = mapped_column(Text, default="[]")
    sortie: Mapped[str] = mapped_column(Text, default="")
    raison: Mapped[str] = mapped_column(Text, default="")
    mission_id: Mapped[str] = mapped_column(String(40), default="")
    modele: Mapped[str] = mapped_column(String(200), default="")
    contexte_json: Mapped[str] = mapped_column(Text, default="{}")
    erreur: Mapped[str] = mapped_column(Text, default="")
    debut: Mapped[float] = mapped_column(Float, default=0.0)
    fin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class FactoryProgrammeRow(Base):
    """Un projet long : une suite ordonnée de jalons, chacun un travail Factory
    complet (spec → revues → Quality Gate). Le programme ne construit rien, il
    enchaîne — et reprend au bon jalon après une interruption."""
    __tablename__ = "factory_programme"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    titre: Mapped[str] = mapped_column(String(200), default="")
    demande: Mapped[str] = mapped_column(Text, default="")
    projet_id: Mapped[str] = mapped_column(String(80), index=True, default="")
    workspace: Mapped[str] = mapped_column(Text, default="")
    #: propose | en_cours | bloque | termine | annule
    statut: Mapped[str] = mapped_column(String(16), index=True, default="propose")
    raison: Mapped[str] = mapped_column(Text, default="")
    jalons_json: Mapped[str] = mapped_column(Text, default="[]")
    version: Mapped[int] = mapped_column(Integer, default=0)
    cree_le: Mapped[float] = mapped_column(Float, default=0.0)
    modifie_le: Mapped[float] = mapped_column(Float, default=0.0)
    fini_le: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


def nouvel_id(prefixe: str) -> str:
    return f"{prefixe}_{uuid.uuid4().hex[:12]}"


_JSON = {"criteres_json": "criteres", "contraintes_json": "contraintes", "plan_json": "plan",
         "validations_json": "validations", "applicabilite_json": "applicabilite",
         "changements_json": "changements", "decision_json": "decision"}


def _travail(r: FactoryTravailRow) -> dict[str, Any]:
    d = {c: getattr(r, c) for c in ("id", "titre", "demande", "projet_id", "workspace", "statut",
                                     "etat_avant_blocage", "raison_blocage", "detail_blocage",
                                     "cycle", "reprises", "max_reprises", "specification",
                                     "approbation_id", "checkpoint", "proprietaire", "version",
                                     "cree_le", "modifie_le", "fini_le")}
    for col, cle in _JSON.items():
        d[cle] = json.loads(getattr(r, col) or "null")
    return d


def _execution(r: FactoryExecutionRoleRow) -> dict[str, Any]:
    return {"id": r.id, "travail_id": r.travail_id, "cycle": r.cycle, "role": r.role,
            "tentative": r.tentative, "statut": r.statut, "verdict": r.verdict,
            "findings": json.loads(r.findings_json or "[]"), "sortie": r.sortie,
            "raison": r.raison, "mission_id": r.mission_id, "modele": r.modele,
            "contexte": json.loads(r.contexte_json or "{}"), "erreur": r.erreur,
            "debut": r.debut, "fin": r.fin}


def _programme(r: FactoryProgrammeRow) -> dict[str, Any]:
    d = {c: getattr(r, c) for c in ("id", "titre", "demande", "projet_id", "workspace", "statut",
                                     "raison", "version", "cree_le", "modifie_le", "fini_le")}
    d["jalons"] = json.loads(r.jalons_json or "[]")
    return d


STATUTS_PROGRAMME_CLOS = ("termine", "annule")


class StoreFactory:
    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.core.config import get_settings
            from backend.memory.db import init_db, make_engine, make_session_factory

            engine = make_engine(get_settings().sqlite_path)
            init_db(engine)
            session_factory = make_session_factory(engine)
        self._sf = session_factory
        self._verrou = threading.RLock()

    # ── travaux ──────────────────────────────────────────────────────

    def creer(self, *, titre: str, demande: str, projet_id: str, workspace: str,
              criteres: list[str], contraintes: list[str], max_reprises: int,
              proprietaire: str) -> dict[str, Any]:
        maintenant = time.time()
        r = FactoryTravailRow(
            id=nouvel_id("fact"), titre=titre[:200], demande=demande, projet_id=projet_id,
            workspace=workspace, statut=Etat.RECEIVED.value, max_reprises=max_reprises,
            criteres_json=json.dumps(criteres, ensure_ascii=False),
            contraintes_json=json.dumps(contraintes, ensure_ascii=False),
            proprietaire=proprietaire, cree_le=maintenant, modifie_le=maintenant)
        with self._verrou, self._sf() as s:
            s.add(r)
            s.add(FactoryTransitionRow(travail_id=r.id, de="", vers=Etat.RECEIVED.value,
                                       raison="creation", cle="creation", le=maintenant))
            s.commit()
            return _travail(r)

    def lire(self, tid: str) -> dict[str, Any]:
        with self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is None:
                raise TravailIntrouvable(tid)
            return _travail(r)

    def lister(self, *, limite: int = 200) -> list[dict[str, Any]]:
        with self._sf() as s:
            rows = s.scalars(select(FactoryTravailRow)
                             .order_by(FactoryTravailRow.cree_le.desc()).limit(limite)).all()
            return [_travail(r) for r in rows]

    def mettre_a_jour(self, tid: str, **champs: Any) -> dict[str, Any]:
        """Champs de contenu (spec, plan…). Le statut ne passe **jamais** par ici."""
        if "statut" in champs:
            raise ValueError("le statut ne change que par transitionner()")
        with self._verrou, self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is None:
                raise TravailIntrouvable(tid)
            if Etat(r.statut) in TERMINAUX:
                raise ConflitDeVersion(f"travail {tid} clos ({r.statut}) : historique immuable")
            for cle, val in champs.items():
                col = next((c for c, k in _JSON.items() if k == cle), None)
                if col:
                    setattr(r, col, json.dumps(val, ensure_ascii=False))
                else:
                    setattr(r, cle, val)
            r.version += 1
            r.modifie_le = time.time()
            s.commit()
            return _travail(r)

    def transitionner(self, tid: str, vers: Etat | str, *, raison: str = "", detail: str = "",
                      cle: str | None = None, version_attendue: int | None = None
                      ) -> tuple[dict[str, Any], bool]:
        """Changer d'état si la machine l'autorise. Rend `(travail, applique)`.

        `cle` : idempotence — une transition déjà enregistrée sous cette clé
        n'est pas rejouée (`applique=False`), même si l'événement revient."""
        vers = Etat(vers)
        with self._verrou, self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is None:
                raise TravailIntrouvable(tid)
            if cle:
                deja = s.scalars(select(FactoryTransitionRow).where(
                    FactoryTransitionRow.travail_id == tid, FactoryTransitionRow.cle == cle)).first()
                if deja is not None:
                    return _travail(r), False
            if version_attendue is not None and version_attendue != r.version:
                raise ConflitDeVersion(f"version {r.version} ≠ {version_attendue}")
            de, vers = verifier(r.statut, vers)
            maintenant = time.time()
            if vers in (Etat.BLOCKED, Etat.PAUSED):
                # Une pause se reprend là où elle a eu lieu, comme un blocage.
                r.etat_avant_blocage = de.value
                r.raison_blocage = raison
                r.detail_blocage = detail
            elif de in (Etat.BLOCKED, Etat.PAUSED):
                r.raison_blocage = r.detail_blocage = ""
            r.statut = vers.value
            r.version += 1
            r.modifie_le = maintenant
            if vers in TERMINAUX:
                r.fini_le = maintenant
            s.add(FactoryTransitionRow(travail_id=tid, de=de.value, vers=vers.value, raison=raison,
                                       detail=detail[:4000],
                                       cle=cle or f"auto:{r.version}:{vers.value}", le=maintenant))
            try:
                s.commit()
            except IntegrityError:
                s.rollback()
                return self.lire(tid), False
            return _travail(r), True

    def transitions(self, tid: str) -> list[dict[str, Any]]:
        with self._sf() as s:
            rows = s.scalars(select(FactoryTransitionRow).where(FactoryTransitionRow.travail_id == tid)
                             .order_by(FactoryTransitionRow.id)).all()
            return [{"de": r.de, "vers": r.vers, "raison": r.raison, "detail": r.detail,
                     "cle": r.cle, "le": r.le} for r in rows]

    def supprimer(self, tid: str) -> None:
        """Retire un travail **terminé** (réussi, échoué ou annulé) de la liste, avec ses transitions et
        ses interventions. Jamais le workspace : ce qui a été écrit sur le disque appartient au projet.

        Constaté le 2026-10-22 : un travail annulé ne pouvait plus rien devenir (un terminal ne se
        rouvre pas), si bien que la liste s'allongeait sans qu'on puisse la nettoyer. Un travail encore
        vivant est refusé — le supprimer sous les pieds de l'orchestrateur laisserait un rôle écrire
        dans un travail disparu — comme un travail dont un programme ouvert attend encore le résultat."""
        with self._verrou, self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is None:
                raise TravailIntrouvable(tid)
            if Etat(r.statut) not in TERMINAUX:
                raise SuppressionRefusee(f"travail {r.statut} : annulez-le d'abord")
            for p in s.scalars(select(FactoryProgrammeRow)
                               .where(FactoryProgrammeRow.statut.in_(("propose", "en_cours", "bloque")))).all():
                if any(j.get("travail_id") == tid for j in json.loads(p.jalons_json or "[]")):
                    raise SuppressionRefusee(f"le programme « {p.titre} » attend encore ce travail")
            s.execute(delete(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.travail_id == tid))
            s.execute(delete(FactoryTransitionRow).where(FactoryTransitionRow.travail_id == tid))
            s.delete(r)
            s.commit()

    def archiver(self, tid: str, archiver: bool = True) -> dict[str, Any]:
        """Ranger un travail arrêté hors de la liste d'attente, ou l'y remettre. Rien n'est effacé ni fermé.

        Le 2026-12-23, dix-huit essais de banc bloqués occupaient « T'attend » : les annuler les aurait clos pour de
        bon, les supprimer aurait perdu leurs mesures. La marque vit dans `changements` (comme la file, H4) et porte
        sa date : dès que le travail bouge, elle ne compte plus (`archive_de`)."""
        with self._verrou, self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is None:
                raise TravailIntrouvable(tid)
            if archiver and Etat(r.statut) not in ARCHIVABLES:
                raise ArchivageRefuse(f"travail {r.statut} : seul un travail bloqué ou suspendu s'archive")
            ch = json.loads(r.changements_json or "null") or {}
            if archiver:
                ch["archive"] = {"le": time.time()}
            else:
                ch.pop("archive", None)
            # `modifie_le` ne bouge pas : ranger n'est pas travailler, et l'ordre de la liste en dépend.
            r.changements_json = json.dumps(ch, ensure_ascii=False)
            r.version += 1
            s.commit()
            return _travail(r)

    def reprendre_propriete(self, tid: str, proprietaire: str) -> None:
        with self._verrou, self._sf() as s:
            r = s.get(FactoryTravailRow, tid)
            if r is not None:
                r.proprietaire = proprietaire
                s.commit()

    # ── interventions des rôles ──────────────────────────────────────

    def ouvrir_execution(self, tid: str, *, cycle: int, role: str, statut: str = "en_cours",
                         raison: str = "", contexte: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._verrou, self._sf() as s:
            n = len(s.scalars(select(FactoryExecutionRoleRow.id).where(
                FactoryExecutionRoleRow.travail_id == tid, FactoryExecutionRoleRow.cycle == cycle,
                FactoryExecutionRoleRow.role == role)).all())
            r = FactoryExecutionRoleRow(
                id=nouvel_id("frole"), travail_id=tid, cycle=cycle, role=role, tentative=n + 1,
                statut=statut, raison=raison,
                contexte_json=json.dumps(contexte or {}, ensure_ascii=False), debut=time.time(),
                fin=time.time() if statut in ("non_applicable",) else None)
            s.add(r)
            s.commit()
            return _execution(r)

    def fermer_execution(self, eid: str, *, statut: str, verdict: str = "",
                         findings: list[dict[str, Any]] | None = None, sortie: str = "",
                         mission_id: str = "", modele: str = "", erreur: str = "",
                         contexte: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._verrou, self._sf() as s:
            r = s.get(FactoryExecutionRoleRow, eid)
            if r is None:
                raise TravailIntrouvable(eid)
            if r.fin is not None:
                # Une intervention close ne se réécrit pas : un événement
                # dupliqué ne remplace pas un verdict.
                return _execution(r)
            r.statut, r.verdict = statut, verdict
            r.findings_json = json.dumps(findings or [], ensure_ascii=False)
            r.sortie = sortie[:MAX_SORTIE]
            r.mission_id, r.modele, r.erreur = mission_id, modele, erreur[:8000]
            if contexte is not None:
                r.contexte_json = json.dumps(contexte, ensure_ascii=False)
            r.fin = time.time()
            s.commit()
            return _execution(r)

    def executions(self, tid: str, *, cycle: int | None = None) -> list[dict[str, Any]]:
        with self._sf() as s:
            q = select(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.travail_id == tid)
            if cycle is not None:
                q = q.where(FactoryExecutionRoleRow.cycle == cycle)
            rows = s.scalars(q.order_by(FactoryExecutionRoleRow.debut)).all()
            return [_execution(r) for r in rows]

    def executions_depuis(self, depuis: float) -> list[dict[str, Any]]:
        """Toutes les interventions commencées après `depuis` (horodatage), tous travaux confondus."""
        with self._sf() as s:
            rows = s.scalars(select(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.debut >= depuis)
                             .order_by(FactoryExecutionRoleRow.debut)).all()
            return [_execution(r) for r in rows]

    def derniere(self, tid: str, role: str, cycle: int) -> dict[str, Any] | None:
        lignes = [e for e in self.executions(tid, cycle=cycle) if e["role"] == role]
        return lignes[-1] if lignes else None

    # ── programmes (projets longs, par jalons) ───────────────────────

    def creer_programme(self, *, titre: str, demande: str, projet_id: str, workspace: str,
                        jalons: list[dict[str, Any]]) -> dict[str, Any]:
        maintenant = time.time()
        r = FactoryProgrammeRow(
            id=nouvel_id("prog"), titre=titre[:200], demande=demande, projet_id=projet_id,
            workspace=workspace, statut="propose",
            jalons_json=json.dumps(jalons, ensure_ascii=False), cree_le=maintenant,
            modifie_le=maintenant)
        with self._verrou, self._sf() as s:
            s.add(r)
            s.commit()
            return _programme(r)

    def lire_programme(self, pid: str) -> dict[str, Any]:
        with self._sf() as s:
            r = s.get(FactoryProgrammeRow, pid)
            if r is None:
                raise TravailIntrouvable(pid)
            return _programme(r)

    def lister_programmes(self, *, limite: int = 100) -> list[dict[str, Any]]:
        with self._sf() as s:
            rows = s.scalars(select(FactoryProgrammeRow)
                             .order_by(FactoryProgrammeRow.cree_le.desc()).limit(limite)).all()
            return [_programme(r) for r in rows]

    def mettre_a_jour_programme(self, pid: str, *, statut: str | None = None,
                                raison: str | None = None,
                                jalons: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        with self._verrou, self._sf() as s:
            r = s.get(FactoryProgrammeRow, pid)
            if r is None:
                raise TravailIntrouvable(pid)
            if r.statut in STATUTS_PROGRAMME_CLOS:
                raise ConflitDeVersion(f"programme {pid} clos ({r.statut}) : historique immuable")
            if statut is not None:
                r.statut = statut
                if statut in STATUTS_PROGRAMME_CLOS:
                    r.fini_le = time.time()
            if raison is not None:
                r.raison = raison
            if jalons is not None:
                r.jalons_json = json.dumps(jalons, ensure_ascii=False)
            r.version += 1
            r.modifie_le = time.time()
            s.commit()
            return _programme(r)

    # ── reprise ──────────────────────────────────────────────────────

    def reconcilier(self, vivant: Any = None) -> list[str]:
        """Bloquer (`interrompu`) les travaux actifs dont le propriétaire est
        **prouvé** mort. Indécidable → on ne touche à rien."""
        if vivant is None:
            from backend.runs.reconciliation import processus_vivant as vivant
        bloques = []
        for t in self.lister(limite=1000):
            if Etat(t["statut"]) not in ACTIFS:
                continue
            if vivant(t["proprietaire"]) is not False:
                continue
            self.transitionner(t["id"], Etat.BLOCKED, raison="interrompu",
                               detail="le processus qui orchestrait ce travail s'est arrêté",
                               cle=f"interrompu:{t['proprietaire']}")
            bloques.append(t["id"])
        self.clore_executions_orphelines()
        return bloques

    def clore_executions_orphelines(self) -> list[str]:
        """Fermer en `erreur` les interventions restées `en_cours` d'un travail qui n'est plus actif.

        Relevé le 2026-11-12 : 14 interventions `en_cours` sans fin, la plus vieille de 157 h, sur des travaux annulés ou
        bloqués. Elles comptaient comme des rôles qui tournent dans chaque mesure par rôle et par modèle.

        La fin écrite est celle du travail, pas l'heure du ménage : ces 14 lignes, closes au redémarrage du 13 novembre, duraient
        une semaine chacune (2 082 h sur les 2 146 h enregistrées). Les lignes déjà faussées se corrigent au passage."""
        closes = []
        marque = "interrompue : son travail n'est plus actif (réconciliation)"
        arrets = [e.value for e in Etat if e not in ACTIFS]

        def fin_du_travail(s: Any, r: FactoryExecutionRoleRow) -> float | None:
            return s.scalars(select(FactoryTransitionRow.le).where(
                FactoryTransitionRow.travail_id == r.travail_id, FactoryTransitionRow.le >= r.debut,
                FactoryTransitionRow.vers.in_(arrets)).order_by(FactoryTransitionRow.le)).first()

        with self._verrou, self._sf() as s:
            for r in s.scalars(select(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.erreur.contains(marque))).all():
                vraie = fin_du_travail(s, r)
                if vraie is not None and r.fin is not None and r.fin > vraie:
                    r.fin = vraie
            for r in s.scalars(select(FactoryExecutionRoleRow).where(FactoryExecutionRoleRow.statut == "en_cours",
                                                                     FactoryExecutionRoleRow.fin.is_(None))).all():
                t = s.get(FactoryTravailRow, r.travail_id)
                if t is not None and Etat(t.statut) in ACTIFS:
                    continue
                r.statut, r.fin = "erreur", fin_du_travail(s, r) or time.time()
                r.erreur = (r.erreur or "") + marque
                closes.append(r.id)
            s.commit()
        return closes
