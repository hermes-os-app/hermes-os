"""Un rôle qui n'écrit pas ne voit le workspace qu'en lecture seule.

Test du site de présentation, 2026-10-22 : refuser `write_file` ne suffisait
pas — un rôle en lecture seule a écrit `index.html` au terminal
(`cat > /workspace/index.html << EOF`). Une heuristique sur la ligne de
commande ne ferme que les contournements qu'elle connaît ; le montage `:ro`
les ferme tous, y compris ceux qu'on n'a pas imaginés.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from backend.ral.adapters import lanceur_agent
from config.hooks import terminal_isole as ti

RACINE = Path(__file__).resolve().parents[2]
PROFIL = RACINE / "config" / "hermes-agent-managed" / "config.yaml"
WS = "/home/test/projet"


def _env(filtre: bool = False, ws: str = WS) -> dict:
    terminal = yaml.safe_load(PROFIL.read_text(encoding="utf-8"))["terminal"]
    if filtre:
        terminal = ti.profil_filtre(terminal)
    volumes = [*(terminal.get("docker_volumes") or []), ti.volume_lecture_seule(ws)]
    env = ti.environnement({**terminal, "docker_volumes": volumes})
    return {**env, ti.VARIABLE_LECTURE_SEULE: "1", "HERMES_OS_WORKSPACE": ws}


@pytest.mark.parametrize("filtre", [False, True])
def test_le_montage_en_lecture_seule_garde_le_terminal_isole(filtre):
    assert ti.ecart_de_l_environnement(_env(filtre)) == ""


def test_un_volume_qui_n_est_pas_le_workspace_en_lecture_seule_referme():
    env = _env()
    for volume in (f"{WS}:/workspace", f"{WS}:/workspace:rw", "/home:/workspace:ro",
                   f"{WS}:/autre:ro"):
        refus = {**env, "TERMINAL_DOCKER_VOLUMES": json.dumps([volume])}
        assert ti.ecart_de_l_environnement(refus), volume


def test_la_demande_de_lecture_seule_sans_le_volume_referme():
    """Le drapeau sans le montage laisserait croire à une lecture seule qui
    n'existe pas."""
    env = _env()
    env.pop("TERMINAL_DOCKER_VOLUMES")
    assert ti.ecart_de_l_environnement(env)


def test_le_montage_sans_le_drapeau_referme():
    env = _env()
    env.pop(ti.VARIABLE_LECTURE_SEULE)
    assert ti.ecart_de_l_environnement(env)


def test_le_lanceur_monte_le_workspace_en_lecture_seule(monkeypatch):
    monkeypatch.setenv("HERMES_OS_WORKSPACE", WS)
    monkeypatch.setenv(ti.VARIABLE_LECTURE_SEULE, "1")
    monkeypatch.delenv(ti.VARIABLE_MODE, raising=False)
    env = lanceur_agent.environnement_terminal()
    # Selon que le proxy de sortie filtrée tourne, des caches de paquets précèdent.
    assert json.loads(env["TERMINAL_DOCKER_VOLUMES"])[-1] == ti.volume_lecture_seule(WS)
    assert ti.ecart_de_l_environnement({**env, ti.VARIABLE_LECTURE_SEULE: "1",
                                        "HERMES_OS_WORKSPACE": WS}) == ""


def test_le_lanceur_laisse_le_workspace_ecrivable_sans_la_demande(monkeypatch):
    monkeypatch.setenv("HERMES_OS_WORKSPACE", WS)
    monkeypatch.delenv(ti.VARIABLE_LECTURE_SEULE, raising=False)
    monkeypatch.delenv(ti.VARIABLE_MODE, raising=False)
    env = lanceur_agent.environnement_terminal()
    assert not any(v.endswith(":ro") for v in json.loads(env.get("TERMINAL_DOCKER_VOLUMES", "[]")))


def test_la_variable_traverse_le_lanceur():
    assert ti.VARIABLE_LECTURE_SEULE in lanceur_agent.ENV_AUTORISES


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker absent")
def test_docker_refuse_vraiment_l_ecriture_dans_le_workspace(tmp_path):
    """La preuve sur le disque, pas sur la ligne de commande : le conteneur
    monté comme le fait l'agent ne peut rien écrire, par aucune voie."""
    (tmp_path / "lu.txt").write_text("ok")
    commande = ("cat /workspace/lu.txt && ! (echo x > /workspace/index.html) 2>/dev/null "
                "&& ! touch /workspace/t 2>/dev/null && ! python3 -c "
                "\"open('/workspace/p','w')\" 2>/dev/null; echo FIN")
    r = subprocess.run(["docker", "run", "--rm", "-v", ti.volume_lecture_seule(str(tmp_path)),
                        "alpine:latest", "sh", "-c", commande],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0 and "Unable to find image" in r.stderr:
        pytest.skip("image alpine absente")
    assert "ok" in r.stdout and "FIN" in r.stdout, r.stdout + r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["lu.txt"]


def test_le_profil_gouverne_garde_le_terminal_le_temps_d_un_rechargement_de_modele():
    """Essai ACP du 2026-10-29 : le profil gouverné ne fixait pas `lifetime_seconds`, l'agent prenait 300 s et tuait le
    conteneur pendant qu'un modèle se rechargeait entre deux tâches ; les tâches suivantes répondaient « No such
    container » et n'écrivaient rien, mission pourtant annoncée réussie."""
    terminal = yaml.safe_load(PROFIL.read_text(encoding="utf-8"))["terminal"]
    assert int(terminal.get("lifetime_seconds", 300)) >= 3600
    assert ti.environnement(terminal)["TERMINAL_LIFETIME_SECONDS"] == "3600"
