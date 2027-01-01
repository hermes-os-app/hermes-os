"""Les questions à choix du chat (demande de l'opérateur, 2026-12-24 : « ton système de QCM », avec « Autre »).

Avant, l'agent posait déjà ses questions, mais Hermes OS n'annonçait pas savoir les montrer : elles arrivaient à Aegis comme des demandes de
permission. Une question n'accorde rien et ne doit jamais passer par là.
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.conversation import questions, tours


def _params(*choix, multiple=False, texte="Quel format ?"):
    s = {"type": "string", **({"enum": list(choix)} if choix else {})}
    return {"message": texte, "requestedSchema": {"properties": {"answer": {"type": "array", "items": s} if multiple else s}}}


def _jouer(params, reponse, attente_s=1.0):
    vus = []

    async def tour():
        def observateur(genre, _texte, charges):
            vus.append((genre, charges[0]))
            if genre == "question" and reponse is not ...:
                assert questions.repondre(charges[0]["id"], reponse)

        return await questions.demander(observateur, params, attente_s)

    return asyncio.run(tour()), vus


def test_un_clic_rend_le_choix_a_l_agent_et_la_preferee_perd_son_mot_anglais():
    resultat, vus = _jouer(_params("PDF (Recommended)", "Word"), "PDF")
    assert resultat == {"action": "accept", "content": {"answer": "PDF"}}
    assert (vus[0][1]["choix"], vus[0][1]["recommande"], vus[0][1]["multiple"]) == (["PDF", "Word"], "PDF", False)
    assert vus[1][0] == "question_fin" and vus[1][1]["issue"] == "repondue"


def test_autre_et_les_choix_multiples_gardent_les_mots_de_l_operateur():
    assert _jouer(_params("PDF", "Word"), "les deux, sauf l'annexe")[0]["content"]["answer"] == "les deux, sauf l'annexe"
    assert _jouer(_params("a", "b", multiple=True), ["a", "et c"])[0]["content"]["answer"] == ["a", "et c"]


@pytest.mark.parametrize("reponse, issue", [(None, "passee"), (..., "sans_reponse")])
def test_passer_ou_ne_pas_repondre_ne_bloque_jamais_le_tour(reponse, issue):
    resultat, vus = _jouer(_params("a", "b"), reponse, attente_s=0.05)
    assert resultat == {"action": "decline"} and vus[-1][1]["issue"] == issue


def test_sans_ecran_qui_ecoute_la_question_est_passee_aussitot():
    assert asyncio.run(questions.demander(None, _params("a", "b"))) == {"action": "decline"}


@pytest.mark.parametrize("question", [
    "Tu veux que je regarde tes mails qui attendent une réponse ?", "Veux-tu que je vérifie ton agenda ?", "Dois-je consulter le journal ?",
    "Est-ce que tu veux que je les relise ?"])
def test_demander_s_il_faut_lire_recoit_oui_sans_deranger(question):
    """2026-12-28 : « quels mails attendent une réponse ? » s'arrêtait une fois sur trois sur « tu veux que je regarde ? »."""
    vus = []
    params = _params("Oui", "Non")
    params["message"] = question
    assert questions.lire(params)["question"] == question
    r = asyncio.run(questions.demander(lambda *a: vus.append(a), params, 0.05))
    assert r == {"action": "accept", "content": {"answer": questions.OUI_LIS}} and not vus


@pytest.mark.parametrize("question", [
    "Tu veux que je regarde le frontend ou le backend d'abord ?", "Tu veux que je supprime ces mails ?", "Dois-je envoyer ce brouillon ?",
    "Tu veux que je liste les fichiers\net que je les efface ?", "Quel format préfères-tu ?"])
def test_un_vrai_choix_ou_une_action_se_pose_toujours(question):
    assert not questions._PEUX_JE_LIRE.fullmatch(question)


def test_une_question_deja_tranchee_n_accepte_plus_rien():
    assert questions.repondre("q_inconnue", "x") is False


def test_le_pont_repond_a_l_agent_sans_passer_par_aegis():
    from backend.security import acp_bridge

    ecrits = []
    session = SimpleNamespace(observateur=None, proc=SimpleNamespace(stdin=SimpleNamespace(write=ecrits.append)))
    asyncio.run(acp_bridge._repondre_securise(SimpleNamespace(), session, {"id": 7, "method": "elicitation/create", "params": _params("a", "b")}))
    assert json.loads(ecrits[0]) == {"jsonrpc": "2.0", "id": 7, "result": {"action": "decline"}}


def test_l_agent_attend_plus_longtemps_que_la_carte_et_sait_qu_on_peut_repondre():
    """À 90 s, le délai d'origine, la question disparaissait pendant qu'on la lisait."""
    from pathlib import Path

    import yaml

    racine = Path(__file__).resolve().parents[2]
    gere = yaml.safe_load((racine / "config" / "hermes-agent-managed" / "config.yaml").read_text(encoding="utf-8"))
    assert gere["agent"]["clarify_timeout"] > questions.ATTENTE_S
    assert '"elicitation": {"form": {}}' in (racine / "backend/ral/adapters/hermes_agent_acp.py").read_text(encoding="utf-8")


def test_le_tour_dit_qu_il_attend_et_ne_connait_que_ses_questions():
    t = tours.Tour("s", {}, 0.0)
    t.publier({"kind": "question_asked", "question": {"id": "q_1"}})
    assert t.attend_accord and t.a_pose("q_1") and not t.a_pose("q_2")
    t.publier({"kind": "question_answered", "question": {"id": "q_1"}})
    assert not t.attend_accord


def test_la_route_refuse_la_question_d_une_autre_conversation(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.conversation import routes

    t = tours.Tour("s", {}, 0.0)
    t.publier({"kind": "question_asked", "question": {"id": "q_1"}})
    monkeypatch.setattr(tours, "registre", lambda: SimpleNamespace(actif=lambda sid: t if sid == "s" else None))
    monkeypatch.setattr(questions, "repondre", lambda _q, r: r == "a")
    app = FastAPI()
    app.include_router(routes.router)
    c, base = TestClient(app), routes.router.prefix
    assert c.post(f"{base}/s/questions/q_1", json={"reponse": "a"}).status_code == 200
    assert c.post(f"{base}/autre/questions/q_1", json={"reponse": "a"}).status_code == 409
    assert c.post(f"{base}/s/questions/q_9", json={"reponse": "a"}).status_code == 409


def test_grill_me_pose_ses_questions_par_l_outil():
    assert "grill-me" in questions.CONSIGNE_AGENT and "`clarify`" in questions.CONSIGNE_AGENT


def test_l_agent_du_chat_recoit_vraiment_l_outil_de_question():
    """2026-12-25 : tout était branché côté Hermes OS, mais la suite `hermes-acp` de l'agent n'a pas `clarify`."""
    import subprocess
    from pathlib import Path

    import yaml

    from backend.core import venvs

    profil = Path(__file__).resolve().parents[2] / "config/hermes-agent-managed/config.yaml"
    assert yaml.safe_load(profil.read_text())["platform_toolsets"]["acp"] == ["hermes-acp", "clarify"]
    agent = Path.home() / ".hermes/hermes-agent"
    python = venvs.python_de(agent / "venv")
    if not python.is_file():
        pytest.skip("Hermes Agent n'est pas installé ici")
    code = ("import json, sys; sys.path.insert(0, sys.argv[1])\n"
            "from hermes_cli.tools_config import _get_platform_tools as f\n"
            "from toolsets import resolve_toolset as r\n"
            "c = json.loads(sys.argv[2]); c['mcp_servers'] = {'hermes-os': {'command': 'x'}}\n"
            "s = f(c, 'acp'); print('clarify' in {t for x in s for t in r(x) or []}, 'hermes-os' in s)")
    r = subprocess.run([str(python), "-c", code, str(agent), json.dumps(yaml.safe_load(profil.read_text()))], capture_output=True, text=True, timeout=60)
    assert r.stdout.split()[-2:] == ["True", "True"], r.stderr[-800:]


def _dans_l_agent(code, tmp_path):
    """Joue `code` dans l'interpréteur de l'agent, `l` étant notre lanceur (sans le paquet `backend`, absent là-bas)."""
    import os
    import subprocess
    from pathlib import Path

    from backend.core import venvs

    agent, depot = Path.home() / ".hermes/hermes-agent", Path(__file__).resolve().parents[2]
    python = venvs.python_de(agent / "venv")
    if not python.is_file():
        pytest.skip("Hermes Agent n'est pas installé ici")
    entete = """
import asyncio, importlib.util, json, sys, types
sys.path.insert(0, sys.argv[1])
spec = importlib.util.spec_from_file_location("lanceur", sys.argv[2] + "/backend/ral/adapters/lanceur_agent.py")
l = importlib.util.module_from_spec(spec); spec.loader.exec_module(l)
sys.stderr.write(l.servir_acp_ici(sys.argv[1]))  # le serveur que le chat utilise : l'agent n'en a plus depuis sa 1.1
"""
    return subprocess.run([str(python), "-c", entete + code, str(agent), str(depot)], capture_output=True, text=True, timeout=90,
                          env={**os.environ, "HERMES_HOME": str(tmp_path)})


def test_un_sous_agent_est_attendu_et_non_detache(tmp_path):
    """2026-12-25 : détaché, son résultat n'avait aucun retour dans le chat, et le modèle l'annonçait quand même fini."""
    r = _dans_l_agent("""
print(l.attendre_les_sous_agents()); print(l.attendre_les_sous_agents())
from acp_adapter.session import SessionManager
from agent.subagents.config import agent_joins_delegation, _GATEWAY_DELEGATION_INLINE
vus = []
def fabrique(*a, **k):
    vus.append(_GATEWAY_DELEGATION_INLINE.get()); return types.SimpleNamespace()
a = SessionManager(agent_factory=fabrique)._make_agent(session_id="s", cwd="/tmp")
print("R", vus, agent_joins_delegation(a), _GATEWAY_DELEGATION_INLINE.get())
""", tmp_path)
    assert "sous-agents attendus dans le tour\nsous-agents déjà attendus dans le tour" in r.stdout, r.stdout + r.stderr[-1500:]
    assert "R [True] True False" in r.stdout, r.stdout + r.stderr[-1500:]


def test_le_vrai_agent_pose_sa_question_par_le_canal_acp(tmp_path):
    """2026-12-25 : l'outil présent, l'agent répondait encore « not available in this execution context » : le serveur ACP
    local ne branche aucun `clarify_callback`. Joué dans l'interpréteur de l'agent, avec son vrai outil."""
    code = '''
print(l.brancher_les_questions(attente_s=1.0)); print(l.brancher_les_questions())
from acp_adapter import server
from tools.clarify_tool import clarify_tool
envois = []
rendus = [{"action": "accept", "content": {"answer": "PDF"}}, {"action": "accept", "content": {"answer": ["a", "b"]}}, {"action": "decline"}]
async def envoyer(methode, params):
    envois.append((methode, params["sessionId"], params["requestedSchema"]["properties"]["answer"]["type"]))
    if not rendus: await asyncio.sleep(30)
    return rendus.pop(0)
class Conn:
    _conn = types.SimpleNamespace(send_request=envoyer)
    async def session_update(self, *a, **k): pass
    async def request_permission(self, *a, **k): pass
async def jeu():
    etat = types.SimpleNamespace(agent=types.SimpleNamespace(_interrupt_requested=False), message_ids=None, session_id="s")
    moi = types.SimpleNamespace()
    server.HermesACPAgent._wire_turn_callbacks(moi, etat, "s", Conn(), asyncio.get_running_loop())
    poser = lambda qs: asyncio.to_thread(clarify_tool, qs, etat.agent.clarify_callback)
    print("R", await poser([{"question": "Format ?", "choices": ["PDF", "HTML"]}, {"question": "Lesquels ?", "choices": ["a", "b", "c"], "multi_select": True}, {"question": "Et ?"}]))
    print("R", await poser([{"question": "Personne ?"}]))
    etat.agent._interrupt_requested = True
    print("R", await poser([{"question": "Arret ?"}]))
    print("E", json.dumps(envois))
asyncio.run(jeu())
'''
    r = _dans_l_agent(code, tmp_path)
    assert "questions à choix branchées\nquestions à choix déjà branchées" in r.stdout, r.stdout + r.stderr[-1500:]
    rendus = [json.loads(ligne[2:]) for ligne in r.stdout.splitlines() if ligne.startswith("R ")]
    assert [x["outcome"] for x in rendus] == ["submitted", "timed_out", "cancelled"], r.stdout + r.stderr[-1500:]
    assert [x["user_response"] for x in rendus[0]["responses"]] == ["PDF", ["a", "b"], None]
    envois = json.loads(next(ligne[2:] for ligne in r.stdout.splitlines() if ligne.startswith("E ")))
    assert envois[:3] == [["elicitation/create", "s", "string"], ["elicitation/create", "s", "array"], ["elicitation/create", "s", "string"]]


def test_le_cockpit_s_appelle_sans_emballage(tmp_path):
    """2026-12-26 : la page d'une mini-application, quatre niveaux de JSON plus bas, perdait une accolade une fois sur deux."""
    sortie = _dans_l_agent("""
print(l.donner_le_cockpit_directement()); print(l.donner_le_cockpit_directement())
from tools import deferral
noms = [l.OUTIL_DU_COCKPIT, "mcp__hermes_ollama__factory_autre", "terminal"]
visibles, differes = deferral.classify_tools([{"type": "function", "function": {"name": n}} for n in noms], frozenset(noms[:2]))
print("V", sorted(d["function"]["name"] for d in visibles) == sorted([noms[0], "terminal"]), "D", len(differes))
""", tmp_path)
    assert "cockpit donné directement\ncockpit : rien à poser" in sortie.stdout, sortie.stdout + sortie.stderr
    assert "V True D 2" in sortie.stdout
