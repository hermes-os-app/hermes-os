"""Une variante `session/update` inconnue ne disparaît plus sans trace (dette P2 du handoff du 2026-09-14)."""
import logging

from backend.ral.adapters import hermes_agent_acp as acp


def _notif(genre):
    return {"method": "session/update", "params": {"update": {"sessionUpdate": genre}}}


def test_une_variante_inconnue_est_comptee_et_journalisee_une_fois(caplog):
    acp._variantes_inconnues.clear()
    with caplog.at_level(logging.WARNING, logger="hermes_os.ral.acp"):
        for _ in range(3):
            assert acp.HermesAgentACP.morceau(_notif("plan")) == ("", "", None)
    assert acp.variantes_inconnues() == {"plan": 3}
    assert len([r for r in caplog.records if "plan" in r.getMessage()]) == 1


def test_une_variante_connue_n_est_pas_signalee():
    acp._variantes_inconnues.clear()
    assert acp.HermesAgentACP.morceau({"params": {"update": {
        "sessionUpdate": "agent_message_chunk", "content": {"text": "x"}}}}) == ("reponse", "x", None)
    assert acp.HermesAgentACP.morceau(_notif("available_commands_update"))[0] == "commandes"
    assert acp.variantes_inconnues() == {}
