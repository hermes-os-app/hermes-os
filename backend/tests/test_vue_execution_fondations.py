"""La vue d'exécution commune à Mission et Objectif (2026-10-07).

Chaque test nomme l'incident qu'il empêche :

* `/resume` valait accord Aegis — une mission retenue pour validation
  humaine repartait au premier clic sur « Reprendre », sans qu'aucune
  demande n'ait été déposée ni approuvée ;
* `resume_goal()` changeait une étiquette et ne reprenait rien ;
* la pause d'un objectif ne suspendait pas la marche de sa mission ;
* un objectif disparaissait au redémarrage alors que sa mission restait ;
* `POST /autonomous/start` ne rendait l'identifiant qu'une fois fini ;
* les événements d'exécution ne disaient pas de quelle mission ils
  parlaient, et rien ne les gardait après un redémarrage ;
* une mission `running` sans marche s'affichait « en cours » pour toujours ;
* le hook `aegis_gate.py` appelait une route supprimée et transformait
  « validation humaine requise » en refus générique ;
* les appels d'outils réels de Hermes Agent n'étaient rattachés à rien.
"""

from __future__ import annotations

import asyncio
import io
import json
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest

from backend.core.event_hub import EventHub
from backend.mission.mission_models import Mission, MissionNode, MissionStatus, NodeStatus


@pytest.fixture
def hub():
    """Un hub neuf, avec le journal d'exécution branché dessus."""
    from backend.runs import contexte_execution
    from backend.runs.journal_execution import brancher

    h = EventHub()
    brancher(h)
    yield h
    contexte_execution.oublier_tout()


@pytest.fixture
def hub_global(monkeypatch, hub):
    """Le même hub, installé comme hub du processus pour les producteurs
    qui publient par `get_event_hub()`."""
    import backend.core.event_hub as module

    monkeypatch.setattr(module, "get_event_hub", lambda: hub)
    return hub


def _id() -> str:
    return uuid.uuid4().hex


def _decider(approbation_id: str, approuve: bool) -> dict:
    from backend.security import approvals
    from backend.security.porte_execution import _session

    with _session() as session:
        entree = approvals.decide(session, approbation_id, approved=approuve)
        return approvals.to_dict(entree)


# ── Journal : corrélation, ordre, persistance ───────────────────────

class TestJournalExecution:
    def test_evenement_sans_mission_est_rattache_par_le_contexte_du_fil(self, hub):
        """L'incident : `execution.task_started` ne portait qu'un `task_id`.
        Publié sous le contexte posé par le nœud, il est rattaché à sa
        mission — sans que le producteur ait rien à savoir."""
        from backend.runs.contexte_execution import delier, lier
        from backend.runs.journal_execution import journal

        mission = _id()
        jeton = lier(mission_id=mission, node_id="n1", task_id="n1-task")
        try:
            hub.publish("execution.task_started", {"task_id": "n1-task", "title": "Écrire"})
        finally:
            delier(jeton)
        entrees = journal().lire(mission)
        assert [e["seq"] for e in entrees] == [1]
        assert entrees[0]["genre"] == "cycle"
        assert entrees[0]["node_id"] == "n1"
        assert entrees[0]["attribution"] == "preuve"

    def test_evenement_non_rattachable_n_est_pas_ecrit(self, hub):
        """Un événement mal rattaché serait un mensonge dans la vue d'une
        autre mission : sans preuve, rien n'est écrit."""
        from backend.runs.journal_execution import journal

        avant = journal().dernier_seq("")
        hub.publish("execution.task_started", {"task_id": "orphelin"})
        assert journal().dernier_seq("") == avant

    def test_seq_continu_par_execution_et_relecture_apres(self, hub):
        from backend.runs.journal_execution import journal

        mission = _id()
        for i in range(5):
            hub.publish("mission.node_completed", {"mission_id": mission, "title": f"t{i}"})
        assert [e["seq"] for e in journal().lire(mission)] == [1, 2, 3, 4, 5]
        assert [e["seq"] for e in journal().lire(mission, apres=3)] == [4, 5]

    def test_journal_survit_a_une_nouvelle_instance(self, hub):
        """L'incident : `SystemEventBus` ne garde qu'une fenêtre en mémoire.
        Une nouvelle instance sur la même base relit tout."""
        from backend.runs.journal_execution import JournalExecution

        mission = _id()
        hub.publish("mission.started", {"mission_id": mission, "nodes": 2})
        relu = JournalExecution().lire(mission)
        assert len(relu) == 1 and relu[0]["type"] == "mission.started"

    def test_chaque_entree_est_rediffusee_pour_le_direct(self, hub):
        recus = []
        hub.ajouter_observateur(lambda t, p: recus.append((t, p)))
        mission = _id()
        hub.publish("mission.cancelled", {"mission_id": mission})
        diffusees = [p for t, p in recus if t == "execution.journal"]
        assert diffusees and diffusees[0]["execution"] == mission and diffusees[0]["seq"] == 1

    def test_mission_d_un_objectif_est_rattachee_a_l_objectif(self, hub):
        from backend.runs.contexte_execution import associer_mission
        from backend.runs.journal_execution import journal

        mission, goal = _id(), _id()
        associer_mission(mission, goal)
        hub.publish("mission.node_failed", {"mission_id": mission, "title": "x"})
        entrees = journal().lire(goal)
        assert entrees and entrees[0]["mission_id"] == mission and entrees[0]["goal_id"] == goal

    def test_rattachement_par_projet_seulement_si_unique_et_dit(self, hub):
        """Une écriture venue par MCP ne traverse pas le fil de la tâche.
        Une seule exécution sur ce projet : rattachée, marquée `projet`.
        Deux : rien."""
        from backend.runs.journal_execution import journal

        mission = _id()
        journal().executions_du_projet = lambda pid: [mission] if pid == "p-seul" else ["a", "b"]
        try:
            hub.publish("filesystem.write", {"path": "x.py", "project_id": "p-seul"})
            hub.publish("filesystem.write", {"path": "y.py", "project_id": "p-deux"})
        finally:
            journal().executions_du_projet = None
        entrees = journal().lire(mission)
        assert len(entrees) == 1
        assert entrees[0]["attribution"] == "projet" and entrees[0]["genre"] == "modification"
        assert journal().lire("a") == [] and journal().lire("b") == []

    def test_observateur_voit_le_contexte_du_fil_publieur(self):
        """Le journal lit un `ContextVar` : un abonné asynchrone le perdrait.
        L'observateur est appelé dans le fil du publieur."""
        from backend.runs.contexte_execution import courant, delier, lier

        h = EventHub()
        vus = []
        h.ajouter_observateur(lambda t, p: vus.append(courant()))

        def fil():
            jeton = lier(mission_id="m-fil")
            try:
                h.publish("mission.started", {})
            finally:
                delier(jeton)

        t = threading.Thread(target=fil)
        t.start()
        t.join()
        assert vus and vus[0] is not None and vus[0].mission_id == "m-fil"

    def test_classement_ne_montre_pas_une_tache_prete_comme_une_activite(self):
        """Ne jamais fabriquer d'activité à partir d'un plan : une tâche
        *prête* n'a rien fait."""
        from backend.runs.journal_execution import classer

        assert classer("mission.node_ready", {"mission_id": "m"}) is None
        assert classer("execution.task_started", {"task_id": "t"})[0] == "cycle"


# ── Appels d'outils réels de Hermes Agent ───────────────────────────

class TestAppelsOutilsReels:
    def test_tool_call_acp_rattache_au_run_et_a_la_tache(self, hub_global):
        """L'incident : `tools_invoked` reste vide sur le chemin de l'agent
        (G-11) et rien d'autre ne disait quel outil avait été appelé.
        Ce qui passe par ACP est rattaché au run et à la tâche du fil."""
        from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, SessionAgent, _publier_appel_outil
        from backend.runs.contexte_execution import delier, lier
        from backend.runs.correlation import delier_run, lier_run
        from backend.runs.journal_execution import journal

        mission = _id()
        session = SessionAgent(session_id="acp-1", cwd="/tmp")
        cache: dict = {}
        debut = {"params": {"update": {"sessionUpdate": "tool_call", "toolCallId": "c1",
                                        "title": "read_file", "rawInput": {"path": "a.py"}}}}
        fin = {"params": {"update": {"sessionUpdate": "tool_call_update", "toolCallId": "c1",
                                      "status": "completed",
                                      "content": [{"type": "content",
                                                   "content": {"text": "contenu"}}]}}}
        jeton_run = lier_run("run-42")
        jeton = lier(mission_id=mission, node_id="n1", task_id="n1-task", attempt=1)
        try:
            for notif in (debut, fin):
                genre, _f, outils = HermesAgentACP.morceau(notif, cache)
                _publier_appel_outil(session, genre, outils or [], notif["params"]["update"])
        finally:
            delier(jeton)
            delier_run(jeton_run)
        entrees = [e for e in journal().lire(mission) if e["genre"] == "outil"]
        assert [e["type"] for e in entrees] == ["agent.tool.started", "agent.tool.completed"]
        assert all(e["run_id"] == "run-42" and e["node_id"] == "n1" for e in entrees)
        assert entrees[0]["donnees"]["arguments"] == {"path": "a.py"}
        assert entrees[1]["donnees"]["result"] == "contenu"


# ── Porte Aegis d'une mission : la reprise ne vaut plus accord ──────

class _ExecuteurFactice:
    """Assez de `GraphExecutor` pour `resume_mission`/`_run_mission_steps`."""

    def __init__(self):
        self.pas = 0

    def execute_step(self, mission):
        self.pas += 1
        fait = 0
        for n in mission.nodes:
            if n.status in (NodeStatus.PENDING, NodeStatus.READY):
                n.status = NodeStatus.COMPLETED
                fait += 1
        if fait:
            mission.status = MissionStatus.COMPLETED
            mission.completed_at = datetime.now(timezone.utc)
        return fait

    def get_progress(self, mission):
        return {"completed": mission.completed_nodes(), "total": mission.total_nodes()}

    def cancel_mission(self, mission):
        mission.status = MissionStatus.CANCELLED
        return True

    def start_mission(self, mission):
        mission.status = MissionStatus.RUNNING
        mission.started_at = datetime.now(timezone.utc)
        return True


class _AegisQuiDemandeUnHumain:
    def evaluate(self, request, *, project_root=None, extra_allowed_paths=None):
        from backend.security.aegis_engine import AegisDecision, Verdict

        verdict = Verdict.ALLOW if request.action_type == "file_read" else Verdict.REQUIRE_HUMAN_VALIDATION
        return AegisDecision(verdict=verdict, reason="mutating action at low autonomy",
                             action_type=request.action_type)


@pytest.fixture
def routes_mission(monkeypatch, tmp_path):
    from backend.mission import pilote
    from backend.mission import routes as mission_routes

    monkeypatch.setattr(mission_routes, "_executor", _ExecuteurFactice())
    monkeypatch.setattr(mission_routes, "_memory_manager", None)
    monkeypatch.setattr(mission_routes, "_evolution_engine", None)
    monkeypatch.setattr(mission_routes, "_aegis_engine", _AegisQuiDemandeUnHumain())
    yield mission_routes
    pilote.oublier_tout()


def _mission_liee(mission_routes, tmp_path) -> Mission:
    m = Mission(title="Liée", nodes=[MissionNode(title="a")])
    for n in m.nodes:
        n.mission_id = m.mission_id
    m.status = MissionStatus.READY
    m.context.local_path = str(tmp_path)
    mission_routes._missions[m.mission_id] = m
    return m


class TestPorteAegisMission:
    def test_validation_requise_depose_une_demande_nommee(self, routes_mission, tmp_path, hub_global):
        from backend.security.porte_execution import statut_de

        m = _mission_liee(routes_mission, tmp_path)
        reponse = asyncio.run(routes_mission.start_mission(m.mission_id))
        assert m.status == MissionStatus.PAUSED
        demande = statut_de(reponse["approbation_id"])
        assert demande["status"] == "pending"
        assert demande["action_type"] == "mission_execute"
        assert demande["requesting_agent"] == f"mission:{m.mission_id}"

    def test_reprendre_sans_accord_ne_lance_rien(self, routes_mission, tmp_path, hub_global):
        """L'incident : « once a human has acted (via /resume), that act
        *is* the approval »."""
        m = _mission_liee(routes_mission, tmp_path)
        asyncio.run(routes_mission.start_mission(m.mission_id))
        reponse = asyncio.run(routes_mission.resume_mission(m.mission_id))
        assert "accord" in reponse["error"]
        assert m.status == MissionStatus.PAUSED
        assert routes_mission._executor.pas == 0

    def test_accord_donne_puis_reprise_consomme_l_accord_et_execute(self, routes_mission, tmp_path, hub_global):
        from backend.security.porte_execution import statut_de

        m = _mission_liee(routes_mission, tmp_path)
        demande = asyncio.run(routes_mission.start_mission(m.mission_id))["approbation_id"]
        _decider(demande, True)
        reponse = asyncio.run(routes_mission.resume_mission(m.mission_id))
        assert reponse["status"] == "completed"
        assert statut_de(demande)["status"] == "used"

    def test_refus_arrete_la_mission(self, routes_mission, tmp_path, hub_global):
        m = _mission_liee(routes_mission, tmp_path)
        demande = asyncio.run(routes_mission.start_mission(m.mission_id))["approbation_id"]
        _decider(demande, False)
        reponse = asyncio.run(routes_mission.resume_mission(m.mission_id))
        assert m.status == MissionStatus.CANCELLED
        assert "refusé" in reponse["error"]

    def test_decision_relance_reellement_la_mission(self, routes_mission, tmp_path, hub_global):
        """Accorder depuis la vue suffit : la suite reprend la mission, en
        repassant par la porte (qui consomme l'accord)."""
        from backend.runs.journal_execution import journal
        from backend.runs.suite_des_accords import apres_decision

        m = _mission_liee(routes_mission, tmp_path)
        demande = asyncio.run(routes_mission.start_mission(m.mission_id))["approbation_id"]

        async def scenario():
            suite = apres_decision(_decider(demande, True))
            for _ in range(100):
                if m.status == MissionStatus.COMPLETED:
                    break
                await asyncio.sleep(0.01)
            return suite

        suite = asyncio.run(scenario())
        assert suite["suite"] == "reprise"
        assert m.status == MissionStatus.COMPLETED
        types = [e["type"] for e in journal().lire(m.mission_id)]
        assert "aegis.decision" in types and "execution.reprise" in types


# ── Interruption par redémarrage ────────────────────────────────────

class TestMissionInterrompue:
    def test_running_sans_marche_est_dite_interrompue_puis_reprise(self, routes_mission, tmp_path, hub_global):
        """L'incident : après un redémarrage, une mission relue `running`
        n'avançait plus et s'affichait en cours pour toujours."""
        from backend.runs.projection import projeter

        m = Mission(title="Coupée", nodes=[MissionNode(title="fini"), MissionNode(title="coupé")])
        for n in m.nodes:
            n.mission_id = m.mission_id
        m.nodes[0].status = NodeStatus.COMPLETED
        m.nodes[1].status = NodeStatus.RUNNING
        m.status = MissionStatus.RUNNING
        m.started_at = datetime.now(timezone.utc)
        routes_mission._missions[m.mission_id] = m

        assert projeter(m.mission_id)["phase"] == "interrompue"
        reponse = asyncio.run(routes_mission.resume_mission(m.mission_id))
        assert reponse["status"] == "completed"
        assert [n.status for n in m.nodes] == [NodeStatus.COMPLETED, NodeStatus.COMPLETED]

    def test_marche_detachee_rend_la_main_et_reste_vivante(self, routes_mission, tmp_path):
        from backend.mission import pilote

        m = Mission(title="Libre", nodes=[MissionNode(title="a")])
        m.status = MissionStatus.READY
        routes_mission._missions[m.mission_id] = m

        async def scenario():
            reponse = await routes_mission.start_mission(m.mission_id, detache=True)
            vivant_au_retour = pilote.est_vivant(m.mission_id)
            for _ in range(100):
                if m.status == MissionStatus.COMPLETED:
                    break
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.01)
            return reponse, vivant_au_retour

        reponse, vivant = asyncio.run(scenario())
        assert reponse["detache"] is True and vivant is True
        assert m.status == MissionStatus.COMPLETED
        assert not pilote.est_vivant(m.mission_id)


# ── La projection ne confond rien ───────────────────────────────────

class TestProjection:
    def test_recommande_n_est_jamais_presente_comme_servi(self, routes_mission):
        from backend.runs.projection import projeter

        m = Mission(title="Aperçu", nodes=[MissionNode(title="a", preferred_runtime="qwen3:4b")])
        m.status = MissionStatus.READY
        routes_mission._missions[m.mission_id] = m
        p = projeter(m.mission_id)
        tache = p["plan"]["taches"][0]
        assert tache["recommande"] == "qwen3:4b"
        assert tache["modele_servi"] == "" and tache["runtime_servi"] == ""
        assert p["phase"] == "preparation" and p["actions"]["demarrer"] is True
        assert p["qualite"] == "non_mesuree"

    def test_vagues_paralleles_et_dependances(self, routes_mission):
        from backend.mission.mission_models import MissionEdge
        from backend.runs.projection import projeter

        a, b, c = MissionNode(title="a"), MissionNode(title="b"), MissionNode(title="c")
        c.depends_on = [a.node_id, b.node_id]
        m = Mission(title="DAG", nodes=[a, b, c],
                    edges=[MissionEdge(source_id=a.node_id, target_id=c.node_id),
                           MissionEdge(source_id=b.node_id, target_id=c.node_id)])
        routes_mission._missions[m.mission_id] = m
        taches = {t["titre"]: t for t in projeter(m.mission_id)["plan"]["taches"]}
        assert taches["a"]["vague"] == taches["b"]["vague"] == 0
        assert taches["c"]["vague"] == 1 and set(taches["c"]["depend_de"]) == {a.node_id, b.node_id}

    def test_la_liste_porte_la_fin_et_un_verdict_distinct_du_statut(self, routes_mission):
        """Le ciel du jour de la colonne de l'opérateur colore chaque
        exécution par son verdict : sans `qualite` dans la liste, il aurait
        dû peindre « terminée » comme « vérifiée » — le `success: True`
        au-dessus d'un workspace contredit que tout le projet combat."""
        from backend.runs.projection import lister

        m = Mission(title="Contredite", nodes=[MissionNode(title="a")])
        m.status = MissionStatus.COMPLETED
        m.completed_at = datetime(2026, 10, 16, 9, 30, tzinfo=timezone.utc)
        m.metadata["verification"] = {"verified": True, "contradicted": True}
        routes_mission._missions[m.mission_id] = m
        ligne = next(l for l in lister() if l["id"] == m.mission_id)
        assert ligne["statut"] == "completed"
        assert ligne["qualite"] == "contredite"
        assert ligne["fini_le"] == "2026-10-16T09:30:00+00:00"


# ── La porte des outils natifs de l'agent ───────────────────────────

class TestHookAegisGate:
    def _executer(self, monkeypatch, reponses, entree):
        import config.hermes_agent_hooks.aegis_gate as gate

        appels = []

        def appel(methode, chemin, corps=None):
            appels.append((methode, chemin))
            r = reponses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

        monkeypatch.setattr(gate, "_appel", appel)
        monkeypatch.setattr(gate, "INTERVALLE_S", 0)
        monkeypatch.setattr(gate.sys, "stdin", io.StringIO(json.dumps(entree)))
        sortie = io.StringIO()
        monkeypatch.setattr(gate.sys, "stdout", sortie)
        gate.main()
        return json.loads(sortie.getvalue() or "{}"), appels

    ENTREE = {"tool_name": "terminal", "tool_input": {"command": "ls"}, "session_id": "s"}

    def test_route_active_et_non_plus_security_evaluate(self, monkeypatch):
        """L'incident : `/security/evaluate` n'existait plus ; chaque appel
        gardé recevait un 404 lu « Aegis unreachable »."""
        sortie, appels = self._executer(monkeypatch, [{"verdict": "allow"}], self.ENTREE)
        assert sortie == {}
        assert appels == [("POST", "/security/gate")]

    def test_validation_requise_attend_puis_execute_apres_accord(self, monkeypatch):
        """L'incident : « validation humaine requise » devenait un refus."""
        sortie, appels = self._executer(monkeypatch, [
            {"verdict": "require_human_validation", "approval_id": "a1", "reason": "r"},
            {"status": "pending", "expired": False},
            {"status": "approved", "expired": False},
            {"verdict": "allow"},
        ], self.ENTREE)
        assert sortie == {}
        assert appels[-1] == ("POST", "/security/gate")  # l'accord est consommé à la porte

    def test_refus_bloque_avec_la_raison(self, monkeypatch):
        sortie, _ = self._executer(monkeypatch, [
            {"verdict": "require_human_validation", "approval_id": "a1", "reason": "r"},
            {"status": "refused", "expired": False},
        ], self.ENTREE)
        assert sortie["decision"] == "block" and "refusé" in sortie["reason"]

    def test_injoignable_ferme(self, monkeypatch):
        import urllib.error

        sortie, _ = self._executer(monkeypatch, [urllib.error.URLError("down")], self.ENTREE)
        assert sortie["decision"] == "block" and "injoignable" in sortie["reason"]

    def test_outil_non_garde_passe_sans_appel(self, monkeypatch):
        sortie, appels = self._executer(monkeypatch, [], {"tool_name": "web_search", "tool_input": {}})
        assert sortie == {} and appels == []


def test_route_gate_rattache_la_demande_a_la_mission_de_la_session(client, hub_global):
    """La demande venue du hook est rattachée à la mission du tour par la
    session ACP — sans quoi la vue ne pourrait pas l'afficher en ligne."""
    from backend.runs.contexte_execution import ContexteExecution, associer_session
    from backend.runs.journal_execution import journal

    mission = _id()
    associer_session("acp-gate", ContexteExecution(mission_id=mission, task_id="n-task"))
    r = client.post("/api/v1/security/gate", json={
        "action_type": "system_command", "description": "rm -rf build",
        "tool_name": "terminal", "session_id": "acp-gate"})
    assert r.status_code == 200, r.text
    corps = r.json()
    assert corps["verdict"] == "require_human_validation" and corps["approval_id"]
    assert corps["execution"] == mission
    lue = client.get(f"/api/v1/security/approvals/{corps['approval_id']}").json()
    assert lue["task_id"] == f"{mission}:n-task"
    assert any(e["genre"] == "attente" and e["donnees"].get("approbation_id") == corps["approval_id"]
               for e in journal().lire(mission))


# ── /executions : une adresse, une forme ────────────────────────────

class TestRoutesExecutions:
    def test_projet_inconnu_refuse_au_lieu_d_une_mission_sans_dossier(self, client):
        """L'incident : un `project_id` non validé laissait partir une mission
        sans outil de fichier — « réussie » au-dessus d'un dossier intact."""
        r = client.post("/api/v1/executions", json={"mode": "mission", "texte": "x",
                                                      "projet_id": "inexistant"})
        assert r.status_code == 422

    def test_politique_lue_et_non_inventee(self, client):
        corps = client.get("/api/v1/executions/politique").json()
        assert corps["routage"] in ("auto", "impose")
        assert corps["budget_mission_defaut_s"] > 0

    def test_lecture_journal_et_actions_d_une_mission(self, client, routes_mission, hub_global):
        m = Mission(title="Vue", nodes=[MissionNode(title="a")])
        m.status = MissionStatus.READY
        routes_mission._missions[m.mission_id] = m
        hub_global.publish("mission.started", {"mission_id": m.mission_id})

        vue = client.get(f"/api/v1/executions/{m.mission_id}").json()
        assert vue["mode"] == "mission" and vue["journal"]["dernier_seq"] == 1
        fil = client.get(f"/api/v1/executions/{m.mission_id}/journal", params={"apres": 0}).json()
        assert [e["seq"] for e in fil["entrees"]] == [1]

        annulee = client.post(f"/api/v1/executions/{m.mission_id}/annuler").json()
        assert annulee["phase"] == "annulee"
        assert client.get("/api/v1/executions/inconnue").status_code == 404

    def test_supprimer_une_execution_finie_ou_bloquee(self, client, routes_mission, hub_global):
        """Décision de l'opérateur du 2026-10-07 : la liste ne doit plus
        s'allonger indéfiniment — dix objectifs annulés en une journée."""
        finie = Mission(title="Finie", nodes=[MissionNode(title="a")])
        finie.status = MissionStatus.CANCELLED
        bloquee = Mission(title="Bloquée", nodes=[MissionNode(title="b")])
        bloquee.status = MissionStatus.PAUSED
        for m in (finie, bloquee):
            routes_mission._missions[m.mission_id] = m
        hub_global.publish("mission.started", {"mission_id": finie.mission_id})

        r = client.delete(f"/api/v1/executions/{finie.mission_id}")
        assert r.status_code == 200 and r.json()["supprimee"] == finie.mission_id
        assert client.get(f"/api/v1/executions/{finie.mission_id}").status_code == 404
        assert finie.mission_id not in routes_mission._missions
        from backend.runs.journal_execution import journal
        assert journal().dernier_seq(finie.mission_id) == 0

        purge = client.post("/api/v1/executions/purger").json()
        assert bloquee.mission_id in purge["supprimees"]
        ids = [e["id"] for e in client.get("/api/v1/executions").json()["executions"]]
        assert finie.mission_id not in ids and bloquee.mission_id not in ids

    def test_une_execution_vivante_ne_se_supprime_pas(self, client, routes_mission, monkeypatch):
        from backend.mission import pilote

        m = Mission(title="En cours", nodes=[MissionNode(title="a")])
        m.status = MissionStatus.RUNNING
        routes_mission._missions[m.mission_id] = m
        monkeypatch.setattr(pilote, "est_vivant", lambda cle: cle == m.mission_id)
        r = client.delete(f"/api/v1/executions/{m.mission_id}")
        assert r.status_code == 409 and "annule-la d'abord" in r.json()["detail"]
        assert m.mission_id in routes_mission._missions
        assert m.mission_id not in client.post("/api/v1/executions/purger").json()["supprimees"]

    def test_nettoyer_sous_un_filtre_ne_touche_que_ce_filtre(self, client, routes_mission):
        """Essai du 2026-10-07 : « Nettoyer » sous l'onglet Objectifs effaçait
        aussi les missions, que l'opérateur n'avait pas sous les yeux."""
        m = Mission(title="Finie", nodes=[MissionNode(title="a")])
        m.status = MissionStatus.COMPLETED
        routes_mission._missions[m.mission_id] = m
        assert client.post("/api/v1/executions/purger?mode=objectif").json()["supprimees"] == []
        assert m.mission_id in routes_mission._missions
        assert m.mission_id in client.post("/api/v1/executions/purger?mode=mission").json()["supprimees"]
        assert client.post("/api/v1/executions/purger?mode=autre").status_code == 422

    def test_decider_une_demande_d_une_autre_execution_est_refuse(self, client, routes_mission, tmp_path, hub_global):
        """Approuver depuis la vue d'une exécution ne doit pas pouvoir
        débloquer celle d'une autre."""
        a = _mission_liee(routes_mission, tmp_path)
        b = _mission_liee(routes_mission, tmp_path)
        demande_b = asyncio.run(routes_mission.start_mission(b.mission_id))["approbation_id"]
        asyncio.run(routes_mission.start_mission(a.mission_id))
        r = client.post(f"/api/v1/executions/{a.mission_id}/approbations/{demande_b}",
                        json={"approuve": True})
        assert r.status_code == 404


def test_le_reglage_d_autonomie_atteint_la_porte_des_missions(client, monkeypatch):
    """Smoke test du 2026-10-07 : passé à `low` depuis le Cockpit, une
    mission démarrait encore « auto-allowed at autonomy level 'full' ». Les
    portes construisaient leur propre `AegisEngine` avec une matrice copiée
    au démarrage ; seul `AegisAgent` suivait le réglage. (La porte des
    objectifs, qui avait le même défaut, est partie avec le moteur autonome.)"""
    from backend.mission import routes as mission_routes
    from backend.security.aegis_engine import ActionRequest, Verdict
    import backend.api.routes.security as routes_securite

    monkeypatch.setattr(mission_routes, "_aegis_engine", None)
    # Comme en production : la route du réglage et les portes lisent le même
    # registre (la fixture `client` n'en substitue un qu'aux routes).
    monkeypatch.setattr("backend.core.agent_registry.get_agent_registry",
                        routes_securite.get_agent_registry)
    demande = ActionRequest(action_type="mission_execute", description="?")

    def verdicts():
        return mission_routes._get_aegis_engine().evaluate(demande).verdict

    try:
        assert client.put("/api/v1/security/autonomy", json={"level": "low"}).status_code == 200
        assert verdicts() == Verdict.REQUIRE_HUMAN_VALIDATION
        assert client.put("/api/v1/security/autonomy", json={"level": "high"}).status_code == 200
        assert verdicts() == Verdict.ALLOW
    finally:
        # La dérogation est durable (fichier sous HERMES_DATA_DIR) : laissée
        # en place, elle réglerait toutes les matrices des tests suivants.
        client.delete("/api/v1/security/autonomy")


def test_les_ecritures_de_l_agent_comptent_comme_modifications():
    """Run 8 du 2026-10-07 : cinq fichiers écrits par `write_file`, et
    « 0 modification » sur chaque tâche — seul `filesystem.write` comptait.
    Une écriture réussie compte une fois, même publiée deux fois ; un patch
    échoué ne compte pas."""
    from backend.runs.projection import _taches

    m = Mission(title="Site", nodes=[MissionNode(title="index")])
    nid = m.nodes[0].node_id

    def _fin(seq, kind, status, appel):
        return {"seq": seq, "node_id": nid, "genre": "outil", "type": "agent.tool.completed",
                "donnees": {"kind": kind, "status": status, "tool_call_id": appel}}

    journal = [_fin(1, "edit", "completed", "tc-1"), _fin(2, "edit", "completed", "tc-1"),
               _fin(3, "edit", "failed", "tc-2"), _fin(4, "read", "completed", "tc-3"),
               _fin(5, "edit", "completed", "tc-4")]
    taches, _ = _taches(m, journal, [])
    assert taches[0]["modifications"] == 2
