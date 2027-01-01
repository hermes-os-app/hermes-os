"""PR #9 — l'intégration Omarchy s'installe, se remplace et revient en
arrière dans un $HOME jetable (2026-09-27).

Deux incidents nommés :

* install.sh écrasait lanceurs, units et entrée de menu sans rien garder —
  une mise à jour ratée de l'intégration n'avait pas de chemin retour ;
* uninstall.sh portait sa propre liste, qui avait oublié
  hermes-os-embedding : le service n'était ni arrêté ni retiré.

Les scripts réels tournent ici, avec HERMES_OS_SKIP_SYSTEMCTL=1 : un
`systemctl --user` parle au gestionnaire réel de l'opérateur quel que soit
$HOME, et un test ne doit jamais recharger ni arrêter ses services.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging" / "omarchy"


def _run(home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home), "HERMES_OS_SKIP_SYSTEMCTL": "1"}
    env.pop("XDG_STATE_HOME", None)
    return subprocess.run(["bash", *args], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=60)


def _targets(home: Path) -> list[Path]:
    out = subprocess.run(
        ["bash", "-c", f'source "{PACKAGING}/targets.sh"; integration_paths'],
        env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, check=True,
    ).stdout.split()
    return [Path(p) for p in out]


@pytest.fixture
def home(tmp_path) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    return h


def test_fresh_install_writes_every_target(home):
    r = _run(home, str(PACKAGING / "install.sh"))
    assert r.returncode == 0, r.stderr
    manquants = [p for p in _targets(home) if not (p.exists() or p.is_symlink())]
    assert manquants == []


def test_rollback_after_a_first_install_removes_what_it_added(home):
    _run(home, str(PACKAGING / "install.sh"))
    r = _run(home, str(PACKAGING / "install.sh"), "--rollback")
    assert r.returncode == 0, r.stderr
    restes = [p for p in _targets(home) if p.exists() or p.is_symlink()]
    assert restes == []


def test_rollback_restores_the_previous_integration_byte_for_byte(home):
    _run(home, str(PACKAGING / "install.sh"))
    unit = home / ".config/systemd/user/hermes-os-backend.service"
    env = home / ".config/hermes-os/environment"
    unit.write_text("[Unit]\nDescription=version précédente\n")
    env.write_text(env.read_text() + "MA_VALEUR=gardée\n")
    avant_unit, avant_env = unit.read_text(), env.read_text()

    _run(home, str(PACKAGING / "install.sh"))  # the "update"
    assert unit.read_text() != avant_unit

    r = _run(home, str(PACKAGING / "install.sh"), "--rollback")
    assert r.returncode == 0, r.stderr
    assert unit.read_text() == avant_unit
    assert env.read_text() == avant_env


def test_the_operators_environment_survives_an_update(home):
    _run(home, str(PACKAGING / "install.sh"))
    env = home / ".config/hermes-os/environment"
    env.write_text(env.read_text().replace("HERMES_BACKEND_PORT=8000", "HERMES_BACKEND_PORT=8123"))
    _run(home, str(PACKAGING / "install.sh"))
    assert "HERMES_BACKEND_PORT=8123" in env.read_text()


def test_rollback_without_any_backup_says_so(home):
    r = _run(home, str(PACKAGING / "install.sh"), "--rollback")
    assert r.returncode != 0
    assert "Aucune sauvegarde" in r.stderr


def test_backups_are_bounded(home):
    for _ in range(8):
        _run(home, str(PACKAGING / "install.sh"))
    sauvegardes = list((home / ".local/state/hermes-os/integration").iterdir())
    assert len(sauvegardes) == 5


def test_uninstall_removes_every_target_including_embedding(home):
    _run(home, str(PACKAGING / "install.sh"))
    assert (home / ".local/bin/hermes-os-embedding").is_symlink()
    r = _run(home, str(PACKAGING / "uninstall.sh"))
    assert r.returncode == 0, r.stderr
    restes = [p for p in _targets(home) if p.exists() or p.is_symlink()]
    assert restes == []


def test_a_shared_state_dir_never_mixes_two_homes(tmp_path):
    """Incident du 2026-09-27 : des installations dans des HOME jetables,
    qui héritaient du vrai XDG_STATE_HOME, ont déposé cinq sauvegardes dans
    le vrai répertoire d'état. Leurs manifestes disent « absent » partout :
    un vrai --rollback aurait supprimé les vrais lanceurs, et la purge à
    cinq aurait évincé les vraies sauvegardes."""
    etat = tmp_path / "state"
    vrai, jetable = tmp_path / "vrai", tmp_path / "jetable"
    vrai.mkdir()
    jetable.mkdir()

    def run(home, *args):
        env = {**os.environ, "HOME": str(home), "HERMES_OS_SKIP_SYSTEMCTL": "1",
               "XDG_STATE_HOME": str(etat)}
        return subprocess.run(["bash", str(PACKAGING / "install.sh"), *args], cwd=ROOT,
                              env=env, capture_output=True, text=True, timeout=60)

    run(vrai)
    run(vrai)  # sa sauvegarde : tout « present »
    for _ in range(6):  # plus que KEEP_BACKUPS
        run(jetable)
    dossiers = [d for d in (etat / "hermes-os" / "integration").iterdir()]
    a_vrai = [d for d in dossiers if (d / "home").read_text().strip() == str(vrai)]
    assert len(a_vrai) == 2, "la purge du HOME jetable a touché celles du vrai"

    r = run(vrai, "--rollback")
    assert r.returncode == 0, r.stderr
    restes = [p for p in _targets(vrai) if not (p.exists() or p.is_symlink())]
    assert restes == [], "le rollback a appliqué la sauvegarde d'un autre HOME"


# ── Démarrage avec la session (audit du 2026-12-23, point A6) ───────


def _appels(home: Path, *args: str) -> list[str]:
    """Lance install.sh et rend les commandes systemctl qu'il aurait passées."""
    trace = home / "systemctl.trace"
    trace.unlink(missing_ok=True)
    env = {**os.environ, "HOME": str(home), "HERMES_OS_SKIP_SYSTEMCTL": "1",
           "HERMES_OS_SYSTEMCTL_TRACE": str(trace)}
    env.pop("XDG_STATE_HOME", None)
    r = subprocess.run(["bash", str(PACKAGING / "install.sh"), *args], cwd=ROOT, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return [a for a in trace.read_text().splitlines() if "able " in a]


ACTIVER = ["enable hermes-os-backend.service", "enable hermes-os-frontend.service"]
REFUSER = ["disable hermes-os-backend.service", "disable hermes-os-frontend.service"]


def test_a_fresh_install_starts_the_app_with_the_session(home):
    """Après un redémarrage du PC, rien ne relançait Hermes OS : pas de
    briefing à 5 h tant que personne n'ouvrait la fenêtre."""
    assert _appels(home) == ACTIVER
    assert "HERMES_DEMARRAGE_SESSION=1" in (home / ".config/hermes-os/environment").read_text()


def test_refusing_survives_an_update(home):
    assert _appels(home, "--sans-demarrage") == REFUSER
    assert _appels(home) == [], "la mise à jour est revenue sur un refus"
    env = (home / ".config/hermes-os/environment").read_text()
    assert env.count("HERMES_DEMARRAGE_SESSION=") == 1 and "HERMES_DEMARRAGE_SESSION=0" in env
    assert _appels(home, "--demarrage") == ACTIVER


def test_an_update_does_not_enable_again_what_the_operator_disabled_by_hand(home):
    _appels(home)
    assert _appels(home) == []


def test_an_installation_from_before_is_enabled_once(home):
    """Une installation existante n'a pas encore fait de choix."""
    _appels(home)
    env = home / ".config/hermes-os/environment"
    env.write_text(env.read_text().replace("HERMES_DEMARRAGE_SESSION=1\n", ""))
    assert _appels(home) == ACTIVER


def test_rollback_disables_what_the_install_had_enabled(home):
    """Sinon le lien `default.target.wants` pointe vers une unité retirée."""
    _appels(home)
    assert _appels(home, "--rollback") == REFUSER


def test_rollback_keeps_what_was_enabled_before(home):
    _appels(home)
    wants = home / ".config/systemd/user/default.target.wants"
    wants.mkdir()
    (wants / "hermes-os-backend.service").symlink_to("../hermes-os-backend.service")
    _appels(home)
    assert _appels(home, "--rollback") == [
        "disable hermes-os-frontend.service", "enable hermes-os-backend.service"]
