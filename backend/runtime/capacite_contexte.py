"""Un modèle peut-il servir la fenêtre qu'une tâche exige ?

## L'incident

Smoke test navigateur du 2026-10-07 : des tâches de mission confiées à
Hermes Agent partaient sur `lfm2.5-2.6b-125k` servi à 32 768 et sur
`lightonocr-2-1b`, dont le catalogue plafonne à 8 192. L'agent refusait
(« context window of 32,768 tokens, which is below the minimum 64,000
required by Hermes Agent »), la taxonomie ne reconnaissait pas le message
et la mission reprenait **à l'identique** — « nouvelle tentative —
inconnue ».

Trois défauts se cumulaient, et aucun ne se voyait seul :

- le verdict agentique ne connaissait la fenêtre servie que du modèle
  *chargé à cet instant* ; pour tout autre, « inconnu », donc conservé
  par T-29 — même un modèle d'OCR ;
- le `num_ctx` transmis était celui du **rôle** routé (32 768 pour
  `resume_fond`), pas l'exigence de l'agent, alors que le catalogue
  autorise 128 000 pour ce tag : un faux échec, le modèle tenait ;
- le routeur ne filtrait jamais sur la fenêtre.

## La règle

Deux grandeurs, et ne pas les confondre :

- la **capacité** d'un modèle — le plus grand contexte que
  `llamacpp_catalog.resolve_profile` acceptera de servir pour lui. Une
  propriété du catalogue, pas du rôle ;
- l'**exigence** d'une tâche — le plancher du runtime qui l'exécute
  (`ModelProfile.AGENTIC_MIN_CONTEXT` pour Hermes Agent, la constante qui
  fondait déjà le verdict agentique) et le prompt lui-même.

Compatible ⇔ capacité ≥ exigence. Le contexte **servi** est alors porté à
l'exigence, borné par la capacité — jamais laissé au réglage du rôle quand
celui-ci est plus petit.

Une capacité inconnue (un tag Ollama, absent du catalogue llama.cpp) est
**compatible** : on ne refuse pas un modèle sur une donnée qu'on n'a pas,
et l'agent garde son propre contrôle (`runtime/context_guard.py`). C'est
la règle « ni un échec sur parole » de CLAUDE.md appliquée au routeur.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: Les codes lisibles par l'opérateur, portés par le message d'erreur et
#: le motif de la taxonomie. La cause, elle, reste une `Cause` du registre.
MODEL_CONTEXT_INSUFFICIENT = "MODEL_CONTEXT_INSUFFICIENT"
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
NO_COMPATIBLE_MODEL = "NO_COMPATIBLE_MODEL"


@dataclass(frozen=True)
class Compatibilite:
    """Le verdict pour un modèle, et de quoi le relire."""

    modele: str
    requis: int
    #: La capacité du catalogue ; `None` = inconnue, pas zéro.
    disponible: Optional[int]
    compatible: bool
    #: `""` quand compatible, sinon un code ci-dessus.
    code: str
    raison: str
    #: Le contexte à demander au runtime si on retient ce modèle.
    num_ctx: Optional[int]

    def to_dict(self) -> dict:
        return {"modele": self.modele, "requis": self.requis,
                "disponible": self.disponible, "compatible": self.compatible,
                "code": self.code, "raison": self.raison,
                "num_ctx": self.num_ctx}


def contexte_max(tag: str) -> Optional[int]:
    """Le plafond servable de `tag`, ou `None` s'il n'est pas catalogué."""
    from backend.runtime.llamacpp_catalog import context_ceiling

    try:
        return context_ceiling(tag)
    except Exception:  # un catalogue illisible ne décide rien
        return None


def plancher(runtime_id: str) -> int:
    """Le contexte minimal qu'un runtime exige, quel que soit le prompt."""
    if runtime_id == "hermes-agent":
        from backend.model_intelligence.model_intelligence_models import ModelProfile

        return ModelProfile.AGENTIC_MIN_CONTEXT
    return 0


def contexte_requis(runtime_id: str, jetons_du_prompt: int = 0) -> int:
    """L'exigence d'une tâche : le plancher du runtime, ou le prompt s'il
    est plus gros. Le prompt de l'agent s'ajoute à ses propres schémas
    d'outils, que le plancher couvre (CLAUDE.md, « en dessous de ~64k
    servis, les schémas d'outils sont tronqués »)."""
    return max(plancher(runtime_id), int(jetons_du_prompt or 0))


def evaluer(tag: str, requis: int,
            num_ctx_demande: Optional[int] = None) -> Compatibilite:
    """Le verdict pour `tag` face à `requis`, sans rien charger."""
    from backend.runtime.llamacpp_catalog import is_catalogued_unavailable

    if is_catalogued_unavailable(tag):
        return Compatibilite(tag, requis, contexte_max(tag), False,
                             MODEL_UNAVAILABLE,
                             f"{tag} est catalogué mais indisponible sur cette machine",
                             None)
    capacite = contexte_max(tag)
    if capacite is None:
        return Compatibilite(tag, requis, None, True, "",
                             "capacité inconnue — non refusé sur une donnée absente",
                             num_ctx_demande)
    if capacite < requis:
        return Compatibilite(tag, requis, capacite, False,
                             MODEL_CONTEXT_INSUFFICIENT,
                             f"{tag} sert au plus {capacite} jetons de contexte, "
                             f"la tâche en exige {requis}",
                             None)
    servi = num_ctx_demande
    if requis:
        # Un agent est servi à la fenêtre maximale du tag, jamais à une estimation de sa tâche
        # (décision de l'opérateur, 2026-10-22). Rejeu fact_5fc1b42e3c38 : Saluki (tag 128k) chargé
        # à 65 536 parce que `requis` valait le plancher ; UI_REVIEW et UX_REVIEW ont dépassé la
        # fenêtre en 7 messages (« request (68013 tokens) exceeds the available context size
        # (65536) »), la compaction n'avait rien à résumer et le tour est parti sans verdict.
        # Le `vram_gb` du catalogue llama.cpp est mesuré à la fenêtre du tag (`context` == `context_max`,
        # tous ≤ 14,72 Gio pour une carte de 15,98) : servir le plafond ne dépasse pas ce qu'elle a réservé. Une fenêtre posée par l'opérateur
        # (override) l'emporte plus bas, dans `resolve_profile`.
        servi = capacite
    return Compatibilite(tag, requis, capacite, True, "",
                         f"{tag} sert jusqu'à {capacite} ≥ {requis} requis", servi)


__all__ = ["Compatibilite", "MODEL_CONTEXT_INSUFFICIENT", "MODEL_UNAVAILABLE",
           "NO_COMPATIBLE_MODEL", "contexte_max", "contexte_requis", "evaluer",
           "plancher"]
