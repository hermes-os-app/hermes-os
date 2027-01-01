"""Programmes : un gros projet en jalons, chacun un travail Factory complet.

Un travail Factory est un cycle (spec → revues → Quality Gate) sur un projet.
Pour un projet qui dure, le programme porte la liste **ordonnée** des jalons
et les enchaîne : le jalon *n+1* ne part qu'après la clôture réussie du
jalon *n*. Il ne construit, ne raisonne ni ne juge rien — chaque jalon est
un travail ordinaire, avec ses revues et sa porte. C'est ce qui garde la
règle « un seul travail ouvert par projet » vraie, et le tout sans seconde
boucle agentique.

**Le plan de jalons se valide.** `proposer` le fait écrire par le rôle
MISSION_PLANNING existant, mais le programme reste `propose` : rien ne
tourne avant `valider`, où l'opérateur peut aussi corriger la liste. Un plan
de plusieurs jours lancé sur la parole d'un modèle serait la définition
d'une dérive.

**Un échec ne se contourne pas.** Un jalon échoué ou annulé bloque le
programme (`bloque`, avec la raison) : sauter un jalon bâtirait le suivant
sur un livrable absent. `reprendre` relance un travail neuf sur le même
jalon. La clôture d'un jalon réveille le programme (`avancer_pour_travail`),
et le démarrage rattrape ceux dont le travail s'est clos pendant l'arrêt.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from backend.factory.etats import Etat
from backend.factory.store import StoreFactory

logger = logging.getLogger(__name__)

MAX_JALONS = 30
#: Ce que les jalons déjà livrés rappellent au suivant : un segment de
#: contrainte, pas l'historique complet.
MAX_RAPPEL = 6


_IGNORES = {".git", ".hermes", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".pytest_cache"}
MAX_FICHIERS_RAPPEL = 60


def fichiers_presents(workspace: str) -> list[str]:
    """Les fichiers déjà dans le workspace, chemins relatifs triés, bornés. Mesuré sur le disque au lancement du jalon : le
    jalon suivant sait ce qui existe, au lieu de le déduire des seuls titres des jalons livrés."""
    from pathlib import Path

    base = Path(workspace)
    if not workspace or not base.is_dir():
        return []
    trouves: list[str] = []
    for chemin in sorted(base.rglob("*")):
        rel = chemin.relative_to(base)
        if set(rel.parts) & _IGNORES or not chemin.is_file():
            continue
        trouves.append(rel.as_posix())
        if len(trouves) > MAX_FICHIERS_RAPPEL:
            break
    return trouves


class ProgrammeInvalide(ValueError):
    pass


class ProjetOccupe(RuntimeError):
    """Un travail est déjà ouvert sur le projet (deux dans le même workspace
    fausseraient la vérification avant/après de chacun)."""

    def __init__(self, travail_id: str) -> None:
        super().__init__(f"le travail {travail_id} est encore ouvert sur ce projet")
        self.travail_id = travail_id


def normaliser(jalons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Une liste de jalons valide, numérotée, sans état d'exécution hérité."""
    if not jalons:
        raise ProgrammeInvalide("un programme demande au moins un jalon")
    if len(jalons) > MAX_JALONS:
        raise ProgrammeInvalide(f"au plus {MAX_JALONS} jalons")
    sortie = []
    for i, j in enumerate(jalons, 1):
        titre = str(j.get("titre") or "").strip()
        demande = str(j.get("demande") or j.get("objectif") or "").strip()
        if not titre or not demande:
            raise ProgrammeInvalide(f"jalon {i} : titre et demande obligatoires")
        sortie.append({"n": i, "titre": titre[:200], "demande": demande,
                       "criteres": [str(c).strip() for c in j.get("criteres") or [] if str(c).strip()],
                       "travail_id": "", "statut": "a_faire"})
    return sortie


def jalons_depuis_plan(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les tâches du rôle de planification, dans l'ordre où elles dépendent
    les unes des autres (tri stable : l'ordre écrit départage)."""
    restant, vus, ordre = list(plan), set(), []
    while restant:
        pret = [t for t in restant if all(d in vus for d in t.get("depend_de") or [])]
        if not pret:  # cycle ou dépendance inconnue : `lire_plan` les refuse déjà
            raise ProgrammeInvalide("plan de jalons sans ordre possible")
        t = pret[0]
        restant.remove(t)
        vus.add(t["id"])
        ordre.append(t)
    return normaliser([{"titre": t["titre"], "demande": t.get("objectif") or t["titre"],
                        "criteres": [t["validation"]] if t.get("validation") else []}
                       for t in ordre])


async def proposer_jalons(executeur: Any, registre: Any, programme: dict[str, Any]) -> list[dict[str, Any]]:
    """Faire écrire les jalons par le rôle MISSION_PLANNING (une mission, comme
    pour tout rôle). Rend la liste ; rien n'est lancé ni enregistré ici."""
    from backend.factory import consignes, contexte
    from backend.factory.orchestrateur import DemandeRole, conventions_du_projet

    role = registre.role("MISSION_PLANNING")
    donnees = {
        "objectif": (f"{programme['titre']} — découpe en JALONS : chaque tâche du plan est un "
                     f"jalon livrable et vérifiable séparément (une spécification, des tests, "
                     f"des revues), dans l'ordre où ils se construisent. Au plus {MAX_JALONS}."),
        "specification": programme["demande"],
        "workspace": {"chemin": programme["workspace"], "projet": programme["projet_id"]},
        "conventions_projet": conventions_du_projet(programme["workspace"])}
    prep = contexte.preparer(role, donnees, consigne=consignes.consigne("MISSION_PLANNING"))
    res = await executeur.executer(DemandeRole(
        travail_id=programme["id"], cycle=0, role=role, prompt=prep.texte,
        workspace=programme["workspace"], projet_id=programme["projet_id"],
        titre=f"[JALONS] {programme['titre']}"[:200],
        portee_session=f"{programme['id']}:MISSION_PLANNING"))
    if res.statut != "termine":
        raise ProgrammeInvalide(f"planification des jalons : {res.erreur or res.statut}")
    try:
        return jalons_depuis_plan(consignes.lire_plan(res.sortie))
    except consignes.SortieIllisible as exc:
        raise ProgrammeInvalide(f"planification des jalons illisible : {exc}") from exc


class Programmes:
    def __init__(self, store: StoreFactory, *,
                 ouvrir_travail: Callable[..., dict[str, Any]],
                 lancer: Callable[[str], bool]) -> None:
        self.store = store
        self._ouvrir_travail = ouvrir_travail
        self._lancer = lancer

    # ── cycle de vie ─────────────────────────────────────────────────

    def creer(self, *, titre: str, demande: str, projet_id: str, workspace: str,
              jalons: list[dict[str, Any]]) -> dict[str, Any]:
        return self.store.creer_programme(titre=titre, demande=demande, projet_id=projet_id,
                                          workspace=workspace, jalons=normaliser(jalons))

    def enregistrer_proposition(self, pid: str, jalons: list[dict[str, Any]]) -> dict[str, Any]:
        """Poser les jalons proposés ; le programme reste `propose`."""
        p = self.store.lire_programme(pid)
        if p["statut"] != "propose":
            raise ProgrammeInvalide(f"programme {p['statut']} : plan figé")
        return self.store.mettre_a_jour_programme(pid, jalons=normaliser(jalons))

    def valider(self, pid: str, jalons: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Lancer le programme. `jalons` remplace la liste proposée (corrigée
        par l'opérateur) ; sinon la liste proposée est acceptée telle quelle."""
        p = self.store.lire_programme(pid)
        if p["statut"] != "propose":
            raise ProgrammeInvalide(f"programme {p['statut']} : déjà validé")
        liste = normaliser(jalons) if jalons is not None else p["jalons"]
        self.store.mettre_a_jour_programme(pid, statut="en_cours", jalons=liste, raison="")
        return self.avancer(pid)

    def annuler(self, pid: str) -> dict[str, Any]:
        return self.store.mettre_a_jour_programme(pid, statut="annule", raison="annulé par l'opérateur")

    def reprendre(self, pid: str) -> dict[str, Any]:
        """Relancer un programme bloqué : un travail neuf sur le jalon échoué."""
        p = self.store.lire_programme(pid)
        if p["statut"] != "bloque":
            raise ProgrammeInvalide(f"programme {p['statut']} : rien à reprendre")
        jalons = p["jalons"]
        for j in jalons:
            if j["statut"] == "echoue":
                j.update(statut="a_faire", travail_id="")
        self.store.mettre_a_jour_programme(pid, statut="en_cours", jalons=jalons, raison="")
        return self.avancer(pid)

    # ── progression ──────────────────────────────────────────────────

    def avancer(self, pid: str) -> dict[str, Any]:
        """Faire ce qui doit l'être, une fois, et rendre le programme. Sûr à
        rappeler : un jalon en cours qui n'est pas clos ne fait rien."""
        p = self.store.lire_programme(pid)
        if p["statut"] != "en_cours":
            return p
        jalons = p["jalons"]
        while True:
            courant = next((j for j in jalons if j["statut"] != "termine"), None)
            if courant is None:
                return self.store.mettre_a_jour_programme(
                    pid, statut="termine", jalons=jalons, raison=f"{len(jalons)} jalon(s) livré(s)")
            if courant["travail_id"]:
                t = self.store.lire(courant["travail_id"])
                etat = Etat(t["statut"])
                if etat is Etat.COMPLETED:
                    courant["statut"] = "termine"
                    self.store.mettre_a_jour_programme(pid, jalons=jalons)
                    continue
                if etat in (Etat.FAILED, Etat.CANCELLED):
                    courant["statut"] = "echoue"
                    return self.store.mettre_a_jour_programme(
                        pid, statut="bloque", jalons=jalons,
                        raison=f"jalon {courant['n']} « {courant['titre']} » : travail "
                               f"{t['id']} {t['statut']} — reprendre relance un travail neuf")
                return p  # le jalon travaille, est bloqué ou attend un accord
            return self._lancer_jalon(p, jalons, courant)

    def _lancer_jalon(self, p: dict[str, Any], jalons: list[dict[str, Any]],
                      j: dict[str, Any]) -> dict[str, Any]:
        livres = [f"jalon {x['n']} « {x['titre']} »" for x in jalons if x["statut"] == "termine"]
        contraintes = [f"Jalon {j['n']}/{len(jalons)} du programme « {p['titre']} » : ne traite que ce jalon."]
        if livres:
            contraintes.append("Déjà livré et vérifié dans le workspace : " + ", ".join(livres[-MAX_RAPPEL:]))
            presents = fichiers_presents(p["workspace"])
            if presents:
                plus = len(presents) > MAX_FICHIERS_RAPPEL
                contraintes.append("Fichiers présents dans le workspace (mesurés avant ce jalon) : "
                                   + ", ".join(presents[:MAX_FICHIERS_RAPPEL]) + (" …" if plus else "")
                                   + ". Réutilise-les, ne les recrée pas.")
        try:
            t = self._ouvrir_travail(titre=f"[{p['titre']}] {j['titre']}"[:200], demande=j["demande"],
                                     projet_id=p["projet_id"], workspace=p["workspace"],
                                     criteres=j["criteres"], contraintes=contraintes)
        except ProjetOccupe as exc:
            return self.store.mettre_a_jour_programme(
                p["id"], raison=f"jalon {j['n']} en attente : {exc}")
        j.update(travail_id=t["id"], statut="en_cours")
        self.store.mettre_a_jour_programme(p["id"], jalons=jalons, raison="")
        self._lancer(t["id"])
        return self.store.lire_programme(p["id"])

    def avancer_pour_travail(self, tid: str) -> str | None:
        """Appelé à la clôture d'un travail : réveille le programme dont il est
        le jalon courant. Rend l'id du programme, ou `None` (travail isolé)."""
        for p in self.store.lister_programmes(limite=200):
            if p["statut"] == "en_cours" and any(j["travail_id"] == tid for j in p["jalons"]):
                self.avancer(p["id"])
                return p["id"]
        return None

    def reconcilier(self) -> list[str]:
        """Au démarrage : réveiller les programmes dont le jalon s'est clos
        (ou n'a jamais été lancé) pendant que le backend était arrêté."""
        reveilles = []
        for p in self.store.lister_programmes(limite=200):
            if p["statut"] != "en_cours":
                continue
            try:
                self.avancer(p["id"])
                reveilles.append(p["id"])
            except Exception:  # noqa: BLE001
                logger.exception("programme %s : reprise impossible", p["id"])
        return reveilles
