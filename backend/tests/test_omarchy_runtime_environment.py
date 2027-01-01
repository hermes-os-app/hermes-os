from __future__ import annotations

from pathlib import Path

from backend.integrations.omarchy.environment import restricted_runtime_environment


def test_l_environment_restreint_oublie_les_variables_arbitraires() -> None:
    env = {
        "HOME": "/home/alice",
        "PATH": "/usr/bin",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        "SECRET_TOKEN": "ne-doit-pas-passer",
        "AWS_SECRET_ACCESS_KEY": "ne-doit-pas-passer",
        "CUSTOM_RUNTIME_FLAG": "ne-doit-pas-passer",
        "XDG_CONFIG_HOME": "/home/alice/.config",
        "LC_CTYPE": "fr_FR.UTF-8",
    }

    filtre = restricted_runtime_environment(env)

    assert filtre["HOME"] == "/home/alice"
    assert filtre["PATH"] == "/usr/bin"
    assert filtre["XDG_CONFIG_HOME"] == "/home/alice/.config"
    assert filtre["LC_CTYPE"] == "fr_FR.UTF-8"
    assert "SECRET_TOKEN" not in filtre
    assert "AWS_SECRET_ACCESS_KEY" not in filtre
    assert "CUSTOM_RUNTIME_FLAG" not in filtre


def test_l_environment_peut_recevoir_un_jeu_de_cles_explicitement_injecte() -> None:
    env = {"HOME": "/home/alice", "SECRET_TOKEN": "parent"}

    filtre = restricted_runtime_environment(
        env,
        extra_keys={"EXPLICIT_RUNTIME_FLAG": "allowed"},
    )

    assert filtre["HOME"] == "/home/alice"
    assert filtre["EXPLICIT_RUNTIME_FLAG"] == "allowed"
    assert "SECRET_TOKEN" not in filtre


def test_le_garde_fou_reste_independant_du_chemin_du_workspace() -> None:
    env = restricted_runtime_environment(
        {
            "HERMES_OS_WORKSPACE": str(Path.home() / "Projects" / "Hermes-OS"),
            "HERMES_WRITE_SAFE_ROOT": str(Path.home() / "Projects" / "Hermes-OS"),
            "UNRELATED_SECRET": "hidden",
        }
    )

    assert "HERMES_OS_WORKSPACE" in env
    assert "HERMES_WRITE_SAFE_ROOT" in env
    assert "UNRELATED_SECRET" not in env
