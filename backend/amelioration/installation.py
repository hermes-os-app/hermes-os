"""L'installation d'une amélioration, dans son propre processus (`service._lancer`).

Ce qui est essayé est exactement ce qui est installé : la fusion se fait dans un dossier à part, la suite passe dessus, et le code en
service avance sur ce commit précis, sans refaire la fusion. Si le code en service a bougé entre-temps, on s'arrête.

Ne jamais importer `backend.main` ici : cet import marque les campagnes vivantes comme interrompues.
"""
from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from backend.amelioration import defauts
from backend.amelioration import service as s

DELAI_SUITE_S = 45 * 60
SERVICE = "hermes-os-backend.service"
SANTE = "http://127.0.0.1:8000/api/v1/health"


class Arret(RuntimeError):
    """On s'arrête sans avoir rien installé ; le message est pour l'opérateur."""


def _suite(cmd: list[str], dossier: Path, nom: str) -> None:
    try:
        r = subprocess.run(cmd, cwd=dossier, capture_output=True, text=True, timeout=DELAI_SUITE_S, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as e:
        raise Arret(f"{nom} : pas fini après {DELAI_SUITE_S // 60} min") from e
    if r.returncode:
        raise Arret(f"{nom} : échec\n" + (r.stdout + "\n" + r.stderr).strip()[-4000:])


def _tester_un_fichier(dossier: Path, test: str) -> int:
    try:
        return subprocess.run([str(dossier / ".venv/bin/python"), "-m", "pytest", "-q", "-x", "-W", "ignore", test], cwd=dossier,
                              capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace").returncode
    except subprocess.TimeoutExpired:
        return -1


def _voit_les_pannes(dossier: Path) -> None:
    if rates := defauts.manques(dossier, _tester_un_fichier):
        raise Arret("suite verte, mais elle ne voit plus une panne posée exprès : " + " ; ".join(rates))


def essayer(ident: str) -> str:
    """Le commit fusionné et vérifié, prêt à devenir le code en service."""
    a, c = s.lire(ident), s.copie()
    essai = c.parent / f".hermes-os-essai-{ident}"
    s.git(c, "fetch", "-q", "origin", "main", delai=600)
    tete = s.git(c, "rev-parse", "FETCH_HEAD").stdout.strip()
    s.git(c, "worktree", "add", "-q", "--detach", str(essai), tete)
    try:
        r = s.git(essai, "merge", "--no-ff", "-m", f"auto(chat): {a['titre']}\n\nProposé par l'assistant, installé par l'opérateur ({ident}).",
                  a["branche"], verifier=False)
        if r.returncode:
            raise Arret("le code en service a changé aux mêmes endroits : l'amélioration est à reprendre sur la version d'aujourd'hui")
        # Relu sur le commit lui-même : la copie a pu changer depuis le clic.
        noms = [ligne.partition("\t") for ligne in s.git(essai, "diff", "--name-status", "--no-renames", tete, "HEAD").stdout.splitlines()]
        fichiers = [{"chemin": n, "etat": s._ETATS.get(e[:1], "modifié")} for e, _, n in noms]
        if bloque := s.refus(fichiers):
            raise Arret(" ; ".join(bloque))
        s.relier(essai)
        if any(f["chemin"].startswith("frontend/") for f in fichiers):
            s.noter(ident, etape="Contrôle de l'écran")
            _suite(["npx", "tsc", "--noEmit"], essai / "frontend", "types de l'écran")
            _suite(["npx", "vitest", "run"], essai / "frontend", "tests de l'écran")
        s.noter(ident, etape="Suite de tests complète, environ 15 min")
        _suite([str(essai / ".venv/bin/python"), "-m", "pytest", "-q", "-W", "ignore"], essai, "suite de tests")
        s.noter(ident, etape="La suite voit-elle encore les pannes ?")
        _voit_les_pannes(essai)
        return s.git(essai, "rev-parse", "HEAD").stdout.strip()
    finally:
        s.git(c, "worktree", "remove", "--force", str(essai), verifier=False)


def redemarrer() -> bool:
    subprocess.run(["systemctl", "--user", "restart", SERVICE], check=False, timeout=120)
    return en_vie()


def en_vie(delai: float = 150) -> bool:
    """Trois réponses de suite : un service qui tombe et repart en boucle répond parfois une fois."""
    fin, suite = time.monotonic() + delai, 0
    while time.monotonic() < fin:
        try:
            with urllib.request.urlopen(SANTE, timeout=5) as r:
                suite = suite + 1 if r.status == 200 else 0
        except OSError:
            suite = 0
        if suite >= 3:
            return True
        time.sleep(3)
    return False


def poser(ident: str, commit: str) -> None:
    depot = s.depot()
    if s.git(depot, "branch", "--show-current").stdout.strip() != "main":
        raise Arret("le code en service n'est pas sur sa branche principale")
    if s.git(depot, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise Arret("le code en service a des modifications non enregistrées : une autre session y travaille")
    if raison := s.occupe():
        raise Arret(f"tests verts, mais {raison} : relance l'installation quand ce sera fini")
    avant = s.git(depot, "rev-parse", "HEAD").stdout.strip()
    if s.git(depot, "rev-parse", f"{avant}^{{commit}}").stdout.strip() != s.git(s.copie(), "rev-parse", f"{commit}^1").stdout.strip():
        raise Arret("tests verts, mais le code en service a changé pendant l'essai : relance l'installation")
    s.noter(ident, etat="installation", etape="Installation et redémarrage")
    s.git(depot, "fetch", "-q", str(s.copie()), commit)
    s.git(depot, "merge", "--ff-only", "-q", commit)
    s.noter(ident, commit=commit, avant=avant)
    if redemarrer():
        s.noter(ident, etat="installee", etape="", fin=time.time())
        return
    revenir(ident, commit)
    s.noter(ident, etat="refusee", etape="", fin=time.time(), raison="Hermes OS ne répondait plus après l'installation : la version d'avant est revenue")


def revenir(ident: str, commit: str) -> bool:
    """Un commit qui défait, jamais une histoire effacée : ce qui a été essayé reste lisible."""
    s.git(s.depot(), "revert", "-m", "1", "--no-edit", commit)
    return redemarrer()


def _annoncer(ident: str) -> None:
    from backend.security.jeton_api import jeton

    try:
        urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:8000/api/v1/ameliorations/{ident}/annoncer", method="POST",
                                                      headers={"X-Hermes-Token": jeton()}), timeout=15)
    except OSError:
        pass  # la carte du chat relit l'état d'elle-même


def main(geste: str, ident: str) -> int:
    try:
        if geste == "annuler":
            vivant = revenir(ident, s.lire(ident)["commit"])
            s.noter(ident, etat="annulee", etape="", fin=time.time(), raison="" if vivant else "la version d'avant est revenue, mais Hermes OS ne répond pas")
        else:
            poser(ident, essayer(ident))
    except Exception as e:  # noqa: BLE001 - toute panne doit laisser un état lisible, pas « essai » pour toujours
        texte = str(e) or type(e).__name__
        # Annuler a échoué : l'amélioration est toujours là. Installer a échoué avant d'écrire : rien n'a changé.
        s.noter(ident, etat="installee" if geste == "annuler" else "refusee", etape="", fin=time.time(), raison=texte.splitlines()[0][:400], journal=texte[-4000:])
    _annoncer(ident)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
