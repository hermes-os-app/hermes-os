"""Un DENY d'Aegis reste un DENY sur le chemin ACP (décision du 2026-10-08).

L'incident : du 2026-10-07 au 2026-10-08, une écriture de l'agent hors du
workspace — ou qu'Aegis refusait — partait dans la file d'approbations. Le
chat affichait alors une carte « Autoriser » sur une frontière dure
(`/etc/passwd` compris), contre la règle « DENY reste DENY ». L'escalade
compensait un défaut résolu depuis : un chemin relatif jugé depuis le
répertoire du backend (run 7). Les écritures Omarchy, seul hors-workspace
légitime, ont leurs outils et leur accord à chaque écriture.
"""
from __future__ import annotations

import pytest

from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
from backend.security import acp_bridge
from backend.security.aegis_engine import AegisDecision, Verdict


class _Stdin:
    def __init__(self):
        self.payloads = []

    def write(self, data):
        import json

        self.payloads.append(json.loads(data.decode()))


class _Proc:
    def __init__(self):
        self.stdin = _Stdin()


class _GateQuiNotePout:
    def __init__(self):
        self.demandes = []

    def demander(self, params, context, *, raison):
        self.demandes.append(raison)
        return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason=raison,
                             action_type="file_write", approval_id="ap-1")

    def evaluate(self, params, context):
        return AegisDecision(verdict=Verdict.ALLOW, reason="ok", action_type="file_write")

    def statut(self, params, context):
        return "refused"


async def _demander(monkeypatch, chemin, *, cwd="/tmp/workspace"):
    porte, consignes = _GateQuiNotePout(), []
    monkeypatch.setattr(acp_bridge, "_gate", lambda: porte)
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setattr(acp_bridge, "INTERVALLE_OPERATEUR_S", 0.0)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **kw: consignes.append(kw))
    session = SessionAgent(session_id="s", cwd=cwd, proc=_Proc())
    await acp_bridge._repondre_securise(HermesAgentACP(), session, {
        "id": 1, "method": "session/request_permission",
        "params": {"toolCall": {"content": [{"type": "diff", "path": chemin, "newText": "x"}]}}})
    return session.proc.stdin.payloads[-1]["result"]["outcome"], porte, consignes


@pytest.mark.asyncio
async def test_hors_du_workspace_est_refuse_sans_etre_soumis(monkeypatch):
    issue, porte, consignes = await _demander(monkeypatch, "/etc/passwd")
    assert issue == {"outcome": "cancelled"}
    assert porte.demandes == []  # aucune carte « Autoriser » sur une frontière dure
    # Refusé, pas en silence : la raison est au journal ACP.
    assert consignes[-1]["issue"] == acp_bridge._journal.REFUSEE_HORS_WORKSPACE
    assert "hors du workspace confié" in consignes[-1]["detail"]


@pytest.mark.asyncio
async def test_un_document_protege_reste_soumis_a_l_operateur(monkeypatch, tmp_path):
    """Protection de Hermes OS dans le workspace, pas un refus d'Aegis."""
    (tmp_path / "PROJECT_SPEC.md").write_text("cahier")
    monkeypatch.setattr(HermesAgentACP, "_touche_un_protege",
                        staticmethod(lambda _p: "PROJECT_SPEC.md"))
    issue, porte, _ = await _demander(monkeypatch, str(tmp_path / "PROJECT_SPEC.md"), cwd=str(tmp_path))
    assert porte.demandes and "définit le travail" in porte.demandes[0]
    assert issue == {"outcome": "cancelled"}  # l'opérateur a refusé


def test_un_deny_d_aegis_ne_remplit_pas_la_file(monkeypatch, tmp_path):
    from backend.core.config import load_security_config
    from backend.memory.db import init_db, make_engine, make_session_factory
    from backend.security import acp_permissions, approvals
    from backend.security.aegis_engine import AegisEngine
    from backend.security.acp_permissions import ACPPermissionContext
    from backend.security.permission_matrix import PermissionMatrix

    racine = tmp_path / "projet"
    racine.mkdir()
    monkeypatch.setattr("backend.security.autonomy.lire_derogation", lambda: None)
    monkeypatch.setattr(acp_permissions, "_project_for_workspace", lambda _cwd: "p1")
    monkeypatch.setattr(acp_permissions, "authorized_root", lambda _pid: str(racine))
    porte = acp_permissions.AegisACPPermissionGate.__new__(acp_permissions.AegisACPPermissionGate)
    porte._engine = AegisEngine(PermissionMatrix({**load_security_config(), "autonomy_level": "full"}), [])
    moteur = make_engine(str(tmp_path / "approbations.db"))
    init_db(moteur)
    porte._session_factory = make_session_factory(moteur)

    demande = {"toolCall": {"kind": "edit", "title": "Approve edit",
                            "content": [{"type": "diff", "path": str(tmp_path / "ailleurs.txt"),
                                         "newText": "x"}]}}
    decision = porte.evaluate(demande, ACPPermissionContext(cwd=str(racine)))
    assert decision.verdict is Verdict.DENY
    with porte._session_factory() as session:
        assert approvals.list_approvals(session, status=approvals.ApprovalStatus.PENDING) == []
