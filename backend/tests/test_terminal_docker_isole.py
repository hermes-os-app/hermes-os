"""Le terminal de Hermes Agent, rouvert dans Docker (décision de l'opérateur,
2026-10-01) — et seulement là.

Il avait été fermé pour une raison mesurée qui tient toujours : il ne
demande aucune permission (2026-08-21, trois écritures refusées par Aegis,
puis « Let me try using the terminal directly » et un fichier hors du
workspace). Ces tests tiennent la seule condition de sa réouverture : un
conteneur par session, le workspace seul monté, sans réseau. Chaque
relâchement doit le refermer, au lanceur comme aux deux crochets.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from backend.ral.adapters import lanceur_agent
from config.hooks import terminal_isole

RACINE = Path(__file__).resolve().parents[2]
PROFIL = RACINE / "config" / "hermes-agent-managed" / "config.yaml"
_VENV_AGENT = Path.home() / ".hermes" / "hermes-agent" / "venv" / "bin" / "python"


def _terminal() -> dict:
    return dict(yaml.safe_load(PROFIL.read_text(encoding="utf-8"))["terminal"])


def test_le_profil_du_depot_isole_le_terminal():
    assert terminal_isole.ecart_du_profil(_terminal()) == ""
    assert lanceur_agent.environnement_terminal()["TERMINAL_ENV"] == "docker"


@pytest.mark.parametrize("cle,valeur", [
    ("backend", "local"),
    ("container_persistent", True),
    ("docker_persist_across_processes", True),
    ("docker_mount_cwd_to_workspace", False),
    ("docker_network", True),
    ("docker_volumes", ["/home:/home"]),
    ("docker_forward_env", ["HERMES_API_TOKEN"]),
    ("docker_env", {"A": "1"}),
    ("docker_extra_args", ["--privileged"]),
    ("docker_shared_container_key", "partage"),
])
def test_chaque_relachement_referme_le_terminal(cle, valeur):
    terminal = {**_terminal(), cle: valeur}
    assert terminal_isole.ecart_du_profil(terminal), f"{cle}={valeur!r} passerait pour isolé"
    env = terminal_isole.environnement(terminal)
    assert terminal_isole.ecart_de_l_environnement(env)


def test_une_variable_absente_n_est_pas_un_defaut_sur():
    """Le défaut de l'agent est le moins isolé : conteneur persistant et
    partagé, réseau ouvert."""
    env = terminal_isole.environnement(_terminal())
    for nom in ("TERMINAL_CONTAINER_PERSISTENT", "TERMINAL_DOCKER_NETWORK", "TERMINAL_ENV"):
        reduit = {k: v for k, v in env.items() if k != nom}
        assert terminal_isole.ecart_de_l_environnement(reduit), nom


def test_le_lanceur_accepte_le_terminal_isole_et_rien_d_autre():
    config = {"agent": {"disabled_toolsets": ["code_execution"]}, "terminal": _terminal()}
    lanceur_agent.verifier_toolsets_desactives(config)
    with pytest.raises(RuntimeError, match="terminal"):
        lanceur_agent.verifier_toolsets_desactives(
            {**config, "terminal": {**_terminal(), "docker_network": True}})
    with pytest.raises(RuntimeError, match="code_execution"):
        lanceur_agent.verifier_toolsets_desactives(
            {"agent": {"disabled_toolsets": []}, "terminal": _terminal()})


# ── les crochets, lancés comme l'agent les lance ───────────────────────

def _crochet(module: str, charge: dict, env: dict) -> dict | None:
    resultat = subprocess.run(
        [sys.executable, "-m", module], input=json.dumps(charge),
        capture_output=True, text=True, timeout=30, cwd=str(RACINE),
        env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(RACINE), **env})
    assert resultat.returncode == 0, resultat.stderr
    sortie = resultat.stdout.strip()
    return json.loads(sortie) if sortie else None


def _env_agent(**retouches) -> dict:
    env = {**terminal_isole.environnement(_terminal()),
           "HERMES_MANAGED_DIR": str(PROFIL.parent)}
    env.update(retouches)
    return env


def _appel(outil: str, **args) -> dict:
    return {"tool_name": outil, "tool_input": args}


def test_le_garde_acp_ouvre_le_terminal_isole_mais_pas_execute_code():
    env = _env_agent()
    assert _crochet("config.hooks.acp_tool_guard", _appel("terminal", command="pytest"), env) is None
    bloque = _crochet("config.hooks.acp_tool_guard", _appel("execute_code", code="1"), env)
    assert bloque and bloque["action"] == "block"


def test_le_garde_acp_referme_le_terminal_sur_un_seul_relachement():
    env = _env_agent(TERMINAL_DOCKER_NETWORK="true")
    bloque = _crochet("config.hooks.acp_tool_guard", _appel("terminal", command="ls"), env)
    assert bloque and bloque["action"] == "block"
    assert "docker_network" in bloque["message"]


def test_le_garde_de_workspace_laisse_travailler_dans_slash_workspace(tmp_path):
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path))
    assert _crochet("config.hooks.garde_workspace",
                    _appel("terminal", command="cd /workspace && pytest -q",
                           workdir="/workspace"), env) is None


def test_le_terminal_isole_n_ecrase_pas_le_document_qui_definit_le_travail(tmp_path):
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "proteges.txt").write_text("PROJECT_SPEC.md\n")
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path))
    bloque = _crochet("config.hooks.garde_workspace",
                      _appel("terminal", command="echo x > PROJECT_SPEC.md"), env)
    assert bloque and bloque["action"] == "block"


def test_hors_isolation_le_garde_de_workspace_ferme_toujours(tmp_path):
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path), TERMINAL_ENV="local")
    bloque = _crochet("config.hooks.garde_workspace", _appel("terminal", command="ls"), env)
    assert bloque and bloque["action"] == "block"


# Smoke test du 2026-10-07 : `write_file` vers le chemin hôte du workspace,
# « completed », rien sur le disque. Les outils de fichiers de l'agent passent
# par le même conteneur que son terminal (`tools/file_tools.py`,
# `_get_file_ops`) ; seul /workspace y atteint l'hôte.

@pytest.mark.parametrize("vu,attendu", [
    ("/workspace", "/h/projet"),
    ("/workspace/a.txt", "/h/projet/a.txt"),
    ("/workspace/sous/../b.txt", "/h/projet/b.txt"),
    ("/workspace/../etc/passwd", "/workspace/../etc/passwd"),  # sortie : inchangé, donc refusé
    ("/workspaces/a.txt", "/workspaces/a.txt"),
    ("a.txt", "a.txt"),
])
def test_un_chemin_du_conteneur_se_ramene_sur_l_hote(vu, attendu):
    assert terminal_isole.vers_hote(vu, "/h/projet") == attendu


def test_le_chemin_hote_du_workspace_est_reconnu_comme_perdu():
    assert terminal_isole.chemin_hote_perdu("/h/projet/a.txt", "/h/projet") == "/workspace/a.txt"
    assert terminal_isole.chemin_hote_perdu("/h/projet", "/h/projet") == "/workspace"
    assert terminal_isole.chemin_hote_perdu("/h/projet2/a.txt", "/h/projet") == ""
    assert terminal_isole.chemin_hote_perdu("a.txt", "/h/projet") == ""


def test_le_lanceur_sait_que_les_fichiers_passent_par_le_conteneur():
    assert lanceur_agent.fichiers_dans_le_conteneur() is True


def test_ecrire_le_chemin_hote_depuis_le_conteneur_est_refuse_avec_le_bon_chemin(tmp_path):
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path))
    bloque = _crochet("config.hooks.garde_workspace",
                      _appel("write_file", path=str(tmp_path / "ecrit.txt"), content="ok"), env)
    assert bloque and bloque["action"] == "block"
    assert "/workspace/ecrit.txt" in bloque["message"]


def test_ecrire_sous_slash_workspace_est_permis(tmp_path):
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path))
    for chemin in ("/workspace/ecrit.txt", "ecrit.txt"):
        assert _crochet("config.hooks.garde_workspace",
                        _appel("write_file", path=chemin, content="ok"), env) is None


def test_slash_workspace_ne_contourne_pas_les_gardes_de_l_hote(tmp_path):
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "proteges.txt").write_text("PROJECT_SPEC.md\n")
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path))
    for chemin in ("/workspace/PROJECT_SPEC.md", "/workspace/.env"):
        bloque = _crochet("config.hooks.garde_workspace",
                          _appel("write_file", path=chemin, content="x"), env)
        assert bloque and bloque["action"] == "block", chemin


def test_hors_isolation_le_chemin_hote_reste_le_bon(tmp_path):
    env = _env_agent(HERMES_OS_WORKSPACE=str(tmp_path), TERMINAL_ENV="local")
    assert _crochet("config.hooks.garde_workspace",
                    _appel("write_file", path=str(tmp_path / "ecrit.txt"), content="ok"),
                    env) is None


@pytest.mark.skipif(not _VENV_AGENT.is_file(), reason="Hermes Agent non installé")
def test_la_configuration_personnelle_ne_rouvre_pas_le_terminal_local():
    """`~/.hermes/config.yaml` porte `terminal.backend: local`. Le vrai
    pont de l'agent (`apply_terminal_config_to_env`), sous son vrai
    interpréteur, doit en tirer `docker` : la surcouche gouvernée gagne."""
    script = (
        "import sys, json, os; sys.path.insert(0, '.'); "
        "from hermes_cli.config import apply_terminal_config_to_env; "
        "env = apply_terminal_config_to_env(env={}, override=True); "
        "print(json.dumps(env))")
    resultat = subprocess.run(
        [str(_VENV_AGENT), "-c", script], cwd=str(_VENV_AGENT.parents[2]),
        env={**os.environ, "HERMES_MANAGED_DIR": str(PROFIL.parent),
             "HERMES_HOME": str(Path.home() / ".hermes")},
        capture_output=True, text=True, timeout=60)
    assert resultat.returncode == 0, resultat.stderr
    env = json.loads(resultat.stdout.strip().splitlines()[-1])
    assert env.get("TERMINAL_ENV") == "docker"
    assert terminal_isole.ecart_de_l_environnement(env) == ""
