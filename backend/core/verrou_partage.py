"""Un verrou `async with` qui tient entre plusieurs boucles d'événements.

Le Dialogue vit dans la boucle du serveur, les travaux de l'Atelier dans celle de `task_executor`, leur clôture dans une troisième
(`graph_executor`). `asyncio.Lock` ne sert qu'une boucle : libéré depuis une autre, il ne réveille pas celle qui attend. Le 2026-12-28, le
Dialogue ouvert pendant qu'un travail démarrait : le travail a dormi pour toujours devant un verrou libre, et le ménage de la mémoire a
échoué chaque minute (« bound to a different event loop »).

Chacun son tour, dans l'ordre d'arrivée. Une attente annulée, ou dont la boucle est fermée, laisse sa place.
"""
from __future__ import annotations

import asyncio
import threading
from collections import deque


class VerrouPartage:
    def __init__(self) -> None:
        self._garde = threading.Lock()  # quelques instructions, jamais une attente
        self._file: deque[tuple[asyncio.AbstractEventLoop, asyncio.Future]] = deque()
        self._pris = False

    def locked(self) -> bool:
        return self._pris

    async def __aenter__(self) -> None:
        boucle = asyncio.get_running_loop()
        with self._garde:
            if not self._pris:
                self._pris = True
                return
            place = boucle.create_future()
            self._file.append((boucle, place))
        try:
            await place
        except asyncio.CancelledError:
            with self._garde:
                if (boucle, place) in self._file:
                    self._file.remove((boucle, place))
            if place.done() and not place.cancelled():  # le tour venait d'être donné : il se transmet
                self._ceder()
            raise

    async def __aexit__(self, *_exc: object) -> None:
        self._ceder()

    def _ceder(self) -> None:
        while True:
            with self._garde:
                if not self._file:
                    self._pris = False
                    return
                boucle, place = self._file.popleft()
            try:
                boucle.call_soon_threadsafe(self._donner, place)
                return
            except RuntimeError:  # cette boucle est fermée : au suivant
                continue

    def _donner(self, place: asyncio.Future) -> None:
        if place.done():  # annulée entre-temps
            self._ceder()
        else:
            place.set_result(True)
