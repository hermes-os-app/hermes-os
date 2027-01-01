"""Mettre à jour une installation Hermes OS depuis son dépôt git (PR #9).

## Pourquoi ce canal

`backend/maj/mise_a_jour.py` sait sauvegarder l'état, migrer, se valider
et revenir en arrière ; `scripts/maj.py` l'appelle sur un paquet local.
Il manquait la source : « d'où vient ce chemin est la question du canal de
distribution, qui n'existe pas ». Une installation Omarchy **est** un
dépôt git (install.sh lie ses lanceurs au checkout) — le canal existe
déjà, c'est le dépôt distant.

Ce script ne crée pas un second moteur : il injecte dans `MiseAJour` un
`installer` qui avance le code par git, et un `valider` qui juge **le
nouveau code**, dans un sous-processus. L'auto-vérification par défaut
tourne dans le processus courant, où l'ancien code est déjà importé : elle
aurait validé l'ancienne version et dit oui à la nouvelle.

## L'ordre

    fetch → dépôt propre ? avance rapide possible ?
      → MiseAJour : compatibilité → sauvegarde état
          → installer : git merge --ff-only, dépendances si elles ont changé
          → valider : import backend.main + sante.verifier(), nouveau code
          ↘ échec → état restauré par le moteur, code remis par git reset

## Ce qu'il refuse

* **Un dépôt modifié.** Revenir en arrière passe par `git reset --hard`
  vers le commit de départ : sur un arbre non commité, ce serait détruire
  le travail de l'opérateur. On refuse avant de toucher à quoi que ce soit.
* **Un historique divergent.** Seule l'avance rapide est une mise à jour ;
  une fusion est une décision humaine.

Essai à blanc par défaut, `--appliquer` pour agir — même forme que
`scripts/maj.py` et `scripts/migrer_etat.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

INSTALLATION = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(INSTALLATION))


def _git(*args: str, cwd: Path = INSTALLATION, check: bool = True) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} : {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip()


def _version_au_commit(sha: str, cwd: Path = INSTALLATION) -> str:
    """La `VERSION` que déclare le code du commit visé, lue sans l'importer."""
    source = _git("show", f"{sha}:backend/maj/version.py", cwd=cwd)
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', source, re.MULTILINE)
    if not m:
        raise RuntimeError(f"pas de VERSION lisible au commit {sha[:12]}")
    return m.group(1)


def _a_change(depart: str, cible: str, chemin: str, cwd: Path = INSTALLATION) -> bool:
    return bool(_git("diff", "--name-only", depart, cible, "--", chemin, cwd=cwd))


def _python(cwd: Path) -> str:
    venv = cwd / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return str(venv) if venv.exists() else sys.executable


def synchroniser_dependances(depart: str, cible: str, cwd: Path = INSTALLATION) -> list[str]:
    """Réinstaller ce qui a changé entre deux commits, et seulement ça."""
    faits = []
    if _a_change(depart, cible, "requirements.txt", cwd):
        subprocess.run([_python(cwd), "-m", "pip", "install", "-q", "-r", "requirements.txt"],
                       cwd=cwd, check=True)
        faits.append("requirements.txt")
    if _a_change(depart, cible, "frontend/package-lock.json", cwd):
        # Windows : l'exécutable est `npm.cmd`, que CreateProcess ne trouve pas sous le nom `npm`.
        subprocess.run([shutil.which("npm") or "npm", "ci", "--prefix", "frontend"], cwd=cwd, check=True)
        faits.append("frontend/package-lock.json")
    return faits


def valider_nouveau_code(cwd: Path = INSTALLATION) -> dict:
    """Le nouveau code, jugé par lui-même : dans un processus neuf."""
    script = (
        "import json, backend.main\n"
        "from backend.maj.sante import verifier\n"
        "r = verifier()\n"
        "print(json.dumps({'sain': r.sain, 'resume': r.resume()}))\n"
    )
    r = subprocess.run([_python(cwd), "-c", script], cwd=cwd, capture_output=True,
                       text=True, timeout=300, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return {"sain": False, "resume": (r.stderr.strip().splitlines() or ["échec"])[-1]}
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"sain": False, "resume": f"sortie illisible : {r.stdout[-200:]}"}


class _Rapport:
    def __init__(self, d: dict) -> None:
        self.sain = bool(d.get("sain"))
        self._resume = str(d.get("resume") or "")

    def resume(self) -> str:
        return self._resume


def preconditions(ref: str, *, fetch: bool, cwd: Path = INSTALLATION) -> tuple[str, str]:
    """(départ, cible), ou lève en disant pourquoi on ne touche à rien."""
    if fetch:
        _git("fetch", "--quiet", "--tags", "origin", cwd=cwd)
    sale = _git("status", "--porcelain", cwd=cwd)
    if sale:
        raise RuntimeError(
            "dépôt modifié — un retour arrière passerait par git reset --hard "
            "et détruirait ce travail. Commiter ou mettre de côté d'abord :\n" + sale)
    depart = _git("rev-parse", "HEAD", cwd=cwd)
    cible = _git("rev-parse", f"{ref}^{{commit}}", cwd=cwd)
    # Un clone de `main` est souvent en avance sur la dernière version publiée : rien à installer, et rien à refuser.
    if subprocess.run(["git", "merge-base", "--is-ancestor", cible, depart], cwd=cwd).returncode == 0:
        return depart, depart
    if subprocess.run(["git", "merge-base", "--is-ancestor", depart, cible], cwd=cwd).returncode != 0:
        raise RuntimeError(f"{ref} n'est pas une avance rapide depuis {depart[:12]} — "
                           "une fusion est une décision humaine")
    return depart, cible


def appliquer(ref: str, *, fetch: bool = True, cwd: Path = INSTALLATION,
              valider=None, synchroniser=None) -> tuple[bool, str]:
    from backend.maj.mise_a_jour import MiseAJour

    depart, cible = preconditions(ref, fetch=fetch, cwd=cwd)
    if depart == cible:
        return True, f"déjà à jour ({depart[:12]})"
    synchroniser = synchroniser or synchroniser_dependances
    valider = valider or (lambda: _Rapport(valider_nouveau_code(cwd)))

    def _installer():
        _git("merge", "--ff-only", "--quiet", cible, cwd=cwd)
        synchroniser(depart, cible, cwd)

    issue = MiseAJour(installer=_installer, valider=valider,
                      installation=cwd).appliquer(None, vers=_version_au_commit(cible, cwd))
    if issue.reussie:
        return True, f"{depart[:12]} → {cible[:12]} : {issue.resume()}"
    # Le moteur a restauré l'état ; le code, lui, est revenu par git.
    if _git("rev-parse", "HEAD", cwd=cwd) != depart:
        _git("reset", "--hard", "--quiet", depart, cwd=cwd)
        try:
            synchroniser(cible, depart, cwd)
        except Exception as exc:  # dit, jamais avalé
            return False, (f"retour à {depart[:12]} fait, mais dépendances non "
                           f"resynchronisées : {exc} — {issue.resume()}")
    return False, f"revenu à {depart[:12]} : {issue.resume()}"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ref", default="", help="commit visé (défaut : la dernière version publiée, origin/main chez l'auteur)")
    parser.add_argument("--a-installer", action="store_true", help="n'écrire que la référence à installer, rien si tout est à jour")
    parser.add_argument("--sans-fetch", action="store_true", help="ne pas interroger le distant")
    parser.add_argument("--appliquer", action="store_true", help="agir réellement")
    args = parser.parse_args(argv[1:])

    from backend.maj.composants import reference_a_suivre

    try:
        if not args.ref and not args.sans_fetch:
            _git("fetch", "--quiet", "--tags", "origin")
        ref = args.ref or reference_a_suivre(INSTALLATION)
        if not ref:
            if not args.a_installer:
                print("aucune version publiée pour l'instant")
            return 0
        depart, cible = preconditions(ref, fetch=bool(args.ref) and not args.sans_fetch)
    except RuntimeError as exc:
        print(f"refusé : {exc}", file=sys.stderr)
        return 2
    if args.a_installer:
        print(ref if depart != cible else "")
        return 0
    if depart == cible:
        print(f"déjà à jour ({depart[:12]})")
        return 0
    print(f"code    : {depart[:12]} → {cible[:12]}")
    print(f"version : {_version_au_commit(depart)} → {_version_au_commit(cible)}")
    print(f"commits : {_git('rev-list', '--count', f'{depart}..{cible}')}")
    for chemin in ("requirements.txt", "frontend/package-lock.json"):
        if _a_change(depart, cible, chemin):
            print(f"dépendances à réinstaller : {chemin}")
    if not args.appliquer:
        print("\nEssai à blanc : rien n'a été touché. Relancer avec --appliquer.")
        return 0
    ok, message = appliquer(ref, fetch=False)
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
