"""REST API routes for Hermes OS Conversation (HOS-064)."""

from __future__ import annotations

import json
import os
import re
import time
from urllib.parse import quote
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, Query, Request, UploadFile
import asyncio
from fastapi.responses import JSONResponse, StreamingResponse

from backend.core.audit_log import redact
from backend.security.masque_flux import MasqueDeTour
from backend.core.event_hub import get_event_hub

from . import ephemere as _ephemere
from . import pannes, resume_fond as _resume_fond
from . import styles as _styles
from backend.memory import extraction_faits as _extraction_faits
from .conversation_manager import ConversationManager
from .metriques_tour import appel_depuis_usage, debit_generation_mesure, sortie_mesuree

from .chemin_du_tour import (
    _HorsHarnais,
    _decision_du_harnais,
    _expliquer_le_routage,
    _harnais_ou_direct,
    _interrupteur_du_chat,
    _raison_fr,
    _specialite_seule,
    _valider_reasoning_budget,
    _valider_reasoning_effort,
)
from .contexte_du_tour import (
    BLOCS_DE_CONSIGNE,
    _mode_terminal_du_projet,
)
from .outils_du_tour import _conversation_tools, _execute_conversation_tool
from .tour_par_l_agent import _repondre_par_le_harnais
from .trace_du_tour import CHAT_EVENTS, _Annonce, _TraceDuTour, _charge_du_morceau, _fusionner, _inspection_directe

logger = logging.getLogger("hermes_os.conversation.routes")

# Global manager singleton
_manager: ConversationManager | None = None


def _get_manager() -> ConversationManager:
    global _manager
    if _manager is None:
        _manager = ConversationManager()
    return _manager


def _active_validated_project_root(project_id: str) -> str | None:
    """The project's root_path, but only if it currently authorizes one —
    `projects.store.authorized_root`, the repo's single implementation of
    that rule (exists + ACTIVE + validation_status="valid" + a root_path).

    Used here so the chat doesn't *offer* a tool it knows Aegis would
    refuse. That is a UX improvement, not the security boundary: Aegis
    re-checks independently on every operation, and since HOS-292 the
    executor re-resolves the root through the same function rather than
    trusting what this returned (see workspace_chat_tools). The three-way
    check used to be spelled out again here, and a third time in
    core/bootstrap/service_registry — three copies of one security rule
    are three chances to drift."""
    from backend.projects.store import authorized_root
    return authorized_root(project_id)


def create_conversation_routes(manager: ConversationManager) -> APIRouter:
    """Bind the container-owned manager to these routes (HOS-066B)."""
    global _manager
    _manager = manager
    return router


# In-memory route handlers (no framework dependency)


def handle_start_session(user_id: str = "anonymous", ephemere: bool = False, sans: Any = None) -> dict[str, Any]:
    """POST /conversation/start"""
    mgr = _get_manager()
    session = mgr.create_session(user_id, ephemere=ephemere)
    if ephemere and isinstance(sans, list):
        _ephemere.retirer_des_consignes(session.session_id, [b for b in sans if b in BLOCS_DE_CONSIGNE])
    _ephemere.armer_oubli(session.session_id, _oublier_ephemere)
    return {
        "success": True,
        "session_id": session.session_id,
        "user_id": session.user_id,
        "created_at": session.created_at,
        "status": session.status.value,
    }


def handle_send_message(session_id: str, message: str) -> dict[str, Any]:
    """POST /conversation/message"""
    mgr = _get_manager()
    response = mgr.handle_message(session_id, message)
    session = mgr.get_session(session_id)
    return {
        "success": True,
        "session_id": response.session_id,
        "message": {
            "role": response.message.role.value,
            "content": response.message.content,
            "timestamp": response.message.timestamp,
        },
        "intent": {
            "type": response.intent.intent.value if response.intent else "unknown",
            "confidence": response.intent.confidence if response.intent else 0.0,
            "domain": response.intent.domain if response.intent else "general",
        } if response.intent else None,
        "requires_approval": response.requires_approval,
        "approval_request": response.approval_request,
        "suggested_actions": response.suggested_actions,
        "status": session.status.value if session else "unknown",
    }


def handle_get_history(session_id: str, limit: int = 50) -> dict[str, Any]:
    """GET /conversation/{id}"""
    mgr = _get_manager()
    history = mgr.get_history(session_id, limit)
    session = mgr.get_session(session_id)
    return {
        "success": True,
        "session_id": session_id,
        # §9.3 Lot C item 17 : l'historique garde le texte brut — le tour
        # suivant le renvoie au modèle. C'est sa relecture par le Cockpit
        # qui est masquée, comme le flux l'a été.
        "messages": redact(history),
        "total": len(history),
        "status": session.status.value if session else "unknown",
    }


def handle_approve(session_id: str) -> dict[str, Any]:
    """POST /conversation/{id}/approve"""
    mgr = _get_manager()
    try:
        response = mgr.approve_action(session_id)
        return {
            "success": True,
            "session_id": session_id,
            "message": response.message.content,
            "status": "approved",
        }
    except ValueError as e:
        return {"success": False, "error": str(e)}


async def handle_cancel(session_id: str) -> dict[str, Any]:
    """POST /conversation/{id}/cancel

    ## Ce que cette route faisait, et ce qu'elle omettait

    Elle marquait la conversation `CANCELLED` cote Hermes OS et rendait
    `"success": true, "status": "cancelled"` — **sans jamais toucher le
    tour Hermes Agent en cours**, qui continuait a ecrire. Un controle qui
    affirme avoir agi sans agir : exactement ce que G-23 a mesure sur le
    Gateway, et qui vivait deja ici.

    Le tour est desormais interrompu par le mecanisme **natif d'ACP**,
    seul chemin qui atteigne la session vivante (G-24). Mesure : meme
    demande, 50 s et 9898 caracteres sans annulation, 12 s et 0 caractere
    avec ; et 195 s avec un identifiant errone, donc le controle est
    correle.

    `tour_interrompu` dit si un ordre a ete emis vers une session vivante.
    Il ne dit pas que le tour s'est arrete — `session/cancel` est une
    notification sans reponse — et l'interface ne doit pas le presenter
    autrement.
    """
    from backend.conversation import tours as _tours

    mgr = _get_manager()
    session = mgr.get_session(session_id)
    if session is None:
        return {"success": False, "error": f"Session {session_id} not found"}

    # Le tour de l'agent d'abord : `session/cancel` ACP.
    tour_interrompu = False
    project_id = session.context.active_project_id or ""
    from backend.conversation.harnais import SUFFIXE_AUDIT, SUFFIXE_PLAN, cle_de
    from backend.ral.adapters.sessions_de_mission import registre

    try:
        cle = cle_de(project_id, session_id)
        tour_interrompu = any([await registre().interrompre(cle),
                               await registre().interrompre(cle + SUFFIXE_PLAN),
                               await registre().interrompre(cle + SUFFIXE_AUDIT)])
    except Exception:  # noqa: BLE001 - ne jamais faire echouer l'annulation
        logger.warning("interruption du tour agent en echec", exc_info=True)

    # Puis le tour du backend (2026-10-14) : le chemin direct n'avait aucune
    # annulation côté serveur — il ne s'arrêtait que si le client
    # raccrochait. Attendu jusqu'à sa clôture, pour que la réponse partielle
    # précède la ligne d'annulation dans l'historique, et non l'inverse.
    tour = _tours.registre().actif(session_id)
    statut_tour = None
    if tour is not None:
        attente = (_tours.ATTENTE_ANNULATION_HARNAIS_S
                   if tour.runtime != "direct" and tour_interrompu else 0.0)
        statut_tour = await _tours.registre().annuler(tour, attente_naturelle_s=attente)

    try:
        response = mgr.cancel_action(session_id)
    except ValueError as e:
        return {"success": False, "error": str(e)}
    return {
        "success": True,
        "session_id": session_id,
        "message": response.message.content,
        "status": "cancelled",
        "tour_interrompu": tour_interrompu,
        "tour_id": tour.id if tour is not None else None,
        "statut_tour": statut_tour,
    }


async def handle_orienter(session_id: str, texte: str) -> dict[str, Any]:
    """POST /conversation/{id}/orienter : corriger l'agent sans l'arrêter. `recue` faux : rien ne tournait qui puisse
    la recevoir (chemin direct, tour fini à l'instant) ; l'écran envoie alors le texte comme un message."""
    from backend.conversation.harnais import SUFFIXE_AUDIT, SUFFIXE_PLAN, cle_de
    from backend.ral.adapters.sessions_de_mission import registre
    from backend.ral.cloud_par_agent import cle_de_session

    session = _get_manager().get_session(session_id)
    if session is None or not texte.strip():
        return {"recue": False}
    cle = cle_de(session.context.active_project_id or "", session_id)
    for candidate in (cle, cle + SUFFIXE_PLAN, cle + SUFFIXE_AUDIT, cle_de_session(cle)):
        if await registre().orienter(candidate, texte):
            return {"recue": True}
    return {"recue": False}


def handle_get_context(session_id: str) -> dict[str, Any]:
    """GET /conversation/{id}/context"""
    mgr = _get_manager()
    session = mgr.get_session(session_id)
    if not session:
        return {"success": False, "error": f"Session {session_id} not found"}
    ctx = session.context
    return {
        "success": True,
        "session_id": session_id,
        "context": {
            "active_goal_id": ctx.active_goal_id,
            "active_mission_id": ctx.active_mission_id,
            "active_project_id": ctx.active_project_id,
            "active_agents": ctx.active_agents,
            "current_runtime": ctx.current_runtime,
            "current_model": ctx.current_model,
            "workspace_status": ctx.workspace_status,
            "security_level": ctx.security_level,
            "recent_events": ctx.recent_events[-5:],
        },
        # 2026-09-28 : le passé que le modèle voit — résumé, en attente ou
        # coupé — avec le texte du résumé pour le panneau /context.
        "resume": _resume_fond.etat(mgr, session_id, avec_texte=True),
    }


def handle_list_sessions(limit: int = 20, **filtres: Any) -> dict[str, Any]:
    """GET /conversation/sessions"""
    from backend.conversation import tours as _tours

    mgr = _get_manager()
    sessions = mgr.list_sessions(limit, **filtres)
    modeles = _tours.registre().derniers_modeles([s["session_id"] for s in sessions])
    # « Génère » se lit sur le registre des tours, pas sur `status` : une
    # session reste `processing` après un arrêt brutal, un tour non.
    for s in sessions:
        actif = _tours.registre().actif(s["session_id"])
        s["generating"] = actif is not None
        s["tour_actif"] = actif.id if actif is not None else None
        s["attend_accord"] = actif is not None and actif.attend_accord
        s["modele"] = (actif.modele if actif is not None else "") or modeles.get(s["session_id"], "")
    return {
        "success": True,
        "sessions": sessions,
        "total": len(sessions),
    }


def _oublier_ephemere(session_id: str) -> None:
    """Deux heures sans échange. Un tour en cours repousse l'oubli : il relancera le compte à rebours."""
    if not handle_delete_session(session_id)["success"]:
        _ephemere.armer_oubli(session_id, _oublier_ephemere)


def handle_delete_session(session_id: str) -> dict[str, Any]:
    """DELETE /conversation/{session_id}

    Now that transcripts outlive the process (HOS-101), erasing one has to
    be possible from the same surface that keeps it.

    Refusé pendant qu'un tour génère (2026-10-14) : son `finally` écrirait
    la réponse dans une conversation effacée, qui renaîtrait avec un seul
    message. Annuler d'abord.
    """
    from backend.conversation import tours as _tours

    actif = _tours.registre().actif(session_id)
    if actif is not None:
        return {"success": False, "deleted": False, "session_id": session_id,
                "error": "un tour génère dans cette conversation : l'annuler d'abord",
                "tour_actif": actif.id}
    deleted = _get_manager().delete_session(session_id)
    if _ephemere.est_ephemere(session_id):
        _ephemere.clore(session_id)
    try:
        _tours.registre().oublier_session(session_id)
    except Exception:  # noqa: BLE001 - la conversation est déjà effacée
        logger.warning("tours de %s non effacés", session_id, exc_info=True)
    return {"success": True, "deleted": deleted, "session_id": session_id}


# ── HTTP surface ─────────────────────────────────────────────
# Paths mirror get_routes() below. "/sessions" precedes "/{session_id}" so the
# literal segment wins the match.

from fastapi import HTTPException  # noqa: E402

from backend.conversation import points_de_retour as _points_de_retour  # noqa: E402
from backend.conversation import preparation as _preparation  # noqa: E402

router = APIRouter(prefix="/conversation", tags=["conversation"])


@router.post("/start")
async def start_session(payload: dict = Body(default_factory=dict)) -> dict[str, Any]:
    return handle_start_session(payload.get("user_id", "anonymous"), payload.get("ephemere") is True, payload.get("sans"))


@router.post("/{session_id}/project")
async def bind_project(session_id: str, payload: dict = Body(default_factory=dict)) -> dict[str, Any]:
    """Bind (project_id set) or unbind (project_id omitted/null) this
    session's active workspace. The real mutation ConversationContext's
    own update_context() placeholder never provided — see
    ConversationManager.set_project(). Filesystem tools only start
    appearing in the next /stream call once this has been called with a
    project_id that resolves to an ACTIVE, validation_status="valid"
    Project (see _active_validated_project_root)."""
    mgr = _get_manager()
    project_id = payload.get("project_id") or None
    session = mgr.set_project(session_id, project_id)
    if session is None:
        return {"success": False, "error": f"Session {session_id} not found"}
    return {
        "success": True,
        "session_id": session_id,
        "active_project_id": session.context.active_project_id,
    }


#: Un nom de dossier, pas un chemin : ni `/`, ni `..`, ni point initial.
def _racine_des_projets() -> Path:
    """Là où vivent les projets de l'opérateur (`~/Projects/Pong Android`…)."""
    from backend.projects.espace import racine_des_projets

    return racine_des_projets()


@router.post("/{session_id}/espace-mission")
async def creer_espace_de_mission(session_id: str, payload: dict = Body(default_factory=dict)) -> dict[str, Any]:
    """Crée un dossier sous `~/Projects`, l'enregistre comme projet validé
    et le lie à la conversation (2026-10-08).

    « Convertir en mission » sans workspace lié partait sans workspace : une
    mission dont rien ne se vérifie sur le disque — l'avant/après de
    `verification.py` n'a rien à comparer. Le dialogue propose désormais de
    créer le dossier (`backend/projects/espace.py`, partagé avec le
    téléphone)."""
    from backend.projects.espace import creer_espace

    mgr = _get_manager()
    if mgr.get_session(session_id) is None:
        return {"success": False, "error": f"Session {session_id} not found"}
    espace = creer_espace(str(payload.get("nom") or ""), _racine_des_projets(),
                          "Créé depuis le Dialogue pour une mission.")
    if espace.projet is None:
        return {"success": False, "error": espace.erreur}
    projet = espace.projet
    mgr.set_project(session_id, projet.id)
    return {"success": True, "projet_id": projet.id, "nom": projet.name, "chemin": projet.root_path}


@router.post("/importer")
async def importer_conversations(fichier: UploadFile = File(...)) -> Any:
    """L'export de données de ChatGPT ou de Claude (archive ou JSON), lu ici et nulle part ailleurs."""
    from backend.conversation.conversation_store import SqliteConversationStore
    from backend.conversation.importation import ImportRefuse, importer

    try:
        bilan = await asyncio.to_thread(importer, fichier.file, SqliteConversationStore())
    except ImportRefuse as exc:
        return JSONResponse(status_code=422, content={"success": False, "error": str(exc)})
    return {"success": True, **bilan}


@router.post("/message")
async def send_message(payload: dict = Body(...)) -> dict[str, Any]:
    return handle_send_message(payload.get("session_id", ""), payload.get("message", ""))


@router.post("/stream")
async def stream_message(payload: dict = Body(...)) -> StreamingResponse:
    """Le tour, porté par une tâche du backend (`tours.py`, 2026-10-14) ;
    cette requête n'en est que le premier abonné.

    Un second envoi pendant qu'un tour génère dans la même conversation est
    refusé (409) : deux générations entrelacées écriraient deux réponses
    dans un historique qui n'en attend qu'une."""
    from backend.conversation import tours as _tours

    t0 = time.monotonic()
    demandee = str(payload.get("session_id") or "")
    reg = _tours.registre()
    try:
        reg.reserver(demandee)
    except _tours.TourOccupe as exc:
        return JSONResponse(status_code=409, content={
            "success": False, "error": str(exc), "tour_id": exc.tour_id})
    try:
        reponse = await _stream_message_brut(payload)
    except BaseException:
        reg.liberer(demandee)
        raise
    reg.liberer(demandee)
    session_id = reponse.headers.get("x-hermes-session")
    if not session_id or not isinstance(reponse, StreamingResponse):
        # Refus avant toute génération (message vide, rôle inconnu…) :
        # rien à faire durer.
        return reponse
    try:
        tour = reg.servir(session_id, reponse.body_iterator, dict(reponse.headers), t0)
    except _tours.TourOccupe as exc:
        return JSONResponse(status_code=409, content={
            "success": False, "error": str(exc), "tour_id": exc.tour_id})
    # Une question que Hermes OS se pose à lui-même (`essai_de_nuit.py`) n'annonce pas « Réponse prête » à quelqu'un qui n'a rien demandé.
    tour.discret = payload.get("discret") is True
    entetes = {k: v for k, v in reponse.headers.items()
               if k.lower().startswith("x-") or k.lower() == "cache-control"}
    entetes["X-Hermes-Tour"] = tour.id
    return StreamingResponse(_ndjson(tour.abonner(0)), media_type="application/x-ndjson",
                             headers=entetes)


async def _ndjson(evenements: AsyncIterator[dict[str, Any]]) -> AsyncIterator[str]:
    async for e in evenements:
        yield json.dumps(e, ensure_ascii=False, default=str) + "\n"


async def _stream_message_brut(payload: dict) -> StreamingResponse:
    """Streamed reply, token by token (HOS-074).

    The Assistant used to POST to ``/conversation/message``, which blocks
    until the whole answer exists: on a local 30B model at ~13 tok/s, a
    400-token reply is 30 s of a bouncing-dots animation with nothing to
    read. A real streaming pipeline already existed (``POST /chat``) but
    nothing in the Cockpit called it, and it carries no session, no
    history and no intent gating.

    So this route keeps the conversation module's own semantics (session,
    history, intent, approval) and delegates the actual inference to the
    *same* agent machinery ``/chat`` uses — ``BaseAgent.respond_events``,
    with its real ModelRouter decision, reasoning channel and cloud
    fallback — rather than adding a third inference path that could drift
    from both.

    Body is NDJSON, one object per line, so the client can distinguish
    reasoning from answer without inferring anything from framing:
    ``{"kind": "thinking"|"content"|"done"|"error", ...}``.
    """
    session_id = str(payload.get("session_id") or "")
    message = str(payload.get("message") or "")
    if not message.strip():
        return StreamingResponse(
            iter([json.dumps({"kind": "error", "error": "message is required"}) + "\n"]),
            media_type="application/x-ndjson",
        )

    mgr = _get_manager()
    session_id, model_messages, intent = mgr.begin_stream(session_id, message, reessayer=payload.get("reessayer") is True)
    if payload.get("reessayer") is True:
        message = mgr.get_session(session_id).messages[-1].content

    # HOS-075: manual model choice / reasoning-effort presets. `role` names
    # a real config/models.yaml role (validated below, never a raw model
    # string a client could invent) — None keeps automatic routing exactly
    # as before this existed.
    forced_role = payload.get("role") or None
    # Un modèle spécialisé choisi à la main ne converse pas : le tour est
    # routé automatiquement, et la raison est dite plutôt qu'une réponse
    # vide de sens servie (voir `_specialite_seule`). Avant la validation
    # des réglages de raisonnement, qui n'appartiennent qu'au choix manuel.
    note_specialise = ""
    specialite = _specialite_seule(forced_role) if forced_role else ""
    if specialite:
        note_specialise = (f"{forced_role} est un modèle spécialisé ({specialite}), "
                           "pas un modèle de conversation : tour routé automatiquement")
        forced_role = None
    # §9.4 : un modèle cloud choisi dans le sélecteur, servi par Hermes
    # Agent seulement. Fermé (pas de clé, payant sans plafond, pas un
    # `:free`), il ne fait pas échouer le tour : celui-ci part en local, et
    # la raison est dite comme pour un modèle spécialisé.
    cloud_choisi = None
    note_cloud = ""
    if payload.get("modele_cloud"):
        from backend.ral import cloud_par_agent as _cloud

        try:
            cloud_choisi = _cloud.analyser(str(payload["modele_cloud"]))
            forced_role = None
        except _cloud.CloudFerme as exc:
            note_cloud = f"cloud indisponible ({exc}) : tour servi en local"
    forced_thinking_raw = payload.get("thinking")
    forced_thinking = bool(forced_thinking_raw) if forced_thinking_raw is not None else None
    # 2026-09-26, Model Picker §12: an independent override of the role's
    # own reasoning_effort/reasoning_budget_tokens — never a second way to
    # pick a model, only ever forwarded alongside `forced_role`
    # (BaseAgent.routing_decision's own scope for these two params).
    # Les réglages du modèle écarté ne suivent pas le routage automatique.
    forced_reasoning_effort = (None if note_specialise
                               else payload.get("reasoning_effort") or None)
    forced_reasoning_budget_raw = (None if note_specialise
                                   else payload.get("reasoning_budget_tokens"))
    forced_reasoning_budget_tokens = (
        int(forced_reasoning_budget_raw) if forced_reasoning_budget_raw is not None else None
    )
    # Volet frontend (2026-09-26) : le backend reste autoritaire même si le
    # Model Picker filtre déjà côté client — une combinaison invalide ne
    # doit jamais atteindre `ModelRouter.decision_for_role`, qui l'aurait
    # acceptée telle quelle (elle ne fait que la transporter).
    erreur_budget = (_valider_reasoning_effort(forced_role, forced_reasoning_effort)
                     or _valider_reasoning_budget(forced_role, forced_reasoning_budget_tokens))
    if erreur_budget:
        mgr.finish_stream(session_id, "")
        return StreamingResponse(
            iter([json.dumps({"kind": "error", "session_id": session_id,
                              "error": erreur_budget}, ensure_ascii=False) + "\n"]),
            media_type="application/x-ndjson",
        )

    # Workspace/Filesystem tool layer (Phase 9): filesystem tools are only
    # offered when this session is bound to an ACTIVE, validated Project —
    # re-checked fresh every turn, never cached, so unbinding or
    # invalidating the workspace mid-conversation takes effect immediately.
    active_session = mgr.get_session(session_id)
    project_id = active_session.context.active_project_id if active_session else ""
    project_root = _active_validated_project_root(project_id)

    # Les actions qu'Aegis suspend pendant ce tour (2026-10-08) : annoncées
    # par l'outil, depuis son fil, dans le flux que `_body` lit
    # (`_fusionner`). `annule` libère l'outil qui attend si le tour se ferme.
    import threading

    annonces: asyncio.Queue = asyncio.Queue()
    boucle_du_tour = asyncio.get_running_loop()
    annule = threading.Event()

    def _annoncer(kind: str, charge: dict) -> None:
        boucle_du_tour.call_soon_threadsafe(
            annonces.put_nowait, _Annonce(kind=kind, text="", tool_calls=[charge]))

    async def _tool_executor(name: str, arguments: dict[str, Any]) -> str:
        return await _execute_conversation_tool(
            name, arguments, project_id=project_id, project_root=project_root or "",
            annoncer=_annoncer, annule=annule,
        )

    # Harnais (HOS-141) : quand la session est liee a un projet, l'inference
    # passe par la session d'agent de ce projet — memes outils que les
    # missions, meme continuite, et la compression de l'agent au lieu de
    # l'erreur terminale quand la conversation s'allonge. Sans projet, le
    # chemin direct reste strictement meilleur : il n'y a rien a faire durer.
    #
    # Le choix est journalise dans les deux sens. Un chat qui bascule en
    # silence entre deux moteurs aux capacites differentes est indebogable :
    # la meme question donnerait deux reponses sans que rien n'explique
    # l'ecart.
    # 2026-09-26 (mega-prompt §1-2) : message → TaskTypeResolver (signaux
    # explicites, règles, puis Laya) → routage. Remplace
    # classify_chat_task_type, qui envoyait 27 demandes sur 45 d'un jeu
    # étiqueté vers `conversation` (voir backend/core/task_type_resolver.py).
    # Hors de la boucle : Laya est un appel HTTP synchrone (~150 ms), borné.
    #
    # Chantier Laya (2026-09-27) : résolu *avant* la bifurcation vers le
    # harnais, qui l'ignorait entièrement. Le harnais garde son modèle de
    # session (voir `_modele_du_role_standard` : changer de modèle par tour
    # reconstruirait l'agent), mais le type détecté y est désormais dit —
    # en-têtes et historique — au lieu d'un tour sans aucune trace de
    # classification.
    from backend.core.task_type_resolver import TaskTypeResolution, resolve_task_type
    from backend.integrations.laya import client as _laya

    if payload.get("task_type"):
        resolution = TaskTypeResolution(str(payload["task_type"]), "payload", None,
                                        "type de tâche fourni par l'appelant")
    else:
        resolution = await asyncio.to_thread(resolve_task_type, message, laya=_laya.classer)

    from backend.conversation import harnais as _harnais

    # `disponible` sonde le backend par un `requests.get` **synchrone** sur
    # son propre `/health`. Appele tel quel depuis ce handler, il bloque la
    # boucle d'un uvicorn mono-worker : le serveur ne peut pas repondre a la
    # sonde qu'il emet, et le harnais etait donc **toujours** ecarte sur
    # `ReadTimeout`. Mesure du 2026-09-09 : chemin ACP jamais choisi depuis
    # l'Assistant, alors qu'il fonctionne parfaitement depuis un autre
    # processus. Le backend se demandait s'il etait vivant pendant qu'il
    # servait la requete qui posait la question.
    # Sans projet lié, la session d'agent travaille dans son propre dossier
    # (2026-10-01) : le harnais, défaut choisi par l'opérateur, vaut aussi là.
    if payload.get("audit") and not project_root:
        # Sans cette porte, un projet non validé faisait contrôler l'espace de travail du chat à sa place (2026-12-28).
        mgr.finish_stream(session_id, "")
        return JSONResponse(status_code=409, content={
            "success": False, "error": "Lie d'abord un projet dont le dossier est validé : c'est lui que je contrôle."})
    espace_harnais = project_root or _harnais.espace_sans_projet()
    _par_harnais, _pourquoi = await asyncio.to_thread(
        _harnais.disponible, espace_harnais)
    _par_harnais, _pourquoi = _interrupteur_du_chat(payload, _par_harnais, _pourquoi)
    hors_harnais = ""
    if _par_harnais:
        try:
            decision_h, charges_h = await _decision_du_harnais(
                str(payload.get("agent") or "hermes_prime"), resolution,
                forced_role, model_messages, forced_thinking=forced_thinking,
                forced_reasoning_effort=forced_reasoning_effort,
                forced_reasoning_budget_tokens=forced_reasoning_budget_tokens)
            decision_h, hors_harnais = _harnais_ou_direct(decision_h, model_messages)
            if hors_harnais:
                raise _HorsHarnais(hors_harnais)
            notes_h = [n for n in (note_specialise, note_cloud) if n]
            if notes_h:
                import dataclasses

                decision_h = dataclasses.replace(
                    decision_h, reason=" | ".join([decision_h.reason, *notes_h]))
            id_explication_h = _expliquer_le_routage(
                str(payload.get("agent") or "hermes_prime"), decision_h,
                resolution, forced_role, charges_h, model_messages)
            return await _repondre_par_le_harnais(
                mgr, session_id, message, intent, model_messages,
                project_id=project_id, project_root=espace_harnais,
                forced_role=forced_role, resolution=resolution,
                decision=decision_h, id_explication=id_explication_h,
                cloud=cloud_choisi, plan=bool(payload.get("plan")), style=_styles.pour_ce_message(payload.get("style")),
                audit=bool(payload.get("audit")) and bool(project_id))
        except KeyError as exc:
            # Meme contrat que le chemin direct plus bas : un role choisi
            # manuellement dans le Assistant qui n'existe pas au catalogue
            # doit rendre une erreur, jamais retomber en silence sur le
            # role `standard` du harnais.
            mgr.finish_stream(session_id, "")
            return StreamingResponse(
                iter([json.dumps({"kind": "error", "session_id": session_id,
                                  "error": f"unknown role {forced_role!r}: {exc}"},
                                 ensure_ascii=False) + "\n"]),
                media_type="application/x-ndjson",
            )
        except _HorsHarnais as exc:
            _par_harnais, _pourquoi = False, str(exc)
    if payload.get("plan") or payload.get("audit"):
        # Le chemin direct n'a pas la lecture seule : mieux vaut refuser que promettre.
        mgr.finish_stream(session_id, "")
        quoi = "mode Plan" if payload.get("plan") else "contrôle de sécurité"
        return JSONResponse(status_code=409, content={
            "success": False, "error": f"{quoi} indisponible sans Hermes Agent : {_pourquoi}"})
    logger.info("chat servi en direct (sans harnais) : %s", _pourquoi)
    if cloud_choisi is not None:
        # Le cloud ne passe que par Hermes Agent (décision du 2026-09-29) :
        # sans harnais, pas de cloud — dit, et servi en local.
        note_cloud = (f"cloud indisponible (le harnais Hermes Agent ne sert pas ce tour : "
                      f"{_pourquoi}) : tour servi en local")

    decision = None
    events: AsyncIterator[Any] | None = None
    try:
        from backend.core.agent_registry import get_agent_registry

        agent = get_agent_registry().get(str(payload.get("agent") or "hermes_prime"))
        # Lu *avant* la décision : après, le modèle retenu est peut-être
        # déjà en cours de chargement et fausserait « déjà chargé ».
        charges_avant: list[str] = []
        if forced_role is None:
            try:
                charges_avant = await agent.modeles_charges()
            except Exception:
                logger.debug("modèles chargés illisibles pour l'explication", exc_info=True)
        outils_offerts = _conversation_tools(project_root)
        if (style := _styles.pour_ce_message(payload.get("style"))) and model_messages and isinstance(model_messages[-1].get("content"), str):
            model_messages = [*model_messages[:-1], {**model_messages[-1], "content": model_messages[-1]["content"] + style}]
        decision, events = await agent.respond_events(
            model_messages,
            task_type=resolution.task_type,
            forced_role=forced_role, forced_thinking=forced_thinking,
            forced_reasoning_effort=forced_reasoning_effort,
            forced_reasoning_budget_tokens=forced_reasoning_budget_tokens,
            tools=outils_offerts, tool_executor=_tool_executor,
        )
    except KeyError as exc:
        mgr.finish_stream(session_id, "")
        return StreamingResponse(
            iter([json.dumps({"kind": "error", "session_id": session_id,
                              "error": f"unknown role {forced_role!r}: {exc}"},
                             ensure_ascii=False) + "\n"]),
            media_type="application/x-ndjson",
        )
    except Exception as exc:
        # The model could not even be reached — say so as a real error
        # rather than streaming an empty, successful-looking answer.
        logger.warning("conversation stream could not start", exc_info=True)
        detail = pannes.dire(exc)
        mgr.finish_stream(session_id, "")
        return StreamingResponse(
            iter([json.dumps({"kind": "error", "session_id": session_id,
                              "error": detail}, ensure_ascii=False) + "\n"]),
            media_type="application/x-ndjson",
        )

    notes = [n for n in (note_specialise, hors_harnais, note_cloud) if n]
    if notes and decision is not None:
        # Dit à l'opérateur, pas seulement au journal : sans cette ligne,
        # un tour servi hors du harnais ressemblait à l'interrupteur coupé.
        import dataclasses

        decision = dataclasses.replace(
            decision, reason=" | ".join([decision.reason, *notes]))
    id_explication = _expliquer_le_routage(
        str(payload.get("agent") or "hermes_prime"), decision, resolution,
        forced_role, charges_avant, model_messages)

    # Latences réelles (2026-09-27) : seul l'ancien `/chat` écrivait dans
    # le journal d'audit, et l'Assistant passe par ici — `/logs/latency`
    # répondait donc 0 échantillon quel que soit l'usage. `/chat`, sans
    # appelant, a été retiré le 2026-09-28 ; ses garanties d'audit sont
    # tenues ici (backend/tests/test_conversation_audit.py).
    from backend.core import audit_log
    from backend.core.audit_log import AuditEntry, Timer

    minuteur = Timer()
    erreur_flux: list[str] = []
    mesures_appels: list[dict[str, Any]] = []

    async def _body() -> AsyncIterator[str]:
        collected: list[str] = []
        # §9.3 Lot C item 17 : voir le chemin du harnais ci-dessus.
        masque = MasqueDeTour()

        def _emettre(kind: str, texte: str) -> str:
            # Copie pour les observateurs : un abonné lent perd des
            # trames, il ne ralentit jamais la réponse.
            get_event_hub().publish(CHAT_EVENTS["token"], {
                "session_id": session_id, "agent": "hermes_prime",
                "kind": kind, "text": texte,
            })
            return json.dumps({"kind": kind, "text": texte}, ensure_ascii=False) + "\n"

        trace = _TraceDuTour()
        # Pour `tours.py` seulement : la fenêtre servie et le prompt de ce
        # tour (caractères / 4), seule base honnête du contexte avant que
        # le runtime ait compté le premier appel.
        yield json.dumps({"kind": "_sonde_tour", "fenetre": decision.num_ctx,
                          "estimation_prompt": sum(len(m.get("content") or "")
                                                   for m in model_messages) // 4}) + "\n"
        try:
            async for chunk in minuteur.measure_events(_fusionner(events, annonces)):
                trace.noter(chunk.kind, getattr(chunk, "tool_calls", None), getattr(chunk, "text", "") or "")
                if chunk.kind == "usage":
                    # Les comptes du runtime pour cet appel de modèle. Partait
                    # au client vide (`{"kind": "usage", "text": ""}`) : la
                    # seule mesure réelle du chemin direct était jetée.
                    appel = appel_depuis_usage(getattr(chunk, "data", None))
                    if appel:
                        mesures_appels.append(appel)
                        yield json.dumps({"kind": "usage", "appel": appel},
                                         ensure_ascii=False) + "\n"
                    continue
                if chunk.kind == "content":
                    collected.append(chunk.text)
                for kind, texte in masque.recevoir(chunk.kind, chunk.text):
                    yield _emettre(kind, texte)
                if chunk.kind in MasqueDeTour.FLUX:
                    continue
                payload_out: dict[str, Any] = {"kind": chunk.kind,
                                               "text": redact(chunk.text)}
                # tool_calls/tool_result (real web search) carry structured
                # data no client can reconstruct from `text` alone — the
                # search query, or the result a client would otherwise have
                # no way to show as anything but blank.
                tool_calls = getattr(chunk, "tool_calls", None)
                if tool_calls:
                    # §9.3 Lot C item 17 : la copie affichée seulement.
                    # `base_agent` a déjà rendu le résultat brut au modèle
                    # (`working_messages`) ; `redact` rend une structure
                    # neuve et ne touche pas à celle-là.
                    cle, valeur = _charge_du_morceau(chunk.kind, tool_calls)
                    payload_out[cle] = redact(valeur)
                yield json.dumps(payload_out, ensure_ascii=False) + "\n"
            for kind, texte in masque.vider():
                yield _emettre(kind, texte)
        except Exception as exc:  # mid-stream drop: keep what arrived
            logger.warning("conversation stream interrupted", exc_info=True)
            erreur_flux.append(pannes.dire(exc))
            for kind, texte in masque.vider():
                yield _emettre(kind, texte)
            yield json.dumps({"kind": "error", "error": pannes.dire(exc)},
                             ensure_ascii=False) + "\n"
        finally:
            # Un outil qui attend encore l'opérateur est libéré : le tour
            # qu'il servait n'écoute plus.
            annule.set()
            # Runs on client disconnect too (the user pressing stop), so a
            # partial answer still becomes real history rather than
            # vanishing and desynchronising the next turn.
            answer = "".join(collected)
            trace.verifier_sur_disque(project_root or "")
            # Rôle, type de tâche et moteur aussi : un avis de l'opérateur
            # (item 20) ne vaut que rapporté à ce qui l'a produit.
            position_reponse = mgr.finish_stream(session_id, answer, metadata={
                "model": decision.model, "intent": intent.intent.value,
                "role": decision.role, "task_type": decision.task_type,
                "runtime": "direct", **trace.metadata(),
            })
            # Les anciens tours résumés sur CPU, sans attendre (2026-09-28) :
            # `rafraichir_resume` n'avait aucun appelant, et la conversation
            # perdait ses premiers messages au lieu de les résumer.
            _resume_fond.planifier(mgr, session_id)
            # Faits durables de l'échange, en quarantaine, sur le même
            # service CPU (§9.3 Lot B, item 10).
            _extraction_faits.planifier(mgr, session_id)
            # Un tour sans jeton de contenu n'est pas un succès : mesuré, un
            # tour de 59 s sans un jeton de contenu (tout dans le canal de
            # raisonnement) s'enregistrait « success ».
            resultat = "failed" if erreur_flux else ("empty" if minuteur.fragments_contenu == 0 else "success")
            try:
                with audit_log.open_session() as s_audit:
                    audit_log.record(s_audit, AuditEntry(
                        agent=str(payload.get("agent") or "hermes_prime"), request=_ephemere.DEMANDE_TUE if _ephemere.est_ephemere(session_id) else message[:500],
                        session_id=session_id, result=resultat,
                        error=erreur_flux[0] if erreur_flux else None,
                        routing_decision={
                            "task_type": decision.task_type, "model_selected": decision.model,
                            "role": decision.role, "tier": decision.tier, "reason": decision.reason,
                            "switch_cost_s": decision.switch_cost_s, "decision_id": id_explication,
                        },
                        duration_ms=minuteur.duration_ms, first_token_ms=minuteur.first_token_ms,
                        first_thinking_ms=minuteur.first_thinking_ms,
                        # Les comptes du runtime (`usage` de chaque appel),
                        # jamais des fragments de flux (2026-10-14).
                        tokens_used=sortie_mesuree(mesures_appels),
                        tokens_per_second=debit_generation_mesure(mesures_appels),
                    ))
            except Exception:
                logger.warning("journal d'audit du tour non écrit", exc_info=True)
        # Context-window usage (HOS-075): an honest estimate (~4 chars/token,
        # the same approximation RealTaskExecutor already uses when a
        # runtime doesn't report real counts — see _estimate_tokens in
        # backend/execution/task_executor.py) over what was actually sent —
        # the prompt this turn plus the answer just generated — against the
        # role's real, benchmarked num_ctx (HOS-065C). Not a token-exact
        # count: Ollama's own tokenizer isn't exposed without a real call
        # per message, and an honest estimate beats a silent omission.
        prompt_chars = sum(len(m.get("content", "")) for m in model_messages)
        used_tokens = max(1, (prompt_chars + len(answer)) // 4)
        yield json.dumps({
            "kind": "done", "session_id": session_id,
            "intent": {"type": intent.intent.value, "confidence": intent.confidence,
                       "domain": intent.domain},
            "context": {"used_tokens_estimate": used_tokens, "window": decision.num_ctx},
            "resume": _resume_fond.etat(mgr, session_id),
            "message_index": position_reponse,
            "inspection": _inspection_directe(model_messages, outils_offerts, project_id),
            "fichiers": trace.fichiers,
        }, ensure_ascii=False) + "\n"

    return StreamingResponse(
        _body(),
        media_type="application/x-ndjson",
        headers={
            "X-Hermes-Session": session_id,
            "X-Hermes-Model": decision.model,
            "X-Hermes-Tier": decision.tier,
            "X-Hermes-Role": decision.role,
            "X-Hermes-Reason": quote(_raison_fr(decision.reason)),
            "X-Hermes-Thinking": "true" if decision.thinking else "false",
            "X-Hermes-Intent": intent.intent.value,
            # Pourquoi ce type de tâche (2026-09-26) : la source et
            # l'explication lisible, pour que l'opérateur voie *pourquoi* ce
            # modèle a été choisi. En-têtes latin-1 : l'explication part
            # encodée en pourcentage, décodée par le client.
            "X-Hermes-Task-Type": decision.task_type,
            "X-Hermes-Task-Source": resolution.source,
            "X-Hermes-Task-Explanation": quote(resolution.explanation),
            "X-Hermes-Decision-Id": id_explication,
            # Volet frontend (2026-09-26) : ce que la décision a *réellement*
            # retenu, pas ce que le payload demandait — `decision` porte déjà
            # l'override de `forced_reasoning_effort`/`forced_reasoning_
            # budget_tokens` (ModelRouter.decision_for_role), donc c'est
            # l'état après arbitrage, jamais un echo du corps de la requête.
            "X-Hermes-Reasoning-Effort": decision.reasoning_effort or "",
            "X-Hermes-Reasoning-Budget": (
                str(decision.reasoning_budget_tokens)
                if decision.reasoning_budget_tokens is not None else ""
            ),
            # Proxies that buffer would defeat the point of streaming.
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/avis/statistiques")
async def statistiques_des_avis() -> dict[str, Any]:
    """Les avis de l'opérateur, par modèle, moteur et type de tâche
    (§9.3 Lot D, item 20). Déclarée avant `/{session_id}`, qu'elle
    serait sinon."""
    from . import avis as _avis

    with _avis.ouvrir() as s:
        return {"groupes": _avis.agreger(s)}


@router.get("/{session_id}/avis")
async def avis_de_la_conversation(session_id: str) -> dict[str, Any]:
    from . import avis as _avis

    with _avis.ouvrir() as s:
        return {"session_id": session_id,
                "avis": {str(k): v for k, v in _avis.lire(s, session_id).items()}}


@router.post("/{session_id}/avis")
async def donner_un_avis(session_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    """Pouce haut (`note: 1`) ou bas (`-1`) sur une réponse, désignée par
    sa position (`message_index`, rendue par `done`). La réponse est
    relue dans la conversation : un client ne peut pas noter ce que Hermes
    n'a pas dit, ni attribuer l'avis à un autre modèle."""
    from fastapi import HTTPException

    from . import avis as _avis

    session = _get_manager().get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail=f"session {session_id!r} inconnue")
    try:
        index = int(payload.get("message_index"))
        note = int(payload.get("note"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="message_index et note sont requis") from exc
    message = session.messages[index] if 0 <= index < len(session.messages) else None
    try:
        with _avis.ouvrir() as s:
            a = _avis.enregistrer(s, session_id=session_id, message_index=index, note=note,
                                  commentaire=str(payload.get("commentaire") or ""),
                                  message=message)
            return {"id": a.id, "note": a.note, "modele": a.modele,
                    "moteur": a.moteur, "type_tache": a.type_tache}
    except _avis.AvisRefuse as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/sessions")
async def list_sessions(limit: int = Query(20, ge=1, le=500), q: str = Query("", max_length=200),
                        archivees: str = Query("non", pattern="^(non|oui|toutes)$"),
                        projet: str = Query("", max_length=64)) -> dict[str, Any]:
    return await asyncio.to_thread(
        handle_list_sessions, limit, recherche=q,
        archivees={"non": False, "oui": True, "toutes": None}[archivees],
        project_id=projet or None)


@router.patch("/{session_id}")
async def annoter_session(session_id: str, payload: dict = Body(...)) -> Any:
    """Renommer (`titre`, `null` rend le titre dérivé), archiver, épingler.
    Le titre choisi est rangé à part du titre dérivé, que chaque tour
    recalcule : il survit aux tours et aux redémarrages."""
    champs: dict[str, Any] = {}
    if "titre" in payload:
        if payload["titre"] is not None and not isinstance(payload["titre"], str):
            return JSONResponse(status_code=422, content={"success": False, "error": "titre : texte ou null"})
        champs["titre"] = payload["titre"]
    for cle, nom in (("archive", "archive"), ("epingle", "epingle")):
        if cle in payload:
            if not isinstance(payload[cle], bool):
                return JSONResponse(status_code=422, content={"success": False, "error": f"{cle} : booléen"})
            champs[nom] = payload[cle]
    if not champs:
        return JSONResponse(status_code=422, content={"success": False, "error": "rien à modifier"})
    ligne = await asyncio.to_thread(_get_manager().annoter_session, session_id, **champs)
    if ligne is None:
        return JSONResponse(status_code=404, content={"success": False, "error": "conversation inconnue"})
    return {"success": True, "session": ligne}


def messages_exportes(session: Any) -> list[dict[str, Any]]:
    return [{"role": getattr(m.role, "value", str(m.role)), "content": m.content,
             "timestamp": m.timestamp,
             **({"provenance": {k: v for k, v in (m.metadata or {}).items()
                                if k in ("model", "runtime", "role", "task_type", "interrompu")}}
                if m.metadata else {})}
            for m in session.messages]


@router.get("/{session_id}/export")
async def exporter_session(session_id: str, format: str = Query("md", pattern="^(md|json)$")):
    """La conversation telle qu'elle est enregistrée — messages, rôles,
    horodatages, provenance. Rien n'est régénéré ni résumé."""
    from fastapi.responses import Response

    session = _get_manager().get_session(session_id)
    if session is None:
        return JSONResponse(status_code=404, content={"success": False, "error": "conversation inconnue"})
    lignes = await asyncio.to_thread(_get_manager().list_sessions, 1, ids=[session_id], archivees=None)
    titre = (lignes[0]["title"] if lignes else "") or "Conversation"
    messages = messages_exportes(session)
    nom = re.sub(r"[^\w.-]+", "_", titre)[:60] or "conversation"
    if format == "json":
        corps = json.dumps({"session_id": session_id, "titre": titre, "cree_le": session.created_at,
                            "messages": messages}, ensure_ascii=False, indent=2)
        return Response(corps, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{nom}.json"'})
    return Response(en_markdown(session_id, titre, messages), media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nom}.md"'})


def en_markdown(session_id: str, titre: str, messages: list[dict[str, Any]]) -> str:
    parties = [f"# {titre}", "", f"_Conversation {session_id} — exportée de Hermes OS._", ""]
    for m in messages:
        qui = {"user": "Vous", "hermes": "Hermes"}.get(m["role"], m["role"])
        meta = m.get("provenance") or {}
        suffixe = f" · {meta['model']}" if meta.get("model") else ""
        if meta.get("interrompu"):
            suffixe += " · interrompue"
        parties += [f"## {qui} — {m['timestamp']}{suffixe}", "", m["content"], ""]
    return "\n".join(parties)


@router.get("/{session_id}")
async def get_history(
    session_id: str, limit: int = Query(50, ge=1, le=500)
) -> dict[str, Any]:
    return handle_get_history(session_id, limit)


def _fichier_omarchy(chemin: str) -> dict[str, Any] | None:
    """Un fichier de configuration Omarchy produit par le tour, relu par
    Aegis (`omarchy_read`, la seule catégorie qui reçoit ces racines) ;
    `None` si le chemin n'est pas sous une racine Omarchy."""
    from pathlib import Path

    from backend.integrations.omarchy.environment import omarchy_user_config_roots
    from backend.integrations.omarchy.integration import get_runtime_service
    from backend.security.aegis_engine import ActionRequest, Verdict

    cible = Path(os.path.expanduser(chemin))
    if not cible.is_absolute():
        return None
    cible = cible.resolve()
    if not any(cible == r or r in cible.parents for r in
               (Path(x).resolve() for x in omarchy_user_config_roots())):
        return None
    service = get_runtime_service()
    if service is None:
        return {"success": False, "error": "intégration Omarchy indisponible"}
    decision = service.command_executor.aegis.evaluate(ActionRequest(
        action_type="omarchy_read", description=f"Read Omarchy file {cible}",
        target_path=str(cible), requesting_agent="omarchy"))
    if decision.verdict is not Verdict.ALLOW:
        return {"success": False, "error": decision.reason}
    try:
        contenu = cible.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {"success": False, "error": pannes.dire(exc)}
    limite = 200_000
    return {"success": True, "chemin": str(cible), "taille": len(contenu),
            "tronque": len(contenu) > limite, "contenu": redact(contenu[:limite])}


@router.get("/{session_id}/fichier")
async def fichier_produit(session_id: str, chemin: str = Query(..., min_length=1)) -> dict[str, Any]:
    """Un fichier qu'un tour a produit, relu sur le disque (2026-10-08).

    Seulement dans le projet lié à **cette** conversation, et par
    `file_tools.read_file`, donc par Aegis — exactement comme l'outil de
    lecture de l'agent. Pas un stockage d'artefacts : le fichier est lu là
    où il est, tel qu'il est maintenant. Un chemin `/workspace/…` (le
    conteneur de l'agent) désigne la racine du projet.
    """
    from backend.projects.store import authorized_root
    from backend.tools import file_tools
    from backend.tools.workspace_chat_tools import _aegis, hors_du_workspace, resolve_in_project

    omarchy = await asyncio.to_thread(_fichier_omarchy, chemin.strip())
    if omarchy is not None:
        return omarchy
    session = _get_manager().get_session(session_id)
    projet = session.context.active_project_id if session else ""
    racine = authorized_root(projet) if projet else None
    if not racine:
        return {"success": False, "error": "aucun projet autorisé lié à cette conversation"}
    brut = chemin.strip()
    if brut == "/workspace" or brut.startswith("/workspace/"):
        brut = brut[len("/workspace"):].lstrip("/") or "."
    resolu = resolve_in_project(racine, brut)
    egare = hors_du_workspace(racine, brut, resolu)
    if egare:
        return {"success": False, "error": egare}
    try:
        contenu = await asyncio.to_thread(file_tools.read_file, _aegis(), resolu, project_id=projet)
    except (PermissionError, FileNotFoundError, IsADirectoryError, UnicodeDecodeError) as exc:
        return {"success": False, "error": pannes.dire(exc)}
    limite = 200_000
    return {"success": True, "chemin": resolu, "taille": len(contenu),
            "tronque": len(contenu) > limite, "contenu": redact(contenu[:limite])}


@router.post("/{session_id}/images")
async def joindre_images(session_id: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Des images jointes à un message du chat (2026-10-08).

    Le chat refusait toute image (« seuls le texte et le code sont
    acceptés ») alors que les missions les prennent depuis le 2026-10-07 :
    même module, `runs/pieces_jointes.py`. L'image est **déposée** sous
    `assets/images/` du projet lié — sinon dans le dossier de la session
    d'agent de l'Assistant —, **décrite** par Hermes Eyes sous bail, et la
    route rend l'annexe que le client place devant le message. Le modèle
    qui répond ne voit pas l'image : la description en tient lieu, et une
    description manquée est dite comme telle, jamais inventée.
    """
    from pydantic import ValidationError

    from backend.conversation import harnais as _harnais
    from backend.projects.store import authorized_root
    from backend.runs import pieces_jointes as _pj

    session = _get_manager().get_session(session_id)
    if session is None:
        return {"success": False, "error": "conversation inconnue"}
    try:
        images = [_pj.ImageJointe(**i) for i in (corps.get("images") or [])]
    except (TypeError, ValidationError) as exc:
        return {"success": False, "error": f"images illisibles : {exc}"}
    if not images:
        return {"success": False, "error": "aucune image"}
    projet = session.context.active_project_id or ""
    racine = (authorized_root(projet) if projet else None) or _harnais.espace_sans_projet()
    try:
        deposees = await asyncio.to_thread(_pj.deposer, images, racine)
    except _pj.PieceRefusee as exc:
        return {"success": False, "error": str(exc)}
    await _pj.decrire(deposees, str(corps.get("message") or "")[:1500],
                      prompt=_pj.PROMPT_DESCRIPTION_CHAT)
    lignes = ["[Images jointes par l'opérateur. Tu ne les vois pas : la "
              "description de Hermes Eyes en tient lieu. Ne les ouvre pas, ne "
              "les convertis pas (base64, hexdump) — ce binaire remplirait ta "
              "fenêtre sans rien t'apprendre.]"]
    for d in deposees:
        lignes.append(f"- `{d.chemin_relatif}` ({d.format}, {d.largeur}×{d.hauteur} px) — "
                      + (f"description ({d.modele}) : {d.description}" if d.description
                         else f"pas de description : {d.raison or 'non obtenue'}"))
    return {"success": True, "projet": projet or None,
            "images": [d.to_dict() for d in deposees],
            "annexe": "\n".join(lignes) + "\n[Fin des images]\n\n"}


@router.post("/{session_id}/documents")
async def joindre_document(session_id: str, corps: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """Le texte d'un PDF ou d'un document Word, pour le message en cours (voir `documents_joints`)."""
    from backend.conversation import documents_joints, harnais as _harnais
    from backend.projects.store import authorized_root
    from backend.runs.pieces_jointes import PieceRefusee

    session = _get_manager().get_session(session_id)
    if session is None:
        return {"success": False, "error": "conversation inconnue"}
    projet = session.context.active_project_id or ""
    racine = (authorized_root(projet) if projet else None) or _harnais.espace_sans_projet()
    try:
        return {"success": True, **await documents_joints.lire(
            str(corps.get("nom") or ""), str(corps.get("donnees_b64") or ""), racine)}
    except PieceRefusee as exc:
        return {"success": False, "error": str(exc)}


@router.get("/{session_id}/bilan")
async def bilan_de_l_atelier(session_id: str) -> dict[str, Any]:
    """Ce que l'agent peut réellement faire dans le projet de cette conversation."""
    from backend.conversation import bilan_atelier

    session = _get_manager().get_session(session_id)
    project_id = (session.context.active_project_id or "") if session else ""
    racine = _active_validated_project_root(project_id) if project_id else ""
    if not racine:
        return {"mode": "", "lignes": [], "pret": False}
    return await asyncio.to_thread(bilan_atelier.bilan, racine, _mode_terminal_du_projet(project_id))


def _racine_de_la_conversation(session_id: str) -> tuple[Any, str, str]:
    mgr = _get_manager()
    session = mgr.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="conversation inconnue")
    project_id = session.context.active_project_id or ""
    racine = _active_validated_project_root(project_id) if project_id else ""
    if not racine:
        raise HTTPException(status_code=409, detail="aucun projet lié à cette conversation")
    return session, project_id, racine


@router.get("/{session_id}/mentions")
def mentions_de_fichiers(session_id: str, q: str = "") -> dict[str, Any]:
    """Les fichiers que `@` propose dans le chat (`backend/conversation/mentions.py`)."""
    from backend.conversation import mentions as _mentions

    session = _get_manager().get_session(session_id)
    projet = session.context.active_project_id if session is not None else ""
    objets = _mentions.objets(q)
    return {"fichiers": [*objets, *_mentions.chercher(q, _active_validated_project_root(projet or "") or "", limite=12 - len(objets))]}


@router.post("/{session_id}/points-de-retour/{point}/revenir")
async def revenir_a_un_point(session_id: str, point: str) -> dict[str, Any]:
    """Annule ce qu'un tour a fait aux fichiers. Seulement un point de cette conversation,
    jamais pendant un tour : l'agent écrirait sur un dossier qui change sous lui."""
    from backend.conversation import tours as _tours

    session, _, racine = _racine_de_la_conversation(session_id)
    if _tours.registre().actif(session_id) is not None:
        raise HTTPException(status_code=409, detail="un tour est en cours")
    if not any(((m.metadata or {}).get("livraison") or {}).get("point") == point for m in session.messages):
        raise HTTPException(status_code=404, detail="point inconnu de cette conversation")
    try:
        return await asyncio.to_thread(_points_de_retour.revenir, racine, point)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{session_id}/brancher")
async def brancher_conversation(session_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    """Une nouvelle conversation qui reprend les `garder` premiers messages. L'originale ne
    change pas : c'est aussi ce qui sert à modifier un message, sans rien effacer."""
    try:
        garder = int(payload.get("garder"))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="garder : un nombre de messages") from exc
    mgr = _get_manager()
    try:
        branche = mgr.brancher(session_id, garder)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if branche is None:
        raise HTTPException(status_code=404, detail="conversation inconnue")
    return {"session_id": branche.session_id, "messages": len(branche.messages)}


@router.post("/{session_id}/verifier")
async def verifier_la_livraison(session_id: str) -> dict[str, Any]:
    """Compile ou teste ce que le projet permet, par la liste blanche de `verification`.
    Sous Aegis comme tout `verification_run`, sur la machine, jamais dans le conteneur."""
    from backend.core.agent_registry import get_agent_registry
    from backend.tools import verification

    _, project_id, racine = _racine_de_la_conversation(session_id)
    runner = _runner_du_projet(racine)
    if not runner:
        return {"ran": False, "reason": "aucune vérification connue pour ce projet"}
    r = await asyncio.to_thread(verification.run, get_agent_registry().get("aegis"), racine, runner,
                                project_id=project_id)
    return {"ran": r.ran, "runner": r.runner, "passed": r.passed, "exit_code": r.exit_code,
            "verdict": r.verdict, "reason": r.reason, "duree_s": r.duration_seconds,
            "sortie": (r.output or "")[-2000:]}


def _runner_du_projet(racine: str) -> str:
    dossier = Path(racine)
    if (dossier / "package.json").is_file():
        try:
            scripts = json.loads((dossier / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
        except (OSError, ValueError):
            scripts = {}
        return "npm_build" if "build" in scripts else "npm_test" if "test" in scripts else ""
    if any((dossier / n).exists() for n in ("pyproject.toml", "pytest.ini", "tests")):
        return "pytest"
    return ""


@router.get("/{session_id}/context")
async def get_context(session_id: str) -> dict[str, Any]:
    return handle_get_context(session_id)


@router.get("/{session_id}/commands")
async def get_commands(session_id: str) -> dict[str, Any]:
    """Les slash commands (`/help`, `/model`, `/compress`, ...) que la
    session d'agent de ce projet a annoncées — HOS-138 bis. `[]` tant
    qu'aucun tour n'a ouvert de session ACP, ou si aucun projet n'est lié
    (le chemin direct n'a pas de session d'agent, donc pas de commandes) ;
    ce n'est jamais une erreur, le menu se masque simplement.
    """
    mgr = _get_manager()
    session = mgr.get_session(session_id)
    if session is None:
        return {"success": False, "error": f"Session {session_id} not found"}
    project_id = session.context.active_project_id
    from backend.conversation import harnais as _harnais

    return {"success": True,
            "commands": _harnais.commandes_de(project_id, session_id)}


@router.post("/actions/proposer")
async def conversation_proposer_action(payload: dict = Body(...)) -> dict:
    """Une commande système reconnue par règles, offerte à la confirmation
    (chantier Laya). N'exécute rien — voir actions_proposees.py."""
    from backend.conversation.actions_proposees import registre as _registre

    proposition = await asyncio.to_thread(
        _registre().proposer, str(payload.get("message") or ""))
    return {"proposition": proposition.as_dict() if proposition else None}


@router.post("/actions/{proposition_id}/confirmer")
async def conversation_confirmer_action(proposition_id: str) -> dict:
    """Exécute une proposition confirmée par l'opérateur — par le chemin
    Omarchy gardé par Aegis, qui reste seul à autoriser."""
    from backend.conversation.actions_proposees import registre as _registre

    return await asyncio.to_thread(_registre().confirmer, proposition_id)


@router.post("/detection-mission")
async def detection_mission(payload: dict = Body(...)) -> dict[str, Any]:
    """Avant l'envoi : la demande mérite-t-elle une mission ? Un avis
    gradué (`mission`, `ambigu`, `chat`), jamais un aiguillage — et jamais
    un blocage : Decide en panne, l'heuristique répond seule."""
    from backend.conversation.detection_mission import detecter

    texte = str(payload.get("message") or "")[:20000]
    return {"success": True, **(await asyncio.to_thread(detecter, texte))}


@router.post("/prechauffage")
async def conversation_prechauffage(request: Request, payload: dict = Body(...)) -> dict:
    """Pré-charge le modèle du rôle probable pendant la frappe (chantier
    Laya). Ne choisit aucun outil ; refuse dès qu'un run tient des
    ressources — voir backend/conversation/prechauffage.py."""
    from backend.conversation.prechauffage import prechauffer
    from backend.core.agent_registry import get_agent_registry

    try:
        resource_manager = request.app.state.container.get("resource_manager")
    except Exception:
        resource_manager = None
    if resource_manager is None:
        # Sans mesure, on refuse (A-15) : ne jamais basculer à l'aveugle.
        return {"action": "refuse", "raison": "gestionnaire de ressources absent"}
    agent = get_agent_registry().get(str(payload.get("agent") or "hermes_prime"))
    resultat = await prechauffer(str(payload.get("message") or ""), agent=agent,
                                 resource_manager=resource_manager)
    return resultat.as_dict()


@router.post("/{session_id}/preparer")
async def preparer_la_conversation(session_id: str, request: Request,
                                   payload: dict = Body(default_factory=dict)) -> dict[str, Any]:
    """Ouvre l'agent de cette conversation, et avec `modele: true` (première lettre écrite) charge le modèle qui
    répondrait et ses consignes. Rien n'attend ici : l'écran n'a pas à savoir si l'avance a abouti."""
    from backend.conversation import harnais as _harnais
    from backend.core.task_type_resolver import TaskTypeResolution

    session = _get_manager().get_session(session_id)
    if session is None:
        return {"agent": "conversation inconnue", "modele": ""}
    project_id = session.context.active_project_id or ""
    espace = _active_validated_project_root(project_id) or _harnais.espace_sans_projet()
    par_harnais, pourquoi = await asyncio.to_thread(_harnais.disponible, espace)
    if not par_harnais:
        return {"agent": pourquoi, "modele": ""}
    etat = {"agent": await _preparation.ouvrir_l_agent(_harnais.cle_de(project_id, session_id), espace), "modele": ""}
    if payload.get("modele") is not True:
        return etat
    try:
        resource_manager = request.app.state.container.get("resource_manager")
    except Exception:  # noqa: BLE001
        resource_manager = None
    try:
        decision, _ = await _decision_du_harnais(
            str(payload.get("agent") or "hermes_prime"),
            TaskTypeResolution("conversation", "ouverture", None, "conversation affichée"),
            str(payload.get("role") or "") or None, [])
    except Exception as exc:  # noqa: BLE001 - une avance n'échoue pas à voix haute
        return {**etat, "modele": f"modèle indéterminé : {exc}"}
    return {**etat, "modele": await _preparation.charger_le_modele(decision, resource_manager=resource_manager)}


@router.post("/{session_id}/approve")
async def approve(session_id: str) -> dict[str, Any]:
    return handle_approve(session_id)


@router.post("/{session_id}/orienter")
async def orienter(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return await handle_orienter(session_id, str(payload.get("texte") or "")[:8000])


@router.post("/{session_id}/questions/{question_id}")
async def repondre_a_une_question(session_id: str, question_id: str, payload: dict[str, Any]) -> Any:
    """La réponse à une question que l'agent pose : un choix, plusieurs, ou les mots de l'opérateur ; vide, il la passe."""
    from backend.conversation import questions
    from backend.conversation import tours as _tours

    tour = _tours.registre().actif(session_id)
    if tour is None or not tour.a_pose(question_id) or not questions.repondre(question_id, payload.get("reponse")):
        return JSONResponse(status_code=409, content={"success": False, "error": "cette question n'attend plus de réponse"})
    return {"success": True}


@router.post("/{session_id}/cancel")
async def cancel(session_id: str) -> dict[str, Any]:
    return await handle_cancel(session_id)


@router.get("/{session_id}/tours")
async def tours_de_la_session(session_id: str) -> dict[str, Any]:
    """Les tours d'une conversation, leur statut et leurs métriques
    finales — l'inspecteur les relit après un rechargement."""
    from backend.conversation import tours as _tours

    tours = await asyncio.to_thread(_tours.registre().de_la_session, session_id)
    actif = _tours.registre().actif(session_id)
    return {"success": True, "tours": tours, "actif": actif.resume() if actif else None}


@router.get("/{session_id}/tours/{tour_id}/flux")
async def flux_du_tour(session_id: str, tour_id: str, depuis: int = 0):
    """Se rattacher à un tour : les événements après `depuis`, puis la
    suite en direct s'il génère encore. Le tour doit appartenir à cette
    conversation — un identifiant de tour seul ne donne accès à rien."""
    from backend.conversation import tours as _tours

    reg = _tours.registre()
    vif = reg.tour(tour_id)
    if vif is not None:
        if vif.session_id != session_id:
            return JSONResponse(status_code=404, content={"success": False, "error": "tour inconnu"})
        return StreamingResponse(_ndjson(vif.abonner(max(0, depuis))),
                                 media_type="application/x-ndjson",
                                 headers={"X-Hermes-Tour": tour_id, "Cache-Control": "no-cache, no-transform",
                                          "X-Accel-Buffering": "no"})
    resume = await asyncio.to_thread(reg.lire, tour_id)
    if resume is None or resume["session_id"] != session_id:
        return JSONResponse(status_code=404, content={"success": False, "error": "tour inconnu"})
    evenements = await asyncio.to_thread(reg.rejouer_base, tour_id, max(0, depuis))

    async def _base() -> AsyncIterator[dict[str, Any]]:
        for e in evenements:
            yield e

    return StreamingResponse(_ndjson(_base()), media_type="application/x-ndjson",
                             headers={"X-Hermes-Tour": tour_id})


@router.post("/{session_id}/tours/{tour_id}/annuler")
async def annuler_le_tour(session_id: str, tour_id: str) -> dict[str, Any]:
    """Annulation explicite et idempotente : un tour déjà fini rend son
    statut sans rien toucher. Une déconnexion n'annule jamais."""
    from backend.conversation import tours as _tours

    reg = _tours.registre()
    vif = reg.tour(tour_id)
    resume = vif.resume() if vif is not None else await asyncio.to_thread(reg.lire, tour_id)
    if resume is None or resume["session_id"] != session_id:
        return JSONResponse(status_code=404, content={"success": False, "error": "tour inconnu"})
    if resume["statut"] != "en_cours":
        return {"success": True, "tour_id": tour_id, "statut_tour": resume["statut"], "deja_fini": True}
    return {**(await handle_cancel(session_id)), "deja_fini": False}


@router.delete("/{session_id}")
async def delete_session(session_id: str) -> Any:
    if _ephemere.est_ephemere(session_id):
        from backend.conversation import tours as _tours

        # Quitter une éphémère pendant une réponse doit l'effacer aussi : le tour s'arrête d'abord.
        if _tours.registre().actif(session_id) is not None:
            await handle_cancel(session_id)
    r = handle_delete_session(session_id)
    return r if r["success"] else JSONResponse(status_code=409, content=r)


def get_routes() -> dict[str, Any]:
    """Return route map for framework integration."""
    return {
        "POST /conversation/start": handle_start_session,
        "POST /conversation/message": handle_send_message,
        "GET /conversation/{id}": handle_get_history,
        "POST /conversation/{id}/approve": handle_approve,
        "POST /conversation/{id}/cancel": handle_cancel,
        "GET /conversation/{id}/context": handle_get_context,
        "GET /conversation/sessions": handle_list_sessions,
        "DELETE /conversation/{id}": handle_delete_session,
    }
