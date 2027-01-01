"""POST /security/evaluate — ask Aegis whether an action is allowed.

This is the integration point future tools (Atlas's file/git tools, etc.)
will call before doing anything mutating. Exposed as its own endpoint now
so the engine is independently testable and usable ahead of those tools
existing (cahier des charges §17).
"""
from __future__ import annotations

import asyncio
import logging

from typing import Any, Literal

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from backend.agents.aegis import AegisAgent
from backend.core.agent_registry import AgentNotFoundError, get_agent_registry

logger = logging.getLogger("hermes_os.api.security")

router = APIRouter()







def _aegis() -> AegisAgent:
    """Aegis from the agent registry, for the approval routes below."""
    try:
        return get_agent_registry().get("aegis")
    except AgentNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/security/approvals")
async def list_approvals(status: str | None = None, project_id: str | None = None) -> list[dict]:
    """Queue of actions Aegis refused pending a human decision — the data
    behind §23's security view."""
    return _aegis().list_approvals(status=status, project_id=project_id)


class ApprovalDecision(BaseModel):
    approved: bool
    #: HOS-224. Absente, la décision reste ce qu'elle était : un accord
    #: exact, à usage unique. Une portée doit être demandée, et nommer
    #: sa racine — le corps de requête ne peut pas en obtenir une par
    #: omission.
    portee: str = "action"
    portee_racine: str | None = None
    usages: int | None = None
    #: La durée d'une portée, bornée par `approvals.TTL_PORTEE_MAX_MINUTES`.
    minutes: int | None = None
    #: « Toujours autoriser » : `projet` ou `partout`. Une règle (`regles_permanentes`) ou un dossier ouvert en écriture
    #: s'ajoute à cet accord-ci, visible et retirable dans la Garde.
    toujours: Literal["projet", "partout"] | None = None


def _retenir(approval_id: str, etendue: str) -> dict:
    """La règle que cette demande laisse derrière elle. Écrite avant la décision : si elle est impossible, l'opérateur
    le lit et choisit un accord simple, au lieu de croire qu'il ne sera plus interrogé."""
    from pathlib import Path

    from backend.security import dossiers_lecture, regles_permanentes
    from backend.security.porte_execution import statut_de

    demande = statut_de(approval_id)
    if demande is None:
        raise HTTPException(status_code=404, detail=f"No approval {approval_id!r}")
    cible = demande.get("target_path") or ""
    if demande["action_type"] == "system_command":
        return regles_permanentes.ajouter(str(demande["description"]).split(": ", 1)[-1], cible,
                                          partout=etendue == "partout")
    if demande["action_type"] == "file_write" and cible:
        dossier = str(dossiers_lecture.le_plus_proche(Path(cible)))
        dossiers_lecture.ajouter(dossier, ecriture=True)
        return {"dossier": dossier}
    raise ValueError("cette action ne peut pas être autorisée pour toujours")


@router.post("/security/approvals/{approval_id}")
async def decide_approval(approval_id: str, decision: ApprovalDecision) -> dict:
    """Relay a human yes/no.

    Par défaut : usage unique, limité dans le temps, pour cette action
    exacte — jamais une permission permanente.

    Avec `portee: "arborescence"` et une `portee_racine`, l'accord couvre
    un type d'action sous un dossier, avec un budget d'usages plafonné et
    une expiration plus courte (HOS-224). Une racine manquante est un
    400, pas un accord silencieusement plus large.
    """
    try:
        regle = _retenir(approval_id, decision.toujours) if decision.approved and decision.toujours else None
        result = _aegis().decide_approval(
            approval_id, approved=decision.approved, portee=decision.portee,
            portee_racine=decision.portee_racine, usages=decision.usages,
            minutes=decision.minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail=f"No approval {approval_id!r}")
    if regle is not None:
        result = {**result, "regle": regle}
    # La décision a une suite : l'exécution qui attendait reprend (en
    # consommant l'accord à sa porte) ou s'arrête. Sans elle, accorder ne
    # faisait rien et « Reprendre » valait accord.
    from backend.runs.suite_des_accords import apres_decision

    try:
        result = {**result, "suite": apres_decision(result)}
    except Exception:  # noqa: BLE001 - la décision est déjà enregistrée
        logger.warning("suite de l'accord %s non donnée", approval_id, exc_info=True)
    return result


@router.get("/security/approvals/{approval_id}")
async def get_approval(approval_id: str) -> dict:
    """Une demande, telle que la file la connaît — ce que le hook de l'agent
    relit pendant qu'il attend la décision."""
    from backend.security.porte_execution import statut_de

    entree = statut_de(approval_id)
    if entree is None:
        raise HTTPException(status_code=404, detail=f"No approval {approval_id!r}")
    return entree


class GateRequest(BaseModel):
    """Ce que le hook `pre_tool_call` de Hermes Agent soumet (aegis_gate.py)."""

    action_type: str
    description: str
    target_path: str | None = None
    tool_name: str = ""
    #: La session ACP de l'agent : c'est elle qui rattache la demande à la
    #: mission et à la tâche du tour (`contexte_execution.associer_session`).
    session_id: str = ""


def _noter_accordee(request: GateRequest) -> None:
    """L'agent reposera sa propre question sur cette commande s'il la juge risquée : la réponse est donnée ici."""
    from backend.ral.adapters.hermes_agent_acp import session_vivante

    accordees = getattr(session_vivante(request.session_id), "commandes_accordees", None)
    if accordees is not None:
        if len(accordees) > 200:
            accordees.clear()
        accordees.add(request.description.split(": ", 1)[-1].strip())


def _sans_carte(request: GateRequest) -> str:
    """Pourquoi cette commande du terminal local passe sans carte ; « » si l'opérateur doit être consulté.

    Le dossier vient de la session que ce processus tient, jamais de la requête : le crochet tourne dans l'agent."""
    from backend.ral.adapters.hermes_agent_acp import session_vivante
    from backend.security import journal_permissions, modes_accord, regles_permanentes

    session: Any = session_vivante(request.session_id)
    if session is None or not getattr(session, "terminal_local", False):
        return ""
    commande = request.description.split(": ", 1)[-1].strip()
    raison = ""
    if regles_permanentes.lecture_seule(commande, session.cwd):
        raison = "lecture seule, dans le projet"
    elif regle := regles_permanentes.couverte(commande, session.cwd):
        raison = f"règle permanente de l'opérateur : {regle['modele']}"
    elif modes_accord.autonome(session) and not regles_permanentes.jamais_par_regle(commande, session.cwd):
        raison = "conversation en mode Autonome"
    if raison:
        _noter_accordee(request)
        journal_permissions.consigner(issue=journal_permissions.ACCORDEE, chemin=commande, detail=raison,
                                      session=request.session_id, workspace=session.cwd)
    return raison


@router.post("/security/gate")
async def gate(request: GateRequest) -> dict:
    """La porte Aegis des outils natifs de Hermes Agent.

    Remplace `POST /security/evaluate`, retiré en §9.2 alors que le hook
    l'appelait encore : chaque appel gardé recevait un 404, que le hook
    lisait « Aegis injoignable » — un refus générique, sans demande dans
    la file, sans rien à approuver.

    Même `AegisAgent.evaluate` que tout le reste : consomme un accord
    existant pour cette action exacte, sinon dépose la demande. La réponse
    porte l'identifiant de la demande, que le hook attend.
    """
    from backend.runs.contexte_execution import contexte_de_session
    from backend.security.acp_bridge import refusee_dans_ce_tour
    from backend.security.aegis_engine import ActionRequest, Verdict

    if refusee_dans_ce_tour(request.session_id, request.description.split(": ", 1)[-1]):
        return {"verdict": Verdict.DENY.value, "action_type": request.action_type, "approval_id": None,
                "reason": "l'opérateur a déjà refusé cette commande : ne la relance pas, réponds-lui",
                "accord_humain": False, "execution": ""}

    if request.action_type == "system_command":
        from backend.ral.adapters.hermes_agent_acp import session_vivante
        from backend.security.choix_outils import commande_interdite

        dossier = commande_interdite(request.description.split(": ", 1)[-1], str(getattr(session_vivante(request.session_id), "cwd", "") or ""))
        if dossier:
            return {"verdict": Verdict.DENY.value, "action_type": request.action_type, "approval_id": None,
                    "reason": f"dossier interdit par l'opérateur dans la Garde ({dossier})", "accord_humain": False, "execution": ""}
        passe = await asyncio.to_thread(_sans_carte, request)
        if passe:
            return {"verdict": Verdict.ALLOW.value, "action_type": request.action_type, "approval_id": None,
                    "reason": passe, "accord_humain": True, "execution": ""}

    contexte = contexte_de_session(request.session_id)
    cle = (contexte.goal_id or contexte.mission_id) if contexte else ""
    if contexte and contexte.mission_id and not contexte.goal_id:
        from backend.runs.contexte_execution import objectif_de

        cle = objectif_de(contexte.mission_id) or contexte.mission_id
    task_id = f"{cle}:{contexte.task_id}" if cle and contexte and contexte.task_id else (cle or None)

    action = ActionRequest(
        action_type=request.action_type,
        description=request.description,
        target_path=request.target_path,
        requesting_agent=f"hermes-agent:{request.tool_name or 'outil'}",
        task_id=task_id,
        discriminants=(("tool", request.tool_name),) if request.tool_name else (),
    )
    from backend.runs.contexte_execution import delier, lier

    jeton = lier(**contexte.to_dict()) if contexte else None
    try:
        decision = _aegis().evaluate(action)
        if decision.approval_id:
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish("execution.waiting_approval", {
                "approbation_id": decision.approval_id, "action_type": action.action_type,
                "cible": action.target_path or "", "reason": decision.reason,
                "outil": request.tool_name, "description": request.description,
            })
            from backend.security.acp_bridge import annoncer_porte_au_chat

            annoncer_porte_au_chat(
                request.session_id, decision.approval_id, action_type=action.action_type,
                action=request.description.split(": ", 1)[-1], cible="",
                raison=decision.reason, portee_racine=action.target_path or "")
    finally:
        if jeton is not None:
            delier(jeton)
    if decision.verdict is Verdict.ALLOW and request.action_type == "system_command":
        _noter_accordee(request)
    return {
        "verdict": decision.verdict.value,
        "reason": decision.reason,
        "action_type": decision.action_type,
        "approval_id": decision.approval_id,
        "accord_humain": decision.reason.startswith("Human approval"),
        "execution": cle,
    }


class AvantOutil(BaseModel):
    tool_name: str
    tool_input: dict = {}
    session_id: str = ""


@router.post("/security/avant")
async def avant_un_outil(corps: AvantOutil) -> dict:
    """Les règles « avant une action » de l'opérateur, lues avant chaque outil de l'agent. Elles retiennent, elles n'accordent rien."""
    from backend.security import regles_avant

    d = await asyncio.to_thread(regles_avant.examiner, corps.tool_name, corps.tool_input, corps.session_id)
    if d["verdict"] == "attendre":
        from backend.core.event_hub import get_event_hub
        from backend.security.acp_bridge import annoncer_porte_au_chat

        get_event_hub().publish("execution.waiting_approval", {
            "approbation_id": d["approval_id"], "action_type": "regle_operateur", "cible": "", "reason": d["raison"],
            "outil": corps.tool_name, "description": d["fait"]})
        annoncer_porte_au_chat(corps.session_id, d["approval_id"], action_type="regle_operateur", action=d["fait"], cible="", raison=d["raison"])
    return d


@router.get("/security/avant")
def regles_avant_action() -> dict:
    from backend.security import regles_avant

    return regles_avant.vue()


@router.post("/security/avant/regles")
def ajouter_une_regle_avant(corps: dict = Body(...)) -> dict:
    from backend.security import regles_avant

    try:
        regles_avant.ajouter(corps)
    except regles_avant.RegleRefusee as exc:
        raise HTTPException(422, str(exc)) from exc
    return regles_avant.vue()


@router.patch("/security/avant/regles/{id_}")
def basculer_une_regle_avant(id_: str, corps: dict = Body(...)) -> dict:
    from backend.security import regles_avant

    try:
        regles_avant.basculer(id_, bool(corps.get("active")))
    except KeyError as exc:
        raise HTTPException(404, "cette règle n'existe plus") from exc
    return regles_avant.vue()


@router.delete("/security/avant/regles/{id_}")
def retirer_une_regle_avant(id_: str) -> dict:
    from backend.security import regles_avant

    try:
        regles_avant.retirer(id_)
    except KeyError as exc:
        raise HTTPException(404, "cette règle n'existe plus") from exc
    return regles_avant.vue()


def _matrice():
    """La matrice réellement en service, pas une relecture du fichier.

    Aegis lit `autonomy_level` sur cet objet à chaque évaluation : c'est
    donc lui qu'il faut modifier pour qu'un changement prenne effet, et lui
    qu'il faut lire pour rapporter ce qui s'applique vraiment. Relire
    `config/security.yaml` rapporterait ce qui est écrit, pas ce qui
    s'applique — la distinction que tout ce dépôt s'efforce de tenir.
    """
    return _aegis()._engine._matrix  # noqa: SLF001


#: L'ordre des niveaux d'autonomie, du plus prudent au plus large. Il
#: décide si `min_autonomy_for_auto_allow` est atteint, et c'est la même
#: comparaison qu'`AegisEngine` fait — reproduite ici pour l'affichage, et
#: gardée par un test qui la confronte au moteur plutôt qu'à elle-même.
#: `full` y manquait jusqu'au 2026-10-09 : à ce niveau — celui de cette
#: machine — chaque catégorie à seuil s'affichait « humain » pendant
#: qu'`AegisEngine` la laissait passer seule. Trouvé pendant la recette de
#: §9.4, quand un tour cloud est parti sans accord sous un écran qui disait
#: le contraire.
_ORDRE_AUTONOMIE = ("low", "medium", "high", "full")


def _effet(policy, niveau: str) -> str:
    """Ce que cette catégorie donne au niveau courant.

    Trois valeurs bornées. `humain` couvre §17.3 (jamais contournable) et
    le cas d'un seuil non atteint : les deux appellent la même conduite —
    demander — même si leurs raisons diffèrent, et la raison est déjà
    lisible dans les colonnes d'à côté.
    """
    if policy.mandatory_validation:
        return "humain"
    if not policy.mutating:
        return "autorise"
    requis = policy.min_autonomy_for_auto_allow
    if requis is None:
        return "humain"
    try:
        return ("autorise"
                if _ORDRE_AUTONOMIE.index(niveau) >= _ORDRE_AUTONOMIE.index(requis)
                else "humain")
    except ValueError:
        return "humain"


@router.get("/security/autonomy")
async def get_autonomy() -> dict:
    """Le niveau en vigueur, ceux disponibles, et ce que chacun change.

    Les quatre niveaux du §17.5 existaient depuis le début, mais rien ne
    les exposait : on ne pouvait ni savoir lequel s'appliquait ni en
    changer sans éditer un fichier et redémarrer (HOS-115).
    """
    from backend.security import autonomy

    courant = _matrice().autonomy_level
    return {
        "level": courant,
        "levels": [
            {"name": nom, "effect": autonomy.EFFETS.get(nom, "")}
            for nom in autonomy.NIVEAUX
        ],
        "overridden": autonomy.lire_derogation() is not None,
        "expire_a": autonomy.echeance(),
        # §17.3 ne se contourne à aucun niveau. L'annoncer ici évite que
        # l'interface laisse croire qu'un curseur au maximum supprime toute
        # validation — il ne le fait pas, et ne doit pas le laisser espérer.
        "always_validated": sorted(
            nom for nom in _matrice().known_categories()
            if (policy := _matrice().get_category(nom)) and policy.mandatory_validation
        ),
        # G-37 : la matrice ENTIÈRE, parce qu'un écran la montrait déjà —
        # mais celle de `backend/policy/` — un module qui n'était appliqué
        # nulle part, et que G-38 a retiré.
        # Ses dix règles recouvrent ces catégories et, sur deux d'entre
        # elles, les **contredisent** : `internet_access_allowed: allow`
        # contre `network_call` qui exige « high », et
        # `system_modification_denied: deny` contre `system_config` qui
        # demande un humain. Un opérateur lisait donc une politique qui
        # n'était ni appliquée ni d'accord avec celle qui l'est.
        #
        # Servie ici plutôt que par une route neuve : c'est le même sujet
        # que `level` et `always_validated`, et la même source — la
        # `PermissionMatrix` qu'`AegisEngine` relit à chaque évaluation.
        # Une seconde route inviterait à une seconde lecture.
        "categories": [
            {
                "nom": nom,
                "mutating": policy.mutating,
                "path_based": policy.path_based,
                "mandatory_validation": policy.mandatory_validation,
                "min_autonomy_for_auto_allow": policy.min_autonomy_for_auto_allow,
                # Ce que la catégorie donne AU NIVEAU COURANT. C'est la
                # seule colonne qui réponde à la question qu'on se pose en
                # ouvrant cet écran, et elle se déduit — donc ne s'invente
                # pas : `mandatory_validation` l'emporte toujours ; une
                # catégorie non mutante passe ; sinon le niveau décide.
                "effet_courant": _effet(policy, courant),
            }
            for nom in sorted(_matrice().known_categories())
            if (policy := _matrice().get_category(nom))
        ],
    }


async def surveiller_l_echeance(periode_s: float = 600.0) -> None:
    """Éteindre `full` à sa date sans attendre un redémarrage : Aegis garde le niveau en mémoire."""
    from backend.core.config import load_security_config
    from backend.security import autonomy

    autonomy.dater_l_ancienne()
    while True:
        fin = autonomy.echeance()
        if fin is not None and autonomy.lire_derogation() is None:
            niveau = load_security_config().get("autonomy_level", "low")
            autonomy.effacer_derogation()
            _matrice().autonomy_level = niveau
            logger.warning("autonomie « full » arrivée à sa date : retour à %r", niveau)
        await asyncio.sleep(periode_s)


class AutonomyChange(BaseModel):
    level: str


@router.put("/security/autonomy")
async def set_autonomy(change: AutonomyChange) -> dict:
    """Changer le niveau, immédiatement et durablement.

    Immédiatement parce qu'Aegis relit l'attribut à chaque évaluation ;
    durablement parce que la dérogation est écrite à côté des données du
    projet — jamais dans `config/security.yaml`, dont les commentaires
    expliquent chaque catégorie et qu'un sérialiseur détruirait.
    """
    from backend.security import autonomy

    try:
        niveau = autonomy.ecrire_derogation(change.level)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    _matrice().autonomy_level = niveau
    logger.info("niveau d'autonomie changé en %r via l'API", niveau)
    return await get_autonomy()


@router.delete("/security/autonomy")
async def reset_autonomy() -> dict:
    """Revenir au niveau écrit dans `config/security.yaml`."""
    from backend.core.config import load_security_config
    from backend.security import autonomy

    autonomy.effacer_derogation()
    _matrice().autonomy_level = load_security_config().get("autonomy_level", "low")
    return await get_autonomy()


# ── Les dossiers que l'assistant peut lire (2026-12-23) ───────────────────


class DossierLecture(BaseModel):
    chemin: str
    nom: str = ""
    ecriture: bool = False


@router.get("/security/dossiers-lecture")
def dossiers_lecture_lister() -> dict:
    from backend.security import dossiers_lecture

    return {"dossiers": dossiers_lecture.lister()}


@router.post("/security/dossiers-lecture")
def dossiers_lecture_ajouter(dossier: DossierLecture) -> dict:
    """Le geste vient de l'écran : aucun outil de l'agent n'appelle cette route, qui demande le jeton du cockpit."""
    from backend.security import dossiers_lecture

    try:
        return {"dossiers": dossiers_lecture.ajouter(dossier.chemin, dossier.nom, ecriture=dossier.ecriture)}
    except dossiers_lecture.DossierRefuse as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/security/dossiers-lecture")
def dossiers_lecture_retirer(chemin: str) -> dict:
    from backend.security import dossiers_lecture

    return {"dossiers": dossiers_lecture.retirer(chemin)}


# ── Mes autorisations (2026-12-24) ───────────────────────────────────────


def _suggestions() -> list[dict[str, Any]]:
    """Les commandes accordées au moins trois fois à la main ce mois-ci, et qu'une règle couvrirait."""
    from collections import Counter
    from datetime import datetime, timedelta, timezone

    from backend.security import regles_permanentes

    depuis = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    compte: Counter[tuple[str, str]] = Counter()
    exemples: dict[tuple[str, str], str] = {}
    for d in _aegis().list_approvals():
        racine = d.get("target_path") or ""
        if d["action_type"] != "system_command" or d["status"] not in ("approved", "used") or not racine \
                or d["created_at"] < depuis:
            continue
        commande = str(d["description"]).split(": ", 1)[-1]
        modele = regles_permanentes.modele_de(commande, racine)
        if modele:
            compte[(modele, racine)] += 1
            exemples[(modele, racine)] = commande
    deja = {(r["modele"], r.get("projet", "")) for r in regles_permanentes.lister()}
    return [{"modele": m, "projet": p, "commande": exemples[(m, p)], "fois": n} for (m, p), n in compte.most_common(10)
            if n >= 3 and (m, p) not in deja and (m, "") not in deja]


class FichierALire(BaseModel):
    chemin: str
    ligne: int = 1


class FichierAEcrire(BaseModel):
    chemin: str
    contenu: str | None = None
    ancien: str | None = None
    nouveau: str | None = None


def _sur_un_fichier(faire, *args) -> dict:
    try:
        return faire(*args)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e) or type(e).__name__) from e


@router.post("/security/fichiers/lire")
def lire_un_fichier(demande: FichierALire) -> dict:
    """Un fichier de la machine, hors du projet. L'assistant n'arrive ici qu'après une carte (`fichiers.lire`)."""
    from backend.security import ecritures_hors_projet

    return _sur_un_fichier(ecritures_hors_projet.lire_fichier, demande.chemin, demande.ligne)


@router.post("/security/fichiers/ecrire")
def ecrire_un_fichier(demande: FichierAEcrire) -> dict:
    """Le change après en avoir gardé une copie : « Annuler » le remet. Même carte (`fichiers.ecrire`)."""
    from backend.security import ecritures_hors_projet

    return _sur_un_fichier(ecritures_hors_projet.ecrire_fichier, demande.chemin, demande.contenu, demande.ancien, demande.nouveau)


@router.get("/security/autorisations")
def autorisations() -> dict:
    """Tout ce que l'opérateur a accordé pour durer, et les dernières modifications qu'il peut annuler."""
    from backend.security import dossiers_lecture, ecritures_hors_projet, regles_permanentes

    return {"regles": regles_permanentes.lister(), "dossiers": dossiers_lecture.lister(),
            "suggestions": _suggestions(), "modifications": ecritures_hors_projet.lister(limite=30)}


class NouvelleRegle(BaseModel):
    commande: str
    projet: str
    partout: bool = False


@router.post("/security/regles")
def regle_ajouter(regle: NouvelleRegle) -> dict:
    from backend.security import regles_permanentes

    try:
        return regles_permanentes.ajouter(regle.commande, regle.projet, partout=regle.partout)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/security/approvals/{approval_id}/annoncer")
def annoncer_au_telephone(approval_id: str, corps: dict = Body(default_factory=dict)) -> dict:
    """Une demande posée par une action du cockpit : le téléphone l'apprend. Ne décide rien."""
    from backend.core.event_hub import get_event_hub
    from backend.security.porte_execution import statut_de

    demande = statut_de(approval_id)
    if demande is None or demande.get("status") != "pending":
        raise HTTPException(status_code=404, detail="aucune demande en attente sous ce nom")
    get_event_hub().publish("execution.waiting_approval", {
        "approbation_id": approval_id, "action_type": demande["action_type"], "description": demande["description"],
        "action": str(corps.get("action") or "")})
    return {"id": approval_id}


@router.get("/security/choix")
def choix_des_actions() -> dict:
    """Toujours, demander ou jamais, action par action, et les dossiers interdits."""
    from backend.security import choix_outils

    return choix_outils.vue()


@router.put("/security/choix")
def choisir_pour_une_action(corps: dict = Body(...)) -> dict:
    from backend.security import choix_outils

    try:
        choix_outils.choisir(str(corps.get("action") or ""), str(corps.get("choix") or ""))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return choix_outils.vue()


@router.post("/security/dossiers-interdits")
def interdire_un_dossier(corps: dict = Body(...)) -> dict:
    from backend.security import choix_outils

    try:
        choix_outils.interdire(str(corps.get("chemin") or ""))
    except (OSError, ValueError) as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    return choix_outils.vue()


@router.delete("/security/dossiers-interdits")
def permettre_un_dossier(chemin: str) -> dict:
    from backend.security import choix_outils

    if not choix_outils.permettre(chemin):
        raise HTTPException(status_code=404, detail="ce dossier n'est pas interdit")
    return choix_outils.vue()


@router.delete("/security/regles/{identifiant}")
def regle_retirer(identifiant: str) -> dict:
    from backend.security import regles_permanentes

    if not regles_permanentes.retirer(identifiant):
        raise HTTPException(status_code=404, detail="cette règle n'existe plus")
    return {"regles": regles_permanentes.lister()}


@router.get("/security/modifications")
def modifications(conversation_id: str = "") -> dict:
    """Les fichiers que l'assistant a changés, du plus récent au plus ancien ; d'une seule conversation si nommée."""
    from backend.security import ecritures_hors_projet

    return {"modifications": ecritures_hors_projet.lister(conversation_id)}


@router.post("/security/modifications/{identifiant}/annuler")
def modification_annuler(identifiant: str) -> dict:
    """Remet le fichier comme avant. L'état annulé est gardé : l'annulation s'annule aussi."""
    from backend.security import ecritures_hors_projet

    try:
        return ecritures_hors_projet.annuler(identifiant)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="cette copie n'est plus gardée") from exc
    except OSError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


class ChoixDeMode(BaseModel):
    mode: Literal["demander", "modifier", "autonome"]


@router.get("/security/modes/{conversation_id}")
def mode_lire(conversation_id: str) -> dict:
    from backend.security import modes_accord

    return {"mode": modes_accord.mode_de(conversation_id)}


@router.put("/security/modes/{conversation_id}")
def mode_choisir(conversation_id: str, choix: ChoixDeMode) -> dict:
    """Pris en compte à la prochaine action, même au milieu d'une réponse."""
    from backend.security import modes_accord

    return {"mode": modes_accord.choisir(conversation_id, choix.mode)}
