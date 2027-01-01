"""Les outils posés avant Hermes OS sur un Linux neuf : `install.sh` et `packaging/linux/outils.sh` (2026-12-31).

L'incident : un Ubuntu neuf n'a ni git, ni Node, ni Docker ; l'installeur s'arrêtait à chacun, et Fedora livrait un Python sans bibliothèques."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
SCRIPT = RACINE / "packaging" / "linux" / "outils.sh"
pytestmark = pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="script de Linux")


def _machine(tmp_path: Path, gestion: str, *la: str) -> dict[str, str]:
    """Un PATH où n'existent que les commandes de base, `sudo`, un gestionnaire de paquets et les outils nommés."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for nom in ("bash", "cat", "sort", "tr", "uname", "id", "env", "mktemp", "mkdir", "rm", "dirname", "readlink", "grep"):
        (bin_ / nom).symlink_to(shutil.which(nom))
    for nom in ("sudo", gestion, *la):
        (bin_ / nom).write_text("#!/bin/sh\nexit 0\n")
        (bin_ / nom).chmod(0o755)
    return {"PATH": str(bin_), "HOME": str(tmp_path), "HERMES_LANGUE": "en", "USER": "essai"}


def _lancer(env: dict[str, str], *options: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([shutil.which("bash"), str(SCRIPT), *options], env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                          start_new_session=True)


@pytest.mark.parametrize("gestion, commande, noms", [
    ("apt-get", "sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y", ("python3-venv", "nodejs npm", "docker.io")),
    ("dnf", "sudo dnf install -y", ("nodejs-npm", "moby-engine")), ("pacman", "sudo pacman -S --needed", ("nodejs npm", "docker")),
    ("zypper", "sudo zypper --non-interactive install", ("nodejs-default npm-default", "docker"))])
def test_a_blanc_montre_la_commande_de_chaque_distribution(tmp_path, gestion, commande, noms):
    r = _lancer(_machine(tmp_path, gestion), "--dry-run")
    assert r.returncode == 0 and commande in r.stdout, r.stdout + r.stderr
    assert all(n in r.stdout for n in noms) and "usermod -aG docker" in r.stdout
    assert not (tmp_path / ".local").exists(), "à blanc n'écrit rien"


def test_sans_terminal_ni_accord_rien_n_est_lance(tmp_path):
    """`sudo` sans accord serait une surprise ; un indispensable absent arrête avec un code d'erreur et sa liste."""
    r = _lancer(_machine(tmp_path, "apt-get"))
    assert r.returncode == 1 and "$ sudo" not in r.stdout and "still missing" in r.stdout


def test_ce_qui_est_deja_la_n_est_pas_redemande(tmp_path):
    r = _lancer(_machine(tmp_path, "apt-get", "git", "docker", "ffmpeg"), "--dry-run")
    installe = next(l for l in r.stdout.splitlines() if "apt-get install" in l).split()
    assert not {"git", "docker.io", "ffmpeg"} & set(installe) and "curl" in installe


def test_les_versions_officielles_sont_verifiees_avant_d_etre_posees():
    texte = SCRIPT.read_text(encoding="utf-8")
    recevoir = texte[texte.index("recevoir() {"):texte.index("\nreleve\n")]
    assert recevoir.index("sha256sum -c") < recevoir.index("tar -xzf") < recevoir.index('mv "$temp/neuf"')
    assert "(3, 12) <= sys.version_info < (3, 15)" in texte


def test_install_sh_pose_les_outils_puis_lance_l_installeur():
    texte = (RACINE / "install.sh").read_text(encoding="utf-8")
    assert texte.index("packaging/linux/outils.sh") < texte.index("-m installer install") and os.access(RACINE / "install.sh", os.X_OK)
    for page in ("README.md", "README.fr.md"):
        assert "./install.sh" in (RACINE / page).read_text(encoding="utf-8"), page


@pytest.mark.parametrize("gestion, pose", [("apt-get", True), ("dnf", False), ("pacman", False)])
def test_le_pilote_nvidia_n_est_pose_que_par_l_outil_de_la_distribution(tmp_path, gestion, pose):
    """Un pilote mal posé laisse un PC sans écran : seule Ubuntu sait choisir le sien toute seule."""
    r = _lancer(_machine(tmp_path, gestion, *(["ubuntu-drivers"] if pose else [])) | {"HERMES_CARTES": "0x10de"}, "--dry-run")
    assert ("ubuntu-drivers install" in r.stdout) is pose, r.stdout


def test_une_radeon_ne_recoit_pas_le_pilote_nvidia(tmp_path):
    r = _lancer(_machine(tmp_path, "apt-get", "ubuntu-drivers") | {"HERMES_CARTES": "0x1002"}, "--dry-run")
    assert "ubuntu-drivers" not in r.stdout
