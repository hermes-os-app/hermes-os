"""Tri des approbations Aegis pour le bureau Omarchy (2026-09-27).

L'incident : `omarchy theme current` était un `system_command` à validation
obligatoire. L'interface relit le thème en continu et chaque accord ne sert
qu'une fois — six approbations données puis consommées dans la journée, la
septième déjà en attente. Ces tests fixent le tri : les lectures passent,
les préférences réversibles passent au niveau livré, et ce qui exécute du
code tiers ou n'est pas listé reste soumis à un humain.
"""
from __future__ import annotations

import pytest

import yaml

from backend.integrations.omarchy.command_executor import categorie_aegis
from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
from backend.security.permission_matrix import PermissionMatrix


@pytest.mark.parametrize("argv, attendu", [
    (["theme", "list"], "desktop_read"),
    (["theme", "current"], "desktop_read"),
    (["theme", "set", "Tokyo Night"], "desktop_preference"),
    (["theme", "set", "catppuccin-latte"], "desktop_preference"),
    # Un nom qui remonte l'arborescence n'est plus une préférence.
    (["theme", "set", "../../etc"], "system_command"),
    (["theme", "set", "a/b"], "system_command"),
    (["theme", "set"], "system_command"),
    # Code tiers téléchargé et exécuté : reste à validation obligatoire.
    (["plugin", "add", "https://example.com/x.git"], "system_command"),
    (["update"], "system_command"),
    ([], "system_command"),
])
def test_chaque_commande_a_sa_categorie(argv, attendu):
    assert categorie_aegis(argv) == attendu


def _matrice() -> PermissionMatrix:
    with open("config/security.yaml", encoding="utf-8") as f:
        return PermissionMatrix(yaml.safe_load(f))


def _moteur() -> AegisEngine:
    return AegisEngine(_matrice(), [])


def _verdict(action_type: str) -> Verdict:
    return _moteur().evaluate(ActionRequest(action_type=action_type, description="t")).verdict


def test_la_lecture_du_theme_ne_demande_plus_d_approbation():
    assert _verdict("desktop_read") is Verdict.ALLOW


def test_changer_de_theme_passe_au_niveau_livre():
    assert _verdict("desktop_preference") is Verdict.ALLOW


def test_une_commande_systeme_reste_soumise_a_un_humain():
    assert _verdict("system_command") is Verdict.REQUIRE_HUMAN_VALIDATION


def test_le_filet_de_verification_n_est_plus_inerte_au_niveau_livre():
    """HOS-121 : au niveau livré, `verification_run` exigeait `high` et le
    filet répondait « je n'ai pas mesuré » à chaque mission."""
    matrice = _matrice()
    assert matrice.autonomy_level == "medium"
    assert matrice.get_category("verification_run").min_autonomy_for_auto_allow == "medium"
