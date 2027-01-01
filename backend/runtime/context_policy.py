"""Resource-aware context profiles for local model routing.

The model catalogue may expose a large maximum context, but a personal GPU
should not pay that memory cost for every task. This module expresses Hermes
OS's operational context policy independently from model names.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ContextProfile:
    name: str
    # 2026-09-26 llama.cpp chantier, rule §19.8 ("ne mélange pas contexte
    # et budget de génération") : ce champ borne la fenêtre de contexte
    # (num_ctx) que ce profil autorise, pas le nombre de tokens générés —
    # renommé depuis `max_tokens`, dont le nom laissait croire l'inverse
    # à quiconque lisait `model_runtime_broker.py`'s status() JSON
    # (`{"max_tokens": ...}`) sans lire ce module. `effective_context()`
    # (ci-dessous) est la seule chose qui en fait un num_ctx réel.
    context_ceiling: int
    purpose: str


PROFILES: dict[str, ContextProfile] = {
    "interactive": ContextProfile("interactive", 8192, "chat and short responses"),
    "code": ContextProfile("code", 16384, "coding and focused editing"),
    "agent": ContextProfile("agent", 32768, "tool-using agent sessions"),
    "deep-agent": ContextProfile("deep-agent", 65536, "complex planning and verification"),
    "long-context": ContextProfile("long-context", 131072, "explicit long-context work"),
}

TASK_PROFILE: dict[str, str] = {
    "conversation": "interactive",
    "conversation_exigeante": "interactive",
    "classification": "interactive",
    "writing": "interactive",
    "summary_short": "interactive",
    "summary_long": "code",
    "code_analysis": "code",
    "code_generation": "code",
    "code_refactor": "code",
    "reasoning": "deep-agent",
    "extraction": "interactive",
    "research": "agent",
    "planning": "agent",
    "verification": "deep-agent",
    "embedding": "interactive",
    "rephrase": "interactive",
    "vision": "agent",
    # No task naturally lands here: this is the explicit opt-in this
    # module's own docstring describes ("long-context work must therefore
    # opt into a task type that permits it") — a caller passes the profile
    # name itself as task_type to get the 131072 ceiling instead of
    # whatever bucket its real task type would otherwise fall into.
    "long-context": "long-context",
}

# Phase roles are not task types. Keep their mapping explicit instead of
# passing role names through ``profile_for`` and accidentally falling back to
# the interactive profile.
ROLE_PROFILE: dict[str, str] = {
    "reasoning": "deep-agent",
    "code": "code",
    "double_check": "deep-agent",
    "standard": "interactive",
}


def profile_for(task_type: str) -> ContextProfile:
    return PROFILES[TASK_PROFILE.get(task_type, "interactive")]


def profile_for_role(role: str) -> ContextProfile:
    """Return the context profile associated with an execution role."""
    return PROFILES[ROLE_PROFILE.get(role, "interactive")]


def effective_context(task_type: str, role_context: int, requested: int | None = None) -> int:
    """Return the context actually justified by the task profile.

    Explicit requests are still bounded by the role's configured safe window;
    long-context work must therefore opt into a task type that permits it.
    """
    role_limit = max(1, int(role_context))
    profile = profile_for(task_type)
    requested_limit = role_limit if requested is None else max(1, int(requested))
    return min(role_limit, profile.context_ceiling, requested_limit)


class RoleOperationnelInconnu(KeyError):
    """Un rôle de la Software Factory sans profil déclaré."""


def profile_for_operational_role(role: str) -> ContextProfile:
    """Le profil d'un rôle opérationnel de la Factory — **strict**.

    `profile_for_role` retombe sur `interactive` (8192) pour un rôle qu'il ne
    connaît pas : transmettre `SECURITY_REVIEW` à cette fonction-là lui
    aurait donné une fenêtre de chat, sans erreur. Ici le profil vient du
    registre validé (`config/factory_roles.yaml`), et un rôle absent lève.
    Le profil borne le contexte préparé ; la fenêtre réellement servie reste
    décidée par le routeur et l'admission."""
    from backend.factory.roles import RegistreInvalide, registre

    try:
        nom = registre().role(role).profil_contexte
    except RegistreInvalide as exc:
        raise RoleOperationnelInconnu(role) from exc
    return PROFILES[nom]
