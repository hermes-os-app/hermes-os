"""Une lecture lente, hors de la boucle du serveur et gardée quelques secondes (2026-12-23, audit C3).

Cinq lectures figeaient toutes les autres demandes pendant 130 à 450 ms : modèles chargés, services, graphe de la mémoire,
compétences, thèmes. Chacune lance des processus ou relit des milliers de lignes dans la boucle asyncio, et le cockpit les
redemande toutes les 4 à 20 s : une réponse du chat qui s'écrivait s'arrêtait d'autant.

Un seul calcul à la fois par clé : dix écrans ouverts ensemble attendent la même réponse au lieu de la calculer dix fois.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable

_gardees: dict[str, tuple[float, Any]] = {}
_verrous: dict[tuple[int, str], asyncio.Lock] = {}


async def lire_a_part(cle: str, lire: Callable[[], Any], garder_s: float) -> Any:
    """Le résultat de `lire()`, au plus vieux de `garder_s` secondes. Un échec n'est jamais gardé."""
    trouvee = _gardees.get(cle)
    if trouvee and time.monotonic() - trouvee[0] < garder_s:
        return trouvee[1]
    # Un verrou appartient à sa boucle : les tests en ouvrent plusieurs dans un même processus.
    verrou = _verrous.setdefault((id(asyncio.get_running_loop()), cle), asyncio.Lock())
    async with verrou:
        trouvee = _gardees.get(cle)
        if trouvee and time.monotonic() - trouvee[0] < garder_s:
            return trouvee[1]
        resultat = await asyncio.to_thread(lire)
        _gardees[cle] = (time.monotonic(), resultat)
        return resultat


def oublier(prefixe: str = "") -> None:
    """Après un geste qui change la réponse (un service démarré, un thème changé) : la prochaine lecture est fraîche."""
    for cle in [c for c in _gardees if c.startswith(prefixe)]:
        _gardees.pop(cle, None)
