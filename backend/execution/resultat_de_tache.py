"""Ce que rend une tâche, et les échecs qui ont un nom (sortis de `task_executor.py` le 2026-12-28)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _cause_de(exc: BaseException) -> str:
    """La cause nommée par la taxonomie, ou une chaîne vide (HOS-231).

    Vide plutôt que « inconnue » : le profileur distingue « la cause n'a
    pas été transmise » de « la cause a été cherchée et non trouvée », et
    seul le second cas signifie qu'on a regardé.
    """
    try:
        from backend.runs.taxonomie import classer

        classement = classer(str(exc))
        return classement.cause.value if classement.classe else "inconnue"
    except Exception:  # pragma: no cover - un diagnostic ne casse rien
        return ""


class RuntimeUnavailableError(RuntimeError):
    """No runtime could serve the task.

    A named type so callers can distinguish "the inference layer is down" —
    retryable, and never the task's fault — from "the model produced something
    unusable", which validation handles.
    """


class PlaceRefuseeError(RuntimeUnavailableError):
    """La carte ou la RAM ne porte pas ce modèle maintenant, attente comprise.

    À part d'un serveur qui ne répond pas ou d'un bail occupé, qui se libèrent seuls : ici, un modèle plus petit passe.
    """


class TourAnnuleError(RuntimeError):
    """Le tour d'agent a été annulé volontairement (`session/cancel`) : la tâche s'arrête là.

    Carnet (fact_964a5dc0666f, 2026-10-30) : un tour annulé rendait « non abouti », et `_chat` retombait sur un second
    runtime qui relançait la même tâche — le travail arrêté continuait d'écrire, et sa mission gardait l'unique place
    d'exécution (« pas obtenu de place en 1200 s »). Ni repli ni reprise : celui qui annule a décidé."""


class ModeleIncompatibleError(RuntimeUnavailableError):
    """Aucun modèle candidat ne peut servir la fenêtre que la tâche exige.

    Smoke test 2026-10-07 : la tâche partait quand même, l'agent refusait,
    et la reprise retombait sur le même modèle — « nouvelle tentative —
    inconnue ». Levée **avant** tout bail et toute inférence ; le message
    porte `NO_COMPATIBLE_MODEL`, que la taxonomie classe en
    `Cause.CAPACITE`, non reprenable : sans changement de catalogue ou de
    machine, la reprise rencontrerait les mêmes candidats.
    """

    def __init__(self, requis: int, verdicts: list[Any]) -> None:
        self.requis = requis
        self.verdicts = list(verdicts)
        detail = "; ".join(
            f"{v.modele} : {v.code} ({v.disponible if v.disponible is not None else 'inconnu'})"
            for v in self.verdicts)
        super().__init__(
            f"NO_COMPATIBLE_MODEL — la tâche exige {requis} jetons de "
            f"contexte ; candidats examinés : {detail or 'aucun'}")


@dataclass
class TaskExecutionOutcome:
    """What actually happened, measured rather than assumed."""

    result: str
    runtime_id: str
    model: str
    duration_ms: float
    prompt_chars: int = 0
    completion_chars: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    artifact_path: str = ""
    retries: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def resources(self) -> dict[str, float]:
        """Shape expected by ``TaskExecution.resources_used``."""
        return {
            "duration_ms": round(self.duration_ms, 2),
            "prompt_tokens": float(self.prompt_tokens),
            "completion_tokens": float(self.completion_tokens),
            "total_tokens": float(self.prompt_tokens + self.completion_tokens),
        }


class RelaisObligatoireManquant(RuntimeError):
    """Le contexte qu'une mission déclare obligatoire n'a pas pu être préparé."""
