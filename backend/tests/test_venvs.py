"""L'agent se lançait par `venv/bin/python` partout : introuvable sous Windows (relevé le 2026-12-23)."""
from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

import pytest

from backend.core import venvs


@pytest.mark.parametrize("systeme, fin", [("nt", "Scripts/python.exe"), ("posix", "bin/python")])
def test_l_interpreteur_suit_le_systeme(monkeypatch, systeme, fin):
    monkeypatch.setattr(venvs, "os", type("Os", (), {"name": systeme}))
    assert PurePosixPath(venvs.python_de(Path("/a/venv")).as_posix()) == PurePosixPath("/a/venv") / fin


def test_l_agent_et_son_controle_lisent_le_meme_chemin():
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    racine = Path.home() / ".hermes" / "hermes-agent"
    assert Path(HermesAgentCliConfig().python_exe) == venvs.python_de(racine / "venv")
    assert HermesAgentACP(str(racine))._python == venvs.python_de(racine / "venv")
    assert os.name in ("nt", "posix")


def _agent(tmp_path: Path) -> Path:
    racine = tmp_path / ".hermes" / "hermes-agent"
    racine.mkdir(parents=True)
    (racine / "cli.py").touch()
    return racine


def _interpreteur(venv: Path) -> Path:
    python = venvs.python_de(venv)
    python.parent.mkdir(parents=True)
    python.touch()
    return python


def test_une_installation_neuve_de_l_agent_est_trouvee(tmp_path):
    """Essai Windows du 2026-12-23 : l'agent venait de s'installer et Hermes OS le disait « introuvable »."""
    import hashlib
    import json

    racine = _agent(tmp_path)
    etat = racine.parent / "installs" / hashlib.sha256(str(racine.resolve()).encode()).hexdigest()[:16]
    python = _interpreteur(etat / "environments" / "a1" / "venv")
    (etat / "facts.json").write_text(json.dumps({"packages": {"venv": {"environment": str(etat / "environments" / "a1" / "venv")}}}))
    assert venvs.python_de_l_agent(racine) == python


def test_l_installation_ancienne_garde_son_environnement(tmp_path):
    racine = _agent(tmp_path)
    assert venvs.python_de_l_agent(racine) == _interpreteur(racine / "venv")


def test_un_agent_absent_rend_un_chemin_qui_n_existe_pas(tmp_path):
    assert not venvs.python_de_l_agent(tmp_path / "rien").exists()
