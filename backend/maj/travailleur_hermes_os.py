"""Mettre Hermes OS à jour depuis le Cockpit (2026-10-16).

Lancé par le backend dans une unité `systemd --user` transitoire, parce que
la mise à jour **redémarre le backend qui l'a lancée** : un sous-processus
ordinaire mourrait avec lui, au milieu de l'opération.

## Ce qui change par rapport à `scripts/maj_git.py`

Le canal est le même — `origin/main` en avance rapide chez l'auteur, l'étiquette de
la dernière version publiée ailleurs (`--ref`), `MiseAJour` pour l'état —, mais pas la validation. `maj_git` juge le nouveau code par
`import backend.main` dans un processus neuf ; or cet import marque
« interrompue » toute campagne vivante dans la base réelle (incident du
2026-10-15). Ici, on juge **le backend redémarré** : sa sonde de vie, puis
la version qu'il sert. C'est la seule preuve qu'il tourne vraiment.

Sur un échec, le backend est **arrêté avant** que `MiseAJour` restaure
l'état : restaurer une base qu'un processus écrit au même moment, ce
serait fabriquer l'état incohérent qu'on veut éviter. Puis le code revient
par git, les dépendances suivent, et le backend redémarre sur l'ancien
code — sa santé est vérifiée aussi, et dite.

    python -m backend.maj.travailleur_hermes_os --ref origin/main
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from backend.maj.composants import INSTALLATION, _git, version_au_commit

SERVICE_BACKEND = "hermes-os-backend.service"
SERVICE_FRONTEND = "hermes-os-frontend.service"
SANTE = "http://127.0.0.1:8000/api/v1/health"
VERSION_URL = "http://127.0.0.1:8000/api/v1/version"
DELAI_DEMARRAGE_S = 240


def _journal(message: str) -> None:
    from backend.maj import centre

    centre.noter(message)


def _systemctl(*args: str) -> None:
    subprocess.run(["systemctl", "--user", *args], check=True, timeout=120)


def attendre_sante(version_attendue: str = "", delai: float = DELAI_DEMARRAGE_S) -> tuple[bool, str]:
    fin = time.monotonic() + delai
    derniere = "aucune réponse"
    while time.monotonic() < fin:
        try:
            with urllib.request.urlopen(SANTE, timeout=5) as r:  # noqa: S310 — boucle locale
                if r.status == 200:
                    if not version_attendue:
                        return True, "backend sain"
                    with urllib.request.urlopen(VERSION_URL, timeout=5) as v:  # noqa: S310
                        servie = json.loads(v.read()).get("version", "")
                    if servie == version_attendue:
                        return True, f"backend sain, version {servie} servie"
                    derniere = f"version servie {servie!r}, attendue {version_attendue!r}"
        except Exception as exc:  # noqa: BLE001 — pas encore prêt
            derniere = str(exc)
        time.sleep(3)
    return False, f"backend non sain après {int(delai)} s : {derniere}"


def synchroniser(depart: str, cible: str, depot: Path) -> list[str]:
    faits = []
    if _git(depot, "diff", "--name-only", depart, cible, "--", "requirements.txt"):
        subprocess.run([str(depot / ".venv" / "bin" / "python"), "-m", "pip", "install", "-q", "-r",
                        "requirements.txt"], cwd=depot, check=True, timeout=1800)
        faits.append("requirements.txt")
    if _git(depot, "diff", "--name-only", depart, cible, "--", "frontend/package-lock.json"):
        subprocess.run(["npm", "ci", "--prefix", "frontend"], cwd=depot, check=True, timeout=1800)
        faits.append("frontend/package-lock.json")
    return faits


class _Verdict:
    def __init__(self, sain: bool, resume: str) -> None:
        self.sain, self._resume = sain, resume

    def resume(self) -> str:
        return self._resume


def appliquer(ref: str = "origin/main", depot: Path = INSTALLATION) -> tuple[bool, str]:
    from backend.maj.mise_a_jour import MiseAJour

    _git(depot, "fetch", "--quiet", "--tags", "origin", timeout=120)
    if _git(depot, "status", "--porcelain", "--untracked-files=no"):
        return False, "refusé : des fichiers suivis sont modifiés (rien n'a été touché)"
    depart = _git(depot, "rev-parse", "HEAD")
    cible = _git(depot, "rev-parse", f"{ref}^{{commit}}")
    if depart == cible:
        return True, f"déjà à jour ({depart[:9]})"
    if subprocess.run(["git", "merge-base", "--is-ancestor", depart, cible], cwd=depot).returncode != 0:
        return False, f"refusé : {ref} n'est pas une avance rapide depuis {depart[:9]}"
    vers = version_au_commit(depot, cible)
    frontend_touche = bool(_git(depot, "diff", "--name-only", depart, cible, "--", "frontend/package-lock.json"))
    _journal(f"Hermes OS : {depart[:9]} → {cible[:9]} ({vers})")

    def installer() -> None:
        _journal("avance rapide du code")
        _git(depot, "merge", "--ff-only", "--quiet", cible)
        faits = synchroniser(depart, cible, depot)
        if faits:
            _journal("dépendances réinstallées : " + ", ".join(faits))

    def valider() -> _Verdict:
        _journal("redémarrage du backend sur le nouveau code")
        _systemctl("restart", SERVICE_BACKEND)
        if frontend_touche:
            _systemctl("restart", SERVICE_FRONTEND)
        ok, message = attendre_sante(vers)
        if not ok:
            # Arrêté AVANT la restauration de l'état par MiseAJour.
            _journal("nouveau backend non sain, arrêt avant restauration de l'état")
            subprocess.run(["systemctl", "--user", "stop", SERVICE_BACKEND], timeout=120)
        return _Verdict(ok, message)

    _journal("sauvegarde de l'état")
    issue = MiseAJour(installer=installer, valider=valider, installation=depot).appliquer(None, vers=vers)
    if issue.reussie:
        return True, f"{depart[:9]} → {cible[:9]} : {issue.resume()}"

    _journal("retour au code de départ")
    if _git(depot, "rev-parse", "HEAD") != depart:
        _git(depot, "reset", "--hard", "--quiet", depart)
        try:
            synchroniser(cible, depart, depot)
        except Exception as exc:  # noqa: BLE001 — dit, jamais avalé
            _journal(f"dépendances non resynchronisées : {exc}")
    _systemctl("restart", SERVICE_BACKEND)
    # `valider` l'a arrêté, et systemd arrête alors le cockpit (PartOf) sans le relancer ensuite : la page restait morte.
    _systemctl("restart" if frontend_touche else "start", SERVICE_FRONTEND)
    ok, message = attendre_sante()
    etat = "backend ancien sain" if ok else f"ATTENTION — {message}"
    return False, f"revenu à {depart[:9]} ({etat}) : {issue.resume()}"


def main(argv: list[str]) -> int:
    from backend.maj import centre

    p = argparse.ArgumentParser()
    p.add_argument("--ref", default="origin/main")
    args = p.parse_args(argv[1:])
    try:
        ok, message = appliquer(args.ref)
    except Exception as exc:  # noqa: BLE001
        ok, message = False, f"interrompue : {exc}"
    centre.terminer_composant("hermes_os", ok, message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
