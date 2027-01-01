"""Ce qui change d'une machine à l'autre dans le Studio : le ComfyUI reçu et le PyTorch de la carte (2026-12-31).

Le reste (nœuds, modèles, graphes) est le même partout, dans `studio_windows`. Les commandes PyTorch sont celles de la
documentation d'installation de ComfyUI v0.49.0. Vérifié sur une vraie carte : RX 6800 sous Linux avec ROCm 7.2.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional

from backend.runtime.resources.materiel import AMD, NVIDIA, Carte

from .modeles import Fichier, telecharger
from .moteurs_windows import _nvidia_smi, version_cuda
from .systeme import EtapeEchouee, Execution

_PYTORCH = "https://download.pytorch.org/whl/"
_AMD = "https://stable.repo.amd.com/rocm/whl-next/"
#: Les Radeon RX 6000 ne sont pas dans les PyTorch courants, sauf la 6800 et au-dessus sous Linux : AMD publie leurs noyaux à part.
_RDNA2 = ((r"Navi 21|RX 6[89]\d0", "gfx1030"), (r"Navi 22|RX 67\d0", "gfx1031"), (r"Navi 23|RX 66\d0", "gfx1032"), (r"Navi 24|RX 6[45]\d0", "gfx1034"))
_RECENTES = re.compile(r"Navi (?:3[123]|4[48])|RX (?:7[6-9]|90)\d0|R9700|Strix|Ryzen AI", re.I)
VRAM_MIN_GIO = 7.0


def famille_amd(modele: str) -> Optional[str]:
    """`gfx103x` pour une RX 6000, `""` pour une plus récente, `None` si ROCm ne la sert pas."""
    for motif, gfx in _RDNA2:
        if re.search(motif, modele, re.I):
            return gfx
    return "" if _RECENTES.search(modele) else None


def empechement(carte: Optional[Carte], systeme: str) -> str:
    """Pourquoi le Studio ne peut pas s'installer ici, ou rien."""
    if systeme not in ("Windows", "Linux"):
        return "le Studio n'est pas encore prêt pour ce système"
    if carte is None or carte.constructeur not in (NVIDIA, AMD):
        return "il demande une carte graphique NVIDIA RTX ou AMD Radeon"
    if carte.vram_totale and carte.vram_totale < VRAM_MIN_GIO * 1024**3:
        return "il demande une carte graphique de 8 Go au moins"
    if carte.constructeur == AMD and famille_amd(carte.modele) is None:
        return "il demande une Radeon RX 6000 ou plus récente"
    return ""


def pytorch(carte: Carte, systeme: str, cuda: tuple[int, int] = (13, 0)) -> list[str]:
    """Les arguments de `pip install`. Vide quand le ComfyUI reçu porte déjà le bon."""
    if carte.constructeur == AMD:
        gfx = famille_amd(carte.modele) or ""
        if gfx and not (systeme == "Linux" and gfx == "gfx1030"):
            return ["--index-url", _AMD, f"torch[device-{gfx}]==2.13.0+rocm10.0.0", f"torchvision[device-{gfx}]==0.28.0+rocm10.0.0",
                    "torchaudio==2.11.0.2+rocm10.0.0"]
        index = "rocm7.2"
    else:
        index = "cu130" if cuda >= (13, 0) else "cu126"
    return [] if systeme == "Windows" else ["--index-url", _PYTORCH + index, "torch", "torchvision", "torchaudio"]


def python_du_studio(racine: Path) -> Path:
    embarque = racine / "python_embeded" / "python.exe"
    return embarque if os.name == "nt" or embarque.is_file() else racine / "venv" / "bin" / "python"


def pip(ex: Execution, racine: Path, *mots: object, echec: str) -> None:
    """Dans un dossier à côté, sur le disque : `/tmp` est souvent en mémoire vive sous Linux, et PyTorch pour AMD pèse 6 Go à lui seul.
    Sans cache : il en garderait une seconde copie."""
    with tempfile.TemporaryDirectory(dir=racine, prefix="pip-") as temp:
        ex.lancer([python_du_studio(racine), "-s", "-m", "pip", "install", "--disable-pip-version-check", "--no-cache-dir", "-q", *map(str, mots)],
                  env={"TMPDIR": temp, "TEMP": temp, "TMP": temp}, echec=echec)


def poser_pytorch(ex: Execution, racine: Path, carte: Optional[Carte], systeme: str) -> None:
    besoins = pytorch(carte, systeme, version_cuda(_nvidia_smi()) if carte.constructeur == NVIDIA else (0, 0)) if carte else []
    marque = racine / "hermes-pytorch.txt"
    if not besoins or (marque.is_file() and marque.read_text(encoding="utf-8") == " ".join(besoins)):
        return
    ex.dire("  PyTorch pour cette carte : plusieurs Go")
    pip(ex, racine, *besoins, echec="PyTorch ne s'installe pas pour cette carte")
    marque.write_text(" ".join(besoins), encoding="utf-8")


def droits_sur_la_carte(carte: Optional[Carte], kfd: Path = Path("/dev/kfd")) -> str:
    """Sous Linux, une Radeon ne calcule que pour les membres du groupe `render` : sans eux, PyTorch ne voit aucune carte, sans le dire."""
    if carte is None or carte.constructeur != AMD or not kfd.exists() or os.access(kfd, os.R_OK | os.W_OK):
        return ""
    return ("ton compte n'a pas le droit de calculer sur la carte. Dans un terminal : « sudo usermod -aG render,video $USER », "
            "puis ferme et rouvre ta session")


def installer_comfyui_linux(ex: Execution, base: Path, version: str, *, recevoir: Callable[..., Path] = telecharger) -> Path:
    """Les sources de la version épinglée et un Python à part : Hermes OS et ComfyUI ne partagent aucune dépendance."""
    racine = base / "ComfyUI_linux"
    code, marque = racine / "ComfyUI", racine / "hermes-version.txt"
    if marque.is_file() and marque.read_text(encoding="utf-8").strip() == version:
        ex.dire(f"  ComfyUI {version} : déjà là")
        return racine
    if not (3, 10) <= sys.version_info[:2] <= (3, 14):
        raise EtapeEchouee(f"ComfyUI demande Python 3.10 à 3.14, Hermes OS tourne ici avec {sys.version_info[0]}.{sys.version_info[1]}")
    racine.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=racine, prefix="comfyui-") as temp:
        zip_ = recevoir(Fichier(local="ComfyUI.zip", modele="ComfyUI", roles=(), licence="GPL-3.0", lien="", commercial="oui"), Path(temp),
                        url=f"https://codeload.github.com/comfyanonymous/ComfyUI/zip/refs/tags/{version}")
        with zipfile.ZipFile(zip_) as z:
            z.extractall(Path(temp) / "x")
        neuf = next((Path(temp) / "x").iterdir())
        if not (neuf / "main.py").is_file():
            raise EtapeEchouee("l'archive de ComfyUI n'a pas la forme attendue")
        # Mise à jour : les modèles et les images de la personne passent dans la nouvelle version, rien n'est perdu.
        for garde in ("models", "input", "output", "user", "custom_nodes"):
            if (code / garde).is_dir():
                shutil.rmtree(neuf / garde, ignore_errors=True)
                shutil.move(str(code / garde), str(neuf / garde))
        shutil.rmtree(code, ignore_errors=True)
        shutil.move(str(neuf), str(code))
    if not (racine / "venv" / "bin" / "python").is_file():
        ex.lancer([sys.executable, "-m", "venv", racine / "venv"], echec="le Python du Studio ne se crée pas (paquet python3-venv ?)")
    return racine


def terminer_comfyui_linux(ex: Execution, racine: Path, version: str) -> None:
    """Après PyTorch : `requirements.txt` demande `torch` sans dire lequel, et pip aurait pris celui de NVIDIA pour une Radeon."""
    marque = racine / "hermes-version.txt"
    if marque.is_file() and marque.read_text(encoding="utf-8").strip() == version:
        return
    pip(ex, racine, "-r", racine / "ComfyUI" / "requirements.txt", echec="les dépendances de ComfyUI ne s'installent pas")
    marque.write_text(version, encoding="utf-8")


def triton_amd_present(racine: Path) -> bool:
    """PyTorch pour Radeon apporte `triton-rocm`."""
    return any((racine / "venv").glob("lib/python*/site-packages/triton_rocm-*.dist-info"))


def besoins_radeon(texte: str) -> str:
    """`triton`, demandé par ReCaVSR, se pose dans le même dossier que `triton-rocm` et l'écrase : les RX 6000 n'y sont pas connues,
    et le premier rendu d'un Studio neuf s'arrêtait sur « PassManager::run failed » (essai sur une RX 6800, 2026-12-31)."""
    return "\n".join(ligne for ligne in texte.splitlines() if re.split(r"[\s<>=!~;\[]", ligne.strip().lower(), maxsplit=1)[0] != "triton") + "\n"


def brancher_linux(ex: Execution, base: Path, reglages: dict[str, str]) -> None:
    """Le lanceur `hermes-os-comfyui` lit le fichier d'environnement des services ; ce que la personne y a déjà écrit reste."""
    from . import etapes

    arguments = f"--disable-auto-launch --reserve-vram 0.8 --output-directory {base / 'Rendus'}"
    etapes.completer(ex, etapes.environnement_des_lanceurs(), {**reglages, "HERMES_COMFYUI_ARGS": f'"{arguments}"'})
