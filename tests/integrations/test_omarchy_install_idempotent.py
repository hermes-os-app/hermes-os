"""`packaging/omarchy/install.sh` ne doit plus écraser l'utilisateur
(#18, prérequis C).

## Le défaut que ceci empêche

`install.sh` réécrivait `~/.config/hermes-os/environment` sans condition à
chaque exécution — incompatible avec une réinstallation ou une mise à
jour : toute valeur que l'utilisateur avait changée à la main (un port,
le chemin ComfyUI) disparaissait au run suivant.

Ces tests lancent le vrai script, avec `HOME` détourné vers un répertoire
temporaire et un `systemctl` factice sur le `PATH` — jamais le vrai
`systemd --user` de la machine, et jamais le vrai `$HOME` de
l'utilisateur.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

RACINE_DEPOT = Path(__file__).resolve().parents[2]
INSTALL_SH = RACINE_DEPOT / "packaging" / "omarchy" / "install.sh"


@pytest.fixture
def systemctl_factice(tmp_path) -> Path:
    """Un `systemctl` qui réussit toujours sans toucher au vrai bus
    systemd — `install.sh` appelle `daemon-reload`, qu'on ne veut pas
    déclencher pour de vrai à chaque exécution de la suite."""
    bin_dir = tmp_path / "stubbin"
    bin_dir.mkdir()
    stub = bin_dir / "systemctl"
    stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def _installer(home: Path, systemctl_factice: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["HOME"] = str(home)
    # Otherwise the backup lands in the real ~/.local/state (2026-09-27).
    env.pop("XDG_STATE_HOME", None)
    env["PATH"] = f"{systemctl_factice}:{env.get('PATH', '')}"
    return subprocess.run(["bash", str(INSTALL_SH)], env=env,
                          capture_output=True, text=True, timeout=30)


def _env_file(home: Path) -> Path:
    return home / ".config" / "hermes-os" / "environment"


def test_installation_vierge_cree_les_valeurs_par_defaut(tmp_path,
                                                          systemctl_factice):
    home = tmp_path / "home"
    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    contenu = _env_file(home).read_text(encoding="utf-8")
    assert f"HERMES_OS_ROOT={RACINE_DEPOT}" in contenu
    assert "HERMES_BACKEND_PORT=8000" in contenu


def test_une_seconde_installation_ne_change_rien(tmp_path, systemctl_factice):
    home = tmp_path / "home"
    _installer(home, systemctl_factice)
    avant = _env_file(home).read_text(encoding="utf-8")

    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    assert _env_file(home).read_text(encoding="utf-8") == avant


def test_une_valeur_personnalisee_survit_a_la_reinstallation(tmp_path,
                                                              systemctl_factice):
    home = tmp_path / "home"
    _installer(home, systemctl_factice)
    env_file = _env_file(home)
    personnalise = env_file.read_text(encoding="utf-8").replace(
        "HERMES_BACKEND_PORT=8000", "HERMES_BACKEND_PORT=9999")
    env_file.write_text(personnalise, encoding="utf-8")

    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    assert "HERMES_BACKEND_PORT=9999" in env_file.read_text(encoding="utf-8")


def test_une_cle_manquante_est_recreee_sans_toucher_au_reste(tmp_path,
                                                              systemctl_factice):
    home = tmp_path / "home"
    _installer(home, systemctl_factice)
    env_file = _env_file(home)
    lignes = [l for l in env_file.read_text(encoding="utf-8").splitlines()
             if not l.startswith("HERMES_AGENT_DASHBOARD_PORT=")]
    lignes_avec_port_modifie = [
        l.replace("HERMES_FRONTEND_PORT=3000", "HERMES_FRONTEND_PORT=4242")
        for l in lignes]
    env_file.write_text("\n".join(lignes_avec_port_modifie) + "\n",
                        encoding="utf-8")

    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    contenu = env_file.read_text(encoding="utf-8")
    assert "HERMES_AGENT_DASHBOARD_PORT=9119" in contenu, (
        "la clé manquante doit être recréée avec sa valeur par défaut")
    assert "HERMES_FRONTEND_PORT=4242" in contenu, (
        "une valeur déjà présente ne doit pas être écrasée pendant le "
        "même passage")


def test_hermes_os_root_reste_synchronise(tmp_path, systemctl_factice):
    """Contrairement aux préférences utilisateur, `HERMES_OS_ROOT` décrit
    où l'app est installée — il doit toujours refléter la réalité, même
    si le fichier en portait une valeur périmée."""
    home = tmp_path / "home"
    _installer(home, systemctl_factice)
    env_file = _env_file(home)
    perime = env_file.read_text(encoding="utf-8").replace(
        f"HERMES_OS_ROOT={RACINE_DEPOT}", "HERMES_OS_ROOT=/chemin/perime")
    env_file.write_text(perime, encoding="utf-8")

    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    assert f"HERMES_OS_ROOT={RACINE_DEPOT}" in env_file.read_text(
        encoding="utf-8")


def test_les_fichiers_systeme_sont_reinstalles_a_chaque_passage(tmp_path,
                                                                 systemctl_factice):
    """Contrairement à `environment`, symlinks/unités/`.desktop` sont du
    contenu packagé — les réécrire est la mise à jour attendue."""
    home = tmp_path / "home"
    _installer(home, systemctl_factice)

    unit = home / ".config" / "systemd" / "user" / "hermes-os-backend.service"
    desktop = home / ".local" / "share" / "applications" / "Hermes-OS.desktop"
    session_link = home / ".local" / "bin" / "hermes-os-session"
    assert unit.is_file()
    assert desktop.is_file()
    assert os.readlink(session_link) == str(
        RACINE_DEPOT / "packaging" / "omarchy" / "hermes-os-session")

    resultat = _installer(home, systemctl_factice)

    assert resultat.returncode == 0, resultat.stderr
    assert unit.is_file()
    assert desktop.is_file()
    assert os.readlink(session_link) == str(
        RACINE_DEPOT / "packaging" / "omarchy" / "hermes-os-session")


def test_le_raccourci_nomme_son_programme_et_son_logo_en_entier(tmp_path, systemctl_factice):
    """Ubuntu neuf, 2027-01-01 : ~/.local/bin n'entre dans la session qu'à la connexion suivante, et GNOME cache un raccourci dont il ne trouve pas
    le programme. « Hermes OS » n'était pas dans le menu, et son logo manquait."""
    home = tmp_path / "home"
    assert _installer(home, systemctl_factice).returncode == 0
    for nom in ("Hermes-OS", "Hermes-OS-envoyer"):
        lignes = dict(l.split("=", 1) for l in (home / ".local/share/applications" / f"{nom}.desktop").read_text().splitlines() if "=" in l)
        assert Path(lignes["Exec"].split()[0]).parent == home / ".local" / "bin" and Path(lignes["Exec"].split()[0]).exists()
        assert Path(lignes["Icon"]).is_file()
