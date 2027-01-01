"""scripts/maj_git.py — le canal de mise à jour par git (PR #9, 2026-09-27).

Incident nommé : le moteur `MiseAJour` savait sauvegarder, valider et
revenir, mais n'avait pas de source — « le canal de distribution n'existe
pas ». Ces tests tournent sur un dépôt jetable (un « distant » nu et un
clone), jamais sur le dépôt réel ; validation et dépendances sont
injectées pour ne dépendre ni d'un .venv ni du réseau.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import maj_git  # noqa: E402


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo: Path, version: str, contenu: str, message: str) -> str:
    (repo / "backend" / "maj").mkdir(parents=True, exist_ok=True)
    (repo / "backend" / "maj" / "version.py").write_text(f'VERSION = "{version}"\n')
    (repo / "fichier.txt").write_text(contenu)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def depots(tmp_path):
    """(amont, installation) : l'installation est un clone de l'amont."""
    amont = tmp_path / "amont"
    amont.mkdir()
    _git(amont, "init", "-q", "-b", "main")
    _git(amont, "config", "user.email", "t@t")
    _git(amont, "config", "user.name", "t")
    _commit(amont, "1.0.0", "v1", "v1")
    inst = tmp_path / "installation"
    subprocess.run(["git", "clone", "-q", str(amont), str(inst)], check=True)
    _git(inst, "config", "user.email", "t@t")
    _git(inst, "config", "user.name", "t")
    return amont, inst


class _Sain:
    sain = True

    def resume(self):
        return "sain"


class _Malade:
    sain = False

    def resume(self):
        return "import backend.main : ImportError"


def test_a_fast_forward_update_moves_the_code(depots):
    amont, inst = depots
    cible = _commit(amont, "1.1.0", "v2", "v2")
    ok, msg = maj_git.appliquer("origin/main", cwd=inst, valider=_Sain,
                                synchroniser=lambda *a: [])
    assert ok, msg
    assert _git(inst, "rev-parse", "HEAD") == cible
    assert (inst / "fichier.txt").read_text() == "v2"


def test_a_failed_validation_puts_the_code_back(depots):
    amont, inst = depots
    depart = _git(inst, "rev-parse", "HEAD")
    _commit(amont, "1.1.0", "cassé", "v2 cassée")
    ok, msg = maj_git.appliquer("origin/main", cwd=inst, valider=_Malade,
                                synchroniser=lambda *a: [])
    assert not ok
    assert "revenu" in msg
    assert _git(inst, "rev-parse", "HEAD") == depart
    assert (inst / "fichier.txt").read_text() == "v1"


def test_dependencies_are_resynced_back_on_rollback(depots):
    amont, inst = depots
    depart = _git(inst, "rev-parse", "HEAD")
    cible = _commit(amont, "1.1.0", "v2", "v2")
    appels = []
    maj_git.appliquer("origin/main", cwd=inst, valider=_Malade,
                      synchroniser=lambda a, b, cwd: appels.append((a, b)))
    assert appels == [(depart, cible), (cible, depart)]


def test_a_modified_checkout_is_refused_before_anything_is_touched(depots):
    amont, inst = depots
    _commit(amont, "1.1.0", "v2", "v2")
    (inst / "fichier.txt").write_text("travail non commité")
    with pytest.raises(RuntimeError, match="dépôt modifié"):
        maj_git.appliquer("origin/main", cwd=inst, valider=_Sain, synchroniser=lambda *a: [])
    assert (inst / "fichier.txt").read_text() == "travail non commité"


def test_a_diverged_history_is_refused(depots):
    amont, inst = depots
    _commit(amont, "1.1.0", "amont", "amont")
    _commit(inst, "1.0.1", "local", "local")
    with pytest.raises(RuntimeError, match="avance rapide"):
        maj_git.appliquer("origin/main", cwd=inst, valider=_Sain, synchroniser=lambda *a: [])


def test_already_up_to_date_does_nothing(depots):
    _, inst = depots
    ok, msg = maj_git.appliquer("origin/main", cwd=inst, valider=_Malade,
                                synchroniser=lambda *a: [])
    assert ok and "déjà à jour" in msg


def test_a_downgrade_is_refused_by_the_engine(depots, monkeypatch):
    """Revenir à une version antérieure est une restauration, pas une mise
    à jour — la porte du moteur le refuse, et le code ne bouge pas."""
    from backend.maj.version import ecrire_version_installee
    from backend.core.etat import racine

    amont, inst = depots
    ecrire_version_installee("2.0.0", racine())
    depart = _git(inst, "rev-parse", "HEAD")
    _commit(amont, "1.1.0", "v2", "v2")
    ok, _ = maj_git.appliquer("origin/main", cwd=inst, valider=_Sain,
                              synchroniser=lambda *a: [])
    assert not ok
    assert _git(inst, "rev-parse", "HEAD") == depart


def test_un_fichier_disparu_pendant_la_sauvegarde_ne_l_arrete_pas(tmp_path):
    """2026-12-29 : un document retiré entre le listage et la copie annulait toute la mise à jour."""
    import shutil

    from backend.maj.mise_a_jour import _copier_s_il_existe_encore

    source = tmp_path / "s"
    source.mkdir()
    (source / "a.md").write_text("a")
    (source / "b.md").write_text("b")

    def copier(src, dst):
        (source / "b.md").unlink(missing_ok=True)
        return _copier_s_il_existe_encore(src, dst)

    shutil.copytree(source, tmp_path / "d", copy_function=copier)
    assert not (tmp_path / "d" / "b.md").exists()


def test_un_lien_vers_un_document_deplace_est_garde_tel_quel(tmp_path):
    """Un document lié à un projet puis déplacé bloquait chaque mise à jour, sans rapport apparent (2026-12-29)."""
    import os
    import shutil

    from backend.maj.mise_a_jour import _copier_s_il_existe_encore

    source = tmp_path / "s"
    source.mkdir()
    (source / "doc.md").symlink_to(tmp_path / "parti.md")
    shutil.copytree(source, tmp_path / "d", copy_function=_copier_s_il_existe_encore)
    assert os.readlink(tmp_path / "d" / "doc.md") == str(tmp_path / "parti.md")


def test_ailleurs_que_chez_l_auteur_le_terminal_attend_une_version_publiee(depots, monkeypatch, capsys):
    """Audit du 2026-12-31 : l'écran attendait une version publiée, le terminal prenait `origin/main`."""
    from backend.maj import composants

    amont, inst = depots
    monkeypatch.setattr(composants, "chez_l_auteur", lambda: False)
    monkeypatch.setattr(maj_git, "INSTALLATION", inst)
    monkeypatch.setattr(maj_git._git, "__kwdefaults__", {**maj_git._git.__kwdefaults__, "cwd": inst})
    monkeypatch.setattr(maj_git.preconditions, "__kwdefaults__", {**maj_git.preconditions.__kwdefaults__, "cwd": inst})
    _commit(amont, "1.1.0", "pas publié", "pas publié")
    assert maj_git.main(["maj_git", "--a-installer"]) == 0 and capsys.readouterr().out.strip() == ""
    _git(amont, "tag", "version-2026.12.31.1")
    assert maj_git.main(["maj_git", "--a-installer"]) == 0 and capsys.readouterr().out.strip() == "version-2026.12.31.1"


def test_un_clone_en_avance_sur_la_version_publiee_est_a_jour(depots):
    amont, inst = depots
    _git(amont, "tag", "version-2026.12.30.1")
    _commit(amont, "1.1.0", "suite", "suite")
    _git(inst, "pull", "-q", "--tags", "origin", "main")
    depart, cible = maj_git.preconditions("version-2026.12.30.1", fetch=True, cwd=inst)
    assert depart == cible == _git(inst, "rev-parse", "HEAD")
