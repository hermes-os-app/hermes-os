"""Le llama-server de cette machine Windows : l'archive officielle de llama.cpp, à la version que Hermes OS emploie.

    .venv\\Scripts\\python -m installer.moteurs_windows [--famille cuda|vulkan|cpu]

L'archive est choisie par la carte détectée, vérifiée par empreinte, extraite à part, et ne prend sa place que si le
binaire se lance. Une seule version, épinglée : les réglages du catalogue ont été mesurés sur celle-là.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional

from backend.runtime import moteur as moteurs
from backend.runtime.resources.materiel import Materiel, detecter

from .langue import tr
from .bibliotheques import poser
from .modeles import Fichier, TelechargementRefuse, telecharger

VERSION = "b13368"
_DEPOT = f"https://github.com/ggml-org/llama.cpp/releases/download/{VERSION}/"

#: Relevé le 2026-12-23 sur la page de la version : nom, octets, sha256.
ARCHIVES: dict[str, tuple[tuple[str, int, str], ...]] = {
    "cuda-13.5": ((f"llama-{VERSION}-bin-win-cuda-13.5-x64.zip", 229711961, "587ec596e095bfdfa796197e47a8cd7116e580bf654d853f46fa5dd6e4efe70e"),
                  ("cudart-llama-bin-win-cuda-13.5-x64.zip", 426314199, "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba")),
    "cuda-12.4": ((f"llama-{VERSION}-bin-win-cuda-12.4-x64.zip", 389543210, "3295675782a69300436556f588fc56c3bd09200c6c9a259aca1114c0bcd56654"),
                  ("cudart-llama-bin-win-cuda-12.4-x64.zip", 391443627, "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6")),
    "vulkan": ((f"llama-{VERSION}-bin-win-vulkan-x64.zip", 30696248, "77549767d85ad0fa04d8c5823394baad7b24ee032e2f444b065c65d51e125a07"),),
    "cpu": ((f"llama-{VERSION}-bin-win-cpu-x64.zip", 27446602, "6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f"),),
}


def version_cuda(sortie: Optional[str]) -> tuple[int, int]:
    """Ce que le **pilote** accepte, écrit en tête de `nvidia-smi`. (0, 0) : illisible."""
    m = re.search(r"CUDA (?:UMD )?Version:\s*(\d+)\.(\d+)", sortie or "")
    return (int(m[1]), int(m[2])) if m else (0, 0)


def _nvidia_smi() -> Optional[str]:
    try:
        return subprocess.run(["nvidia-smi"], capture_output=True, text=True, errors="replace", timeout=20, encoding="utf-8").stdout
    except (OSError, subprocess.SubprocessError):
        return None


def choisir_archive(materiel: Materiel, cuda: tuple[int, int]) -> str:
    familles = moteurs.backends_pour(materiel)
    if moteurs.CUDA in familles:
        # Les archives CUDA portent la version du compilateur ; un pilote de la même version majeure les exécute. Un
        # pilote plus vieux que 12 n'en exécute aucune, et Vulkan marche sur toute carte récente.
        return "cuda-13.5" if cuda >= (13, 0) else "cuda-12.4" if cuda >= (12, 0) else "vulkan"
    return "vulkan" if moteurs.VULKAN in familles else "cpu"


def dossier(environ: Optional[dict[str, str]] = None) -> Path:
    """Celui où `moteur.binaires_connus` cherche."""
    return Path((environ if environ is not None else os.environ).get("LOCALAPPDATA") or Path.home()) / "HermesOS" / "llama.cpp"


def installer(archive: str, cible: Path, *, recevoir: Callable[..., Path] = telecharger,
              verifier: Callable[[Path], bool] = lambda b: moteurs._lancer([str(b), "--version"]) is not None) -> Path:
    marque = cible / "version.txt"
    attendu, binaire = f"{VERSION} {archive}", cible / "llama-server.exe"
    if binaire.is_file() and marque.is_file() and marque.read_text(encoding="utf-8").strip() == attendu:
        return binaire
    cible.parent.mkdir(parents=True, exist_ok=True)
    telechargements = cible.parent / "telechargements"
    with tempfile.TemporaryDirectory(dir=cible.parent, prefix="moteur-") as temp:
        neuf = Path(temp) / "llama.cpp"
        for nom, octets, sha in ARCHIVES[archive]:
            print(tr(f"  {nom}, {octets / 1e6:.0f} Mo"), flush=True)
            zipfile.ZipFile(recevoir(Fichier(local=nom, modele="llama.cpp", roles=(), licence="MIT", lien="", commercial="oui",
                                             octets=octets, sha256=sha), telechargements, url=_DEPOT + nom)).extractall(neuf)
        poser(neuf)  # avant l'essai : sans elles, le binaire ne se lance pas sur un Windows neuf
        if not (neuf / "llama-server.exe").is_file() or not verifier(neuf / "llama-server.exe"):
            raise TelechargementRefuse(f"le llama-server de {archive} ne se lance pas sur cette machine")
        (neuf / "version.txt").write_text(attendu, encoding="utf-8")
        # Renommé avant d'être effacé : un moteur en marche fait échouer ce geste-là, et reste entier. Effacé d'abord, il aurait perdu la moitié de
        # ses fichiers.
        ancien = Path(temp) / "ancien"
        if cible.exists():
            os.replace(cible, ancien)
        shutil.move(str(neuf), str(cible))
    shutil.rmtree(telechargements, ignore_errors=True)
    return binaire


def suivre_la_carte(noter: Callable[[str], None]) -> None:
    """Un pilote arrivé après Hermes OS laissait le moteur du processeur en place, et la carte ne servait jamais. Rien à faire : rien n'est reçu."""
    materiel = detecter()
    voulu = choisir_archive(materiel, version_cuda(_nvidia_smi()))
    marque = dossier() / "version.txt"
    pose = marque.read_text(encoding="utf-8").split() if marque.is_file() else []
    if voulu == "cpu" or (len(pose) == 2 and pose[1] == voulu):
        return
    noter(f"Moteur llama.cpp pour ta carte graphique : {voulu}")
    try:
        installer(voulu, dossier())
    except (OSError, TelechargementRefuse, zipfile.BadZipFile) as erreur:
        # Celui d'avant est resté entier : il répond encore, moins vite. Le prochain essai le remplacera.
        noter(f"{voulu} : {erreur}")


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="installer.moteurs_windows", description=__doc__.splitlines()[0])
    p.add_argument("--famille", choices=("cuda", "vulkan", "cpu"), help=tr("forcer une famille"))
    args = p.parse_args(argv)
    materiel, cuda = detecter(), version_cuda(_nvidia_smi())
    archive = choisir_archive(materiel, cuda)
    if args.famille:
        archive = next((a for a in ARCHIVES if a.startswith(args.famille) and (a != "cuda-13.5" or cuda >= (13, 0))), args.famille)
    carte = materiel.carte_de_service
    print(tr(f"  Carte : {carte.modele if carte else 'aucune utilisable'} ; moteur : {archive}"), flush=True)
    # Un pilote trop vieux ou une archive qui ne se lance pas ne doit pas laisser la machine sans moteur du tout.
    for essai in dict.fromkeys((archive, "vulkan" if carte else "cpu", "cpu")):
        try:
            print(tr(f"  prêt : {installer(essai, dossier())}"))
            return 0
        except (TelechargementRefuse, OSError, zipfile.BadZipFile) as erreur:
            print(tr(f"  {essai} : {erreur}"), file=sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
