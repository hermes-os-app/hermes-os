from __future__ import annotations

import json

import pytest

from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
from backend.security import acp_bridge
from backend.security.aegis_engine import AegisDecision, Verdict


class _Stdin:
    def __init__(self) -> None:
        self.payloads: list[dict] = []

    def write(self, payload: bytes) -> None:
        self.payloads.append(json.loads(payload.decode()))


class _Proc:
    def __init__(self) -> None:
        self.stdin = _Stdin()


@pytest.mark.asyncio
async def test_permission_request_uses_aegis_gate_instead_of_acp_option_picker(monkeypatch) -> None:
    session = SessionAgent(session_id="s1", cwd="/tmp/workspace", proc=_Proc())

    expected = AegisDecision(
        verdict=Verdict.REQUIRE_HUMAN_VALIDATION,
        reason="pending",
        action_type="file_write",
    )
    seen: list[tuple[dict, object]] = []

    class _Gate:
        def evaluate(self, params: dict, context: object) -> AegisDecision:
            seen.append((params, context))
            return expected

        def statut(self, params, context):
            return "refused"  # l'opérateur refuse : l'agent reçoit un refus

    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **_kwargs: None)

    await HermesAgentACP._repondre(
        HermesAgentACP(),
        session,
        {
            "id": 7,
            "method": "session/request_permission",
            "params": {
                "toolCall": {
                    "kind": "edit",
                    "title": "write file",
                    "content": [{"type": "diff", "path": "note.txt", "newText": "x"}],
                },
                "options": [
                    {"optionId": "allow_always"},
                    {"optionId": "allow_once"},
                ],
            },
        },
    )

    assert len(seen) == 1
    response = session.proc.stdin.payloads[-1]
    assert response["result"]["outcome"] == {"outcome": "cancelled"}


@pytest.mark.asyncio
async def test_hard_workspace_denial_never_enters_legacy_option_selection(monkeypatch) -> None:
    session = SessionAgent(session_id="s2", cwd="/tmp/workspace", proc=_Proc())
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **_kwargs: None)
    raisons: list[str] = []

    class _Gate:
        def demander(self, params, context, *, raison):
            raisons.append(raison)
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason=raison,
                                 action_type="file_write")

        def statut(self, params, context):
            return "refused"

    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())

    await acp_bridge._repondre_securise(
        HermesAgentACP(),
        session,
        {
            "id": 8,
            "method": "session/request_permission",
            "params": {
                "toolCall": {
                    "content": [{"type": "diff", "path": "/etc/passwd", "newText": "x"}],
                },
                "options": [{"optionId": "allow_always"}],
            },
        },
    )

    response = session.proc.stdin.payloads[-1]
    assert response["result"]["outcome"] == {"outcome": "cancelled"}
    # Un DENY reste un DENY (2026-10-08) : refusée sans être soumise —
    # du 2026-10-07 au 2026-10-08, elle partait dans la file d'approbations.
    assert raisons == []


# ═══ Le verdict d'Aegis est appliqué tel quel (smoke test 2026-10-07) ═══
#
# Le pont réduisait tout verdict non-DENY à « accord humain requis » : à
# l'autonomie `full`, dans un projet validé, chaque `write_file` de chaque
# mission était annulé en ~30 ms (« Edit approval denied by ACP client »),
# et les missions annonçaient un succès au-dessus d'un workspace inchangé.


def _porte(monkeypatch, security_config, racine, autonomie, tmp_path):
    from backend.memory.db import init_db, make_engine, make_session_factory
    from backend.security import acp_permissions
    from backend.security.aegis_engine import AegisEngine
    from backend.security.permission_matrix import PermissionMatrix

    monkeypatch.setattr("backend.security.autonomy.lire_derogation", lambda: None)
    monkeypatch.setattr(acp_permissions, "_project_for_workspace", lambda _cwd: "p1")
    monkeypatch.setattr(acp_permissions, "authorized_root", lambda _pid: str(racine))
    porte = acp_permissions.AegisACPPermissionGate.__new__(acp_permissions.AegisACPPermissionGate)
    porte._engine = AegisEngine(PermissionMatrix({**security_config, "autonomy_level": autonomie}), [])
    moteur = make_engine(str(tmp_path / "approbations.db"))
    init_db(moteur)
    porte._session_factory = make_session_factory(moteur)
    return porte


def _demande(chemin):
    return {"toolCall": {"kind": "edit", "title": f"Approve edit: {chemin}",
                         "content": [{"type": "diff", "path": str(chemin), "newText": "ok"}]}}


@pytest.mark.parametrize("autonomie", ["medium", "high", "full"])
def test_une_ecriture_que_aegis_autorise_est_accordee(monkeypatch, security_config, tmp_path, autonomie):
    from backend.security.acp_permissions import ACPPermissionContext

    racine = tmp_path / "projet"
    racine.mkdir()
    porte = _porte(monkeypatch, security_config, racine, autonomie, tmp_path)
    decision = porte.evaluate(_demande(racine / "normal.txt"), ACPPermissionContext(cwd=str(racine)))
    assert decision.verdict is Verdict.ALLOW, decision.reason


def test_sous_le_seuil_d_autonomie_l_accord_humain_reste_exige(monkeypatch, security_config, tmp_path):
    from backend.security.acp_permissions import ACPPermissionContext

    racine = tmp_path / "projet"
    racine.mkdir()
    porte = _porte(monkeypatch, security_config, racine, "low", tmp_path)
    decision = porte.evaluate(_demande(racine / "normal.txt"), ACPPermissionContext(cwd=str(racine)))
    assert decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION


def test_un_fichier_secret_demande_toujours_l_operateur(monkeypatch, security_config, tmp_path):
    """La rigueur au-delà d'ALLOW est celle d'Aegis lui-même, pas du pont."""
    from backend.security.acp_permissions import ACPPermissionContext

    racine = tmp_path / "projet"
    racine.mkdir()
    porte = _porte(monkeypatch, security_config, racine, "full", tmp_path)
    decision = porte.evaluate(_demande(racine / ".env"), ACPPermissionContext(cwd=str(racine)))
    assert decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION


def test_hors_du_projet_n_est_jamais_accorde(monkeypatch, security_config, tmp_path):
    """Hors du projet, Aegis refuse et le refus tient : ni accordé, ni mis
    en file pour un accord (2026-10-08). Du 2026-10-07 au 2026-10-08, la
    porte le transformait en demande à l'opérateur — une escalade qui
    compensait le chemin relatif mal résolu du run 7, corrigé depuis."""
    from backend.security import approvals
    from backend.security.acp_permissions import ACPPermissionContext

    racine = tmp_path / "projet"
    racine.mkdir()
    porte = _porte(monkeypatch, security_config, racine, "full", tmp_path)
    contexte = ACPPermissionContext(cwd=str(racine))
    decision = porte.evaluate(_demande(tmp_path / "ailleurs.txt"), contexte)
    assert decision.verdict is Verdict.DENY
    assert "outside" in decision.reason
    with porte._session_factory() as session:  # noqa: SLF001
        file = approvals.list_approvals(session, status=approvals.ApprovalStatus.PENDING)
    assert file == []
    assert porte.statut(_demande(tmp_path / "ailleurs.txt"), contexte) == ""


def test_un_chemin_relatif_est_juge_depuis_le_workspace(monkeypatch, security_config, tmp_path):
    """Run 7 du 2026-10-07 : `ANALYSE-BRIEF-ET-IMAGES.md`, relatif, était
    comparé à la racine du projet sans être résolu — « outside the
    project's root », la première écriture de la mission refusée."""
    from backend.security.acp_permissions import ACPPermissionContext

    racine = tmp_path / "projet"
    racine.mkdir()
    porte = _porte(monkeypatch, security_config, racine, "full", tmp_path)
    decision = porte.evaluate(_demande("ANALYSE-BRIEF-ET-IMAGES.md"), ACPPermissionContext(cwd=str(racine)))
    assert decision.verdict is Verdict.ALLOW, decision.reason


@pytest.mark.asyncio
async def test_le_pont_attend_la_decision_de_l_operateur(monkeypatch) -> None:
    """L'ancienne porte annulait à l'instant de la mise en file : l'accord
    arrivait pour une écriture que plus personne ne tentait."""
    session = SessionAgent(session_id="s5", cwd="/tmp/workspace", proc=_Proc())
    reponses = iter(["pending", "pending", "approved"])

    class _Gate:
        def evaluate(self, params, context):
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason="secret",
                                 action_type="file_write")

        def statut(self, params, context):
            return next(reponses)

    consignes = []
    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setattr(acp_bridge, "INTERVALLE_OPERATEUR_S", 0.01)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **kw: consignes.append(kw))
    await acp_bridge._repondre_securise(HermesAgentACP(), session, {
        "id": 11, "method": "session/request_permission",
        "params": {"toolCall": {"content": [{"type": "diff", "path": "/tmp/workspace/.env"}]}}})
    assert session.proc.stdin.payloads[-1]["result"]["outcome"] == {
        "outcome": "selected", "optionId": "allow_once"}
    assert [c["issue"] for c in consignes] == ["en_attente", "accordee"]


@pytest.mark.asyncio
async def test_sans_decision_l_attente_finit_par_un_refus_explique(monkeypatch) -> None:
    session = SessionAgent(session_id="s6", cwd="/tmp/workspace", proc=_Proc())

    class _Gate:
        def evaluate(self, params, context):
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason="secret",
                                 action_type="file_write")

        def statut(self, params, context):
            return "pending"

    consignes = []
    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setattr(acp_bridge, "INTERVALLE_OPERATEUR_S", 0.01)
    monkeypatch.setattr(acp_bridge, "ATTENTE_OPERATEUR_S", 0.05)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **kw: consignes.append(kw))
    await acp_bridge._repondre_securise(HermesAgentACP(), session, {
        "id": 12, "method": "session/request_permission",
        "params": {"toolCall": {"content": [{"type": "diff", "path": "/tmp/workspace/.env"}]}}})
    assert session.proc.stdin.payloads[-1]["result"]["outcome"] == {"outcome": "cancelled"}
    assert "sans décision de l'opérateur" in consignes[-1]["detail"]


@pytest.mark.asyncio
async def test_le_pont_repond_allow_once_jamais_allow_always(monkeypatch) -> None:
    session = SessionAgent(session_id="s3", cwd="/tmp/workspace", proc=_Proc())

    class _Gate:
        def evaluate(self, params, context):
            return AegisDecision(verdict=Verdict.ALLOW, reason="auto-allowed at 'full'",
                                 action_type="file_write")

    consignes = []
    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **kw: consignes.append(kw))
    await acp_bridge._repondre_securise(HermesAgentACP(), session, {
        "id": 9, "method": "session/request_permission",
        "params": {"toolCall": {"content": [{"type": "diff", "path": "/tmp/workspace/a.txt"}]},
                   "options": [{"optionId": "allow_always"}, {"optionId": "allow_once"}]}})
    assert session.proc.stdin.payloads[-1]["result"]["outcome"] == {
        "outcome": "selected", "optionId": "allow_once"}
    assert consignes[-1]["detail"] == "auto-allowed at 'full'"


# Smoke test du 2026-10-07, second défaut derrière « aucune mission n'a créé
# son fichier » : une fois l'écriture accordée, l'agent a écrit le chemin
# hôte du workspace depuis son conteneur — « completed », rien sur le disque.
# Sous terminal isolé, ses outils de fichiers ne voient le workspace que par
# /workspace.

async def _demander_dans_le_conteneur(monkeypatch, tmp_path, chemin):
    racine = tmp_path / "projet"
    racine.mkdir()
    session = SessionAgent(session_id="s4", cwd=str(racine), proc=_Proc())
    vus, consignes = [], []

    class _Gate:
        def evaluate(self, params, context):
            vus.append(params["toolCall"]["content"][0]["path"])
            return AegisDecision(verdict=Verdict.ALLOW, reason="ok", action_type="file_write")

        def demander(self, params, context, *, raison):
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason=raison,
                                 action_type="file_write")

        def statut(self, params, context):
            return "refused"

    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: True)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **kw: consignes.append(kw))
    await acp_bridge._repondre_securise(HermesAgentACP(), session, {
        "id": 10, "method": "session/request_permission",
        "params": {"toolCall": {"content": [{"type": "diff", "path": chemin, "newText": "ok"}],
                                "locations": [{"path": chemin}]}}})
    return racine, session.proc.stdin.payloads[-1]["result"]["outcome"], vus, consignes


@pytest.mark.asyncio
async def test_un_chemin_du_conteneur_est_juge_sur_son_chemin_hote(monkeypatch, tmp_path) -> None:
    racine, issue, vus, _ = await _demander_dans_le_conteneur(
        monkeypatch, tmp_path, "/workspace/livrable.txt")
    assert issue == {"outcome": "selected", "optionId": "allow_once"}
    assert vus == [str(racine / "livrable.txt")]


@pytest.mark.asyncio
async def test_le_chemin_hote_dans_le_conteneur_est_refuse_pas_perdu(monkeypatch, tmp_path) -> None:
    racine = tmp_path / "projet"
    _, issue, vus, consignes = await _demander_dans_le_conteneur(
        monkeypatch, tmp_path, str(racine / "livrable.txt"))
    assert issue == {"outcome": "cancelled"}
    assert vus == []  # Aegis n'a même pas été consulté
    assert "/workspace" in consignes[-1]["detail"]


@pytest.mark.asyncio
async def test_sortir_du_montage_par_dotdot_reste_hors_du_workspace(monkeypatch, tmp_path) -> None:
    _, issue, vus, _ = await _demander_dans_le_conteneur(
        monkeypatch, tmp_path, "/workspace/../etc/passwd")
    assert issue == {"outcome": "cancelled"}
    assert vus == []
