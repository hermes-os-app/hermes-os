"""Relais d'un port du terminal isolé vers l'hôte (loopback seulement).

Un serveur de développement lancé dans le terminal de l'agent n'écoute que dans
son conteneur, sur un réseau interne : aucune route de l'hôte n'y mène (le
démon Docker est sans privilèges, la passerelle du bridge vit dans le netns de
rootlesskit). Ce relais tourne dans un conteneur relié au réseau interne ET au
bridge, avec le port publié sur 127.0.0.1 de l'hôte ; il ne fait que recopier
les octets vers `CIBLE` (nom du conteneur du terminal : port).

Bibliothèque standard seulement : l'image est celle du terminal.
"""
from __future__ import annotations

import asyncio
import os

CIBLE_HOTE, _, CIBLE_PORT = os.environ["CIBLE"].rpartition(":")
ECOUTE = int(os.environ["PORT_ECOUTE"])


async def _copier(lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
    try:
        while data := await lecteur.read(65536):
            ecrivain.write(data)
            await ecrivain.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        ecrivain.close()


async def _client(lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
    try:
        distant_l, distant_e = await asyncio.open_connection(CIBLE_HOTE, int(CIBLE_PORT))
    except OSError:
        ecrivain.close()
        return
    await asyncio.gather(_copier(lecteur, distant_e), _copier(distant_l, ecrivain))


async def main() -> None:
    serveur = await asyncio.start_server(_client, "0.0.0.0", ECOUTE)
    async with serveur:
        await serveur.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
