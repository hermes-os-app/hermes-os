"""Un chemin relatif de l'agent atteint le projet dans le conteneur.

Essai de nuit du 2026-12-30 : `write_file(path="somme.py")` était résolu contre le dossier de la session, donc en
`/home/…/nuit/somme.py`, que le conteneur n'a pas. Hermes OS refusait l'écriture, l'agent abandonnait, et l'Atelier
restait bloqué sans un seul fichier.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from backend.ral.adapters.lanceur_agent import _projet_sous_son_nom_du_conteneur

_LANCEUR = Path(__file__).resolve().parents[1] / "ral" / "adapters" / "lanceur_agent.py"
_AGENT = Path.home() / ".hermes" / "hermes-agent"
_PYTHON = _AGENT / "venv" / "bin" / "python"

_SONDE = """
import importlib.util, json, sys
sys.path.insert(0, {agent!r})
# Chargé seul, comme au lancement : le Python de l'agent n'a pas les dépendances de Hermes OS.
spec = importlib.util.spec_from_file_location("lanceur_agent", {lanceur!r})
lanceur_agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lanceur_agent)
if {corriger}:
    lanceur_agent.nommer_le_projet_dans_le_conteneur()
from terminal_backends import workspace_paths as chemins
from tools import terminal_tool
terminal_tool.register_task_env_overrides("default", {{"cwd": {projet!r}}})
from tools.builtin.files import tool as outil
rendus = [chemins._resolve_path_for_task(c) for c in {demandes!r}]
alertes = [bool(outil._path_resolution_warning(c, r)) for c, r in zip({demandes!r}, rendus)]
print("RENDU" + json.dumps(alertes if {alertes} else [str(r) for r in rendus]))
"""


def _resoudre(projet: Path, demandes: list[str], terminal: str, corriger: bool = True, alertes: bool = False) -> list:
    code = _SONDE.format(agent=str(_AGENT), lanceur=str(_LANCEUR), corriger=corriger, projet=str(projet), demandes=demandes, alertes=alertes)
    env = {**os.environ, "HERMES_OS_WORKSPACE": str(projet), "TERMINAL_ENV": terminal, "HERMES_HOME": str(projet / ".foyer")}
    r = subprocess.run([str(_PYTHON), "-c", code], capture_output=True, text=True, timeout=120, env=env, cwd=projet)
    ligne = next((x for x in r.stdout.splitlines() if x.startswith("RENDU")), "")
    assert ligne, r.stderr[-800:]
    return json.loads(ligne[len("RENDU"):])


def test_le_projet_prend_son_nom_du_conteneur_et_rien_d_autre():
    texte = _projet_sous_son_nom_du_conteneur(lambda t, conteneur, *a: t, "/h/projet")
    assert texte("/h/projet", True) == "/workspace"
    assert texte("/h/projet/sous/a.py", True, "tache") == "/workspace/sous/a.py"
    for tel_quel in ("/h/projet2/a.py", "/etc/passwd", "/workspace/a.py", "a.py", "/h/projet/../autre/a.py"):
        assert texte(tel_quel, True) == tel_quel
    assert texte("/h/projet/a.py", False) == "/h/projet/a.py", "terminal local : la machine garde ses noms"


@pytest.mark.skipif(not _PYTHON.is_file(), reason="Hermes Agent non installé")
def test_le_vrai_agent_ecrit_un_chemin_court_dans_le_projet(tmp_path):
    demandes = ["somme.py", "sous/a.py", "/workspace/b.py", "../dehors.py"]
    assert _resoudre(tmp_path, demandes, "docker") == [
        "/workspace/somme.py", "/workspace/sous/a.py", "/workspace/b.py", "/dehors.py"]
    # Sans le correctif, le chemin court part vers la machine : le jour où l'agent s'en charge seul, le correctif s'enlève.
    assert _resoudre(tmp_path, ["somme.py"], "docker", corriger=False) == [str(tmp_path / "somme.py")]


@pytest.mark.skipif(not _PYTHON.is_file(), reason="Hermes Agent non installé")
def test_ecrire_dans_le_projet_n_alerte_pas_et_en_sortir_alerte(tmp_path):
    assert _resoudre(tmp_path, ["somme.py", "../dehors.py"], "docker", alertes=True) == [False, True]


@pytest.mark.skipif(not _PYTHON.is_file(), reason="Hermes Agent non installé")
def test_le_terminal_local_garde_les_chemins_de_la_machine(tmp_path):
    assert _resoudre(tmp_path, ["somme.py"], "local") == [str(tmp_path / "somme.py")]
