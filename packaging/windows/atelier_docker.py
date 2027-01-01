"""Préparer l'Atelier et les missions sous Windows : l'agent écrit et exécute dans un conteneur, jamais directement sur le PC.

    .venv\\Scripts\\python packaging\\windows\\atelier_docker.py

Il faut Docker Desktop, que l'utilisateur installe lui-même. L'image de la machine de référence porte en plus de quoi construire
des applications Android ; elle n'est publiée nulle part et pèse 7 Go. Ici, on prend l'image publique dont elle dérive, figée par
son empreinte, sous le nom que le profil de l'agent demande : Python et Node y sont, pas Android.

La preuve est un fichier écrit par le conteneur et relu sur le disque : Docker peut répondre et ne pas voir le dossier monté.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from installer.langue import tr  # noqa: E402 — après `sys.path`

BASE = "nikolaik/python-nodejs@sha256:8f958bdc1b4a422bfafd97cab4f69836401f616ae985d4b57a53d254f5bcb038"
IMAGE = "hermes-os/terminal-android:1"
ABSENT = """Docker ne répond pas. L'agent en a besoin pour écrire et exécuter sans toucher à ton PC.
  1. Installe Docker Desktop : https://www.docker.com/products/docker-desktop/ (gratuit pour un usage personnel).
  2. Lance-le et attends « Engine running ».
  3. Dans Hermes OS : Garde, Services, « État de l'installation », ligne « Docker et l'Atelier »."""


def _lancer(*mots: str, muet: bool = False) -> int:
    try:
        return subprocess.run(["docker", *mots], **({"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} if muet else {})).returncode
    except OSError:
        return 127


def _telecharger(lancer: Callable[..., int]) -> int:
    """L'image publique, sans compte. Docker Desktop interroge d'abord le coffre d'identifiants de Windows, qui n'est pas toujours prêt
    dans les minutes qui suivent un redémarrage : « Une ouverture de session spécifiée n'existe pas » (2027-01-01). Une configuration
    vide s'en passe."""
    if not lancer("pull", BASE):
        return 0
    with tempfile.TemporaryDirectory(prefix="hermes-docker-") as vide:
        return lancer("--config", vide, "pull", BASE)


def ecrit_sur_le_disque(lancer: Callable[..., int] = _lancer) -> bool:
    with tempfile.TemporaryDirectory(prefix="hermes-atelier-") as dossier:
        code = lancer("run", "--rm", "--network", "none", "-v", f"{dossier}:/workspace", IMAGE, "sh", "-c",
                      "python3 -c \"open('/workspace/preuve.txt','w').write('ok')\" && node --version")
        preuve = Path(dossier) / "preuve.txt"
        return code == 0 and preuve.is_file() and preuve.read_text(encoding="utf-8") == "ok"


def preparer(lancer: Callable[..., int] = _lancer) -> int:
    if lancer("info", muet=True):
        print(tr(ABSENT))
        return 1
    if lancer("image", "inspect", IMAGE, muet=True):
        print(tr("Téléchargement de l'image de l'agent (2,2 Go une fois ouverte)…"), flush=True)
        if _telecharger(lancer) or lancer("tag", BASE, IMAGE):
            print(tr("L'image n'a pas pu être téléchargée, raison ci-dessus. Relancer reprend où elle en était."))
            return 1
    if not ecrit_sur_le_disque(lancer):
        print(tr("Le conteneur démarre mais n'écrit pas sur ton disque. Docker Desktop, Settings, Resources, File sharing : "
              "ajoute ton dossier personnel, puis relance."))
        return 1
    print(tr("Prêt : l'agent peut écrire et exécuter dans son conteneur. L'Atelier et les missions sont utilisables."))
    return 0


if __name__ == "__main__":
    sys.exit(preparer())
