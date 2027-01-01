"""Un `patch` de l'agent dans le terminal Docker trouve son fichier.

Run Pong du 2026-10-07 : chaque `patch` échouait sur « Failed to read file:
/workspace/app/.../PongView.kt » — l'approbation relisait côté hôte un
chemin du conteneur — et l'agent réécrivait le fichier entier à la place.
"""
from __future__ import annotations

import sys
import types

import pytest

from backend.ral.adapters import lanceur_agent


@pytest.fixture
def edition(monkeypatch, tmp_path):
    module = types.ModuleType("acp_adapter.edit_approval")
    lus = []

    def _read_text_if_exists(path):
        lus.append(path)
        from pathlib import Path
        p = Path(path)
        return p.read_text() if p.is_file() else None

    module._read_text_if_exists = _read_text_if_exists
    paquet = types.ModuleType("acp_adapter")
    paquet.edit_approval = module
    monkeypatch.setitem(sys.modules, "acp_adapter", paquet)
    monkeypatch.setitem(sys.modules, "acp_adapter.edit_approval", module)
    monkeypatch.setenv("HERMES_OS_WORKSPACE", str(tmp_path))
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "PongView.kt").write_text("class PongView")
    return module, lus


def test_un_chemin_du_conteneur_se_lit_dans_le_workspace(edition, tmp_path):
    module, lus = edition
    assert lanceur_agent.corriger_lecture_des_editions() == "correctif édition posé"
    assert module._read_text_if_exists("/workspace/app/PongView.kt") == "class PongView"
    assert lus == [str(tmp_path / "app" / "PongView.kt")]


def test_un_chemin_de_l_hote_reste_tel_quel(edition, tmp_path):
    module, lus = edition
    lanceur_agent.corriger_lecture_des_editions()
    hote = str(tmp_path / "app" / "PongView.kt")
    assert module._read_text_if_exists(hote) == "class PongView" and lus == [hote]


def test_un_chemin_relatif_se_lit_dans_le_workspace(edition, tmp_path):
    """Test du site de présentation, 2026-10-21 : Hermes OS demande des chemins
    relatifs à l'agent, qui a donc écrit `patch(path="index.html")`. Le
    correctif ne couvrait que `/workspace/...` : deux `patch` refusés sur
    « Failed to read file: index.html », la réparation a conclu READY sans
    avoir corrigé le fichier."""
    module, lus = edition
    lanceur_agent.corriger_lecture_des_editions()
    assert module._read_text_if_exists("app/PongView.kt") == "class PongView"
    assert lus == [str(tmp_path / "app" / "PongView.kt")]


def test_sans_workspace_connu_rien_n_est_pose(edition, monkeypatch):
    monkeypatch.delenv("HERMES_OS_WORKSPACE")
    assert "non posé" in lanceur_agent.corriger_lecture_des_editions()
