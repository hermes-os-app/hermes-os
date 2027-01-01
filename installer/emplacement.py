"""Windows : le dossier des modèles, quand il n'est pas sur le disque de Windows. Choisi dans la fenêtre d'installation.

Bibliothèque standard seulement. `installer/__init__.py` le relit à chaque lancement : services, réparation et installations faites
depuis le cockpit voient le même dossier.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import MutableMapping, Optional

FICHIER = Path("config") / "emplacement.env"
CLE = "HERMES_DOSSIER_MODELES"
#: `HermesOS.iss` n'efface qu'un dossier qui porte ce nom.
NOM = "HermesOS-modeles"


def reglages(dossier: Path) -> dict[str, str]:
    return {CLE: str(dossier), "HERMES_MODELS_DIR": str(dossier), "LLAMACPP_GGUF_DIR": str(dossier / "GGUF")}


def retenir(dossier: Path, donnees: Path) -> None:
    if dossier.name != NOM:
        raise ValueError(f"le dossier des modèles s'appelle {NOM}")
    (dossier / "GGUF").mkdir(parents=True, exist_ok=True)
    fichier = donnees / FICHIER
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text("".join(f"{c}={v}\n" for c, v in reglages(dossier).items()), encoding="utf-8")


def charger(environ: MutableMapping[str, str]) -> None:
    """Sans effet si rien n'a été choisi. Une variable déjà posée garde sa valeur."""
    donnees = environ.get("HERMES_DATA_DIR") or (str(Path(environ["LOCALAPPDATA"]) / "HermesOS") if environ.get("LOCALAPPDATA") else "")
    try:
        lignes = (Path(donnees) / FICHIER).read_text(encoding="utf-8").splitlines() if donnees else []
    except OSError:
        return
    for ligne in lignes:
        cle, egal, valeur = ligne.partition("=")
        if egal and valeur:
            environ.setdefault(cle, valeur)


def gros_fichiers(defaut: Path, environ: Optional[MutableMapping[str, str]] = None) -> Path:
    """Où vont les très gros téléchargements (Qwen4, Studio) : le dossier choisi, sinon `defaut`."""
    choisi = (os.environ if environ is None else environ).get(CLE)
    return Path(choisi) / defaut.name if choisi else defaut
