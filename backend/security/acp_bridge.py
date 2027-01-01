"""Install the security boundary between ACP permissions and Aegis.

Kept separate from the large ACP transport adapter so the protocol plumbing
stays stable while the authorization policy can evolve and be tested in
isolation.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
from backend.security import annonce_accord as _annonce
from backend.ral.adapters.lanceur_agent import fichiers_dans_le_conteneur
from config.hooks.terminal_isole import MONTAGE, chemin_hote_perdu, vers_hote
from backend.security import choix_outils, dossiers_lecture, ecritures_hors_projet, modes_accord, regles_permanentes
from backend.security.acp_permissions import (
    ACP_ACTION_TYPE,
    ACP_COMMANDE,
    _chemins as chemins_demandes,
    ACPPermissionContext,
    AegisACPPermissionGate,
    commande_demandee,
)
from backend.security import journal_permissions as _journal
from backend.security.aegis_engine import AegisDecision, Verdict

_GATE: AegisACPPermissionGate | None = None


def _gate() -> AegisACPPermissionGate:
    global _GATE
    if _GATE is None:
        _GATE = AegisACPPermissionGate()
    return _GATE


def _ecrire_reponse(session: SessionAgent, requete: dict, resultat: dict) -> None:
    reponse = {"jsonrpc": "2.0", "id": requete.get("id"), "result": resultat}
    session.proc.stdin.write((json.dumps(reponse) + "\n").encode())


def _annuler_permission(session: SessionAgent, requete: dict) -> None:
    _ecrire_reponse(session, requete, {"outcome": {"outcome": "cancelled"}})


def _depuis_le_conteneur(params: dict, racine: str) -> tuple[dict, str]:
    """La demande aux chemins ramenés sur l'hôte, et le chemin hôte visé
    directement s'il y en a un.

    Les gardes ci-dessous raisonnent en chemins hôtes ; sous terminal isolé,
    l'agent nomme ses fichiers comme le conteneur les voit
    (`terminal_isole.vers_hote`). Sans traduction, `/workspace/x` serait
    refusé comme hors du workspace — et le chemin hôte, accordé, perdu."""
    appel = dict(params.get("toolCall") or {})
    perdus: list[str] = []

    def traduire(chemin):
        if not isinstance(chemin, str) or not chemin:
            return chemin
        if chemin_hote_perdu(chemin, racine):
            perdus.append(chemin)
        return vers_hote(chemin, racine)

    def blocs(valeur):
        if isinstance(valeur, str):
            return traduire(valeur)
        if isinstance(valeur, list):
            return [{**v, "path": traduire(v.get("path"))} if isinstance(v, dict) and v.get("path") else v
                    for v in valeur]
        return valeur

    if "content" in appel:
        appel["content"] = blocs(appel["content"])
    sortie = dict(params)
    for cle in ("path", "locations"):
        if cle in appel:
            appel[cle] = blocs(appel[cle])
        if cle in sortie:
            sortie[cle] = blocs(sortie[cle])
    if "toolCall" in params:
        sortie["toolCall"] = appel
    return sortie, " ; ".join(perdus)


def _cible_unique(session: SessionAgent, params: dict) -> Path | None:
    """Le fichier visé, résolu ; `None` si la demande en nomme zéro ou plusieurs."""
    from backend.security.acp_permissions import _chemins

    chemins = _chemins(params.get("toolCall") or {})
    if len(chemins) != 1:
        return None
    try:
        brut = Path(chemins[0]).expanduser()
        return (brut if brut.is_absolute() else Path(session.cwd) / brut).resolve()
    except (OSError, ValueError, RuntimeError):
        return None


def _hors_du_projet(session: SessionAgent, params: dict, contexte: ACPPermissionContext, dehors: str,
                    dans_conteneur: bool) -> AegisDecision:
    """Une écriture hors du projet (`backend/security/ecritures_hors_projet.py`).

    Sans personne pour répondre — une mission —, elle reste refusée sans être soumise (décision du 2026-10-08). Dans le
    chat, elle se demande, sauf ce qui ne se rattrape pas ; et un dossier ouvert en écriture ne se redemande plus."""
    def refuser(raison: str) -> AegisDecision:
        return AegisDecision(verdict=Verdict.DENY, reason=raison, action_type=ACP_ACTION_TYPE)

    observateur = getattr(session, "observateur", None)
    cible = _cible_unique(session, params)
    if observateur is None or cible is None:
        return refuser(f"hors du workspace confié : {dehors}")
    if not dans_conteneur and ecritures_hors_projet.est_un_brouillon(cible):
        return AegisDecision(verdict=Verdict.ALLOW, reason="brouillon de l'agent", action_type=ACP_ACTION_TYPE)
    ferme = ecritures_hors_projet.refus(cible)
    if ferme:
        return refuser(f"{ferme} : {cible}")
    ouvert = dossiers_lecture.peut_ecrire(cible)
    if dans_conteneur:
        # Le conteneur ne voit que ce qui était monté à son ouverture : accorder le reste écrirait dans le vide.
        monte = any(v.endswith(":rw") and cible.is_relative_to(v.split(":")[0])
                    for v in getattr(session, "dossiers_lecture", ()))
        if not (ouvert and monte):
            _annonce.appeler(observateur, "acces_dossier", [_dossier_a_ouvrir(cible)])
            return refuser(f"{cible.parent} n'est pas ouvert en écriture : l'écran propose de l'ouvrir")
    if ouvert:
        return AegisDecision(verdict=Verdict.ALLOW, reason="dossier ouvert en écriture par l'opérateur",
                             action_type=ACP_ACTION_TYPE)
    return _gate().demander(params, contexte, raison="ce fichier est en dehors du projet")


def _dossier_a_ouvrir(cible: Path) -> dict:
    dossier = dossiers_lecture.le_plus_proche(cible)
    refus = ""
    try:
        dossiers_lecture.verifier(str(dossier))
    except dossiers_lecture.DossierRefuse as exc:
        refus = str(exc)
    return {"chemin": str(dossier), "nom": dossier.name, "refus": refus, "ecriture": True}


#: Dans le conteneur, seul le projet est à portée : ce qui mérite encore une question, c'est de l'effacer en bloc.
_EFFACE_LE_PROJET = re.compile(
    r"\brm\s+(?:-\S+\s+)*(?:/workspace/?|\./?|\*|/workspace/\*|\./\*|(?:\S*/)?\.git/?)(?=\s|$|[;&|])"
    r"|\bgit\s+(?:clean\b|reset\s+--hard|push\b)|\bfind\s+(?:\.|/workspace)/?\s.*-delete\b")


def _pour_une_commande(session: SessionAgent, params: dict, contexte: ACPPermissionContext, commande: str,
                       dans_conteneur: bool) -> AegisDecision:
    """La question que l'agent pose sur une commande qu'il juge risquée. Aucun modèle n'y répond."""
    def accorder(raison: str) -> AegisDecision:
        return AegisDecision(verdict=Verdict.ALLOW, reason=raison, action_type=ACP_COMMANDE)

    if dans_conteneur:
        if not _EFFACE_LE_PROJET.search(commande):
            return accorder("terminal isolé : seul le projet est à sa portée")
        if getattr(session, "observateur", None) is None:
            return AegisDecision(verdict=Verdict.DENY, reason="efface le projet, et personne ne peut l'accorder",
                                 action_type=ACP_COMMANDE)
        return _gate().demander(params, contexte, raison="cette commande peut effacer le travail du projet")
    if commande in getattr(session, "commandes_accordees", ()):
        return accorder("déjà passée par la porte d'Aegis à l'instant")
    return _gate().demander(params, contexte, raison="commande du terminal de la machine")


def _touche_a_git(params: dict) -> str:
    """Le fichier visé dans un dossier `.git`, sinon « ». Sa configuration choisit des programmes que `git status` ou
    `git diff` lancent ensuite : libre, elle rendait exécutables des commandes passées pour de simples lectures."""
    from backend.security.acp_permissions import _chemins

    return next((c for c in _chemins(params.get("toolCall") or {}) if ".git" in Path(c).parts), "")


async def _repondre_securise(self: HermesAgentACP, session: SessionAgent, requete: dict) -> None:
    """Replace ACP's local option chooser with Aegis + persistent approval."""
    methode = requete.get("method", "")
    if methode == "elicitation/create":
        from backend.conversation import questions as _questions  # tard : le paquet conversation importe ce pont

        # Une question n'autorise rien : elle ne passe pas par Aegis, et sa réponse n'accorde aucune action.
        resultat = await _questions.demander(getattr(session, "observateur", None), requete.get("params") or {})
        session.proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": requete.get("id"), "result": resultat}) + "\n").encode())
        return
    if not methode.endswith("request_permission"):
        # No permission method is delegated here. The original ACP adapter is
        # responsible for transport-level protocol requests elsewhere; this
        # bridge owns the security-sensitive request_permission boundary.
        reponse = {
            "jsonrpc": "2.0",
            "id": requete.get("id"),
            "error": {"code": -32601, "message": f"methode non geree : {methode}"},
        }
        session.proc.stdin.write((json.dumps(reponse) + "\n").encode())
        return

    params = requete.get("params") or {}
    dans_conteneur = fichiers_dans_le_conteneur() and not getattr(session, "terminal_local", False)
    commande = commande_demandee(params)
    if dans_conteneur and not commande:
        params, perdu = _depuis_le_conteneur(params, str(Path(session.cwd).resolve()))
        if perdu:
            # Accorder, ce serait laisser l'agent écrire dans le système de
            # fichiers jetable du conteneur et répondre « completed ».
            _journal.consigner(
                issue=_journal.REFUSEE_HORS_WORKSPACE,
                chemin=perdu,
                detail=("chemin hôte : dans le conteneur, le workspace est "
                        f"{MONTAGE} — l'écriture y serait perdue"),
                session=session.session_id,
                workspace=session.cwd,
            )
            _annuler_permission(session, requete)
            return
    # Hard boundary first. Do not delegate to the historical ACP selector:
    # even though it currently cancels these cases, keeping a second decision
    # path would let the two policies drift again.
    dehors = "" if commande else self._hors_workspace(session, params)
    protege = "" if dehors or commande else self._touche_un_protege(params)
    git = "" if dehors or commande or protege else _touche_a_git(params)
    chemin = commande or self._chemin_demande(params)
    contexte = ACPPermissionContext(
        cwd=session.cwd,
        session_id=session.session_id,
        task_id=str((params.get("_meta") or {}).get("hermes", {}).get("turnId") or "") or None,
    )
    interdit = (choix_outils.commande_interdite(commande, session.cwd) if commande
                else next((d for c in chemins_demandes(params.get("toolCall") or {}) if (d := choix_outils.dossier_interdit(c))), ""))
    if interdit:
        decision = AegisDecision(verdict=Verdict.DENY, action_type=ACP_COMMANDE if commande else ACP_ACTION_TYPE,
                                 reason=f"dossier interdit par l'opérateur dans la Garde ({interdit})")
    elif commande:
        decision = _pour_une_commande(session, params, contexte, commande, dans_conteneur)
    elif dehors:
        decision = _hors_du_projet(session, params, contexte, dehors, dans_conteneur)
    elif git:
        decision = _gate().demander(params, contexte, raison="la configuration de git peut lancer des programmes")
    elif protege:
        # Un document qui définit le travail est une protection de Hermes
        # OS dans le workspace, pas un refus d'Aegis : l'opérateur peut
        # vouloir qu'il change, il tranche (décision du 2026-10-07).
        decision = _gate().demander(
            params, contexte, raison=f"{protege} définit le travail à faire")
    elif modes_accord.de_la_session(session) == "demander":
        decision = _gate().demander(params, contexte, raison="cette conversation demande avant chaque modification")
    else:
        decision = _gate().evaluate(params, contexte)

    if decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION:
        decision = await _attendre_l_operateur(session, params, contexte, chemin,
                                               decision.reason,
                                               approval_id=decision.approval_id or "",
                                               hors_limite=bool(protege or dehors or git))

    if decision.verdict is Verdict.ALLOW:
        if getattr(session, "observateur", None) is not None and not commande:
            cible = _cible_unique(session, params)
            if cible is not None and not ecritures_hors_projet.est_un_brouillon(cible):
                copie = await asyncio.to_thread(ecritures_hors_projet.garder, cible, _conversation_de(session))
                if dehors and not copie:
                    decision = AegisDecision(verdict=Verdict.DENY, action_type=ACP_ACTION_TYPE,
                                             reason="la copie de sécurité de ce fichier n'a pas pu être faite")

    if decision.verdict is Verdict.ALLOW:
        _journal.consigner(
            issue=_journal.ACCORDEE,
            chemin=chemin,
            # La raison d'Aegis : autorisation par niveau d'autonomie, ou
            # consentement humain consommé — les deux ne se confondent pas.
            detail=decision.reason,
            session=session.session_id,
            workspace=session.cwd,
        )
        # Never surface allow_always. A consumed approval is represented to
        # ACP as the least-persistent successful option.
        _ecrire_reponse(
            session,
            requete,
            {"outcome": {"outcome": "selected", "optionId": "allow_once"}},
        )
        return

    _journal.consigner(
        issue=(_journal.REFUSEE_PROTEGE if protege else _journal.REFUSEE_HORS_WORKSPACE),
        chemin=chemin,
        detail=decision.reason,
        session=session.session_id,
        workspace=session.cwd,
    )
    _annuler_permission(session, requete)


#: Combien de temps une écriture attend la décision de l'opérateur. Au-delà,
#: l'agent reçoit un refus et la demande reste dans la file : un accord donné
#: plus tard sert à sa prochaine tentative.
ATTENTE_OPERATEUR_S = 600.0
INTERVALLE_OPERATEUR_S = 2.0


#: `aegis_gate.ATTENTE_MAX_S` : ce que le crochet attend avant de refuser.
ATTENTE_CROCHET_S = 280.0


def annoncer_porte_au_chat(session_id: str, approval_id: str, *, action_type: str,
                           action: str, cible: str, raison: str, portee_racine: str = "") -> None:
    """Une commande suspendue par `/security/gate`, montrée dans le tour qui l'a lancée.

    Le terminal local passe par le crochet, pas par `request_permission` : la
    demande n'allait qu'à la file de la Garde, et le chat restait figé sur
    « génère » jusqu'à l'échec à 280 s, sans rien à valider (mesuré le 2026-11-05)."""
    from backend.ral.adapters.hermes_agent_acp import session_vivante
    from backend.security.porte_execution import statut_de

    session = session_vivante(session_id)
    observateur = getattr(session, "ecoute", None)
    if observateur is None:
        return
    session.portes_du_tour[action] = approval_id
    _annonce.appeler(observateur, "approbation", _annonce.annonce(
        approval_id=approval_id, action_type=action_type, action=action, cible=cible,
        raison=raison, attente_s=ATTENTE_CROCHET_S, portee_racine=portee_racine,
        # « Toujours » ne lèverait pas une règle « avant une action » : ne pas le proposer.
        toujours="" if action_type == "regle_operateur" else regles_permanentes.modele_de(action, portee_racine)))

    async def suivre() -> None:
        echeance = asyncio.get_running_loop().time() + ATTENTE_CROCHET_S
        issue, detail = "expired", "aucune décision à temps : la commande échoue"
        while asyncio.get_running_loop().time() < echeance:
            entree = await asyncio.to_thread(statut_de, approval_id) or {}
            statut = entree.get("status")
            if statut in ("approved", "used"):
                issue, detail = "approved", "la commande reprend"
                break
            if statut == "refused":
                issue, detail = "refused", "l'agent reçoit un refus"
                break
            if getattr(session, "interrompu", False):
                detail = "tour interrompu"
                break
            await asyncio.sleep(1.0)
        _annonce.appeler(observateur, "approbation_fin", _annonce.resolution(approval_id, issue, detail))

    tache = asyncio.create_task(suivre())
    _suivis_de_porte.add(tache)
    tache.add_done_callback(_suivis_de_porte.discard)


_suivis_de_porte: set[asyncio.Task] = set()


def refusee_dans_ce_tour(session_id: str, action: str) -> bool:
    """L'opérateur a déjà refusé cette commande pendant ce tour.

    Un agent relance volontiers ce qu'on vient de lui refuser : une carte neuve à
    chaque « Refuser », et le tour ne finissait jamais (mesuré le 2026-11-05). Le
    tour suivant repart de zéro : redemander après coup reste son droit."""
    from backend.ral.adapters.hermes_agent_acp import session_vivante
    from backend.security.porte_execution import statut_de

    approval_id = (getattr(session_vivante(session_id), "portes_du_tour", None) or {}).get(action)
    return bool(approval_id) and (statut_de(approval_id) or {}).get("status") == "refused"


def _conversation_de(session: SessionAgent) -> str:
    morceaux = str(getattr(session, "cle", "") or "").split(":")
    return morceaux[1] if morceaux[0] == "conversation" and len(morceaux) > 1 else ""


def _dossier_permanent(session: SessionAgent, params: dict) -> str:
    """Le dossier qu'un « toujours autoriser » ouvrirait en écriture ; « » dans le projet ou s'il ne peut pas s'ouvrir."""
    cible = _cible_unique(session, params)
    if cible is None or cible.is_relative_to(Path(session.cwd).resolve()):
        return ""
    propose = _dossier_a_ouvrir(cible)
    return "" if propose["refus"] else propose["chemin"]


async def _attendre_l_operateur(session: SessionAgent, params: dict,
                                contexte: ACPPermissionContext, chemin: str,
                                raison: str, *, approval_id: str = "",
                                hors_limite: bool = False) -> AegisDecision:
    """La demande est dans la file d'approbations : on attend la réponse.

    Avant, la permission était annulée à l'instant où elle était mise en
    file — l'agent lisait « approval denied », passait à autre chose, et
    l'accord arrivait pour une écriture que plus personne ne tentait.
    L'agent, lui, attend sa réponse ACP : le faire attendre est le
    protocole, pas un blocage."""
    _journal.consigner(
        issue=_journal.EN_ATTENTE, chemin=chemin, detail=raison,
        session=session.session_id, workspace=session.cwd)
    gate = _gate()
    # Le tour de Chat qui écoute, s'il y en a un (`SessionAgent.observateur`,
    # posé le temps de cette requête) : il affiche la demande avec Accorder
    # / Refuser. Une mission n'en a pas ; sa vue d'exécution lit la file.
    observateur = getattr(session, "observateur", None)
    if approval_id:
        commande = commande_demandee(params)
        _annonce.appeler(observateur, "approbation", _annonce.annonce(
            approval_id=approval_id, action_type=ACP_COMMANDE if commande else ACP_ACTION_TYPE,
            action=commande or str((params.get("toolCall") or {}).get("title") or "modifier un fichier"),
            cible="" if commande else chemin, raison=raison, attente_s=ATTENTE_OPERATEUR_S,
            diff="" if commande else _annonce.diff_acp(params), hors_limite=hors_limite,
            toujours=(regles_permanentes.modele_de(commande, session.cwd) if commande
                      else _dossier_permanent(session, params))))

    def _fin(issue: str, detail: str) -> None:
        if approval_id:
            _annonce.appeler(observateur, "approbation_fin",
                             _annonce.resolution(approval_id, issue, detail))

    echeance = asyncio.get_running_loop().time() + ATTENTE_OPERATEUR_S
    while True:
        statut = await asyncio.to_thread(gate.statut, params, contexte)
        if statut == "approved":
            _fin("approved", "l'action reprend")
            return AegisDecision(verdict=Verdict.ALLOW,
                                 reason="accordée par l'opérateur",
                                 action_type=ACP_ACTION_TYPE)
        if statut == "refused":
            _fin("refused", "l'agent reçoit un refus")
            return AegisDecision(verdict=Verdict.DENY,
                                 reason=f"refusée par l'opérateur ({raison})",
                                 action_type=ACP_ACTION_TYPE)
        if getattr(session, "interrompu", False):
            # Stop pendant l'attente : le tour s'arrête, l'écriture n'a pas
            # lieu ; la demande reste dans Gouvernance pour un essai suivant.
            _fin("expired", "tour interrompu")
            return AegisDecision(verdict=Verdict.DENY,
                                 reason=f"tour interrompu avant la décision ({raison})",
                                 action_type=ACP_ACTION_TYPE)
        if asyncio.get_running_loop().time() >= echeance:
            _fin("expired", "sans décision : la demande reste dans la Garde")
            return AegisDecision(
                verdict=Verdict.DENY,
                reason=(f"sans décision de l'opérateur en {ATTENTE_OPERATEUR_S:.0f} s "
                        f"({raison}) — la demande reste dans la file"),
                action_type=ACP_ACTION_TYPE)
        await asyncio.sleep(INTERVALLE_OPERATEUR_S)


# Install the bridge at package import time. `backend.ral.adapters` is imported
# before any concrete adapter, so every ACP client instance uses this policy.
HermesAgentACP._repondre = _repondre_securise
