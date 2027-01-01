"""Incident du 2026-10-21 : model.default est devenu l'abonnement Claude et le
ticker de routines l'a servi sous un bail llama-server (503 « injoignable »).
`cron.model` doit primer, sans toucher au modèle par défaut de l'agent."""
import pytest

from backend.runtime import ticker_routines


def _config(tmp_path, monkeypatch, texte):
    (tmp_path / "config.yaml").write_text(texte, encoding="utf-8")
    monkeypatch.setattr("backend.services.routines_agent._hermes_home", lambda: tmp_path)


def test_cron_model_prime_sur_le_modele_par_defaut(tmp_path, monkeypatch):
    _config(tmp_path, monkeypatch,
            "model:\n  default: claude-sonnet-5-5\ncron:\n  model: saluki-27b-iq2-mtp-128k\n")
    assert ticker_routines.modele_de_l_agent() == "saluki-27b-iq2-mtp-128k"


def test_sans_cron_model_on_retombe_sur_le_defaut(tmp_path, monkeypatch):
    _config(tmp_path, monkeypatch, "model:\n  default: qwen\n")
    assert ticker_routines.modele_de_l_agent() == "qwen"


def test_aucun_modele_leve(tmp_path, monkeypatch):
    _config(tmp_path, monkeypatch, "cron: {}\n")
    with pytest.raises(RuntimeError):
        ticker_routines.modele_de_l_agent()


def test_un_profil_sans_role_garde_sa_fenetre_mesuree():
    """Incident du 2026-10-21 : saluki-27b, porté par aucun rôle, était servi à
    8192 (défaut du client) et l'agent exigeait 64k."""
    from backend.conversation.harnais import fenetre_de

    assert fenetre_de("saluki-27b-iq2-mtp-128k") == 131072
