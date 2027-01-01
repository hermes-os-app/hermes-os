"""`/factory` — piloter les travaux de la Software Factory.

L'état se lit ici et nulle part ailleurs : la base (`factory_travail`,
transitions, interventions) est la source de vérité ; l'onglet n'en garde
qu'une copie d'affichage. Le workspace vient **toujours** du projet
canonique (`authorized_root`) — jamais d'un chemin saisi, pour que les
portes Aegis et les outils de fichiers voient la même racine que le travail.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.factory import entree, jalons, pilotage, rapport, service
from backend.factory.evenements import publier
from backend.factory.etats import ACTIFS, TERMINAUX, Etat, transitions_permises
from backend.factory.roles import registre
from backend.factory.store import ArchivageRefuse, SuppressionRefusee, TravailIntrouvable, archive_de

router = APIRouter(prefix="/factory", tags=["factory"])


class NouveauTravail(BaseModel):
    titre: str = Field(min_length=1, max_length=200)
    demande: str = Field(min_length=1, max_length=20000)
    projet_id: str = Field(min_length=1)
    criteres: list[str] = Field(default_factory=list, max_length=30)
    contraintes: list[str] = Field(default_factory=list, max_length=30)
    demarrer: bool = True
    #: « Dépôt existant » (A4) : le travail tourne dans un worktree sur sa propre branche, fusionnée au clic.
    #: Absent : oui dès que le projet a déjà du code (2026-12-24).
    sur_branche: bool | None = None
    #: H4 : `jarvis`, `operateur` ou `banc` ; l'ordre de passage dans la file.
    origine: str = "operateur"
    #: `toujours` : voir le plan avant le code ; `questions` : seulement si une décision revient à l'opérateur ; `jamais`.
    plan: Literal["jamais", "questions", "toujours"] = "questions"
    #: Petite retouche : la demande tient lieu de spécification, une seule revue.
    rapide: bool = False
    #: Cadrer, construire, une relecture. Par défaut depuis le 2026-12-31 : aussi juste que le complet sur neuf essais, en 40 % de
    #: temps en moins. `false` : le parcours complet. `rapide` l'emporte.
    court: bool = True


class DemandeAReecrire(BaseModel):
    demande: str = Field(min_length=1, max_length=20000)
    titre: str = Field(default="", max_length=200)
    #: Facultatif : avec lui, la proposition s'appuie sur les fichiers et la fiche du projet.
    projet_id: str = ""
    reponses: str = Field(default="", max_length=4000)


class Phrase(BaseModel):
    phrase: str = Field(min_length=1, max_length=20000)
    #: Facultatif : sans lui, le projet est reconnu par son nom dans la phrase.
    projet_id: str = ""
    demarrer: bool = True
    plan: Literal["jamais", "questions", "toujours"] = "questions"
    rapide: bool = False
    #: Comme à la commande : le parcours court, sauf `false` explicite.
    court: bool = True


class PlanValide(BaseModel):
    reponses: str = Field(default="", max_length=4000)
    #: Absents : gardés tels quels.
    taches: list[dict[str, Any]] | None = Field(default=None, max_length=12)
    criteres: list[str] | None = Field(default=None, max_length=30)
    accords: list[str] = Field(default_factory=list, max_length=5)
    remontrer: bool = False


class Message(BaseModel):
    texte: str = Field(min_length=1, max_length=4000)


class Commentaire(BaseModel):
    texte: str = Field(min_length=1, max_length=1000)
    fichier: str = Field(default="", max_length=300)
    ligne: int | None = None
    extrait: str = Field(default="", max_length=300)


class Suite(BaseModel):
    demande: str = Field(default="", max_length=20000)
    commentaires: list[Commentaire] = Field(default_factory=list, max_length=40)
    rapide: bool = True


class DeuxVersions(NouveauTravail):
    #: Ce qui distingue chaque version, en une phrase.
    premiere: str = Field(min_length=1, max_length=1000)
    seconde: str = Field(min_length=1, max_length=1000)


class Programmation(BaseModel):
    titre: str = Field(min_length=1, max_length=200)
    demande: str = Field(min_length=1, max_length=20000)
    projet_id: str = Field(min_length=1)
    heure: str
    #: 0 = lundi.
    jours: list[int] = Field(min_length=1, max_length=7)
    rapide: bool = False


class Fiche(BaseModel):
    texte: str = Field(default="", max_length=pilotage.FICHE_MAX)


class Interrupteur(BaseModel):
    actif: bool


class Jalon(BaseModel):
    titre: str = Field(min_length=1, max_length=200)
    demande: str = Field(min_length=1, max_length=20000)
    criteres: list[str] = Field(default_factory=list, max_length=30)


class NouveauProgramme(BaseModel):
    titre: str = Field(min_length=1, max_length=200)
    demande: str = Field(min_length=1, max_length=20000)
    projet_id: str = Field(min_length=1)
    #: Absent : le plan est à proposer (`/proposer`), sinon fourni tel quel.
    jalons: list[Jalon] = Field(default_factory=list, max_length=jalons.MAX_JALONS)


class ValidationProgramme(BaseModel):
    #: Absent : la liste proposée est acceptée telle quelle.
    jalons: list[Jalon] | None = None


class Note(BaseModel):
    note: str = Field(default="", max_length=4000)


def _store():
    return service.orchestrateur().store


def _lire(tid: str) -> dict[str, Any]:
    try:
        return _store().lire(tid)
    except TravailIntrouvable:
        raise HTTPException(404, f"travail introuvable : {tid}") from None


def _vue(t: dict[str, Any]) -> dict[str, Any]:
    return {**t, "en_cours": service.orchestrateur().actif(t["id"]), "archive": archive_de(t) is not None,
            "transitions_permises": [e.value for e in transitions_permises(Etat(t["statut"]))]}


#: Ce que seule la fiche d'un travail montre. Le 2026-12-23, la liste pesait 1,9 Mo pour 76 travaux et l'Atelier la relit
#: toutes les 5 à 30 s : les deux tiers étaient des diffs, des spécifications et des comptes rendus jamais affichés en liste.
RESERVE_A_LA_FICHE = ("demande", "specification", "plan", "criteres", "contraintes", "validations", "applicabilite")
CHANGEMENTS_EN_LISTE = ("verification", "qualite", "echec", "rapport", "essai_reel")


def _en_liste(t: dict[str, Any]) -> dict[str, Any]:
    v = {k: x for k, x in _vue(t).items() if k not in RESERVE_A_LA_FICHE}
    if isinstance(v.get("changements"), dict):
        v["changements"] = {k: v["changements"][k] for k in CHANGEMENTS_EN_LISTE if k in v["changements"]}
    return v


class ModeleRole(BaseModel):
    model: str = Field(min_length=1, max_length=200)


class ConseilPiege(BaseModel):
    conseil: str = Field(min_length=20, max_length=1000)


@router.get("/pieges/propositions")
def pieges_propositions() -> dict[str, Any]:
    """Les erreurs réparées que la Factory propose de retenir, en attente de la décision de l'opérateur."""
    from backend.factory import apprentissage

    return {"propositions": apprentissage.propositions()}


@router.post("/pieges/propositions/{pid}/activer")
def piege_activer(pid: str, corps: ConseilPiege) -> dict[str, Any]:
    from backend.factory import apprentissage

    try:
        return apprentissage.activer(pid, corps.conseil)
    except KeyError as exc:
        raise HTTPException(404, f"proposition {pid} inconnue") from exc


@router.post("/pieges/propositions/{pid}/rejeter")
def piege_rejeter(pid: str) -> dict[str, Any]:
    from backend.factory import apprentissage

    try:
        return apprentissage.rejeter(pid)
    except KeyError as exc:
        raise HTTPException(404, f"proposition {pid} inconnue") from exc


@router.get("/telemetrie")
def telemetrie_des_appels(travail: str = "", jours: float = 14.0) -> dict[str, Any]:
    """Les appels de modèle consignés (un travail, ou tous), et leur synthèse par rôle et modèle."""
    import time as _time

    from backend.factory import telemetrie

    depuis = _time.time() - max(0.0, jours) * 86_400
    return {"synthese": telemetrie.synthese(depuis=depuis),
            "appels": telemetrie.appels(depuis=depuis, travail=travail, limite=2000) if travail else []}


@router.get("/conduite")
def conduite_et_propositions() -> dict[str, Any]:
    """La conduite en place et ce que l'auto-réglage propose d'y changer, en attente de la décision de l'opérateur."""
    from backend.factory import autoreglage, conduite

    return {"conduite": conduite.vue(), "propositions": autoreglage.propositions(store=_store()),
            "alertes_debit": conduite.alertes_debit()}


@router.post("/conduite/propositions/{pid}/appliquer")
def conduite_appliquer(pid: str) -> dict[str, Any]:
    from backend.factory import autoreglage

    try:
        return autoreglage.appliquer(pid, store=_store())
    except KeyError as exc:
        raise HTTPException(404, f"proposition {pid} inconnue ou plus justifiée") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/conduite/propositions/{pid}/rejeter")
def conduite_rejeter(pid: str) -> dict[str, Any]:
    from backend.factory import autoreglage

    return autoreglage.rejeter(pid)


@router.get("/roles/modeles")
def roles_modeles() -> dict[str, Any]:
    """Le modèle effectif de chaque rôle (override compris), pour l'Arsenal."""
    from backend.factory import modeles

    return {"roles": modeles.vue()}


@router.post("/roles/{role}/modele")
def role_assigner(role: str, corps: ModeleRole) -> dict[str, Any]:
    from backend.factory import modeles
    from backend.runtime.role_overrides import RoleIncompatibleError

    try:
        modeles.assigner(role, corps.model)
    except modeles.RoleFactoryInconnu as exc:
        raise HTTPException(404, str(exc.args[0])) from exc
    except RoleIncompatibleError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"role": role, "model": corps.model}


@router.delete("/roles/{role}/modele")
def role_retablir(role: str) -> dict[str, Any]:
    from backend.factory import modeles

    return {"role": role, "efface": modeles.store().clear(role)}


@router.get("/roles")
def roles() -> dict[str, Any]:
    reg = registre()
    return {"max_reprises": reg.max_reprises,
            # Les sous-agents de Jarvis ne sont pas des étapes d'un travail : ils n'ont rien à faire dans ce tableau.
            "roles": [r.en_dict() for r in reg.roles.values() if r.declenchement != "jarvis"]}


@router.get("/etat")
def etat() -> dict[str, Any]:
    """Synthèse : nombre de travaux par état — rien d'estimé."""
    travaux = _store().lister(limite=1000)
    par_etat: dict[str, int] = {e.value: 0 for e in Etat}
    for t in travaux:
        par_etat[t["statut"]] = par_etat.get(t["statut"], 0) + 1
    return {"par_etat": par_etat, "actifs": sum(1 for t in travaux if Etat(t["statut"]) in ACTIFS),
            "en_cours": [t["id"] for t in travaux if service.orchestrateur().actif(t["id"])],
            "total": len(travaux)}


@router.get("/travaux")
def lister() -> list[dict[str, Any]]:
    return [_en_liste(t) for t in _store().lister()]


@router.get("/travaux/{tid}")
def detail(tid: str) -> dict[str, Any]:
    t = _lire(tid)
    return {**_vue(t), "historique": _store().transitions(tid), "interventions": _store().executions(tid),
            "questions": pilotage.questions(t), "confiance": pilotage.confiance(t), "bilan": pilotage.bilan(t),
            "remplacements": pilotage.remplacements(_store().executions(tid))}


def _racine(projet_id: str) -> str:
    from backend.projects.store import authorized_root

    racine = authorized_root(projet_id)
    if not racine:
        raise HTTPException(400, "projet inconnu ou non autorisé : validez-le dans Projets")
    return racine


def _ouvrir(**kw: Any) -> dict[str, Any]:
    try:
        return service.ouvrir_travail(**kw)
    except jalons.ProjetOccupe as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/demande/reecrire")
def reecrire_la_demande(corps: DemandeAReecrire) -> dict[str, Any]:
    """Une proposition de demande prête pour la Factory. Rien n'est créé : l'opérateur la garde ou non."""
    from backend.factory import carte, pilotage, redaction

    racine = _racine(corps.projet_id) if corps.projet_id else ""
    return redaction.proposer(corps.demande, titre=corps.titre, reponses=corps.reponses, fichiers=carte.carte(racine) if racine else "",
                              fiche=pilotage.fiche(corps.projet_id)["texte"] if corps.projet_id else "")


@router.post("/travaux")
async def creer(corps: NouveauTravail) -> dict[str, Any]:
    if corps.origine == "banc":
        # Personne ne valide le plan d'un banc, et sa mesure se lit dans le dossier qu'il a donné.
        corps = corps.model_copy(update={"plan": "jamais", "sur_branche": bool(corps.sur_branche)})
    t = _ouvrir(titre=corps.titre, demande=corps.demande, projet_id=corps.projet_id,
                workspace=_racine(corps.projet_id), criteres=corps.criteres,
                contraintes=corps.contraintes, demarrer=corps.demarrer, sur_branche=corps.sur_branche,
                origine=corps.origine, options={"plan": corps.plan, "rapide": corps.rapide, "court": corps.court})
    return _vue(_lire(t["id"]))


@router.post("/travaux/deux-versions")
async def creer_deux_versions(corps: DeuxVersions) -> dict[str, Any]:
    """Le même travail, deux partis pris, chacun sur sa branche : l'opérateur garde celui qu'il préfère. Deux fois le temps."""
    from backend.factory import fusion

    racine = _racine(corps.projet_id)
    if not fusion.est_depot_existant(racine):
        raise HTTPException(400, "deux versions demandent un dépôt git avec au moins un commit : chacune vit sur sa branche")
    paires, crees = (("A", corps.premiere), ("B", corps.seconde)), []
    for lettre, parti in paires:
        t = _ouvrir(titre=f"{corps.titre[:190]} (version {lettre})", demande=corps.demande, projet_id=corps.projet_id, workspace=racine,
                    criteres=corps.criteres, contraintes=[*corps.contraintes, f"Parti pris de cette version : {parti}"],
                    demarrer=False, sur_branche=True, origine=corps.origine, options={"plan": "jamais"},
                    jumeau=crees[0] if crees else "")
        crees.append(t["id"])
    premier = _lire(crees[0])
    _store().mettre_a_jour(crees[0], changements={**(premier.get("changements") or {}), "jumeau": crees[1]})
    if corps.demarrer:
        for tid in crees:
            service.lancer(tid)
    return {"travaux": [_vue(_lire(x)) for x in crees]}


@router.post("/travaux/depuis-phrase")
async def creer_depuis_phrase(corps: Phrase) -> dict[str, Any]:
    """Une phrase libre devient un travail. Le projet est reconnu par son nom
    ou donné ; ambigu, on répond 422 avec les candidats plutôt que de choisir
    le dossier où le travail écrira."""
    from backend.projects.store import authorized_root, get_project_store

    autorises = [{"id": p.id, "name": p.name} for p in get_project_store().list()
                 if authorized_root(p.id)]
    try:
        r = entree.resoudre(corps.phrase, autorises, corps.projet_id)
    except entree.ProjetAmbigu as exc:
        raise HTTPException(422, {"erreur": str(exc), "candidats": exc.candidats}) from None
    t = _ouvrir(titre=r["titre"], demande=r["demande"], projet_id=r["projet_id"],
                workspace=_racine(r["projet_id"]), criteres=[], contraintes=[],
                demarrer=corps.demarrer, sur_branche=None, options={"plan": corps.plan, "rapide": corps.rapide, "court": corps.court})
    return _vue(_lire(t["id"]))


class Nettoyage(BaseModel):
    #: Les états à retirer ; jamais un travail vivant. Par défaut ce qui n'a rien produit.
    statuts: list[str] = Field(default_factory=lambda: ["CANCELLED", "FAILED"])


@router.delete("/travaux/{tid}")
async def supprimer(tid: str) -> dict[str, Any]:
    """Retirer un travail terminé de la liste. Le workspace n'est pas touché."""
    t = _lire(tid)
    try:
        _store().supprimer(tid)
    except SuppressionRefusee as exc:
        raise HTTPException(409, str(exc)) from None
    publier("travail_supprime", {"travail_id": tid, "statut": t["statut"]})
    return {"supprime": tid}


@router.post("/travaux/nettoyer")
async def nettoyer(corps: Nettoyage) -> dict[str, Any]:
    """Retirer d'un coup les travaux terminés des états demandés (annulés et échoués par défaut)."""
    voulus = {Etat(x) for x in corps.statuts if x in Etat.__members__}
    if not voulus or not voulus <= TERMINAUX:
        raise HTTPException(400, "seuls les états terminaux (COMPLETED, FAILED, CANCELLED) se nettoient")
    retires, gardes = [], []
    for t in _store().lister(limite=1000):
        if Etat(t["statut"]) not in voulus:
            continue
        try:
            _store().supprimer(t["id"])
            retires.append(t["id"])
        except SuppressionRefusee as exc:
            gardes.append({"id": t["id"], "raison": str(exc)})
    if retires:
        publier("travail_supprime", {"travail_id": retires[0], "statut": "nettoyage", "nombre": len(retires)})
    return {"supprimes": retires, "gardes": gardes}


class Archivage(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    #: Faux : remettre ces travaux dans la liste d'attente.
    archiver: bool = True


@router.post("/travaux/archiver")
def archiver(corps: Archivage) -> dict[str, Any]:
    """Ranger des travaux bloqués ou suspendus, ou les ressortir. Réversible : ni l'état, ni l'historique, ni le
    workspace ne changent."""
    faits, gardes = [], []
    for tid in dict.fromkeys(corps.ids):
        try:
            _store().archiver(tid, corps.archiver)
            faits.append(tid)
        except TravailIntrouvable:
            gardes.append({"id": tid, "raison": "travail introuvable"})
        except ArchivageRefuse as exc:
            gardes.append({"id": tid, "raison": str(exc)})
    return {"faits": faits, "gardes": gardes}


@router.post("/travaux/{tid}/demarrer")
async def demarrer(tid: str) -> dict[str, Any]:
    t = _lire(tid)
    if Etat(t["statut"]) in TERMINAUX or t["statut"] in (
            Etat.BLOCKED.value, Etat.WAITING_APPROVAL.value, Etat.PAUSED.value):
        raise HTTPException(409, f"travail {t['statut']} : rien à dérouler")
    return {"lance": service.lancer(tid), "travail": _vue(_lire(tid))}


class EtatLecon(BaseModel):
    etat: str
    raison: str = ""


@router.get("/lecons")
def lister_lecons() -> list[dict[str, Any]]:
    """I2/I3 : les leçons, actives et archivées (rien n'est jamais supprimé)."""
    from backend.factory import lecons

    lecons.entretenir()
    return lecons.lister()


@router.post("/lecons/{lid}/etat")
def changer_etat_lecon(lid: str, corps: EtatLecon) -> dict[str, Any]:
    from backend.factory import lecons

    try:
        return lecons.changer_etat(lid, corps.etat, corps.raison)
    except KeyError:
        raise HTTPException(404, f"leçon inconnue : {lid}") from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/ameliorations")
def ameliorations_etat() -> dict[str, Any]:
    """F/G : l'interrupteur (coupé par défaut), les essais et le journal des changements de la Factory."""
    from backend.factory import ameliorations

    d = ameliorations.etat()
    return {**d, "journal": d["journal"][-50:]}


@router.post("/ameliorations/interrupteur")
def ameliorations_interrupteur(corps: Interrupteur) -> dict[str, Any]:
    from backend.factory import ameliorations

    d = ameliorations.basculer(corps.actif)
    return {**d, "journal": d["journal"][-50:]}


@router.post("/ameliorations/{eid}/annuler")
def ameliorations_annuler(eid: str) -> dict[str, Any]:
    """G1 : annuler d'un clic un changement fait par la Factory."""
    from backend.factory import ameliorations

    try:
        return ameliorations.annuler(eid, retablir=ameliorations.retablir_reel)
    except KeyError:
        raise HTTPException(404, f"essai inconnu : {eid}") from None


class OrdreFile(BaseModel):
    ordre: list[str]


@router.get("/file")
def file_d_attente() -> list[dict[str, Any]]:
    """H4 : les travaux qui attendent leur tour, dans l'ordre où ils partiront."""
    return service.file_d_attente()


@router.post("/file")
def reordonner_la_file(corps: OrdreFile) -> list[dict[str, Any]]:
    return service.reordonner_file(corps.ordre)


@router.post("/travaux/{tid}/plan")
async def valider_le_plan(tid: str, corps: PlanValide) -> dict[str, Any]:
    """Le plan est bon, corrigé, ou une question a sa réponse : le travail repart."""
    _lire(tid)
    try:
        t = pilotage.valider_plan(_store(), tid, **corps.model_dump())
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    publier("transition", {"travail_id": tid, "vers": t["statut"], "raison": "plan_valide"})
    service.lancer(tid)
    return _vue(_lire(tid))


@router.post("/travaux/{tid}/dire")
async def dire(tid: str, corps: Message) -> dict[str, Any]:
    """Parler au travail en cours, sans l'arrêter."""
    _lire(tid)
    try:
        return await pilotage.dire(_store(), tid, corps.texte)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/travaux/{tid}/suite")
async def suite(tid: str, corps: Suite) -> dict[str, Any]:
    """Commenter des lignes, ou demander la suite. Un travail qui attend l'accord repart lui-même ; un travail fini ouvre une suite
    sur la même branche."""
    t = _lire(tid)
    remarques = pilotage.remarques_en_texte([c.model_dump() for c in corps.commentaires])
    demande = corps.demande.strip()
    if not remarques and not demande:
        raise HTTPException(422, "donne une remarque ou une demande")
    etat = Etat(t["statut"])
    if etat is Etat.WAITING_APPROVAL:
        t = pilotage.renvoyer_avec_remarques(_store(), tid, [*remarques, *([demande] if demande else [])])
        if t.get("approbation_id"):
            from backend.core.agent_registry import get_agent_registry

            # La carte d'accord portait sur l'état d'avant les remarques.
            get_agent_registry().get("aegis").decide_approval(t["approbation_id"], approved=False)
        service.lancer(tid)
        return _vue(_lire(tid))
    if etat is not Etat.COMPLETED:
        raise HTTPException(409, "ce travail n'est pas fini : parle-lui, ou réponds-lui pour le débloquer")
    texte = "\n".join(([demande] if demande else []) + (["Remarques de l'opérateur, à traiter toutes :", *(f"- {r}" for r in remarques)]
                                                         if remarques else []))
    titre = re.sub(r"^Suite : ", "", t["titre"])
    neuf = _ouvrir(titre=f"Suite : {titre}"[:200], demande=texte, projet_id=t["projet_id"], workspace=_racine(t["projet_id"]),
                   criteres=remarques, contraintes=pilotage.contexte_de_suite(t), sur_branche=None,
                   options={"rapide": corps.rapide, "plan": "jamais"}, suite_de=tid)
    return _vue(_lire(neuf["id"]))


@router.get("/travaux/{tid}/captures/{n}")
def capture(tid: str, n: int) -> FileResponse:
    """La n-ième photo du résultat, prise par Hermes OS pendant la vérification."""
    t = _lire(tid)
    prises = ((t.get("changements") or {}).get("rendu") or {}).get("captures") or []
    if not 0 <= n < len(prises):
        raise HTTPException(404, "capture inconnue")
    racine = Path(t["workspace"]).resolve()
    f = (racine / str(prises[n].get("fichier") or "")).resolve()
    if not f.is_relative_to(racine) or f.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or not f.is_file():
        raise HTTPException(404, "capture absente du disque")
    return FileResponse(f)


# ── travaux programmés, fiche d'un projet, tickets ───────────────────


@router.get("/programmations")
def programmations() -> dict[str, Any]:
    return {"programmations": pilotage.programmations()}


@router.post("/programmations")
def programmer(corps: Programmation) -> dict[str, Any]:
    _racine(corps.projet_id)
    try:
        return pilotage.programmer(**corps.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/programmations/{pid}/interrupteur")
def basculer_programmation(pid: str, corps: Interrupteur) -> dict[str, Any]:
    try:
        return pilotage.modifier_programmation(pid, actif=corps.actif)
    except LookupError:
        raise HTTPException(404, "programmation inconnue") from None


@router.delete("/programmations/{pid}")
def supprimer_programmation(pid: str) -> dict[str, Any]:
    if not pilotage.supprimer_programmation(pid):
        raise HTTPException(404, "programmation inconnue")
    return {"supprimee": pid}


@router.get("/fiches/{projet_id}")
def lire_fiche(projet_id: str) -> dict[str, Any]:
    _racine(projet_id)
    return pilotage.fiche(projet_id)


@router.put("/fiches/{projet_id}")
def ecrire_fiche(projet_id: str, corps: Fiche) -> dict[str, Any]:
    _racine(projet_id)
    return pilotage.ecrire_fiche(projet_id, corps.texte)


@router.get("/tickets/{projet_id}")
def tickets(projet_id: str) -> dict[str, Any]:
    """Les tickets GitHub ouverts du projet, à transformer en travail d'un clic. Rien ne part sans ce clic."""
    from backend.factory import tickets as lecture

    return lecture.lister(_racine(projet_id))


@router.post("/travaux/{tid}/annuler")
async def annuler(tid: str) -> dict[str, Any]:
    _lire(tid)
    return _vue(await service.orchestrateur().annuler(tid))


@router.post("/travaux/{tid}/pause")
async def pauser(tid: str) -> dict[str, Any]:
    """Suspendre. Un rôle déjà engagé termine ; la pause est prise avant
    l'étape suivante (`pause_demandee` dit si elle l'est déjà)."""
    _lire(tid)
    try:
        t = service.orchestrateur().pauser(tid)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {**_vue(t), "pause_demandee": t.get("pause_demandee", False)}


@router.post("/travaux/{tid}/reprendre")
async def reprendre(tid: str) -> dict[str, Any]:
    _lire(tid)
    try:
        t = service.orchestrateur().reprendre(tid)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    service.lancer(tid)
    return _vue(t)


@router.get("/estimation")
def estimation_des_travaux(projet_id: str = "") -> dict[str, Any]:
    """Durée, cycles et taux de réussite médians de travaux terminés comparables (faits persistés, pas une prévision)."""
    return rapport.estimation(_store(), projet_id)


@router.get("/travaux/{tid}/rapport")
def rapport_du_travail(tid: str) -> dict[str, Any]:
    _lire(tid)
    return rapport.construire(_store(), tid)


@router.post("/travaux/{tid}/debloquer")
async def debloquer(tid: str, corps: Note) -> dict[str, Any]:
    _lire(tid)
    try:
        t = service.orchestrateur().debloquer(tid, corps.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    service.lancer(tid)
    return _vue(t)


@router.post("/travaux/{tid}/approbation")
async def relire_approbation(tid: str) -> dict[str, Any]:
    """Relire la décision Aegis (bouton « vérifier » : la décision se prend
    dans la file d'approbations, jamais ici)."""
    _lire(tid)
    return _vue(await service.orchestrateur().apres_approbation(tid))


# ── programmes : un gros projet en jalons ────────────────────────────


def _programme(pid: str) -> dict[str, Any]:
    try:
        return _store().lire_programme(pid)
    except TravailIntrouvable:
        raise HTTPException(404, f"programme introuvable : {pid}") from None


@router.get("/programmes")
def lister_programmes() -> list[dict[str, Any]]:
    return _store().lister_programmes()


@router.get("/programmes/{pid}")
def detail_programme(pid: str) -> dict[str, Any]:
    return _programme(pid)


@router.post("/programmes")
async def creer_programme(corps: NouveauProgramme) -> dict[str, Any]:
    """Créer un programme `propose`. Sans jalons, ils sont à proposer par le
    rôle de planification ; dans tous les cas rien ne tourne avant `valider`."""
    liste = [j.model_dump() for j in corps.jalons]
    try:
        if liste:
            return service.programmes().creer(titre=corps.titre, demande=corps.demande,
                                              projet_id=corps.projet_id,
                                              workspace=_racine(corps.projet_id), jalons=liste)
        # Sans jalons : créé vide, `proposer` les écrit ; `valider` refuse un
        # programme qui n'en a toujours aucun.
        return _store().creer_programme(titre=corps.titre, demande=corps.demande,
                                        projet_id=corps.projet_id,
                                        workspace=_racine(corps.projet_id), jalons=[])
    except jalons.ProgrammeInvalide as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/programmes/{pid}/proposer")
async def proposer_programme(pid: str) -> dict[str, Any]:
    p = _programme(pid)
    orch = service.orchestrateur()
    try:
        liste = await jalons.proposer_jalons(orch.executeur, orch.registre, p)
        return service.programmes().enregistrer_proposition(pid, liste)
    except jalons.ProgrammeInvalide as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/programmes/{pid}/valider")
async def valider_programme(pid: str, corps: ValidationProgramme) -> dict[str, Any]:
    p = _programme(pid)
    liste = [j.model_dump() for j in corps.jalons] if corps.jalons is not None else None
    if liste is None and not p["jalons"]:
        raise HTTPException(409, "aucun jalon : proposez-les ou fournissez-les")
    try:
        return service.programmes().valider(pid, liste)
    except jalons.ProgrammeInvalide as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/programmes/{pid}/reprendre")
async def reprendre_programme(pid: str) -> dict[str, Any]:
    _programme(pid)
    try:
        return service.programmes().reprendre(pid)
    except jalons.ProgrammeInvalide as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/programmes/{pid}/annuler")
async def annuler_programme(pid: str) -> dict[str, Any]:
    p = _programme(pid)
    # Clos d'abord : la clôture du travail réveille son programme, qui ne doit
    # pas y voir un jalon échoué à reprendre. Puis le jalon en cours est annulé
    # avec lui : un programme annulé ne laisse pas un travail écrire.
    try:
        clos = service.programmes().annuler(pid)
    except Exception as exc:  # noqa: BLE001 — programme déjà clos
        raise HTTPException(409, str(exc)) from None
    for j in p["jalons"]:
        if j["statut"] == "en_cours" and j["travail_id"]:
            await service.orchestrateur().annuler(j["travail_id"])
    return clos


# ── aperçu du livrable (Factory v4, C4/E1) ──────────────────────────


@router.post("/travaux/{tid}/apercu")
async def apercu_demarrer(tid: str) -> dict[str, Any]:
    import asyncio

    from backend.factory import apercu

    t = _lire(tid)
    res = await asyncio.to_thread(apercu.demarrer, tid, t["workspace"], t.get("projet_id") or None)
    if res.get("ok"):
        res["url"] = f"/api/v1/factory/travaux/{tid}/apercu/" + ("site/" if res.get("genre") == "statique" else "app/")
    return res


@router.get("/travaux/{tid}/apercu")
def apercu_etat(tid: str) -> dict[str, Any]:
    from backend.factory import apercu

    _lire(tid)
    apercu.nettoyer_inactifs()
    return apercu.etat(tid)


@router.delete("/travaux/{tid}/apercu")
def apercu_arreter(tid: str) -> dict[str, Any]:
    from backend.factory import apercu

    return {"arrete": apercu.arreter(tid)}


# Sans barre finale aussi : le Cockpit la retire, et le renvoi de FastAPI menait à son adresse à lui, sans jeton. Aucune page d'accueil ne
# s'ouvrait dans l'aperçu (2026-12-28).
@router.get("/travaux/{tid}/apercu/site", include_in_schema=False)
@router.get("/travaux/{tid}/apercu/site/{chemin:path}")
def apercu_site(tid: str, chemin: str = ""):
    from fastapi.responses import FileResponse, Response

    from backend.factory import apercu

    f = apercu.fichier_statique(tid, chemin)
    if f is None:
        raise HTTPException(404, "aucun aperçu de site actif pour ce travail, ou fichier absent")
    type_ = apercu.type_mime(f)
    if f.suffix.lower() in (".html", ".htm", ".css", ".js", ".mjs"):
        return Response(apercu.prete(f.read_bytes(), type_, apercu.racine(tid, "site")), media_type=type_, headers=apercu.ISOLEMENT)
    return FileResponse(f, media_type=type_, headers=apercu.ISOLEMENT)


@router.api_route("/travaux/{tid}/apercu/app", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], include_in_schema=False)
@router.api_route("/travaux/{tid}/apercu/app/{chemin:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
async def apercu_app(tid: str, request: Request, chemin: str = ""):
    from fastapi.responses import Response

    from backend.factory import apercu

    # La question préalable du navigateur vient de l'isolement, pas de l'app : elle ne saurait pas y répondre.
    if request.method == "OPTIONS" and "access-control-request-method" in request.headers:
        return Response(status_code=204, headers=apercu.ISOLEMENT)
    racine, demande = apercu.racine(tid, "app"), (request.url.query, dict(request.headers), await request.body())
    rep = await apercu.relayer(tid, request.method, chemin, *demande)
    # Une app qui réclame la barre finale (`/notes` renvoie à `/notes/`) tournerait en rond, le Cockpit la retirant à chaque fois.
    if rep is not None and chemin and rep.is_redirect and apercu.adresse(rep.headers.get("location", ""), racine).split("?")[0] == f"{racine}/{chemin}/":
        rep = await apercu.relayer(tid, request.method, chemin + "/", *demande)
    if rep is None:
        raise HTTPException(404, "aucun aperçu d'app actif pour ce travail (arrêté après 15 min sans usage ?)")
    garder = {k: v for k, v in rep.headers.items() if k.lower() not in ("content-length", "transfer-encoding", "connection", "content-encoding")
              and k.title() not in apercu.ISOLEMENT}
    type_ = rep.headers.get("content-type", "")
    # Une API sans page d'accueil s'ouvre sur sa notice ; celle qui en a une la montre.
    if not chemin and request.method == "GET" and apercu.etat(tid).get("genre") == "api" and (
            rep.status_code == 404 or rep.is_success and not type_.startswith("text/html")):
        return Response(status_code=307, headers={**apercu.ISOLEMENT, "Location": racine + "/docs"})
    if "location" in garder:
        garder["location"] = apercu.adresse(garder["location"], racine)
    return Response(apercu.prete(rep.content, type_, racine), status_code=rep.status_code, headers={**garder, **apercu.ISOLEMENT})


# ── dépôt existant : diff et fusion au clic (Factory v4, A4/E2) ──────


class Refus(BaseModel):
    motif: str = Field(default="", max_length=4000)


def _etat_fusion(t: dict[str, Any]) -> dict[str, Any]:
    from backend.factory import fusion

    etat = fusion.etat_de(t["workspace"], t["id"])
    if etat is None:
        raise HTTPException(404, "ce travail ne tourne pas sur une branche de dépôt existant")
    return etat


@router.get("/travaux/{tid}/diff")
async def diff_du_travail(tid: str) -> dict[str, Any]:
    import asyncio

    from backend.factory import fusion

    t = _lire(tid)
    etat = _etat_fusion(t)
    if etat["statut"] != "ouvert":
        return {"statut": etat["statut"], "fichiers": [], "patch": ""}
    return await asyncio.to_thread(fusion.diff, etat, t["titre"])


@router.post("/travaux/{tid}/fusionner")
async def fusionner_le_travail(tid: str) -> dict[str, Any]:
    import asyncio

    from backend.core.agent_registry import get_agent_registry
    from backend.factory import fusion

    t = _lire(tid)
    etat = _etat_fusion(t)
    if Etat(t["statut"]) not in (Etat.COMPLETED, Etat.WAITING_APPROVAL):
        raise HTTPException(409, f"le travail est {t['statut']} : on ne fusionne qu'un travail livré")
    res = await asyncio.to_thread(fusion.fusionner, etat, tid, t["titre"], aegis=get_agent_registry().get("aegis"),
                                  projet_id=t.get("projet_id") or None)
    publier("travail_fusion", {"travail_id": tid, **{k: v for k, v in res.items() if k != "conflits"}})
    return res


@router.post("/travaux/{tid}/refuser")
async def refuser_le_travail(tid: str, corps: Refus) -> dict[str, Any]:
    import asyncio

    from backend.factory import fusion, memoire

    t = _lire(tid)
    etat = _etat_fusion(t)
    res = await asyncio.to_thread(fusion.refuser, etat, tid)
    if res.get("refuse") and corps.motif.strip():
        memoire.noter_retour(t.get("projet_id") or "", tid, t["titre"], corps.motif)
    publier("travail_refuse", {"travail_id": tid})
    return res
