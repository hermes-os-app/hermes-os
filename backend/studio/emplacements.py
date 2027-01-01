"""Où le Studio lit et écrit : un seul endroit, plus de lettre de lecteur codée en dur.

Le Studio venait de Windows (`E:\\YouTube\\Generations`, `C:\\AI\\Apps\\ComfyUI-ROCm\\…`). Sous Linux, ces chaînes
ne sont pas des chemins absolus : `open(r"E:\\YouTube\\…\\rapport.json")` crée un fichier **nommé ainsi** dans le
répertoire courant du backend, sans erreur. Ici, chaque emplacement a une variable d'environnement ; sans
elle, on retombe sur la racine d'état de Hermes OS (`<racine>/studio/generations`), jamais sur un
chemin inventé.

Le dossier d'entrée de ComfyUI n'a pas de repli : c'est celui de l'installation (`HERMES_COMFYUI_INPUT`, ou
`HERMES_COMFYUI_ROOT/input`). Sans l'un des deux, il vaut `""` et les appelants refusent au lieu d'écrire ailleurs.
"""
from __future__ import annotations

import os


def choisi() -> str:
    """Le dossier donné à la main (un autre disque), vide quand Hermes OS garde le sien."""
    return os.environ.get("HERMES_STUDIO_GENERATIONS", "").strip()


def generations() -> str:
    """Racine des rendus, du journal de nuit, de la narration et de la table de calibration."""
    if choisi():
        return choisi()
    from backend.core import etat

    return str(etat.resoudre_racine() / "studio" / "generations")


def sous(*parties: str) -> str:
    """Un chemin sous `generations()`, avec le séparateur de la plateforme."""
    return os.path.join(generations(), *parties)


#: Arborescence par projet (choisie par l'opérateur le 2026-12-12) : la racine est le dossier YouTube entier, et le
#: Studio n'y montre que ces dossiers. Le reste de la racine (Episodes, Exports, Assets…) n'est pas à lui.
PROJETS = "Projets"
SANS_PROJET = "Studio-sans-projet"
VISIBLES = (PROJETS, SANS_PROJET, "Essais", "Bibliotheque")
#: Un rendu par sous-dossier de projet, d'après l'étape de son gabarit.
TYPES = {"cle": "cles", "brouillon": "brouillons", "agrandir": "agrandis", "image_agrandie": "agrandis", "visages": "visages",
         "krea": "krea"}
#: Sous-dossiers qu'un projet reçoit à sa création ; `montage` et `exports` servent au montage.
SOUS_DOSSIERS = ("cles", "brouillons", "agrandis", "visages", "krea", "montage", "exports")


def travail(*parties: str) -> str:
    """Ce que l'écran ne montre pas : journal et registre de la nuit, latents, conditionnements, vignettes."""
    return sous(".travail", *parties)


def dossier_rendu(projet: str, type_: str) -> str:
    """Le dossier relatif d'un rendu : `Projets/<projet>/<type>` ou `Studio-sans-projet/<type>`."""
    return f"{PROJETS}/{projet}/{type_}" if projet else f"{SANS_PROJET}/{type_}"


def entree_comfy() -> str:
    """Le dossier que `LoadImage` lit, ou `""` si l'installation de ComfyUI n'est pas connue."""
    choisi = os.environ.get("HERMES_COMFYUI_INPUT", "").strip()
    if choisi:
        return choisi
    racine = os.environ.get("HERMES_COMFYUI_ROOT", "").strip()
    if racine:
        return os.path.join(racine, "input")
    return ""


def modeles_comfy() -> str:
    """Le dossier `models` de l'installation ComfyUI, ou `""` s'il n'est pas connu."""
    racine = os.environ.get("HERMES_COMFYUI_ROOT", "").strip()
    return os.path.join(racine, "models") if racine else ""
