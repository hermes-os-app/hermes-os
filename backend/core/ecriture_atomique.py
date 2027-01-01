"""Écrire un fichier sans jamais en laisser une moitié.

Le motif existait déjà, recopié dans `security/cles_api.py` et
`skills/security.py` : fichier temporaire **dans le même dossier** (un
`os.replace` entre deux systèmes de fichiers n'est pas atomique), droits
posés avant le contenu, synchronisation, remplacement. Le Voice Center en
a besoin pour les préférences, les profils de voix et le dictionnaire —
trois endroits où un fichier tronqué relu comme « valeurs par défaut »
efface en silence le choix de l'opérateur.

Une erreur n'est jamais avalée ici : l'appelant décide de ce qu'il en dit.
Le dernier fichier valide reste en place tant que le remplacement n'a pas
eu lieu.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def ecrire_octets(chemin: Path, contenu: bytes, *, mode: int = 0o600) -> None:
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    descripteur, brut = tempfile.mkstemp(
        dir=str(chemin.parent), prefix=f".{chemin.name}.", suffix=".tmp")
    temporaire = Path(brut)
    try:
        with os.fdopen(descripteur, "wb") as sortie:
            os.fchmod(sortie.fileno(), mode)
            sortie.write(contenu)
            sortie.flush()
            os.fsync(sortie.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        temporaire.unlink(missing_ok=True)
        raise


def ecrire_texte(chemin: Path, texte: str, *, mode: int = 0o600) -> None:
    ecrire_octets(chemin, texte.encode("utf-8"), mode=mode)
