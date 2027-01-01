"""Les réglages que l'éditeur d'un modèle recommande, appliqués par toutes les fonctions qui l'appellent (2026-12-28).

Audit de ce jour, modèle par modèle contre sa fiche : le catalogue portait les bonnes valeurs, et presque personne ne les
utilisait. Trois défauts, tous silencieux :

1. le chat, Aegis et le planificateur imposaient à tous les modèles les 0,6 / 0,95 de `generation_defaults`, quand les fiches
   demandent 1,0 (réflexion) ou 0,7 / 0,8 (sans) ;
2. réflexion coupée, Bonsai gardait les réglages de la réflexion : sa fiche en donne d'autres (`sampling_sans_reflexion`) ;
3. l'effort et la limite de réflexion suivaient le **rôle**. Ceux de Gyro (900 et 1 800 jetons) venaient du 27B supprimé le
   2026-11-27, et tout modèle sans rôle à lui héritait des 1 800 du code : une réponse juste à une question de code en demande
   2 900 à 28 500 selon le modèle (banc par niveaux).

`reflexion:` au catalogue donne donc, par modèle, `effort` et `budget` pour deux usages : `direct` (une question, une réponse)
et `agent` (un appel parmi des dizaines dans un tour d'outils). Le budget est une garde contre les boucles, pas une économie.
"""
from __future__ import annotations

from typing import Any, Optional

DIRECT, AGENT = "direct", "agent"
#: Les rôles dont chaque appel est un appel d'agent.
ROLES_D_AGENT = frozenset({"code_agentic"})


def _entree(tag: str) -> dict[str, Any]:
    from backend.core.config import load_models_config

    return (load_models_config().get("llamacpp") or {}).get(tag) or {}


def a_sa_fiche(tag: str) -> bool:
    """Ce modèle est servi avec l'échantillonnage de son éditeur : `sampling:` au catalogue (drapeaux de llama-server), ou un
    lanceur dont le moteur le porte (Strata lit la famille du modèle et l'état de la réflexion)."""
    entree = _entree(tag)
    return bool(entree.get("sampling") or entree.get("lanceur"))


def echantillonnage(tag: str, params: dict[str, Any]) -> dict[str, Any]:
    """`temperature` et `top_p` à envoyer : aucun pour un modèle qui a sa fiche, ceux de l'appelant sinon (cloud, Ollama)."""
    if a_sa_fiche(tag):
        return {"temperature": None, "top_p": None}
    return {"temperature": params.get("temperature"), "top_p": params.get("top_p")}


def sans_reflexion(tag: str, *, contraint: bool = False) -> dict[str, Any]:
    """L'échantillonnage de la fiche quand la réflexion est coupée, vide si elle n'en donne pas d'autre.

    `contraint` : la sortie suit un schéma. La pénalité de présence y punit les clés que le schéma oblige à répéter."""
    valeurs = dict(_entree(tag).get("sampling_sans_reflexion") or {})
    if contraint:
        valeurs.pop("presence_penalty", None)
    return valeurs


def reflexion(entree: dict[str, Any], usage: str) -> tuple[Optional[str], Optional[int]]:
    """`(effort, budget)` de ce modèle pour cet usage, `(None, None)` si le catalogue n'en dit rien."""
    valeurs = (entree.get("reflexion") or {}).get(usage) or {}
    return valeurs.get("effort"), valeurs.get("budget")


def reflexion_de_tag(tag: str, usage: str) -> tuple[Optional[str], Optional[int]]:
    return reflexion(_entree(tag), usage)


def champs_reflexion(tag: str, usage: str, *, plafond: Optional[int] = None) -> dict[str, Any]:
    """Les mots-clés `reasoning_effort` / `reasoning_budget_tokens` de `chat_events`, seulement ceux que le catalogue donne."""
    effort, budget = reflexion_de_tag(tag, usage)
    champs: dict[str, Any] = {}
    if effort is not None:
        champs["reasoning_effort"] = effort
    if budget is not None:
        champs["reasoning_budget_tokens"] = min(budget, plafond) if plafond else budget
    return champs


def completer_roles(roles: dict[str, dict], catalogue: dict[str, dict]) -> dict[str, dict]:
    """Chaque rôle avec la réflexion du modèle qui le sert. Un réglage écrit sur le rôle lui-même l'emporte."""
    resultat = {}
    for nom, role in roles.items():
        effort, budget = reflexion(catalogue.get((role or {}).get("model")) or {}, AGENT if nom in ROLES_D_AGENT else DIRECT)
        ajout = {}
        if effort is not None and role.get("reasoning_effort") is None:
            ajout["reasoning_effort"] = effort
        if budget is not None and role.get("reasoning_budget_tokens") is None:
            ajout["reasoning_budget_tokens"] = budget
        resultat[nom] = {**role, **ajout} if ajout else role
    return resultat
