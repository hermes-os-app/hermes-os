"""Les journaux d'installation, masqués, à la suite du rapport de support. Bibliothèque standard seulement : quand l'installation a
raté à sa première étape, `.venv` n'existe pas, et c'est là que le rapport sert le plus.

    outils\\python\\python.exe -X utf8 -m installer.rapport <fichier>
"""
from __future__ import annotations

import getpass
import re
import sys
import tempfile
from pathlib import Path
from typing import Optional

from .langue import tr
from .systeme import RACINE

LIGNES = 400
_MASQUES = (
    (re.compile(r"(-EncodedCommand)\s+\S+", re.I), r"\1 <script>"),  # il contient le chemin du compte, en base 64
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<adresse>"),
    (re.compile(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b)\d{1,3}(?:\.\d{1,3}){3}\b"), "<ip>"),
    (re.compile(r"\b(?:hf_|sk-|ghp_|github_pat_|xox[a-z]-)[\w-]{8,}"), "<secret>"),
    (re.compile(r"((?:token|jeton|password|mot_de_passe|secret|api_?key)\w*\s*[=:]\s*)\S+", re.I), r"\1<secret>"),
)


def masquer(texte: str, *, accueil: Optional[Path] = None, utilisateur: Optional[str] = None) -> str:
    accueil, utilisateur = accueil or Path.home(), utilisateur if utilisateur is not None else getpass.getuser()
    for chemin in {str(accueil), str(accueil).replace("\\", "/")}:
        texte = re.sub(re.escape(chemin), "~", texte, flags=re.I)
    for motif, par in _MASQUES:
        texte = motif.sub(par, texte)
    if len(utilisateur) >= 3:
        texte = re.sub(rf"(?<!\w){re.escape(utilisateur)}(?!\w)", "<moi>", texte, flags=re.I)
    return texte


def journaux(racine: Path = RACINE, temporaire: Optional[Path] = None) -> list[Path]:
    """Les nôtres, du plus récent au plus ancien, puis celui de la fenêtre d'installation (`Setup Log`)."""
    temporaire = temporaire or Path(tempfile.gettempdir())
    notres = sorted(racine.glob("installation*.log"), key=lambda f: f.stat().st_mtime, reverse=True)
    fenetre = sorted(temporaire.glob("Setup Log*.txt"), key=lambda f: f.stat().st_mtime, reverse=True)[:1]
    return [*notres, *fenetre]


def composer(fichiers: list[Path]) -> str:
    morceaux = []
    for f in fichiers:
        lignes = f.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if f.name.startswith("Setup Log"):  # une ligne par fichier copié : dix mégaoctets, sans intérêt
            lignes = [l for l in lignes if not re.search(r"Dest filename|Time stamp|Dest file|Installing the file|Successfully installed|File entry|Same |Version of", l)]
        morceaux.append(f"--- {f.name}\n" + "\n".join(lignes[-LIGNES:]))
    return masquer("\n\n".join(morceaux)) if morceaux else tr("Aucun journal d'installation.")


def main(argv: Optional[list[str]] = None) -> int:
    cible = Path((sys.argv[1:] if argv is None else argv)[0])
    with cible.open("a", encoding="utf-8") as f:
        f.write("\n\n=== " + tr("Journaux d'installation") + "\n" + composer(journaux()) + "\n")
    print(tr(f"Rapport posé : {cible}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
