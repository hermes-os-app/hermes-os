"""Windows : les petits modèles du processeur, réveillés par la première demande et arrêtés ensuite.

    python -m installer.a_la_demande        # ce que lance la tâche `petits-modeles`

Sous Linux, systemd tient le port et lance le service (`packaging/omarchy/hermes-os-*.socket`). Ici, un seul petit programme tient
les trois mêmes ports, avec les mêmes délais. Un port n'est ouvert que si le modèle est sur le disque : ouvert sans lui, il ferait
croire au backend que le service existe (`backend/runtime/veille.py` lit `petits-services.json`, sans se connecter).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from installer.langue import tr

DEMARRAGE_MAX_S = 180.0
RELEVE_S = 20.0


@dataclass
class Service:
    nom: str
    port: int
    interne: int
    veille_s: float
    #: Rend la commande, ou `None` tant qu'un fichier manque.
    commande: Callable[[], Optional[list[str]]]
    env: dict[str, str] = field(default_factory=dict)
    processus: Optional[asyncio.subprocess.Process] = None
    connexions: int = 0
    dernier: float = 0.0
    ecoute: Optional[asyncio.AbstractServer] = None
    verrou: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def tourne(self) -> bool:
        return self.processus is not None and self.processus.returncode is None


def _pret(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


async def reveiller(s: Service, *, pret: Callable[[int], bool] = _pret) -> bool:
    async with s.verrou:
        if s.tourne:
            return True
        commande = s.commande()
        if commande is None:
            return False
        s.processus = await asyncio.create_subprocess_exec(*commande, env={**os.environ, **s.env},
                                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        fin = time.monotonic() + DEMARRAGE_MAX_S
        while time.monotonic() < fin and s.tourne:
            if await asyncio.to_thread(pret, s.interne):
                print(tr(f"{s.nom} : prêt"), flush=True)
                return True
            await asyncio.sleep(0.3)
        print(tr(f"{s.nom} : ne démarre pas (code {s.processus.returncode})"), flush=True)
        await endormir(s)
        return False


async def endormir(s: Service) -> None:
    p, s.processus = s.processus, None
    if p is None or p.returncode is not None:
        return
    p.terminate()
    try:
        await asyncio.wait_for(p.wait(), 10)
    except asyncio.TimeoutError:
        p.kill()
    print(tr(f"{s.nom} : arrêté, mémoire rendue"), flush=True)


async def _verser(lecteur: asyncio.StreamReader, sortie: asyncio.StreamWriter, s: Service) -> None:
    try:
        while bloc := await lecteur.read(65536):
            s.dernier = time.monotonic()
            sortie.write(bloc)
            await sortie.drain()
        if sortie.can_write_eof():
            sortie.write_eof()
    except (ConnectionError, OSError):
        pass


async def relayer(s: Service, lecteur: asyncio.StreamReader, sortie: asyncio.StreamWriter, *, pret: Callable[[int], bool] = _pret) -> None:
    s.connexions += 1
    s.dernier = time.monotonic()
    vers = None
    try:
        if not await reveiller(s, pret=pret):
            return
        de, vers = await asyncio.open_connection("127.0.0.1", s.interne)
        aller = asyncio.create_task(_verser(lecteur, vers, s))
        await _verser(de, sortie, s)  # la réponse finie, la conversation l'est aussi
        aller.cancel()
    except (ConnectionError, OSError):
        pass
    finally:
        s.connexions -= 1
        s.dernier = time.monotonic()
        for flux in (vers, sortie):
            if flux is not None:
                flux.close()


async def relever(services: list[Service], etat: Path, *, pret: Callable[[int], bool] = _pret) -> None:
    """Un passage : ouvrir ce qui vient d'être téléchargé, fermer ce qui a été retiré, endormir ce qui ne sert plus."""
    for s in services:
        possible = s.commande() is not None
        if possible and s.ecoute is None:
            try:
                s.ecoute = await asyncio.start_server(lambda r, w, s=s: relayer(s, r, w, pret=pret), "127.0.0.1", s.port)
            except OSError as exc:
                print(tr(f"{s.nom} : port {s.port} refusé ({exc})"), flush=True)
        elif not possible and s.ecoute is not None:
            s.ecoute.close()
            s.ecoute = None
        if s.processus is not None and not s.verrou.locked() and not s.connexions and (
                not s.tourne or not possible or time.monotonic() - s.dernier > s.veille_s):
            await endormir(s)
    tmp = etat.with_suffix(".tmp")
    tmp.write_text(json.dumps({"vu": time.time(), "services": {str(s.port): {"tourne": s.tourne} for s in services if s.ecoute}}), encoding="utf-8")
    try:
        os.replace(tmp, etat)
    except PermissionError:  # le backend le lit en ce moment : le passage suivant l'écrira
        pass


def services() -> list[Service]:
    from backend.core.config import get_settings
    from backend.voice.locale import dossier_des_modeles

    from .petits_modeles import dossier_decide, python_decide

    r = get_settings()
    binaire, ggufs = Path(r.llamacpp_binary), Path(r.llamacpp_gguf_dir).expanduser()
    fils = max(2, min(12, (os.cpu_count() or 4) // 2))
    commun = ["-ngl", "0", "-dev", "none", "-t", str(fils), "-tb", str(fils), "-np", "1", "--cache-ram", "0", "--host", "127.0.0.1"]

    def llama(gguf: str, port: int, *options: str) -> Callable[[], Optional[list[str]]]:
        return lambda: ([str(binaire), "-m", str(ggufs / gguf), *commun, "--port", str(port), *options]
                        if binaire.is_file() and (ggufs / gguf).is_file() else None)

    def decide() -> Optional[list[str]]:
        python, modele = python_decide(), dossier_decide(dossier_des_modeles())
        serveur = Path(__file__).resolve().parents[1] / "backend" / "integrations" / "decide" / "serveur.py"
        return [str(python), str(serveur)] if python.is_file() and (modele / "model.safetensors").is_file() else None

    # Mêmes réglages que packaging/omarchy/hermes-os-{embedding,resume,decide}, mesurés là-bas.
    return [
        Service("embedding", 8095, 18095, 900, llama("granite-embedding-r2-311m-Q8_0.gguf", 18095,
                                                     "--embedding", "--pooling", "cls", "-c", "4096", "-b", "4096", "-ub", "4096")),
        Service("resume", 8096, 18096, 300, llama("LFM3-1.7B-Q8_0.gguf", 18096, "-fa", "on", "-c", "65536", "--reasoning-budget", "0")),
        Service("decide", 8099, 18099, 30, decide, {"HERMES_DECIDE_PORT": "18099", "DECIDE_THREADS": str(fils),
                                                    "DECIDE_MODEL_DIR": str(dossier_decide(dossier_des_modeles()))}),
    ]


async def servir(liste: list[Service], etat: Path) -> None:
    while True:
        await relever(liste, etat)
        await asyncio.sleep(RELEVE_S)


def main() -> int:
    from backend.core.etat import racine

    asyncio.run(servir(services(), racine() / "petits-services.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
