"""Une question à un modèle local, une réponse, sans outil ni historique.

Pour ce qui n'est ni une conversation ni une mission : réécrire une consigne du Studio, proposer un menu. Le client prend
son bail (`LlamaCppClient._sous_bail`) : une carte occupée rend un refus, jamais l'éviction de ce qui tourne."""
from __future__ import annotations

from typing import Any, Optional


def demander(modele: str, num_ctx: Optional[int], messages: list[dict[str, Any]], delai: float, schema: Optional[dict[str, Any]] = None) -> str:
    import asyncio

    from backend.connectors.llamacpp_client import LlamaCppClient
    from backend.runtime.execution_lease import _executer

    async def _appel() -> str:
        client = LlamaCppClient(timeout=delai)
        try:
            r = await asyncio.wait_for(client.chat(messages, model=modele, num_ctx=num_ctx, think=False, schema=schema),
                                       timeout=delai)
            return r.content
        finally:
            await client.aclose()

    return _executer(_appel) or ""


#: Sous cette fenêtre, ce qui est chargé est un spécialiste (reranker, OCR), pas un modèle qui converse.
FENETRE_MINI = 16_384


def modele_disponible() -> tuple[str, Optional[int]]:
    """Celui qui est déjà chargé, sinon le rôle « standard » : une petite question n'évince personne."""
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    p = get_llamacpp_server_manager().current_profile
    if p is not None and p.context >= FENETRE_MINI:
        return p.tag, p.context
    from backend.core.router import ModelRouter

    d = ModelRouter().decision_for_role("standard", "standard")
    return d.model, d.num_ctx


def premier_objet(texte: str, attendu: type = dict) -> Any:
    """Le premier objet JSON lisible du type `attendu`, quel que soit ce qui l'entoure. `None` sinon."""
    import json

    ouvre = "{" if attendu is dict else "["
    decodeur, i = json.JSONDecoder(), (texte or "").find(ouvre)
    while i >= 0:
        try:
            valeur, _ = decodeur.raw_decode(texte, i)
            if isinstance(valeur, attendu):
                return valeur
        except ValueError:
            pass
        i = texte.find(ouvre, i + 1)
    return None
