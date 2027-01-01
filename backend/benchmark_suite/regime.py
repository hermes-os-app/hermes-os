"""Débit en régime stable — §9.3 A-3.

Repris d'OpenJarvis (`telemetry/steady_state.py`) : ne noter un débit
qu'une fois le coefficient de variation retombé sous un seuil.

**Pourquoi une sonde dédiée, et pas le CV des tâches du run.** Mesuré le
2026-09-29 sur les 93 runs stockés : le CV du débit d'une tâche à l'autre
va de 0,002 (27B dense) à 0,55 (27B vision), sans que la première tâche
soit plus lente — il n'y a pas de chauffe à attendre, il y a des tâches
différentes (longueur de contexte, acceptation MTP selon le contenu :
Ornith MTP passe de 103 à 26 tok/s d'une tâche à l'autre). Un seuil de CV
sur ces valeurs rejetterait des modèles sains pour l'hétérogénéité du
banc. Le régime se mesure donc sur **le même appel répété** : c'est la
seule série dont la variation dit quelque chose de la machine.

Le débit en régime est aussi celui qui se compare d'un modèle à l'autre,
et son énergie par jeton (energie.py) la seule qui ne dépende pas du
mélange des tâches.
"""
from __future__ import annotations

import statistics
from typing import Any, Awaitable, Callable, Optional

#: Consigne fixe, courte, sans raisonnement utile : on mesure la machine,
#: pas le modèle. Texte prévisible — un MTP y accepte beaucoup, et le
#: débit en régime d'un modèle spéculatif est donc un plafond.
CONSIGNE = "Écris les nombres de 1 à 60 en toutes lettres, séparés par des virgules."
JETONS = 128
FENETRE = 3
CV_MAX = 0.05
ESSAIS_MAX = 8


def coefficient_de_variation(valeurs: list[float]) -> Optional[float]:
    if len(valeurs) < 2:
        return None
    moyenne = statistics.fmean(valeurs)
    if moyenne <= 0:
        return None
    return statistics.pstdev(valeurs) / moyenne


def regime_atteint(valeurs: list[float], *, fenetre: int = FENETRE,
                   cv_max: float = CV_MAX) -> bool:
    if len(valeurs) < fenetre:
        return False
    cv = coefficient_de_variation(valeurs[-fenetre:])
    return cv is not None and cv <= cv_max


async def mesurer_regime(
    appel: Callable[[], Awaitable[Any]], *, fenetre: int = FENETRE,
    cv_max: float = CV_MAX, essais_max: int = ESSAIS_MAX,
) -> dict[str, Any]:
    """Répète `appel` (qui rend un `TelemetrySample`) jusqu'au régime.

    Le débit rendu est la moyenne de la **fenêtre stable**, jamais de toute
    la série. Sans régime après `essais_max`, `stable` est `False` et le
    débit reste rendu — pour être lu comme instable, pas pour être noté.
    """
    debits: list[float] = []
    echantillons: list[Any] = []
    for _ in range(essais_max):
        t = await appel()
        if not t.generation_tokens_per_s:
            # Pas de débit rapporté : rien ne convergera, inutile d'insister.
            break
        debits.append(float(t.generation_tokens_per_s))
        echantillons.append(t)
        if regime_atteint(debits, fenetre=fenetre, cv_max=cv_max):
            break
    stable = regime_atteint(debits, fenetre=fenetre, cv_max=cv_max)
    retenus = echantillons[-fenetre:] if echantillons else []
    jpt = [t.joules_per_output_token for t in retenus if t.joules_per_output_token]
    watts = [t.power_avg_w for t in retenus if t.power_avg_w]
    return {
        "stable": stable,
        "essais": len(debits),
        "debits": [round(d, 2) for d in debits],
        "cv": (round(coefficient_de_variation(debits[-fenetre:]), 4)
               if len(debits) >= 2 else None),
        "generation_tps": (round(statistics.fmean(debits[-fenetre:]), 2)
                           if debits else None),
        "joules_per_output_token": round(statistics.fmean(jpt), 4) if jpt else None,
        "power_avg_w": round(statistics.fmean(watts), 1) if watts else None,
    }
