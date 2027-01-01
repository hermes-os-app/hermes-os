"""Le moteur d'inférence sous Linux : l'archive officielle de llama.cpp, pour qui n'a rien compilé.

Dans un Linux neuf, le premier modèle arrivait (1,85 Go), puis « No such file: /usr/bin/llama-server » : rien ne disait qu'il manquait
un moteur, et le seul chemin était de le compiler avec ROCm (2026-12-31). Même version et mêmes règles que sous Windows
(`moteurs_windows.py`). Un moteur déjà là et qui convient n'est jamais remplacé : compilé pour la carte, il va plus vite.
"""
from __future__ import annotations

import platform
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Callable, Optional

from backend.runtime import moteur as moteurs
from backend.runtime.resources.materiel import Materiel, detecter

from .modeles import Fichier, TelechargementRefuse, telecharger
from .moteurs_windows import VERSION, _DEPOT, _nvidia_smi, version_cuda

#: Relevé le 2026-12-31 par l'API de GitHub : nom, octets, sha256.
ARCHIVES: dict[str, tuple[tuple[str, int, str], ...]] = {
    "cuda-13.5": ((f"llama-{VERSION}-bin-ubuntu-cuda-13.5-x64.tar.gz", 227579048, "5e02a5c20816617e12a1a80bccb28adb796effd60a277280bedece458d7f3ebd"),
                  (f"cudart-llama-{VERSION}-bin-ubuntu-cuda-13.5-x64.tar.gz", 444080035, "23b3f4a151e762dc15690450a4504b6d0e32cce441a6b6fbe9ae9c5cb3cb875d")),
    "cuda-12.8": ((f"llama-{VERSION}-bin-ubuntu-cuda-12.8-x64.tar.gz", 242645820, "ded84158a9ea5af84349398dee449a17ab266584a2aa77ddfd1cf8dd7729cf82"),
                  (f"cudart-llama-{VERSION}-bin-ubuntu-cuda-12.8-x64.tar.gz", 594379620, "c9bd3c9415eecbd5295e160845264d153e6715977be83b3469130d2900f5bc22")),
    "vulkan": ((f"llama-{VERSION}-bin-ubuntu-vulkan-x64.tar.gz", 29003767, "cf3808175fe69d93f2b5283a9585638603cb61a7b4e6bb7e03fc2f8994ebddd5"),),
    "cpu": ((f"llama-{VERSION}-bin-ubuntu-x64.tar.gz", 24501903, "20bc773e5520fd593df1cd7f51d9845f4b7e565296fbda940db739727358ba83"),),
}
FAMILLE = {"cuda-13.5": moteurs.CUDA, "cuda-12.8": moteurs.CUDA, "vulkan": moteurs.VULKAN, "cpu": moteurs.CPU}


def archives_pour(materiel: Materiel, cuda: tuple[int, int]) -> tuple[str, ...]:
    """De la meilleure à la dernière. AMD prend Vulkan : l'archive ROCm demande un ROCm déjà posé sur la machine."""
    familles = moteurs.backends_pour(materiel)
    liste = []
    if moteurs.CUDA in familles:
        liste += ["cuda-13.5"] if cuda >= (13, 0) else ["cuda-12.8"] if cuda >= (12, 0) else []
    if moteurs.VULKAN in familles:
        liste.append("vulkan")
    return (*liste, "cpu") if familles else ()


def dossier() -> Path:
    """Celui où `moteur.binaires_connus` cherche."""
    return Path.home() / ".local/share/hermes-os/llama.cpp"


def poser(archive: str, cible: Path, materiel: Materiel, *, recevoir: Callable[..., Path] = telecharger,
          verifier: Callable[..., moteurs.Moteur] = moteurs.verifier, noter: Callable[[str], None] = print) -> moteurs.Moteur:
    """Reçue, comparée à son empreinte, essayée sur la carte, puis mise en place d'un seul geste."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cible.parent, prefix="moteur-") as temp:
        neuf = Path(temp) / "llama.cpp"
        neuf.mkdir()
        for nom, octets, sha in ARCHIVES[archive]:
            noter(f"Moteur llama.cpp : {nom}, {octets / 1e6:.0f} Mo")
            recu = recevoir(Fichier(local=nom, modele="llama.cpp", roles=(), licence="MIT", lien="", commercial="oui", octets=octets, sha256=sha),
                            Path(temp) / "recus", url=_DEPOT + nom)
            with tarfile.open(recu) as t:
                for m in t.getmembers():  # tout est rangé sous `llama-<version>/` : à plat, le programme trouve ses bibliothèques à côté
                    m.name = m.name.removeprefix("./").split("/", 1)[-1] if "/" in m.name.removeprefix("./") else m.name
                    if not m.isdir():
                        t.extract(m, neuf, filter="data")
        essai = verifier(str(neuf / "llama-server"), FAMILLE[archive], materiel.carte_de_service)
        if not essai.retenu:
            raise TelechargementRefuse(essai.raison)
        shutil.rmtree(cible, ignore_errors=True)
        shutil.move(str(neuf), str(cible))
    return verifier(str(cible / "llama-server"), FAMILLE[archive], materiel.carte_de_service)


def assurer(noter: Callable[[str], None], *, materiel: Optional[Materiel] = None) -> Optional[moteurs.Moteur]:
    """Le moteur en place, posé s'il manquait, et réglé pour ce serveur sans le redémarrer. `None` hors de Linux."""
    if sys.platform != "linux":
        return None
    from backend.core.config import get_settings

    materiel, reglages = materiel or detecter(), get_settings()
    retenu, _ = moteurs.choisir(materiel, reglages.llamacpp_binary)
    if retenu is None:
        if platform.machine() not in ("x86_64", "AMD64"):
            raise TelechargementRefuse(f"aucun moteur prêt pour ce processeur ({platform.machine()}) : {moteurs.a_faire(materiel)}")
        for archive in archives_pour(materiel, version_cuda(_nvidia_smi())):
            try:
                retenu = poser(archive, dossier(), materiel, noter=noter)
                break
            except (TelechargementRefuse, OSError, tarfile.TarError) as erreur:
                noter(f"{archive} : {erreur}")
        if retenu is None:
            raise TelechargementRefuse("aucun moteur ne se lance sur cette machine")
        noter(f"Moteur prêt : {retenu.raison}")
    if (reglages.llamacpp_binary, reglages.llamacpp_device) != (retenu.binaire, retenu.appareil):
        _regler(retenu, reglages)
    return retenu


def _regler(m: moteurs.Moteur, reglages) -> None:
    from backend.runtime import llamacpp_server as serveurs

    from . import etapes
    from .systeme import RACINE, Execution

    cles = {"LLAMACPP_BINARY": m.binaire, "LLAMACPP_DEVICE": m.appareil}
    ex = Execution(racine=RACINE)
    etapes.completer(ex, RACINE / ".env", cles)
    etapes.completer(ex, etapes.environnement_des_lanceurs(), {f"HERMES_{k}": v for k, v in cles.items()})
    reglages.llamacpp_binary, reglages.llamacpp_device = m.binaire, m.appareil
    for gerant in (serveurs._manager, serveurs._manager_voix, serveurs._manager_cerveau):
        if gerant is not None:
            gerant._binary = m.binaire
