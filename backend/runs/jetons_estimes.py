"""L'estimation de jetons de `context_engineering`, face au compte de llama-server.

## Le besoin

`context_engineering.estimate_tokens` compte à ~4 caractères par jeton, et
c'est ce chiffre qui décide quels blocs du relais tiennent. Personne ne
savait si ce chiffre est juste : le seul compte réel (`prompt_tokens` de
llama-server, relevé par `relais_agent`) n'était jamais posé à côté de lui.

## Ce qui se compare, et ce qui ne se compare pas

* Le compte réel d'un **tour** est la somme des entrées de *chaque* appel
  (le contexte est relu à chaque appel d'outil : 1,96 M de jetons d'entrée
  sur une tâche, mesuré le 2026-10-29). Rapporté à une estimation du prompt
  initial, il ne dirait que le nombre d'appels. On ne compare donc que le
  **premier appel** du tour, qui ne porte que le prompt de départ.
* Ce premier appel porte aussi le prompt système et les schémas d'outils
  de Hermes Agent, que Hermes OS n'estime pas : le rapport réel/estimé est
  donc *supérieur* à 1 par construction, et l'écart absolu (`ecart`) en dit
  autant que le rapport. Ce module mesure, il ne corrige rien.
* Dans une session qui a déjà des tours, le premier appel relit aussi
  l'historique. Ces échantillons sont conservés mais exclus de l'agrégat
  (`session_neuve` faux) : ils mesureraient la session, pas l'estimateur.

Le relais seul (`estime_relais`) est conservé à titre d'information : le
serveur ne compte pas un segment, seulement le prompt entier.
"""

from __future__ import annotations

import logging
from statistics import median
from typing import Any, Iterable, Optional

logger = logging.getLogger("hermes_os.runs.jetons_estimes")

#: La clé sous laquelle l'échantillon voyage, de la réponse du harnais
#: jusqu'à l'événement `execution.routage` (donc au journal d'exécution).
CLE = "jetons_estimes_vs_reels"

#: Sous cet effectif, une médiane n'est pas une base de correction : le
#: rapport l'affiche mais dit qu'elle est trop mince pour toucher aux budgets.
ECHANTILLONS_POUR_CORRIGER = 20


def echantillon(*, estime_relais: int, estime_prompt: int,
                appels: Iterable[dict[str, Any]],
                tours_de_session: int) -> Optional[dict[str, Any]]:
    """Poser l'estimation et le compte réel du premier appel du tour.

    `None` quand rien de réel n'a été vu : une absence de mesure ne devient
    pas un zéro. Les appels « hors tour » (titre de session, compaction)
    portent une `nature` et ne sont pas le prompt de la tâche.
    """
    premier = next((a for a in appels
                    if not a.get("nature") and int(a.get("entree") or 0) > 0), None)
    if premier is None or estime_prompt <= 0:
        return None
    reel = int(premier["entree"])
    return {
        "estime_relais": int(estime_relais),
        "estime_prompt": int(estime_prompt),
        "reel_premier_appel": reel,
        "ecart": reel - int(estime_prompt),
        "rapport": round(reel / estime_prompt, 3),
        "session_neuve": int(tours_de_session) <= 1,
    }


def _stats(valeurs: list[float]) -> dict[str, Optional[float]]:
    if not valeurs:
        return {"mediane": None, "min": None, "max": None}
    return {"mediane": round(median(valeurs), 3),
            "min": round(min(valeurs), 3), "max": round(max(valeurs), 3)}


def agreger(entrees: Iterable[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    """Par modèle : rapport réel/estimé (médiane, min, max) et effectif.

    `entrees` : des `(modèle, échantillon)`. Les échantillons de session
    non neuve sont comptés à part et n'entrent dans aucune statistique.
    """
    par_modele: dict[str, dict[str, list]] = {}
    for modele, e in entrees:
        if not isinstance(e, dict) or not e.get("rapport"):
            continue
        cellule = par_modele.setdefault(
            modele or "?", {"rapports": [], "ecarts": [], "relais": [], "exclus": 0})
        if not e.get("session_neuve"):
            cellule["exclus"] += 1
            continue
        cellule["rapports"].append(float(e["rapport"]))
        cellule["ecarts"].append(float(e.get("ecart") or 0))
        cellule["relais"].append(float(e.get("estime_relais") or 0))
    modeles = {}
    for modele, c in sorted(par_modele.items()):
        n = len(c["rapports"])
        modeles[modele] = {
            "echantillons": n,
            "exclus_session_non_neuve": c["exclus"],
            "rapport_reel_sur_estime": _stats(c["rapports"]),
            "ecart_jetons": _stats(c["ecarts"]),
            "estime_relais_jetons": _stats(c["relais"]),
            "assez_pour_corriger": n >= ECHANTILLONS_POUR_CORRIGER,
        }
    return {
        "nature": "estimation confrontée à la mesure ; rien n'est corrigé ici",
        "echantillons_pour_corriger": ECHANTILLONS_POUR_CORRIGER,
        "modeles": modeles,
    }


def depuis_le_journal(lignes: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Agréger les événements `execution.routage` d'un journal (lecture seule)."""
    entrees = []
    for ligne in lignes:
        d = ligne.get("donnees") or {}
        e = d.get(CLE)
        if isinstance(e, dict):
            entrees.append((str(d.get("modele") or ""), e))
    return agreger(entrees)
