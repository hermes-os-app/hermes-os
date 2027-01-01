"""Travailler sur un dépôt existant sans toucher à la branche de l'opérateur (A4, E2 de la Factory v4).

Le travail tourne dans un **git worktree** sur sa propre branche `factory/<id>`, rangé sous `<dépôt>/.hermes/worktrees/`
(dans la racine du projet, donc dans ce qu'Aegis accorde au projet, et exclu de git par `.git/info/exclude`, jamais par un
`.gitignore` suivi). L'opérateur voit le diff, puis clique « Fusionner » : la fusion est d'abord **simulée** par
`git merge-tree`, sans rien écrire ; sur conflit elle est refusée avec la liste des fichiers, et le dépôt reste tel quel.

Un refus de l'opérateur, avec son motif, devient un retour qui prime sur ce que la Factory déduit seule (F4,
`memoire.noter_retour`).

Toutes les commandes git sont des argv fixes construits ici, sans shell ; les noms de branche viennent de l'identifiant du
travail, nettoyé.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("hermes_os.factory.fusion")

DOSSIER = ".hermes/worktrees"
#: Ce que l'atelier pose dans un workspace et qui ne doit jamais entrer dans un commit de la Factory.
EXCLUS = (".hermes/", "node_modules/", "__pycache__/", ".venv/")
DIFF_MAX = 200_000
_DELAI_S = 60


class FusionErreur(RuntimeError):
    pass


def _git(dossier: str | Path, *args: str, verifier: bool = True) -> subprocess.CompletedProcess:
    from backend.security import git_sur

    try:
        env = git_sur.environnement(dossier)
    except git_sur.DepotPiege as exc:
        raise FusionErreur(str(exc)) from exc
    p = subprocess.run(["git", *git_sur.arguments(args)], cwd=str(dossier), env=env, capture_output=True, text=True,  # noqa: S603 — argv fixe
                       timeout=_DELAI_S, encoding="utf-8", errors="replace", shell=False)
    if verifier and p.returncode != 0:
        raise FusionErreur(f"git {' '.join(args[:3])} : {(p.stderr or p.stdout).strip()[-400:]}")
    return p


def _propre(tid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", tid)[:60] or "travail"


def est_depot_existant(workspace: str) -> bool:
    """Un dépôt git avec au moins un commit : il a une histoire et une branche à protéger."""
    if not (Path(workspace) / ".git").exists():
        return False
    return _git(workspace, "rev-parse", "--verify", "HEAD", verifier=False).returncode == 0


def _fichier_etat(racine: Path, tid: str) -> Path:
    return racine / DOSSIER / f"{_propre(tid)}.json"


def _exclure(racine: Path) -> None:
    commun = Path(_git(racine, "rev-parse", "--git-common-dir").stdout.strip())
    exclude = (commun if commun.is_absolute() else racine / commun) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    present = exclude.read_text(encoding="utf-8").splitlines() if exclude.exists() else []
    manquants = [e for e in EXCLUS if e not in present]
    if manquants:
        with exclude.open("a", encoding="utf-8") as f:
            f.write("\n# Hermes OS Factory\n" + "\n".join(manquants) + "\n")


def preparer(racine_depot: str, tid: str) -> dict[str, Any]:
    """Crée le worktree du travail et rend l'état (`worktree`, `branche`, `branche_operateur`, `base`)."""
    racine = Path(racine_depot).resolve()
    nom = _propre(tid)
    branche, chemin = f"factory/{nom}", racine / DOSSIER / nom
    _exclure(racine)
    operateur = _git(racine, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    base = _git(racine, "rev-parse", "HEAD").stdout.strip()
    if not chemin.exists():
        chemin.parent.mkdir(parents=True, exist_ok=True)
        _git(racine, "worktree", "add", "-b", branche, str(chemin), base)
    etat = {"racine": str(racine), "worktree": str(chemin), "branche": branche, "branche_operateur": operateur,
            "base": base, "cree": time.time(), "statut": "ouvert"}
    _fichier_etat(racine, tid).write_text(json.dumps(etat, indent=1), encoding="utf-8")
    logger.info("worktree %s sur %s (base %s, branche de l'opérateur %s)", chemin, branche, base[:8], operateur)
    return etat


def etat_de(workspace: str, tid: str) -> Optional[dict[str, Any]]:
    """L'état de fusion d'un travail dont `workspace` est le worktree, ou None (projet neuf)."""
    w = Path(workspace).resolve()
    if w.parent.name != "worktrees" or w.parent.parent.name != ".hermes":
        return None
    f = _fichier_etat(w.parent.parent.parent, tid)
    return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None


def adopter(workspace: str, ancien: str, nouveau: str) -> bool:
    """Une suite reprend la branche du travail d'avant : la même, avec son point de départ, pour que la fusion porte les deux.
    L'ancien ne la fusionne plus, il renvoie à sa suite. Faux si la branche est déjà fusionnée ou refusée."""
    etat = etat_de(workspace, ancien)
    if etat is None or etat["statut"] != "ouvert" or not Path(etat["worktree"]).is_dir():
        return False
    _ecrire(etat, nouveau)
    _ecrire({**etat, "statut": "repris", "repris_par": nouveau}, ancien)
    return True


def _ecrire(etat: dict[str, Any], tid: str) -> None:
    _fichier_etat(Path(etat["racine"]), tid).write_text(json.dumps(etat, indent=1), encoding="utf-8")


def fixer(etat: dict[str, Any], titre: str) -> Optional[str]:
    """Commite sur la branche du travail ce qui n'y est pas encore ; rend le sha, ou None si rien à fixer."""
    w = etat["worktree"]
    _git(w, "add", "-A")
    if _git(w, "diff", "--cached", "--quiet", verifier=False).returncode == 0:
        return None
    _git(w, "-c", "user.name=Hermes OS Factory", "-c", "user.email=factory@hermes-os.local",
         "commit", "-q", "-m", f"Factory : {titre}"[:200])
    return _git(w, "rev-parse", "HEAD").stdout.strip()


def diff(etat: dict[str, Any], titre: str) -> dict[str, Any]:
    """Le diff de la branche du travail contre la base : fichiers (+/-) et patch, borné."""
    fixer(etat, titre)
    w, plage = etat["worktree"], f"{etat['base']}...{etat['branche']}"
    fichiers = []
    for ligne in _git(w, "diff", "--numstat", plage).stdout.splitlines():
        plus, moins, nom = (ligne.split("\t", 2) + ["", "", ""])[:3]
        fichiers.append({"fichier": nom, "ajouts": None if plus == "-" else int(plus),
                         "retraits": None if moins == "-" else int(moins)})
    patch = _git(w, "diff", plage).stdout
    return {"branche": etat["branche"], "vers": etat["branche_operateur"], "base": etat["base"][:12],
            "fichiers": fichiers, "patch": patch[:DIFF_MAX], "tronque": len(patch) > DIFF_MAX, "statut": etat["statut"]}


def conflits(etat: dict[str, Any]) -> list[str]:
    """Les fichiers en conflit si l'on fusionnait maintenant ; rien n'est écrit (`git merge-tree`)."""
    p = _git(etat["racine"], "merge-tree", "--write-tree", "--name-only", "--no-messages",
             etat["branche_operateur"], etat["branche"], verifier=False)
    if p.returncode == 0:
        return []
    if p.returncode == 1:
        return [l for l in p.stdout.splitlines()[1:] if l.strip()]
    raise FusionErreur(f"simulation de fusion impossible : {(p.stderr or p.stdout).strip()[-300:]}")


def fusionner(etat: dict[str, Any], tid: str, titre: str, *, aegis: Any = None, projet_id: Optional[str] = None) -> dict[str, Any]:
    """Fusionne la branche du travail dans celle de l'opérateur, au clic. Refuse sans rien écrire en cas de conflit."""
    if etat["statut"] != "ouvert":
        return {"fusionne": False, "raison": f"travail déjà {etat['statut']}"}
    racine = etat["racine"]
    fixer(etat, titre)
    actuelle = _git(racine, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if actuelle != etat["branche_operateur"]:
        return {"fusionne": False, "raison": f"le dépôt est sur `{actuelle}`, le travail visait `{etat['branche_operateur']}` : "
                                             "reviens sur cette branche, puis fusionne"}
    suivis = [l for l in _git(racine, "status", "--porcelain", "--untracked-files=no").stdout.splitlines() if l.strip()]
    if suivis:
        return {"fusionne": False, "raison": "des modifications non commitées dans le dépôt : " + ", ".join(l[3:] for l in suivis[:8])}
    en_conflit = conflits(etat)
    if en_conflit:
        return {"fusionne": False, "conflits": en_conflit,
                "raison": "conflit avec la branche de l'opérateur, rien n'a été écrit : " + ", ".join(en_conflit[:8])}
    if aegis is not None:
        from backend.security.aegis_engine import ActionRequest, Verdict
        from backend.tools.git_tools import is_protected_branch

        decision = aegis.evaluate(ActionRequest(
            action_type="git_critical" if is_protected_branch(etat["branche_operateur"]) else "git_operation",
            description=f"Fusion du travail Factory {tid} dans {etat['branche_operateur']}", target_path=racine,
            requesting_agent="atlas", project_id=projet_id, discriminants=(("branche", etat["branche_operateur"]),)))
        if decision.verdict is not Verdict.ALLOW:
            return {"fusionne": False, "raison": f"Aegis : {decision.verdict.value} — {decision.reason}"}
    _git(racine, "-c", "user.name=Hermes OS Factory", "-c", "user.email=factory@hermes-os.local",
         "merge", "--no-ff", "-q", "-m", f"Fusion Factory : {titre}"[:200], etat["branche"])
    sha = _git(racine, "rev-parse", "HEAD").stdout.strip()
    _clore(etat, tid, "fusionne", supprimer_branche="-d")
    return {"fusionne": True, "commit": sha, "branche": etat["branche_operateur"]}


def refuser(etat: dict[str, Any], tid: str) -> dict[str, Any]:
    """Abandonne la branche du travail ; le dépôt de l'opérateur n'a jamais été touché."""
    if etat["statut"] != "ouvert":
        return {"refuse": False, "raison": f"travail déjà {etat['statut']}"}
    _clore(etat, tid, "refuse", supprimer_branche="-D")
    return {"refuse": True}


def _clore(etat: dict[str, Any], tid: str, statut: str, *, supprimer_branche: str) -> None:
    racine = etat["racine"]
    _git(racine, "worktree", "remove", "--force", etat["worktree"], verifier=False)
    _git(racine, "branch", supprimer_branche, etat["branche"], verifier=False)
    etat.update(statut=statut, clos=time.time())
    _ecrire(etat, tid)
