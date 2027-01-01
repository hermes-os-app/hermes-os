"""Aegis's deterministic decision engine (cahier des charges §17).

This is a rules engine on purpose, not an LLM call: security gates need
to be predictable and auditable. phi4-reasoning:14b-q4_K_M (Aegis's
configured model, see config/models.yaml) is used for an advisory pass
on require_human_validation cases only ("doute élevé sur l'intention",
§17.3) — see AegisAgent.advise() in agents/aegis.py. The deterministic
engine below is the non-negotiable first line of defense: it never
depends on model output, and the advisory pass can only annotate its
verdict with context for the human reviewer, never change it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from backend.security.permission_matrix import PermissionMatrix

#: Le même ordre que `autonomy.NIVEAUX`. `full` y manquait : le niveau le
#: plus permissif tombait au rang 0, celui de `low`, et chaque mission
#: lancée à `full` attendait un humain (smoke test du 2026-10-07). Il vaut
#: `high` côté seuils (`autonomy.EFFETS`) ; les catégories à validation
#: obligatoire (§17.3) sont tranchées avant ce classement et le restent.
_AUTONOMY_ORDER = {"low": 0, "medium": 1, "high": 2, "full": 3}


class Verdict(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_HUMAN_VALIDATION = "require_human_validation"


@dataclass(frozen=True)
class ActionRequest:
    action_type: str
    description: str
    target_path: str | None = None
    requesting_agent: str = "unknown"
    task_id: str | None = None
    project_id: str | None = None
    discriminants: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class AegisDecision:
    verdict: Verdict
    reason: str
    action_type: str
    advisory: str | None = None
    #: La demande déposée dans la file quand le verdict attend un humain —
    #: ce qu'un appelant doit nommer pour qu'on sache *quoi* approuver.
    #: `None` hors de ce cas, et quand aucune file n'a été consultée.
    approval_id: str | None = None


class AegisEngine:
    def __init__(self, matrix: PermissionMatrix, allowed_paths: list[str]) -> None:
        self._matrix = matrix
        # Treat Windows-style backslashes as path separators for policy
        # comparisons even when tests run on Linux. This is deliberately
        # conservative: a real Linux filename containing a backslash may be
        # rejected as though it were nested, but it can never make an
        # out-of-scope path look in-scope.
        self._allowed_paths = [self._resolve_policy_path(p) for p in allowed_paths]

    @staticmethod
    def _resolve_policy_path(path: str) -> Path:
        return Path(path.replace("\\", "/")).resolve()

    def evaluate(
        self,
        action: ActionRequest,
        *,
        project_root: str | None = None,
        extra_allowed_paths: list[str] | None = None,
        autonomie: str | None = None,
    ) -> AegisDecision:
        """`autonomie` : le niveau choisi pour ce projet, à la place du niveau général. Il ne touche que ce dernier seuil : la
        liste blanche, les fichiers sensibles et les validations obligatoires sont décidés avant lui."""
        category = self._matrix.get_category(action.action_type)

        if category is None:
            return AegisDecision(
                verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
                reason=(
                    f"Unknown action category {action.action_type!r} — "
                    "treated as out of scope (§17.3)."
                ),
                action_type=action.action_type,
            )

        if category.path_based:
            if not action.target_path:
                return AegisDecision(
                    verdict=Verdict.DENY,
                    reason=f"{action.action_type} requires target_path but none was given.",
                    action_type=action.action_type,
                )
            if not self._is_within_whitelist(action.target_path, extra_allowed_paths):
                return AegisDecision(
                    verdict=Verdict.DENY,
                    reason=(
                        f"{action.target_path!r} is outside ALLOWED_PATHS and outside "
                        "the workspace this action names — a hard boundary, not "
                        "negotiable by autonomy level (§17.1). A validated project "
                        "grants its root only to actions that name it (A-4)."
                    ),
                    action_type=action.action_type,
                )
            if project_root is not None and not self._is_within_path(
                action.target_path, project_root
            ):
                return AegisDecision(
                    verdict=Verdict.DENY,
                    reason=(
                        f"{action.target_path!r} is inside the whitelist but outside "
                        f"the project's root {project_root!r} — project scoping only "
                        "narrows access, it never widens it."
                    ),
                    action_type=action.action_type,
                )

            # §9.3 Lot C, item 15 : un fichier qui porte un secret — clé SSH,
            # certificat, `.netrc`, jeton d'API — demande l'opérateur, même
            # en lecture et même dans la liste blanche. Pas un refus : un
            # projet peut légitimement en contenir, et un garde qui refuse
            # tout finit désarmé. La décision est humaine et unitaire
            # (`approvals`), comme une suppression.
            from config.hooks.fichiers_sensibles import motif_sensible

            motif = motif_sensible(action.target_path)
            if motif is not None:
                return AegisDecision(
                    verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
                    reason=(
                        f"{action.target_path!r} porte vraisemblablement un secret "
                        f"({motif}) — validation humaine requise (§9.3 Lot C, item 15)."
                    ),
                    action_type=action.action_type,
                )

        if category.mandatory_validation:
            return AegisDecision(
                verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
                reason=f"{action.action_type} always requires human validation (§17.3).",
                action_type=action.action_type,
            )

        if not category.mutating:
            return AegisDecision(
                verdict=Verdict.ALLOW,
                reason=f"{action.action_type} is read-only and in scope.",
                action_type=action.action_type,
            )

        required = category.min_autonomy_for_auto_allow or "high"
        niveau = autonomie or self._matrix.autonomy_level
        current_rank = _AUTONOMY_ORDER.get(niveau, 0)
        required_rank = _AUTONOMY_ORDER.get(required, 2)

        if current_rank >= required_rank:
            return AegisDecision(
                verdict=Verdict.ALLOW,
                reason=(
                    f"{action.action_type} auto-allowed at autonomy level "
                    f"{niveau!r}."
                ),
                action_type=action.action_type,
            )

        return AegisDecision(
            verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
            reason=(
                f"{action.action_type} needs autonomy level {required!r} to "
                f"auto-allow; current level is {niveau!r}."
            ),
            action_type=action.action_type,
        )

    def _is_within_whitelist(
        self, target_path: str, extra_allowed_paths: list[str] | None = None
    ) -> bool:
        roots = list(self._allowed_paths)
        if extra_allowed_paths:
            for p in extra_allowed_paths:
                try:
                    roots.append(self._resolve_policy_path(p))
                except (OSError, RuntimeError):
                    continue
        if not roots:
            return False
        resolved = self._resolve_policy_path(target_path)
        return any(
            resolved == allowed or resolved.is_relative_to(allowed)
            for allowed in roots
        )

    @classmethod
    def _is_within_path(cls, target_path: str, root: str) -> bool:
        resolved = cls._resolve_policy_path(target_path)
        resolved_root = cls._resolve_policy_path(root)
        return resolved == resolved_root or resolved.is_relative_to(resolved_root)