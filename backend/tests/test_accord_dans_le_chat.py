"""Une action suspendue par Aegis s'annonce dans le Chat et reprend telle
quelle à l'accord (2026-10-08).

L'incident : une écriture de l'agent qu'Aegis soumettait à l'opérateur
attendait dix minutes (`acp_bridge`) sans que le Chat n'en dise un mot —
la demande n'existait que dans Gouvernance, et le tour semblait figé. Sur
le chemin direct, la même demande revenait au modèle comme un refus.
"""
from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace

import pytest

from backend.security import annonce_accord
from backend.security.aegis_engine import ActionRequest, AegisDecision, Verdict


class _Aegis:
    """Aegis qui attend un humain, puis accorde une fois l'accord déposé."""

    def __init__(self, premier: Verdict = Verdict.REQUIRE_HUMAN_VALIDATION):
        self.appels = 0
        self.premier = premier

    def evaluate(self, action):
        self.appels += 1
        if self.appels == 1:
            return AegisDecision(verdict=self.premier, reason="validation requise",
                                 action_type=action.action_type,
                                 approval_id="ap-1" if self.premier is Verdict.REQUIRE_HUMAN_VALIDATION else None)
        return AegisDecision(verdict=Verdict.ALLOW, reason="accord consommé",
                             action_type=action.action_type)


def _action():
    return ActionRequest(action_type="file_write", description="Write to a.txt",
                         target_path="/p/a.txt", requesting_agent="atlas")


def _porte(monkeypatch, statuts, aegis=None):
    suite = iter(statuts)
    monkeypatch.setattr("backend.security.porte_execution.statut_de",
                        lambda _id: {"status": next(suite, statuts[-1])})
    monkeypatch.setattr(annonce_accord, "INTERVALLE_S", 0.0)
    annonces = []
    porte = annonce_accord.AegisQuiAttend(aegis or _Aegis(), lambda k, c: annonces.append((k, c)),
                                          threading.Event(), attente_s=5)
    return porte, annonces


def test_accordee_l_action_reprend_telle_quelle(monkeypatch):
    aegis = _Aegis()
    porte, annonces = _porte(monkeypatch, ["pending", "approved"], aegis)
    porte.diff = "--- a\n+++ b\n+x\n"
    decision = porte.evaluate(_action())
    assert decision.verdict is Verdict.ALLOW
    # La même action réévaluée : c'est Aegis qui consomme l'accord.
    assert aegis.appels == 2
    genre, charge = annonces[0]
    assert genre == "approval_required"
    assert charge["approval_id"] == "ap-1" and charge["cible"] == "/p/a.txt"
    assert charge["diff"].startswith("--- a") and charge["risque"] in ("faible", "moyen", "élevé")
    assert charge["expire_le"] and charge["reprise"] == "suspendue"
    assert annonces[-1] == ("approval_resolved",
                            {"approval_id": "ap-1", "issue": "approved", "detail": "l'action reprend"})


def test_refusee_l_action_ne_s_execute_pas(monkeypatch):
    porte, annonces = _porte(monkeypatch, ["refused"])
    assert porte.evaluate(_action()).verdict is Verdict.DENY
    assert annonces[-1][1]["issue"] == "refused"


def test_un_deny_n_est_jamais_attendu_ni_soumis(monkeypatch):
    aegis = _Aegis(premier=Verdict.DENY)
    porte, annonces = _porte(monkeypatch, ["approved"], aegis)
    assert porte.evaluate(_action()).verdict is Verdict.DENY
    assert annonces == [] and aegis.appels == 1


def test_un_tour_ferme_libere_l_outil_sans_rien_accorder(monkeypatch):
    porte, annonces = _porte(monkeypatch, ["pending"])
    porte._annule.set()
    assert porte.evaluate(_action()).verdict is Verdict.REQUIRE_HUMAN_VALIDATION
    assert annonces[-1][1]["issue"] == "expired"


def test_la_fusion_sort_l_annonce_pendant_que_le_modele_attend():
    from backend.conversation.trace_du_tour import _Annonce, _fusionner

    annonces: asyncio.Queue = asyncio.Queue()
    libere = asyncio.Event()

    async def modele():
        yield SimpleNamespace(kind="content", text="Je vais écrire.", tool_calls=None)
        await libere.wait()  # l'outil attend l'opérateur
        yield SimpleNamespace(kind="content", text=" Fait.", tool_calls=None)

    async def scenario():
        vus = []
        async for m in _fusionner(modele(), annonces):
            vus.append(m.kind)
            if m.kind == "content" and m.text == "Je vais écrire.":
                annonces.put_nowait(_Annonce("approval_required", "", [{"approval_id": "x"}]))
            if m.kind == "approval_required":
                libere.set()
        return vus

    assert asyncio.run(asyncio.wait_for(scenario(), 5)) == [
        "content", "approval_required", "content"]


def test_la_charge_voyage_sous_la_cle_approval():
    from backend.conversation.trace_du_tour import _charge_du_morceau

    assert _charge_du_morceau("approval_required", [{"approval_id": "x"}]) == (
        "approval", {"approval_id": "x"})
    assert _charge_du_morceau("tool_calls", [1]) == ("tool_calls", [1])
    assert _charge_du_morceau("commands", [2]) == ("commands", [2])


@pytest.mark.asyncio
async def test_l_ecriture_suspendue_de_l_agent_s_annonce_au_tour_qui_ecoute(monkeypatch):
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent
    from backend.security import acp_bridge

    class _Stdin:
        def __init__(self):
            self.ecrit = []

        def write(self, octets):
            self.ecrit.append(json.loads(octets.decode()))

    session = SessionAgent(session_id="s1", cwd="/tmp/ws", proc=SimpleNamespace(stdin=_Stdin()))
    recus = []
    session.observateur = lambda genre, texte, charge: recus.append((genre, charge[0]))

    statuts = iter(["pending", "approved"])

    class _Gate:
        def evaluate(self, params, contexte):
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason="à valider",
                                 action_type="file_write", approval_id="ap-9")

        def statut(self, params, contexte):
            return next(statuts)

    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge, "INTERVALLE_OPERATEUR_S", 0.0)
    monkeypatch.setattr(acp_bridge, "fichiers_dans_le_conteneur", lambda: False)
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **_: None)
    monkeypatch.setattr(HermesAgentACP, "_hors_workspace", lambda self, s, p: "")
    monkeypatch.setattr(HermesAgentACP, "_touche_un_protege", lambda self, p: "")

    await HermesAgentACP._repondre(HermesAgentACP(), session, {
        "id": 3, "method": "session/request_permission",
        "params": {"toolCall": {"kind": "edit", "title": "write_file",
                                "content": [{"type": "diff", "path": "note.txt",
                                             "oldText": "a\n", "newText": "b\n"}]},
                   "options": [{"optionId": "allow_once"}]}})

    assert [g for g, _ in recus] == ["approbation", "approbation_fin"]
    annonce = recus[0][1]
    assert annonce["approval_id"] == "ap-9" and "+b" in annonce["diff"]
    assert recus[1][1]["issue"] == "approved"
    # Et l'agent reçoit l'accord : l'écriture suspendue reprend.
    assert session.proc.stdin.ecrit[-1]["result"]["outcome"]["optionId"] == "allow_once"


@pytest.mark.asyncio
async def test_un_stop_pendant_l_attente_libere_la_porte_sans_accorder(monkeypatch):
    from backend.security import acp_bridge
    from backend.ral.adapters.hermes_agent_acp import SessionAgent

    session = SessionAgent(session_id="s2", cwd="/tmp/ws")
    session.interrompu = True
    recus = []
    session.observateur = lambda genre, texte, charge: recus.append((genre, charge[0]))

    class _Gate:
        def statut(self, params, contexte):
            return "pending"

    monkeypatch.setattr(acp_bridge, "_gate", lambda: _Gate())
    monkeypatch.setattr(acp_bridge._journal, "consigner", lambda **_: None)
    decision = await asyncio.wait_for(acp_bridge._attendre_l_operateur(
        session, {"toolCall": {}}, None, "a.txt", "à valider", approval_id="ap-2"), 5)
    assert decision.verdict is Verdict.DENY
    assert recus[-1][1]["issue"] == "expired" and recus[-1][1]["detail"] == "tour interrompu"


# ── le terminal local d'un projet de confiance : essai du 2026-11-05 ──

@pytest.mark.asyncio
async def test_une_commande_suspendue_par_la_porte_s_affiche_dans_le_tour(monkeypatch):
    """Elle n'allait qu'à la file de la Garde : le chat restait sur « génère »
    jusqu'à l'échec de la commande, sans rien à valider."""
    from types import SimpleNamespace

    from backend.ral.adapters import hermes_agent_acp
    from backend.security import acp_bridge, porte_execution

    recus = []
    session = SimpleNamespace(ecoute=lambda genre, _f, charge: recus.append((genre, charge[0])), portes_du_tour={},
                              interrompu=False)
    monkeypatch.setitem(hermes_agent_acp._SESSIONS_VIVANTES, "s-1", session)
    statuts = iter([{"status": "pending"}, {"status": "approved"}])
    monkeypatch.setattr(porte_execution, "statut_de", lambda _id: next(statuts))
    vraie_attente = asyncio.sleep
    monkeypatch.setattr(acp_bridge.asyncio, "sleep", lambda _s: vraie_attente(0))

    acp_bridge.annoncer_porte_au_chat("s-1", "a-1", action_type="system_command",
                                      action="npm install", cible="", raison="§17.3")
    assert recus[0][0] == "approbation" and recus[0][1]["action"] == "npm install"
    await asyncio.gather(*acp_bridge._suivis_de_porte)
    assert recus[-1][0] == "approbation_fin" and recus[-1][1]["issue"] == "approved"


def test_un_refus_vaut_jusqu_a_la_fin_du_tour(monkeypatch):
    """5 novembre : `systemctl --version` refusé, relancé aussitôt, nouvelle carte, sans fin."""
    from backend.ral.adapters import hermes_agent_acp
    from backend.security import acp_bridge, porte_execution

    session = SimpleNamespace(portes_du_tour={"systemctl --version": "a-1"})
    monkeypatch.setitem(hermes_agent_acp._SESSIONS_VIVANTES, "s-1", session)
    statut = {"status": "pending"}
    monkeypatch.setattr(porte_execution, "statut_de", lambda _id: statut)

    assert not acp_bridge.refusee_dans_ce_tour("s-1", "systemctl --version")
    statut["status"] = "refused"
    assert acp_bridge.refusee_dans_ce_tour("s-1", "systemctl --version")
    assert not acp_bridge.refusee_dans_ce_tour("s-1", "date")
    assert not acp_bridge.refusee_dans_ce_tour("inconnue", "systemctl --version")
    session.portes_du_tour = {}  # le tour suivant repart de zéro
    assert not acp_bridge.refusee_dans_ce_tour("s-1", "systemctl --version")


def test_sans_tour_a_l_ecoute_la_demande_reste_dans_la_file(monkeypatch):
    from backend.security import acp_bridge

    acp_bridge.annoncer_porte_au_chat("inconnue", "a-1", action_type="system_command",
                                      action="ls", cible="", raison="")
    assert not acp_bridge._suivis_de_porte
