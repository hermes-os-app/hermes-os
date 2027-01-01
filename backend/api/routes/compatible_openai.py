"""Une surface compatible OpenAI pour la conversation simple (§9.3 Lot E, item 29).

    base_url = http://127.0.0.1:8000/api/v1/openai
    api_key  = le jeton d'API de Hermes OS (item 11)

Pour qu'un client qui parle déjà OpenAI — un éditeur, un script, un outil
en ligne de commande — converse avec les modèles locaux **tels que Hermes
OS les route**, sans réimplémenter le routage : même résolution du type de
tâche (règles puis Laya), même décision du routeur, même bail (§9.1), même
réglage de raisonnement, même masquage des secrets que l'Assistant. Cette
route n'a pas de chemin à elle : elle appelle `hermes_prime.respond_events`,
le chemin direct du chat.

**Jamais pour les missions.** Une requête qui porte des outils
(`tools`, `functions`, `tool_choice`) est refusée : une boucle d'outils
menée par un client externe serait une seconde boucle agentique hors de
Hermes Agent, sans workspace confié, sans Aegis, sans vérification sur le
disque — exactement ce que `test_hermes_agent_is_the_brain.py` interdit.
Les missions passent par `/missions`.

Le champ `model` choisit un **rôle** (`standard`, `code`…) ou laisse le
routeur décider (`auto`, ou absent) ; la réponse dit le modèle réellement
servi. Rien ne part au cloud qui ne serait déjà parti par l'Assistant.
"""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse, StreamingResponse

router = APIRouter(prefix="/openai", tags=["openai-compatible"])

CHAMPS_D_OUTILS = ("tools", "functions", "tool_choice", "function_call")
AUTO = "auto"


def _erreur(message: str, code: int, type_: str = "invalid_request_error") -> JSONResponse:
    return JSONResponse({"error": {"message": message, "type": type_, "code": code}},
                        status_code=code)


def _roles() -> list[str]:
    from backend.core.config import load_models_config

    return sorted((load_models_config().get("roles") or {}).keys())


def _texte(contenu: Any) -> str:
    """Le texte d'un message, contenu simple ou en parties."""
    if isinstance(contenu, str):
        return contenu
    if isinstance(contenu, list):
        return "".join(str(p.get("text") or "") for p in contenu
                       if isinstance(p, dict) and p.get("type") == "text")
    return ""


@router.get("/models", summary="Rôles routables, au format OpenAI")
async def modeles() -> dict:
    """`auto` (le routeur décide) puis chaque rôle du catalogue."""
    maintenant = int(time.time())
    return {"object": "list", "data": [
        {"id": nom, "object": "model", "created": maintenant, "owned_by": "hermes-os"}
        for nom in (AUTO, *_roles())]}


@router.post("/chat/completions", summary="Conversation simple, routée comme l'Assistant")
async def completions(corps: dict = Body(...)):
    outils = [c for c in CHAMPS_D_OUTILS if corps.get(c)]
    if outils:
        return _erreur(
            f"{', '.join(outils)} refusé(s) : cette route sert la conversation simple. "
            "Une boucle d'outils menée hors de Hermes Agent serait une seconde boucle "
            "agentique ; les missions passent par /missions.", 400)
    messages = [{"role": str(m.get("role") or "user"), "content": _texte(m.get("content"))}
                for m in (corps.get("messages") or []) if isinstance(m, dict)]
    if not messages or not any(m["role"] == "user" and m["content"] for m in messages):
        return _erreur("messages sans message utilisateur", 400)
    demande = str(corps.get("model") or AUTO)
    if demande != AUTO and demande not in _roles():
        return _erreur(f"modèle inconnu : {demande!r} — `auto` ou un rôle de "
                       "GET /openai/models", 404, "not_found_error")

    import asyncio

    from backend.core.agent_registry import get_agent_registry
    from backend.core.task_type_resolver import resolve_task_type
    from backend.integrations.laya import client as laya

    dernier = next(m["content"] for m in reversed(messages) if m["role"] == "user")
    resolution = await asyncio.to_thread(resolve_task_type, dernier, laya=laya.classer)
    agent = get_agent_registry().get("hermes_prime")
    try:
        decision, flux = await agent.respond_events(
            messages, task_type=resolution.task_type,
            forced_role=None if demande == AUTO else demande)
    except KeyError as exc:
        return _erreur(f"rôle indisponible : {exc}", 404, "not_found_error")

    ident = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    cree = int(time.time())
    entetes = {"X-Hermes-Role": str(decision.role), "X-Hermes-Task-Type": resolution.task_type,
               "X-Hermes-Routing-Source": str(resolution.source)}

    if corps.get("stream"):
        return StreamingResponse(_sse(flux, ident, cree, decision.model),
                                 media_type="text/event-stream", headers=entetes)

    from backend.security.masque_flux import MasqueDeTour

    masque = MasqueDeTour()
    texte, pensee, usage = [], [], {}
    async for morceau in flux:
        if morceau.kind == "usage":
            usage = _usage(getattr(morceau, "data", None))
            continue
        for genre, fragment in masque.recevoir(morceau.kind, morceau.text):
            (texte if genre == "content" else pensee).append(fragment)
    for genre, fragment in masque.vider():
        (texte if genre == "content" else pensee).append(fragment)
    message: dict[str, Any] = {"role": "assistant", "content": "".join(texte)}
    if pensee:
        message["reasoning_content"] = "".join(pensee)
    return JSONResponse({"id": ident, "object": "chat.completion", "created": cree,
                         "model": decision.model,
                         "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                         "usage": usage}, headers=entetes)


def _usage(brut: Any) -> dict:
    """Les compteurs du moteur, ramenés aux noms OpenAI quand ils y sont."""
    if not isinstance(brut, dict):
        return {}
    entree = brut.get("prompt_tokens", brut.get("prompt_eval_count"))
    sortie = brut.get("completion_tokens", brut.get("eval_count"))
    if entree is None and sortie is None:
        return {}
    return {"prompt_tokens": entree or 0, "completion_tokens": sortie or 0,
            "total_tokens": (entree or 0) + (sortie or 0)}


async def _sse(flux: AsyncIterator[Any], ident: str, cree: int, modele: str) -> AsyncIterator[str]:
    from backend.security.masque_flux import MasqueDeTour

    masque = MasqueDeTour()

    def trame(delta: dict, fin: Any = None) -> str:
        return "data: " + json.dumps({
            "id": ident, "object": "chat.completion.chunk", "created": cree, "model": modele,
            "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]},
            ensure_ascii=False) + "\n\n"

    def delta(genre: str, fragment: str) -> dict:
        return {"content": fragment} if genre == "content" else {"reasoning_content": fragment}

    yield trame({"role": "assistant"})
    async for morceau in flux:
        for genre, fragment in masque.recevoir(morceau.kind, morceau.text):
            if fragment:
                yield trame(delta(genre, fragment))
    for genre, fragment in masque.vider():
        if fragment:
            yield trame(delta(genre, fragment))
    yield trame({}, "stop")
    yield "data: [DONE]\n\n"
