"""Un projet peut demander plus, ou moins, que le niveau général ; jamais franchir une validation obligatoire (2026-12-31)."""
from __future__ import annotations

import pytest

from backend.core.config import load_security_config
from backend.projects import project_manager as P
from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
from backend.security.permission_matrix import PermissionMatrix


@pytest.fixture
def moteur(tmp_path):
    def faire(general):
        m = PermissionMatrix(load_security_config())
        m.autonomy_level = general
        return AegisEngine(m, [str(tmp_path)]), str(tmp_path / "a.txt")
    return faire


@pytest.mark.parametrize("general, projet, attendu", [
    ("full", "low", Verdict.REQUIRE_HUMAN_VALIDATION), ("low", "high", Verdict.ALLOW),
    ("low", None, Verdict.REQUIRE_HUMAN_VALIDATION), ("high", None, Verdict.ALLOW)])
def test_le_niveau_du_projet_remplace_le_general(moteur, general, projet, attendu):
    e, cible = moteur(general)
    assert e.evaluate(ActionRequest("file_write", "écrire", cible), autonomie=projet).verdict is attendu


def test_une_suppression_demande_toujours(moteur):
    e, cible = moteur("low")
    assert e.evaluate(ActionRequest("file_delete", "supprimer", cible), autonomie="high").verdict is Verdict.REQUIRE_HUMAN_VALIDATION


def test_full_et_l_inconnu_sont_refuses():
    for niveau in ("full", "tout", ""):
        with pytest.raises(P.AutonomieInvalide):
            P.definir_autonomie(None, "p", niveau)
