from __future__ import annotations

import os

from backend.ral.adapters import lanceur_agent
from backend.ral.adapters.lanceur_agent import configurer_racine_ecriture, museler


def test_configurer_racine_ecriture_propage_le_workspace(monkeypatch) -> None:
    monkeypatch.setattr(lanceur_agent, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setenv("HERMES_OS_WORKSPACE", "/tmp/hermes-workspace")
    monkeypatch.delenv("HERMES_WRITE_SAFE_ROOT", raising=False)

    assert configurer_racine_ecriture() == os.path.abspath("/tmp/hermes-workspace")
    assert os.environ["HERMES_WRITE_SAFE_ROOT"] == os.path.abspath("/tmp/hermes-workspace")


def test_sous_conteneur_la_racine_d_ecriture_couvre_slash_workspace(monkeypatch) -> None:
    """Smoke test 2026-10-07 : `write_file('/workspace/conteneur.txt')` refusé
    « outside HERMES_WRITE_SAFE_ROOT (/tmp/hermes-smoke) » — le seul chemin
    qui, depuis le conteneur, atteint le workspace."""
    monkeypatch.setattr(lanceur_agent, "fichiers_dans_le_conteneur", lambda: True)
    monkeypatch.setenv("HERMES_OS_WORKSPACE", "/tmp/hermes-workspace")
    monkeypatch.delenv("HERMES_WRITE_SAFE_ROOT", raising=False)

    assert configurer_racine_ecriture() == os.path.abspath("/tmp/hermes-workspace")
    assert os.environ["HERMES_WRITE_SAFE_ROOT"].split(os.pathsep) == [
        os.path.abspath("/tmp/hermes-workspace"), "/workspace"]


def test_configurer_racine_ecriture_ne_remplace_pas_une_racine_absente(monkeypatch) -> None:
    monkeypatch.delenv("HERMES_OS_WORKSPACE", raising=False)
    monkeypatch.setenv("HERMES_WRITE_SAFE_ROOT", "/tmp/existing-root")

    assert configurer_racine_ecriture() == os.path.abspath("/tmp/existing-root")
    assert os.environ["HERMES_WRITE_SAFE_ROOT"] == "/tmp/existing-root"


def test_museler_conserve_les_canaux_explicitement_fournis() -> None:
    result = museler(("cmd", "arg", None, "stdin-explicite", "stdout-explicite"), {})

    assert result == {}
