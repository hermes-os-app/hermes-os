"""Qui fait avancer quelle exécution, en ce moment, dans ce processus.

## Deux défauts que ce module ferme

**Une exécution tenue par une requête HTTP.** `POST /missions/{id}/start`
et `POST /autonomous/start` ne répondaient qu'à la fin de la mission —
des minutes. La vue attendait une réponse au lieu de regarder le travail,
un objectif n'avait pas d'identifiant tant qu'il n'était pas fini, et un
rechargement de page coupait la seule chose qui attendait le résultat.
`lancer` détache la marche : la requête rend la main tout de suite, la
mission continue, la vue la suit par son journal.

**Une mission `running` que personne ne fait tourner.** Après un
redémarrage, le magasin relit une mission `running` — c'est ce qu'elle
était quand le processus est mort. Rien ne la faisait plus avancer, et
rien ne le disait : la vue l'aurait montrée « en cours » pour toujours.
`est_vivant` répond à la seule question qui tranche — une marche de ce
processus porte-t-elle cette exécution ? — et la projection en déduit
« interrompue », état qu'une reprise sait ensuite poursuivre.

Ce module ne décide rien de l'exécution elle-même : il ne choisit ni
nœud, ni modèle, ni ordre. Il tient le registre des marches vivantes.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from contextlib import contextmanager
from typing import Any, Awaitable, Callable, Iterator

logger = logging.getLogger("hermes_os.mission.pilote")

_verrou = threading.Lock()
#: clé d'exécution → nombre de marches en cours. Un compteur et non un
#: booléen : une reprise peut démarrer pendant que la marche précédente
#: finit de rendre la main.
_vivantes: dict[str, int] = {}
#: Les tâches asyncio détachées, retenues pour ne pas être ramassées en
#: plein vol — `asyncio.create_task` ne garde qu'une référence faible.
_taches: set = set()


@contextmanager
def en_marche(*cles: str) -> Iterator[None]:
    """Déclarer qu'une marche porte ces exécutions pendant le bloc."""
    cles = tuple(c for c in cles if c)
    with _verrou:
        for cle in cles:
            _vivantes[cle] = _vivantes.get(cle, 0) + 1
    try:
        yield
    finally:
        with _verrou:
            for cle in cles:
                reste = _vivantes.get(cle, 0) - 1
                if reste > 0:
                    _vivantes[cle] = reste
                else:
                    _vivantes.pop(cle, None)


def est_vivant(cle: str) -> bool:
    with _verrou:
        return _vivantes.get(cle, 0) > 0


def vivantes() -> list[str]:
    with _verrou:
        return list(_vivantes)


def lancer(cle: str, fabrique: Callable[[], Awaitable[Any]]) -> None:
    """Détacher une marche asynchrone sur la boucle courante.

    La clé est marquée vivante **avant** de rendre la main : sans cela, la
    vue qui interroge juste après le lancement verrait une mission
    `running` sans marche, c'est-à-dire « interrompue ».
    """
    boucle = asyncio.get_running_loop()
    with _verrou:
        _vivantes[cle] = _vivantes.get(cle, 0) + 1

    async def _porter() -> None:
        try:
            await fabrique()
        except Exception:  # noqa: BLE001 - la marche dit son échec par ses événements
            logger.exception("marche détachée de %s en échec", cle)
        finally:
            with _verrou:
                reste = _vivantes.get(cle, 0) - 1
                if reste > 0:
                    _vivantes[cle] = reste
                else:
                    _vivantes.pop(cle, None)

    tache = boucle.create_task(_porter())
    _taches.add(tache)
    tache.add_done_callback(_taches.discard)


def lancer_fil(cle: str, cible: Callable[[], Any], *, nom: str = "") -> threading.Thread:
    """La même chose pour une marche synchrone (l'orchestrateur autonome)."""
    with _verrou:
        _vivantes[cle] = _vivantes.get(cle, 0) + 1

    def _porter() -> None:
        try:
            cible()
        except Exception:  # noqa: BLE001
            logger.exception("marche détachée de %s en échec", cle)
        finally:
            with _verrou:
                reste = _vivantes.get(cle, 0) - 1
                if reste > 0:
                    _vivantes[cle] = reste
                else:
                    _vivantes.pop(cle, None)

    fil = threading.Thread(target=_porter, name=nom or f"marche-{cle[:12]}", daemon=True)
    fil.start()
    return fil


def missions_actives_du_projet(project_id: str) -> list[str]:
    """Les missions vivantes liées à ce projet — pour le seul rattachement
    du journal qui ne soit pas une preuve directe."""
    if not project_id:
        return []
    from backend.mission import routes as mission_routes

    resultat = []
    for cle in vivantes():
        mission = mission_routes.get_mission_by_id(cle)
        if mission is not None and getattr(mission.context, "project_id", "") == project_id:
            resultat.append(mission.mission_id)
    return resultat


def oublier_tout() -> None:
    """Pour les tests."""
    with _verrou:
        _vivantes.clear()


__all__ = ["en_marche", "est_vivant", "lancer", "lancer_fil",
           "missions_actives_du_projet", "oublier_tout", "vivantes"]
