"""Le budget de contexte d'une tâche : ce dont elle a besoin, pièce par pièce.

## Le défaut

L'exigence de contexte d'une tâche valait jusqu'ici le plancher du runtime
(`capacite_contexte.contexte_requis`, 65 536 pour Hermes Agent) ou rien. Un
brief de mission de 40 000 caractères, trois résultats amont et deux skills
chargés n'y entraient pas : le routeur pouvait retenir un modèle servi à
64k pour un prompt qui, réponse comprise, n'y tenait pas — et Ollama/llama
tronque sans erreur.

## Ce que calcule ce module

    tâche + brief + contrat + skills + outils + mémoire + amont
      + réserve de sortie + budget de raisonnement
      = besoin
    max(besoin, plancher du runtime) arrondi au palier = contexte minimal sûr

Les jetons sont **estimés** (4 caractères par jeton, la même règle
qu'`_estimate_tokens` de l'exécuteur) : le budget le dit (`estimated`), et
il ne sert qu'à choisir une fenêtre, jamais à facturer.

Les paliers sont ceux que le catalogue sert réellement (8k … 128k) : demander
37 413 jetons à llama-server alloue 37 413 positions de cache KV, et le
catalogue n'a été mesuré qu'aux paliers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Optional

#: Caractères par jeton — la règle de l'exécuteur (`_estimate_tokens`).
CHARS_PAR_JETON = 4

#: Les paliers mesurés du catalogue llama.cpp.
PALIERS = (8192, 16384, 32768, 65536, 131072, 196608, 262144)

#: Ce qu'on laisse à la réponse quand rien d'autre n'est dit.
RESERVE_SORTIE = 4096

#: Les composantes reconnues, dans l'ordre d'affichage.
COMPOSANTES = ("task", "system_prompt", "mission_brief", "contract", "skills",
               "tools", "memory", "upstream_results")


def estimer_jetons(texte: str) -> int:
    return (len(texte or "") + CHARS_PAR_JETON - 1) // CHARS_PAR_JETON


def palier(jetons: int) -> int:
    """Le plus petit palier qui contient `jetons` — le dernier sinon."""
    for p in PALIERS:
        if jetons <= p:
            return p
    return PALIERS[-1]


@dataclass
class ContextBudget:
    components: dict[str, int] = field(default_factory=dict)
    output_reserve: int = RESERVE_SORTIE
    reasoning_budget: int = 0
    runtime_floor: int = 0
    #: Somme des composantes, réserve et raisonnement compris.
    needed: int = 0
    #: max(besoin, plancher) — ce que la tâche exige.
    required: int = 0
    #: `required` porté au palier servable.
    minimal_safe: int = 0
    estimated: bool = True
    #: Le besoin dépasse le plus grand palier : aucune fenêtre ne suffit.
    overflow: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def budget_contexte(*, runtime_floor: int = 0,
                    parts: Optional[Mapping[str, str]] = None,
                    token_counts: Optional[Mapping[str, int]] = None,
                    reasoning_budget: int = 0,
                    output_reserve: int = RESERVE_SORTIE) -> ContextBudget:
    """Le budget à partir de textes (`parts`) et/ou de comptes déjà connus
    (`token_counts`, p. ex. le coût en jetons d'un schéma d'outil).

    Une composante absente compte 0 et n'apparaît pas : le budget ne
    prétend pas avoir regardé ce qu'on ne lui a pas montré.
    """
    composantes: dict[str, int] = {}
    for nom, texte in (parts or {}).items():
        if texte:
            composantes[nom] = composantes.get(nom, 0) + estimer_jetons(texte)
    for nom, jetons in (token_counts or {}).items():
        if jetons:
            composantes[nom] = composantes.get(nom, 0) + int(jetons)
    besoin = sum(composantes.values()) + int(output_reserve) + int(reasoning_budget or 0)
    requis = max(besoin, int(runtime_floor or 0))
    return ContextBudget(
        components=composantes, output_reserve=int(output_reserve),
        reasoning_budget=int(reasoning_budget or 0), runtime_floor=int(runtime_floor or 0),
        needed=besoin, required=requis, minimal_safe=palier(requis),
        overflow=requis > PALIERS[-1],
    )


__all__ = ["COMPOSANTES", "ContextBudget", "PALIERS", "budget_contexte",
           "estimer_jetons", "palier"]
