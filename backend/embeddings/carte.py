"""Les grosses passes d'embedding sur la carte, sous bail (2026-11-13).

Pourquoi : sur le processeur, Qwen3-Embedding-4B traite 39 jetons/s (llama-bench, 6 cœurs P) ; 250 notes ont pris
3206 s au banc `experiments/embedding-leger`. La même passe sur la carte : 2934 jetons/s. Une recherche (une phrase)
reste sur le processeur, une réindexation ne doit plus y passer des heures, ni prendre la main à Whisper.

Le serveur de la carte sert **le même fichier GGUF et le même pooling** que `hermes-os-embedding` : deux modèles
différents rendent des vecteurs incomparables, et l'index mélangerait les deux sans erreur.

Jamais sans bail (`execution_lease`), jamais en attente : une carte occupée (Jarvis, Factory, mission) laisse la passe
sur le processeur. Le port est relevé libre dans 8180-8198, jamais celui d'un autre service (8090-8092 Jarvis,
8099 Decide, 8095 l'embedding public).
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

#: Mesuré le 2026-11-13 (mem_info_vram_used, avant/après) : +6,03 Gio à -ub 2048, 2 400 jetons/s. -ub 512 descend à
#: 5,09 Gio au même débit, mais un morceau plein (`decoupage.MAX_CARACTERES`, 3000 car.) peut dépasser 512 jetons et
#: llama-server refuse alors l'entrée : on garde le lot du service. Lot passé à 4096 le même jour : avec le tokeniseur de
#: Granite r2, 8 des 4160 passages réels (3000 caractères, du code) font 2192 à 2201 jetons et étaient refusés à 2048.
VRAM_DECLAREE_OCTETS = int(6.25 * 2**30)
PORTS = range(8180, 8199)
DEMARRAGE_MAX_S = 90.0


def gguf() -> Path:
    racine = os.environ.get("HERMES_LLAMACPP_GGUF_DIR") or str(Path.home() / "AI/Models/GGUF")
    return Path(os.environ.get("HERMES_EMBEDDING_GGUF") or f"{racine}/granite-embedding-r2-311m-Q8_0.gguf")


def commande(port: int) -> list[str]:
    """Celle du lanceur `packaging/omarchy/hermes-os-embedding`, la carte en plus."""
    binaire = os.environ.get("HERMES_LLAMACPP_BINARY") or "/usr/bin/llama-server"
    pooling = os.environ.get("HERMES_EMBEDDING_POOLING") or "cls"
    return [binaire, "-m", str(gguf()), "--embedding", "--pooling", pooling,
            "-ngl", "999", "-dev", (os.environ.get("HERMES_LLAMACPP_DEVICE") or "ROCm0").split(",")[0], "-sm", "none",
            "-np", "1", "-c", "4096", "-b", "4096", "-ub", "4096", "--cache-ram", "0",
            "--host", "127.0.0.1", "--port", str(port)]


def _port_libre() -> int | None:
    for p in PORTS:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return None


class Carte:
    """Un serveur d'embedding sur la carte, le temps d'une passe. `ouvrir` rend l'URL, ou `None` (rester sur le
    processeur) ; `fermer` arrête le processus et rend le bail, sans jamais lever."""

    def __init__(self, ordonnanceur: Any = None, lancer: Any = subprocess.Popen) -> None:
        self._ordo = ordonnanceur
        self._lancer = lancer
        self._bail: Any = None
        self._proc: Any = None
        self.url: str | None = None

    def ouvrir(self) -> str | None:
        if not gguf().is_file():
            return None
        from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

        ordo = self._ordo or get_execution_scheduler()
        try:
            self._bail = ordo.accorder(source="embedding", model="embedding-carte", task_type="indexation",
                                       resource_bytes=VRAM_DECLAREE_OCTETS, raison="réindexation en masse",
                                       decideur="embeddings", attente_s=0)
        except BailRefuse as e:
            logger.info("carte refusée à l'indexation, la passe reste sur le processeur : %s", e)
            return None
        self._ordo = ordo
        port = _port_libre()
        if port is None:
            self.fermer()
            return None
        try:
            self._proc = self._lancer(commande(port), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            url = f"http://127.0.0.1:{port}"
            fin = time.monotonic() + DEMARRAGE_MAX_S
            while time.monotonic() < fin:
                if self._proc.poll() is not None:
                    raise RuntimeError(f"llama-server sorti au démarrage (code {self._proc.returncode})")
                try:
                    if httpx.get(f"{url}/health", timeout=2).status_code == 200:
                        self.url = url
                        logger.info("indexation sur la carte (%s)", url)
                        return url
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
            raise RuntimeError("llama-server pas prêt à temps")
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            logger.warning("embedding sur la carte impossible, la passe reste sur le processeur : %s", e)
            self.fermer()
            return None

    def fermer(self) -> None:
        self.url = None
        proc, self._proc = self._proc, None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=30)
            except (OSError, subprocess.SubprocessError):  # pragma: no cover - processus bloqué
                logger.warning("llama-server d'embedding sur la carte ne s'arrête pas : kill")
                proc.kill()
        bail, self._bail = self._bail, None
        if bail is not None and self._ordo is not None:
            self._ordo.liberer(bail)
