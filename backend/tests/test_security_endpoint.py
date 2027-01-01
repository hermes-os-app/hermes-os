"""Les verdicts d'Aegis, pris à l'agent lui-même.

Ces tests passaient par `POST /security/evaluate` jusqu'au §9.2
(2026-09-28), qui a retiré la route faute d'appelant — ni cockpit, ni
script, ni plugin. Les propriétés qu'ils tenaient ne dépendaient pas de la
route : elles sont reportées sur `AegisAgent.evaluate`/`advise`, que toute
action réelle traverse.
"""
from __future__ import annotations

import asyncio

from backend.security.aegis_engine import ActionRequest


def _aegis(client):
    # `client` installe le registre de test ; la route d'approbation lit
    # Aegis au même endroit.
    from backend.api.routes import security as routes_securite

    return routes_securite.get_agent_registry().get("aegis")


def test_evaluate_returns_decision_for_mandatory_category(client):
    # git_critical is not path_based, so this exercises the mandatory-
    # validation rule without depending on the environment's ALLOWED_PATHS.
    decision = _aegis(client).evaluate(ActionRequest(
        action_type="git_critical", description="force push to main"))
    assert decision.verdict.value == "require_human_validation"
    assert decision.action_type == "git_critical"


def test_evaluate_denies_unwhitelisted_write(client):
    decision = _aegis(client).evaluate(ActionRequest(
        action_type="file_write", description="write a file",
        target_path="/definitely/not/allowed.txt"))
    assert decision.verdict.value == "deny"


def test_evaluate_handles_unknown_action_type(client):
    decision = _aegis(client).evaluate(ActionRequest(action_type="nonsense", description="?"))
    assert decision.verdict.value == "require_human_validation"


def test_advisory_defaults_to_none(client):
    decision = _aegis(client).evaluate(ActionRequest(
        action_type="git_critical", description="force push to main"))
    assert decision.advisory is None


def test_advise_populates_it_on_require_human_validation(client):
    aegis = _aegis(client)
    action = ActionRequest(action_type="git_critical", description="force push to main")
    decision = asyncio.run(aegis.advise(action, aegis.evaluate(action)))
    assert decision.verdict.value == "require_human_validation"
    assert decision.advisory is not None


def test_advise_is_noop_on_allow_or_deny(client, tmp_path):
    aegis = _aegis(client)
    action = ActionRequest(action_type="file_read", description="?",
                           target_path=str(tmp_path / "f.txt"))
    decision = asyncio.run(aegis.advise(action, aegis.evaluate(action)))
    # ALLOWED_PATHS in the test app's .env won't cover tmp_path, so this
    # is actually a deny — either way (allow or deny), advisory stays
    # unset since it's only populated for require_human_validation.
    assert decision.verdict.value in {"allow", "deny"}
    assert decision.advisory is None
