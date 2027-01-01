"""Point d'entrée réel vers le moteur de mise à jour (#18, prérequis A).

## Pourquoi ici, et pas ailleurs

`backend/maj/mise_a_jour.py` a un moteur testé — sauvegarde, remplacement
de code, migration, self-check, retour arrière — mais rien ne l'appelait
hors des tests : `MiseAJour`, `code.py` et `paquet.py` n'avaient aucun
appelant réel.

`scripts/` est déjà le point d'entrée des opérations d'administration
locales de ce dépôt — `migrer_etat.py` en est le patron : argparse, un
essai à blanc par défaut, `--appliquer` pour agir réellement. Ce script
suit la même forme plutôt que d'inventer une route API interne ou un
second mécanisme : le moteur reste unique, ce script ne fait
qu'orchestrer son appel et afficher ce qu'il a fait.

## Ce qu'il ne fait pas

Aucun téléchargement, aucun canal de distribution : `paquet` est un
chemin local obligatoire, fourni par l'appelant — jamais deviné, jamais
par défaut. C'est la même limite que `backend/maj/paquet.py` documente
déjà, et c'est délibéré : rien ici ne doit pouvoir déclencher une mise à
jour distante qui n'existe pas.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.core.etat import racine  # noqa: E402
from backend.maj import paquet as _paquet  # noqa: E402
from backend.maj.mise_a_jour import MiseAJour  # noqa: E402
from backend.maj.paquet import PaquetInvalide  # noqa: E402
from backend.maj.version import lire_version_installee  # noqa: E402


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paquet",
        help="chemin local vers un répertoire de version "
             "(doit contenir hermes.json)")
    parser.add_argument(
        "--vers", default="",
        help="forcer le numéro de version (par défaut : celui du paquet)")
    parser.add_argument(
        "--appliquer", action="store_true",
        help="mettre à jour réellement (sinon : essai à blanc)")
    args = parser.parse_args(argv[1:])

    try:
        lu = _paquet.lire(args.paquet)
    except PaquetInvalide as exc:
        print(f"paquet invalide : {exc}", file=sys.stderr)
        return 2

    vers = args.vers or lu.version
    installee = lire_version_installee(racine())
    print(f"paquet  : {lu.chemin}")
    print(f"version : {installee or '(aucune)'} → {vers}")
    print(f"racines : {', '.join(lu.racines)}")
    print(f"mode    : {'APPLIQUÉ' if args.appliquer else 'essai à blanc'}\n")

    if not args.appliquer:
        print("Rien n'a été touché. Relancer avec --appliquer.")
        return 0

    # Le paquet n'est relu qu'une fois de plus, par le moteur lui-même —
    # c'est la même validation, pas une seconde. `MiseAJour` reste la
    # seule séquence qui sauvegarde, remplace et sait revenir en arrière.
    issue = MiseAJour().appliquer(args.paquet, vers=args.vers)
    print(issue.resume())
    if issue.fatal:
        return 3
    return 0 if issue.reussie else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
