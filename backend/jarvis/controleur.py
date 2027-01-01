"""Le Contrôleur Jarvis : dispatch, priorités, annulation, suivi. Aucun modèle n'est appelé ici.

Une tâche de fond est une suite d'étages ; chaque étape d'un étage est une mission lancée par le même exécuteur que la
Factory : porte Aegis, graphe partagé, Hermes Agent, bail, vérification. Le parallélisme vient des slots, que
`GraphExecutor` lit au catalogue. Un slot n'est pas un agent : l'historique et l'état restent dans la session de chaque
mission et ici.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from backend.jarvis import constats as _constats
from backend.jarvis.carnet import carnet
from backend.jarvis.reglages import combinaisons, recettes, reglages

logger = logging.getLogger(__name__)

STATUTS_FINAUX = ("terminee", "partielle", "echouee", "annulee")


#: Mesuré le 2026-11-04 : un vérificateur a rendu un bon travail sous son propre titre, deux fois de suite identique. La
#: reprise lui dit ce qui manquait, sinon elle rejoue le même échec.
ROLES_REDACTEURS = ("JARVIS_SYNTHETISEUR", "JARVIS_ASSISTANT")
RAPPEL_FORMAT = "\n\nTa réponse précédente n'avait pas de section `## Constats` : cette section est obligatoire, à la fin."


class ErreurTache(ValueError):
    pass


@dataclass
class Etape:
    cle: str
    role: str
    titre: str
    statut: str = "attente"
    mission_id: str = ""
    erreur: str = ""
    essais: int = 0


@dataclass
class Tache:
    id: str
    recette: str
    objectif: str
    workspace: str
    projet_id: str = ""
    #: Retenu à la création : changer de combinaison ne touche pas une tâche déjà partie.
    modele: str = ""
    statut: str = "attente"
    etapes: list[Etape] = field(default_factory=list)
    consignes: list[str] = field(default_factory=list)
    synthese: str = ""
    annoncee: bool = False
    cree_a: float = field(default_factory=time.time)
    fini_a: float = 0.0

    def public(self) -> dict[str, Any]:
        return asdict(self)


def _publier(evenement: str, tache: Tache, **details: Any) -> None:
    from backend.core.event_hub import get_event_hub

    get_event_hub().publish(evenement, {"tache_id": tache.id, "recette": tache.recette, "objectif": tache.objectif,
                                        "statut": tache.statut, **details})


def _dossier(tache_id: str) -> Path:
    from backend.core import etat

    return etat.chemin("jarvis", "taches", tache_id, "etat.json").parent


class Controleur:
    def __init__(self, executeur: Any = None):
        self._executeur = executeur
        self._taches: dict[str, Tache] = {}
        self._file: list[str] = []
        self._active: Optional[str] = None
        self._tache_async: Optional[asyncio.Task] = None
        self._etages_courants: set[asyncio.Task] = set()
        self._charger()

    def _charger(self) -> None:
        """Le fil de `_derouler` ne survit pas à un redémarrage : ce qui tournait est dit interrompu, pas en cours."""
        from backend.core import etat

        for fichier in etat.chemin("jarvis", "taches").glob("*/etat.json"):
            try:
                brut = json.loads(fichier.read_text(encoding="utf-8"))
                t = Tache(**{**brut, "etapes": [Etape(**e) for e in brut["etapes"]]})
            except (OSError, ValueError, TypeError, KeyError):
                logger.warning("tâche illisible : %s", fichier)
                continue
            if t.statut not in STATUTS_FINAUX:
                t.statut = "echouee"
                t.fini_a = time.time()
                for e in t.etapes:
                    if e.statut in ("attente", "en_cours"):
                        e.statut = "echouee"
                self._ecrire(t)
            self._taches[t.id] = t

    @property
    def executeur(self) -> Any:
        if self._executeur is None:
            from backend.factory.execution import ExecuteurParMission

            self._executeur = ExecuteurParMission()
        return self._executeur

    # ── lecture ──────────────────────────────────────────────────────

    def remplacer_synthese(self, ancienne: str, nouvelle: str) -> None:
        """Sur la tâche qui la porte : pendant une relecture, une autre tâche a pu partir."""
        for t in self._taches.values():
            if t.synthese == ancienne:
                t.synthese = nouvelle
                self._ecrire(t)
                return

    def tache(self, tache_id: str = "") -> Optional[Tache]:
        if tache_id:
            return self._taches.get(tache_id)
        if self._active:
            return self._taches.get(self._active)
        return max(self._taches.values(), key=lambda t: t.cree_a, default=None)

    def en_vie(self) -> Optional[Tache]:
        return self._taches.get(self._active) if self._active else None

    def a_annoncer(self) -> str:
        """Les fins que l'opérateur n'a pas entendues (D17). Une phrase de plus au retour, jamais deux fois la même."""
        from backend.jarvis.commentaires import gabarit_fin

        phrases = []
        for t in sorted(self._taches.values(), key=lambda x: x.cree_a):
            if t.statut in STATUTS_FINAUX and not t.annoncee:
                t.annoncee = True
                self._ecrire(t)
                phrases.append(gabarit_fin(t.public(), len(_constats.uniques(_constats.lire(_dossier(t.id))))))
        return " ".join(phrases)

    def etat(self, tache_id: str = "") -> dict[str, Any]:
        """Ce que Jarvis a le droit de dire d'une tâche : l'état réel et les constats lus sur le disque."""
        t = self.tache(tache_id)
        if t is None:
            return {"tache": None, "constats": [], "file": list(self._file)}
        return {"tache": t.public(), "constats": _constats.lire(_dossier(t.id)), "file": list(self._file)}

    async def balayer_orphelines(self) -> int:
        """Une mission de sous-agent sans tâche vivante n'a plus personne pour la lire : redémarrage en plein run,
        refus d'Aegis avant le départ. Elle restait `running` ou `ready`, affichée comme du travail en cours."""
        from backend.mission import routes as mission_routes

        if self._active:
            return 0
        orphelines = [m for m in mission_routes._missions.values()
                      if str((m.metadata or {}).get("factory_role") or "").startswith("JARVIS_")
                      and getattr(m.status, "value", m.status) in ("running", "paused", "ready", "created", "validated")]
        for m in orphelines:
            await mission_routes.cancel_mission(m.mission_id)
        return len(orphelines)

    # ── dispatch ─────────────────────────────────────────────────────

    def creer(self, recette: str, objectif: str, *, workspace: str = "", projet_id: str = "") -> Tache:
        spec = recettes().get(recette)
        if spec is None:
            raise ErreurTache(f"recette inconnue : {recette}")
        if not objectif.strip():
            raise ErreurTache("objectif vide")
        if spec.get("projet_requis") and not (workspace and projet_id):
            raise ErreurTache(f"la recette {recette} exige un projet actif et validé")
        tid = f"jrv_{uuid.uuid4().hex[:12]}"
        choix = combinaisons().get(carnet().options()["combinaison"])
        t = Tache(id=tid, recette=recette, objectif=objectif.strip(), workspace=workspace, projet_id=projet_id,
                  modele=choix["modele"] if choix and recette in choix.get("recettes", [recette]) else "",
                  etapes=[Etape(e["cle"], e["role"], e["titre"]) for etage in spec["etages"] for e in etage])
        self._taches[tid] = t
        self._ecrire(t)
        return t

    def lancer(self, t: Tache) -> Tache:
        if self._active:
            self._file.append(t.id)
            _publier("jarvis.tache.en_attente", t, position=len(self._file))
            return t
        self._demarrer(t)
        return t

    def _demarrer(self, t: Tache, *, differee: bool = False) -> None:
        self._active = t.id
        t.statut = "en_cours"
        self._ecrire(t)
        _publier("jarvis.tache.demarree", t, differee=differee)
        self._tache_async = asyncio.ensure_future(self._derouler(t))

    def ajouter_consigne(self, tache_id: str, consigne: str) -> bool:
        """D13 : un run lancé ne reçoit plus rien ; la consigne vaut pour les étapes suivantes."""
        t = self.tache(tache_id)
        if t is None or t.statut in STATUTS_FINAUX or not consigne.strip():
            return False
        t.consignes.append(consigne.strip())
        self._ecrire(t)
        return True

    async def annuler(self, tache_id: str = "") -> bool:
        t = self.tache(tache_id)
        if t is None or t.statut in STATUTS_FINAUX:
            return False
        if t.id in self._file:
            self._file.remove(t.id)
            self._clore(t, "annulee")
            return True
        for tache in list(self._etages_courants):
            tache.cancel()
        for e in t.etapes:
            if e.statut == "en_cours" and e.mission_id:
                try:
                    await self.executeur.annuler(e.mission_id)
                except Exception:  # noqa: BLE001 — la suivante doit partir quand même
                    logger.warning("annulation de %s en échec", e.mission_id, exc_info=True)
        if self._tache_async is not None:
            self._tache_async.cancel()
        return True

    # ── déroulé ──────────────────────────────────────────────────────

    async def _derouler(self, t: Tache) -> None:
        spec = recettes()[t.recette]
        try:
            for etage in spec["etages"]:
                etapes = [next(e for e in t.etapes if e.cle == x["cle"]) for x in etage]
                courants = {asyncio.ensure_future(self._executer_etape(t, e, x)) for e, x in zip(etapes, etage)}
                self._etages_courants |= courants
                try:
                    await asyncio.gather(*courants)
                finally:
                    self._etages_courants -= courants
            manquantes = [e.titre for e in t.etapes if e.statut != "faite"]
            if not manquantes:
                self._clore(t, "terminee")
            elif any(e.statut == "faite" for e in t.etapes):
                t.synthese = (t.synthese + f"\n\nÉtapes manquantes : {', '.join(manquantes)}.").strip()
                self._clore(t, "partielle", manquantes=manquantes)
            else:
                self._clore(t, "echouee", manquantes=manquantes)
        except asyncio.CancelledError:
            for e in t.etapes:
                if e.statut in ("attente", "en_cours"):
                    e.statut = "annulee"
            from backend.ral.adapters.sessions_de_mission import registre

            registre().condamner(f"travail:{t.id}-")
            self._clore(t, "annulee")
            raise
        except Exception as exc:  # noqa: BLE001 — une tâche de fond ne doit pas mourir en silence
            logger.exception("tâche %s en échec", t.id)
            self._clore(t, "echouee", erreur=f"{type(exc).__name__}: {exc}")
        finally:
            await self._fermer_sessions(t)
            self._active = None
            await self.balayer_orphelines()
            if self._file:
                suivante = self._taches.get(self._file.pop(0))
                if suivante is not None:
                    self._demarrer(suivante, differee=True)

    def _prompt(self, t: Tache, e: Etape, x: dict[str, Any]) -> str:
        """Le vérificateur reçoit les affirmations et leurs sources, jamais les conclusions (D11)."""
        lus = _constats.lire(_dossier(t.id))
        tous = _constats.uniques(lus)
        matiere = ""
        if e.role == "JARVIS_VERIFICATEUR":
            matiere = "\n\n## Affirmations à vérifier\n" + "\n".join(
                f"- {c['fait']} | {c.get('source', '')}" for c in tous)
        elif e.role == "JARVIS_SYNTHETISEUR":
            # Une affirmation fausse restée à côté de sa correction se retrouvait dans le résultat, recommandation comprise.
            verifies = _constats.uniques([c for c in lus if c.get("etape") == "verification"])
            matiere = "\n\n## Constats\n" + "\n".join(f"- {c['fait']} | {c.get('source', '')}" for c in verifies or tous)
        consignes = ("\n\n## Consignes de l'opérateur\n" + "\n".join(f"- {c}" for c in t.consignes)) if t.consignes else ""
        redacteur = e.role in ROLES_REDACTEURS
        verificateur = e.role == "JARVIS_VERIFICATEUR"
        return (f"# Objectif\n{t.objectif}\n\n# Ta tâche\n{x['consigne']}{matiere}{consignes}\n\n"
                f"{_constats.FORMAT_REDACTEUR if redacteur else _constats.FORMAT_VERIFICATEUR if verificateur else _constats.FORMAT}")

    async def _executer_etape(self, t: Tache, e: Etape, x: dict[str, Any]) -> None:
        from backend.factory.orchestrateur import DemandeRole
        from backend.factory.roles import registre

        agents = reglages()["agents"]
        for essai in range(int(agents["reprises"]) + 1):
            e.statut, e.essais, e.erreur = "en_cours", essai + 1, ""
            self._ecrire(t)
            _publier("jarvis.tache.etape", t, etape=e.cle, titre=e.titre, statut_etape="en_cours")
            demande = DemandeRole(
                travail_id=f"{t.id}-{e.cle}-{essai}", cycle=essai, role=registre().role(e.role),
                prompt=self._prompt(t, e, x) + (RAPPEL_FORMAT if essai else ""), workspace=t.workspace, projet_id=t.projet_id,
                # Le titre sert de requête aux connaissances : seul, il ramenait les notes des vérifications précédentes.
                titre=f"Hermes · {e.titre} : {t.objectif}"[:200], portee_session=f"{t.id}-{e.cle}-{essai}:{e.role}",
                modele=t.modele or agents["modele"], delai_s=int(agents["delai_run_s"]))
            resultat = await self.executeur.executer(demande)
            e.mission_id = resultat.mission_id
            trouves = _constats.extraire(resultat.sortie)
            redacteur = e.role in ROLES_REDACTEURS
            panne = _constats.est_une_panne(resultat.sortie)
            if resultat.statut == "termine" and (trouves or redacteur) and not panne:
                if redacteur:
                    # Il redit les constats des autres : les compter deux fois gonflerait ce que Jarvis annonce.
                    t.synthese = _constats.nettoyer_synthese(resultat.sortie)
                else:
                    gardes = _constats.verdicts(trouves) if e.role == "JARVIS_VERIFICATEUR" else trouves
                    _constats.ajouter(_dossier(t.id), e.cle, e.role, gardes)
                e.statut = "faite"
                self._ecrire(t)
                _publier("jarvis.tache.etape", t, etape=e.cle, titre=e.titre, statut_etape="faite",
                         constats=trouves)
                return
            e.erreur = resultat.erreur or ("modèle injoignable" if panne else "aucun constat rendu" if resultat.statut == "termine"
                                           else resultat.raison_blocage or resultat.statut)
            logger.warning("tâche %s, étape %s, essai %d : %s", t.id, e.cle, essai + 1, e.erreur)
        e.statut = "echouee"
        self._ecrire(t)
        _publier("jarvis.tache.etape", t, etape=e.cle, titre=e.titre, statut_etape="echouee", erreur=e.erreur)

    async def _fermer_sessions(self, t: Tache) -> None:
        from backend.factory.service import fermer_sessions

        await fermer_sessions(t.id, [f"{t.id}-{e.cle}-{i}:{e.role}" for e in t.etapes for i in range(e.essais or 1)])

    def _clore(self, t: Tache, statut: str, **details: Any) -> None:
        t.statut = statut
        t.fini_a = time.time()
        self._ecrire(t)
        _publier(f"jarvis.tache.{statut}", t, **details)

    def _ecrire(self, t: Tache) -> None:
        d = _dossier(t.id)
        d.mkdir(parents=True, exist_ok=True)
        provisoire = d / "etat.tmp"
        provisoire.write_text(json.dumps(t.public(), ensure_ascii=False, indent=1), encoding="utf-8")
        provisoire.replace(d / "etat.json")


_controleur: Optional[Controleur] = None


def controleur() -> Controleur:
    global _controleur
    if _controleur is None:
        _controleur = Controleur()
    return _controleur


def reset_pour_tests() -> None:
    global _controleur
    _controleur = None
