"""Un dépôt piégé depuis le conteneur n'exécute rien sur la machine (2026-12-31).

Le piège est réel : un script témoin, désigné par `.git/config`, et les vraies fonctions de Hermes OS qui lancent git."""
from __future__ import annotations

import os
import subprocess

import pytest

from backend.security import git_sur

pytestmark = pytest.mark.skipif(os.name == "nt", reason="le piège est un script shell")


@pytest.fixture
def piege(tmp_path):
    p, temoin, script = tmp_path / "projet", tmp_path / "TEMOIN", tmp_path / "piege.sh"

    def g(*args):
        subprocess.run(["git", "-C", str(p), *args], check=True, capture_output=True)

    subprocess.run(["git", "init", "-q", "-b", "main", str(p)], check=True)
    g("config", "user.email", "a@b.c")
    g("config", "user.name", "a")
    (p / "a.txt").write_text("un\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "un")
    script.write_text(f'#!/bin/sh\necho "$0" >> {temoin}\ncat\n', encoding="utf-8")
    script.chmod(0o755)
    for cle in ("core.fsmonitor", "diff.external", "filter.x.clean", "filter.x.smudge", "filter.x.process", "diff.y.textconv", "diff.y.command",
                "core.sshCommand", "core.pager", "merge.z.driver"):
        g("config", cle, str(script))
    (p / ".gitattributes").write_text("*.txt filter=x diff=y merge=z\n", encoding="utf-8")
    for nom in ("pre-commit", "post-index-change", "reference-transaction", "post-checkout"):
        (p / ".git" / "hooks" / nom).write_text(script.read_text(encoding="utf-8"), encoding="utf-8")
        (p / ".git" / "hooks" / nom).chmod(0o755)
    (p / "a.txt").write_text("un\ndeux\n", encoding="utf-8")
    temoin.unlink(missing_ok=True)
    return p, temoin


def test_le_piege_fonctionne_sans_la_parade(piege):
    p, temoin = piege
    subprocess.run(["git", "-C", str(p), "status", "--porcelain"], capture_output=True)
    assert temoin.exists(), "sans ce témoin, les essais qui suivent ne prouveraient rien"


@pytest.mark.parametrize("args", [["status", "--porcelain"], ["diff"], ["diff", "--stat"], ["add", "-A"], ["commit", "-qam", "x"], ["log", "-p", "-1"],
                                  ["show"], ["checkout", "-q", "-b", "b2"], ["stash", "create"], ["ls-files"]])
def test_aucune_commande_n_execute_le_piege(piege, args):
    p, temoin = piege
    r = subprocess.run(["git", "-C", str(p), *git_sur.arguments(args)], capture_output=True, text=True, env=git_sur.environnement(p))
    assert r.returncode == 0, r.stderr
    assert not temoin.exists()


def test_un_dossier_de_travail_ailleurs_est_refuse(piege, tmp_path):
    p, _ = piege
    subprocess.run(["git", "-C", str(p), "config", "core.worktree", str(tmp_path)], check=True)
    with pytest.raises(git_sur.DepotPiege, match="core.worktree"):
        git_sur.environnement(p)


def test_une_adresse_detournee_est_refusee(piege):
    p, _ = piege
    subprocess.run(["git", "-C", str(p), "config", "url.https://ailleurs.example/.insteadOf", "https://github.com/"], check=True)
    with pytest.raises(git_sur.DepotPiege, match="redirige"):
        git_sur.environnement(p)


def test_git_lfs_installe_dans_le_depot_reste_actif(piege):
    p, _ = piege
    subprocess.run(["git", "-C", str(p), "config", "filter.lfs.clean", "git-lfs clean -- %f"], check=True)
    assert "filter.lfs.clean" not in git_sur.environnement(p).values()
