"""2026-09-27 : la santé Omarchy servie au frontend doit porter `runtime`,
que OmarchyHealthSchema (frontend/src/services/omarchy-client.ts) exige —
sans lui, la vue System › Omarchy était en erreur permanente.

Appelle la fonction de route directement : démarrer l'application entière
ici faisait fuir son état dans les tests suivants (test_vue_operations)."""


def test_la_sante_omarchy_porte_le_statut_du_runtime():
    from backend.api.routes.system import system_omarchy_health

    corps = system_omarchy_health()
    for cle in ("status", "detected", "cli_available", "hermes_home", "config_roots", "protected_roots", "detail", "runtime"):
        assert cle in corps, cle
    for cle in ("status", "ready", "available", "status_detail", "skill_registered", "cli_available", "shell_available", "skill_available"):
        assert cle in corps["runtime"], cle
