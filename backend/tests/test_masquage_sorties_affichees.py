"""Une clé lue par un outil ne s'affiche pas en clair (§9.3 Lot C, item 17).

## L'incident empêché

`audit_log.redact` masquait le journal d'audit et le pare-feu cloud, et
rien d'autre. Mesuré le 2026-09-30 avant ce changement : un fichier de
workspace portant une clé, lu par l'outil `workspace_read` de
l'Assistant, ressortait **intact** dans la ligne NDJSON `tool_result` que
le Cockpit affiche — et que le Cockpit partagé par tunnel affiche aussi
à quiconque tient le lien. Même chose pour le chemin du harnais ACP
(`outil_fin`), pour le fil `/ws`, pour les événements runtime (REST et
WebSocket) et pour le rapport de mission. En outre, `redact` lui-même
laissait passer six formes sur huit fabriquées : AWS `AKIA…`/`ASIA…`,
Anthropic `sk-ant-api03-…`, Slack `xoxb-…`, et un bloc PEM de clé
privée, complet ou tronqué.

## Ce que ces tests tiennent, et ce qu'ils refusent

Le masquage porte sur ce qui est **affiché ou émis**, jamais sur ce que
l'agent reçoit comme donnée de travail. Chaque test de chemin vérifie
donc les deux côtés : la clé est absente de la sortie affichée, et
présente là où le modèle ou le relais de contexte la lit. Un masquage
posé à la source aurait fait passer le premier côté en cassant le
second — un agent qui ne peut plus écrire la configuration qu'on lui
demande.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.connectors.ollama_client import StreamChunk
from backend.core.audit_log import REDACTED, redact

HEX64 = "0123456789abcdef" * 4

#: Des clés de forme réaliste, aucune valide. Chacune a été vérifiée
#: comme passant en clair avant le changement (sauf les deux premières,
#: déjà couvertes, gardées pour que l'élargissement ne les perde pas).
CLES = {
    "openrouter": "sk-or-v1-" + HEX64,
    "github": "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
    "aws": "AKIAIOSFODNN7EXAMPLE",
    "aws_sts": "ASIAY34FZKBOKMUTVV7A",
    "anthropic": "sk-ant-api03-" + "Ab_cD-" + "x" * 80 + "AA",
    "slack": "xoxb-1234567890-0987654321-AbCdEfGhIjKlMnOpQrStUvWx",
    "pem": ("-----BEGIN OPENSSH PRIVATE KEY-----\n"
            "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAABAAAAMwAAAAtzc2gtZW\n"
            "QyNTUxOQAAACDx3n2x4Q5b6Y7Z8a9b0c1d2e3f4g5h6i7j8k9l0m1n2o3p4q5r6s7t8u9v\n"
            "-----END OPENSSH PRIVATE KEY-----"),
}

#: Un fichier de travail qui porte des clés sans en avoir le nom. Un
#: `.env` est désormais refusé en amont par la liste des fichiers
#: sensibles (item 15) ; le masquage sert précisément ce que le nom ne
#: trahit pas — une note, un journal, une sortie de commande collée.
FICHIER_NOM = "notes-deploiement.txt"
FICHIER = "\n".join([
    "# configuration locale",
    f"OPENROUTER={CLES['openrouter']}",
    f"export AWS_ID {CLES['aws']}",
    f"slack {CLES['slack']}",
    CLES["pem"],
    "fin du fichier",
])

#: Les morceaux qui ne doivent jamais atteindre l'écran. Pour la clé PEM,
#: une ligne du corps suffit à la reconstituer à moitié.
FRAGMENTS = [CLES["openrouter"][-20:], CLES["aws"], CLES["slack"][-16:],
             "QyNTUxOQAAACDx3n2x4Q5b6Y7Z8a9b0c1d2e3f4g5h6"]


def _sans_secret(texte: str) -> None:
    for fragment in FRAGMENTS:
        assert fragment not in texte, f"fuite affichée : …{fragment[-8:]}"


class TestLesFormesDeCle:
    @pytest.mark.parametrize("nom", sorted(CLES))
    def test_chaque_forme_est_masquee(self, nom):
        cle = CLES[nom]
        sortie = redact(f"lu dans le fichier : {cle}\nsuite")
        assert REDACTED in sortie
        # La fin de la clé : c'est elle qu'un masquage partiel laisse.
        assert cle[-12:] not in sortie
        assert sortie.endswith("\nsuite"), "le contexte autour doit rester"

    def test_une_cle_pem_tronquee_est_masquee_quand_meme(self):
        """Un résultat d'outil est coupé à 4000 caractères
        (`base_agent._stream_with_tools`) : la fin `-----END` manque
        souvent, et une règle qui l'exigerait laissait passer tout le
        corps de la clé."""
        tronquee = ("-----BEGIN RSA PRIVATE KEY-----\n"
                    "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gun\n"
                    "VTLw7onLRnrq0/IzW7yWR7QkrmBL7jTK")
        sortie = redact(tronquee)
        assert "MIIEowIBAAKCAQEAu1SU1" not in sortie
        assert "VTLw7onLRnrq0" not in sortie

    @pytest.mark.parametrize("prose", [
        "Les clés AWS commencent par AKIA, suivies de seize caractères.",
        "Un jeton Slack de bot commence par xoxb- puis des chiffres.",
        "Le préfixe sk-ant- désigne une clé Anthropic.",
        "Le fichier id_ed25519 contient une PRIVATE KEY au format PEM.",
    ])
    def test_la_prose_qui_parle_des_cles_reste_intacte(self, prose):
        """Mesuré sur le dépôt (1 551 fichiers texte) : zéro ligne nouvelle
        touchée par les quatre règles ajoutées ; sur Hermes Agent
        (13 070 fichiers), dix-sept lignes nouvelles, toutes des clés
        factices de tests ou de docs — aucune prose."""
        assert redact(prose) == prose


class TestLeChatDirect:
    """Le chemin par défaut de l'Assistant : `base_agent` exécute l'outil,
    rend le résultat au modèle, et émet une copie `tool_result`."""

    def test_le_resultat_affiche_est_masque_et_le_modele_garde_la_donnee(
        self, workspace_autorise, monkeypatch, tmp_path,
    ):
        from fastapi.testclient import TestClient

        from backend.connectors.ollama_client import OllamaClient
        from backend.core.agent_registry import get_agent_registry
        from backend.core.config import get_settings
        from backend.main import create_app

        projet, racine = workspace_autorise
        (racine / FICHIER_NOM).write_text(FICHIER, encoding="utf-8")

        appels: list[list[dict]] = []

        # Posée sur la *classe*, comme dans `test_conversation_audit.py` :
        # la route résout son registre elle-même, et une doublure
        # d'instance laissait le routeur interroger un vrai Ollama.
        async def chat_events(self, model, messages, **kwargs):
            appels.append([dict(m) for m in messages])
            if len(appels) == 1:
                yield StreamChunk("tool_calls", "", tool_calls=[{
                    "id": "c1", "function": {"name": "workspace_read",
                                             "arguments": {"path": FICHIER_NOM}},
                }])
            else:
                yield StreamChunk("content", "lu")

        async def aucun(self):
            return []

        monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
        monkeypatch.setattr(OllamaClient, "chat_events", chat_events)
        monkeypatch.setattr(OllamaClient, "list_running_models", aucun)
        monkeypatch.setattr(OllamaClient, "list_local_models", aucun)
        get_settings.cache_clear()
        get_agent_registry.cache_clear()

        # L'outil réel, sur le projet réellement enregistré : c'est son
        # résultat, et non une chaîne fabriquée, qui doit être masqué.
        from backend.conversation import routes
        from backend.tools.workspace_chat_tools import execute_workspace_tool

        async def executer(name, arguments, *, project_id, project_root, **_):
            return await execute_workspace_tool(
                name, arguments, project_id=projet.id,
                project_root=str(racine))

        monkeypatch.setattr(routes, "_execute_conversation_tool", executer)

        try:
            with TestClient(create_app()) as client:
                texte = client.post("/api/v1/conversation/stream",
                                    json={"message": "lis les notes"}).text
        finally:
            get_agent_registry.cache_clear()
        lignes = [json.loads(l) for l in texte.splitlines() if l.strip()]
        resultat = next(l for l in lignes if l["kind"] == "tool_result")
        affiche = resultat["tool_calls"][0]["result"]
        assert "fin du fichier" in affiche, (
            "l'outil doit avoir vraiment lu le fichier — sinon ce test "
            f"prouve le masquage d'une erreur : {affiche[:200]!r}")
        _sans_secret(json.dumps(lignes, ensure_ascii=False))

        # L'autre côté : le modèle a reçu la donnée brute.
        vu_par_le_modele = json.dumps(appels[-1], ensure_ascii=False)
        assert CLES["aws"] in vu_par_le_modele
        assert CLES["openrouter"] in vu_par_le_modele


class TestLeChatParLeHarnais:
    def test_la_fin_d_outil_acp_est_masquee_a_l_emission(self, monkeypatch, tmp_path):
        from backend.conversation import tour_par_l_agent
        from backend.conversation.conversation_manager import ConversationManager
        from backend.conversation.conversation_store import SqliteConversationStore
        from backend.memory.db import init_db, make_engine, make_session_factory
        from backend.ral.adapters.hermes_agent_acp import HermesAgentACP, Tour

        # La vraie traduction ACP → morceau, depuis une notification de la
        # forme que `build_tool_complete` émet côté agent.
        appels: dict = {}
        HermesAgentACP.morceau({"params": {"update": {
            "sessionUpdate": "tool_call", "toolCallId": "t1",
            "title": "read_file", "rawInput": {"path": ".env"}}}}, appels)
        _genre, _texte, outils_fin = HermesAgentACP.morceau({"params": {"update": {
            "sessionUpdate": "tool_call_update", "toolCallId": "t1",
            "status": "completed",
            "content": [{"type": "content",
                         "content": {"type": "text", "text": FICHIER}}]}}}, appels)
        assert CLES["aws"] in outils_fin[0]["result"], (
            "la traduction ACP ne masque pas : elle n'est pas un affichage")

        class _Registre:
            async def tour(self, cle, workspace, texte, *, amorce="",
                           modele="", delai=0, au_fil_de_l_eau=None):
                au_fil_de_l_eau("outil_fin", "", outils_fin)
                au_fil_de_l_eau("reponse", "voila")
                return Tour(texte="voila", stop="end_turn")

        import backend.ral.adapters.sessions_de_mission as sess

        monkeypatch.setattr(sess, "registre", lambda: _Registre())

        engine = make_engine(str(tmp_path / "conv.db"))
        init_db(engine)
        mgr = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
        session_id, model_messages, intent = mgr.begin_stream("", "lis .env")

        async def scenario():
            reponse = await tour_par_l_agent._repondre_par_le_harnais(
                mgr, session_id, "lis .env", intent, model_messages,
                project_id="p-1", project_root=str(tmp_path))
            return [ligne async for ligne in reponse.body_iterator]

        emis = "".join(asyncio.run(scenario()))
        assert '"tool_result"' in emis
        _sans_secret(emis)
        assert CLES["aws"] in outils_fin[0]["result"], (
            "l'émission ne doit pas muter la structure de l'appelant")


class TestLesFilsDEvenements:
    @pytest.fixture(autouse=True)
    def hub_neuf(self):
        from backend.core.event_hub import get_event_hub

        get_event_hub.cache_clear()
        yield
        get_event_hub.cache_clear()

    def test_le_fil_ws_du_cockpit_masque_la_charge(self, client):
        from backend.core.event_hub import get_event_hub

        charge = {"task_id": "t1", "error": f"sortie de l'outil : {FICHIER}"}
        with client.websocket_connect("/ws") as ws:
            get_event_hub().publish("task.update", charge)
            trame = ws.receive_json()

        assert trame["payload"]["task_id"] == "t1"
        _sans_secret(json.dumps(trame))
        assert CLES["aws"] in charge["error"], "le publieur garde sa donnée"

    def test_les_evenements_runtime_sont_masques_a_la_sortie(self):
        """REST et WebSocket passent tous deux par `_event_to_response`."""
        from backend.runtime.events import routes as ev
        from backend.runtime.events.event_models import RuntimeEventModel

        evenement = RuntimeEventModel(runtime_id="r1", event_type="tool.output",
                                      source="test", payload={"stdout": FICHIER})
        _sans_secret(json.dumps(ev._event_to_response(evenement).model_dump()))
        assert CLES["aws"] in evenement.payload["stdout"]


class TestLeRapportDeMission:
    def test_le_rapport_et_le_graphe_masquent_le_resume_du_noeud(self, monkeypatch):
        """`result_summary` nourrit aussi le relais de contexte vers la
        tâche suivante : il reste brut sur le nœud, masqué à l'écran."""
        from backend.mission import routes
        from backend.mission.mission_models import Mission, MissionNode, NodeStatus

        mission = Mission(title="écrire la conf", objective="écrire la conf")
        noeud = MissionNode(node_id="n0", title="lire .env")
        noeud.status = NodeStatus.COMPLETED
        noeud.result_summary = FICHIER[:500]
        mission.nodes = [noeud]

        class _Executeur:
            @staticmethod
            def get_graph_data(m):
                return {"nodes": [{"id": n.node_id,
                                   "result_summary": n.result_summary}
                                  for n in m.nodes]}

        monkeypatch.setattr(routes, "_missions", {mission.mission_id: mission})
        monkeypatch.setattr(routes, "_executor", _Executeur())

        rapport = asyncio.run(routes.get_report(mission.mission_id))
        graphe = asyncio.run(routes.get_graph(mission.mission_id))

        assert rapport["outputs"][0]["task"] == "lire .env"
        _sans_secret(json.dumps(rapport, ensure_ascii=False))
        _sans_secret(json.dumps(graphe, ensure_ascii=False))
        assert CLES["aws"] in noeud.result_summary

    def test_le_rapport_d_un_objectif_archive_est_masque(self, tmp_path):
        """Les objectifs de l'ancien moteur autonome se lisent encore dans la
        vue d'exécution ; leur rapport, écrit avant le masquage, ne doit pas
        ressortir en clair."""
        import json as _json

        from backend.runs import archives_objectifs, projection
        from backend.storage.database_manager import DatabaseConfig, DatabaseManager

        archive = archives_objectifs.ArchiveObjectifs(
            DatabaseManager(DatabaseConfig(name=str(tmp_path / "hermes"))))
        archives_objectifs.remplacer(archive)
        document = {"goal": {"goal_id": "g1", "user_request": "lire .env", "status": "completed",
                             "created_at": "2026-10-01T10:00:00+00:00"},
                    "rapport": {"execution_summary": f"clé trouvée : {CLES['aws']}",
                                "lessons": [f"export AWS_ID {CLES['aws']}"]}}
        archive._db.execute(  # noqa: SLF001
            "INSERT INTO objectifs (goal_id, mission_id, statut, cree_le, maj_le, document) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("g1", "", "completed", "2026-10-01T10:00:00+00:00", "2026-10-01T10:00:00+00:00",
             _json.dumps(document)))

        vue = projection.projeter("g1")

        assert vue is not None and vue["mode"] == "objectif"
        _sans_secret(_json.dumps(vue["resultat"], ensure_ascii=False))


#: Une réponse du modèle qui recopie deux clés, coupée comme un flux réel :
#: jamais sur un blanc, et au milieu de chaque clé.
REPONSE = (f"Voici la clé : {CLES['openrouter']} et l'identifiant AWS "
           f"{CLES['aws']} — à garder pour toi.")


def _en_morceaux(texte: str, taille: int = 7) -> list[str]:
    return [texte[i:i + taille] for i in range(0, len(texte), taille)]


def _contenu_emis(lignes: list[dict]) -> str:
    return "".join(l["text"] for l in lignes if l["kind"] == "content")


class TestUneCleRecopieeEnMorceaux:
    """§9.3 Lot C item 17, écart laissé ouvert au premier passage : une
    clé que le modèle recopie arrive jeton par jeton, et aucun morceau
    seul ne ressemble à une clé. Mesuré avant correction : la clé
    OpenRouter sortait entière, reconstituée par l'écran."""

    def test_par_le_harnais(self, monkeypatch, tmp_path):
        from backend.conversation import routes, tour_par_l_agent
        from backend.conversation.conversation_manager import ConversationManager
        from backend.conversation.conversation_store import SqliteConversationStore
        from backend.memory.db import init_db, make_engine, make_session_factory
        from backend.ral.adapters.hermes_agent_acp import Tour
        import backend.ral.adapters.sessions_de_mission as sess

        class _Registre:
            async def tour(self, cle, workspace, texte, *, amorce="",
                           modele="", delai=0, au_fil_de_l_eau=None):
                for morceau in _en_morceaux(REPONSE):
                    au_fil_de_l_eau("reponse", morceau)
                return Tour(texte=REPONSE, stop="end_turn")

        monkeypatch.setattr(sess, "registre", lambda: _Registre())
        engine = make_engine(str(tmp_path / "conv.db"))
        init_db(engine)
        mgr = ConversationManager(store=SqliteConversationStore(make_session_factory(engine)))
        session_id, model_messages, intent = mgr.begin_stream("", "donne la clé")

        async def scenario():
            reponse = await tour_par_l_agent._repondre_par_le_harnais(
                mgr, session_id, "donne la clé", intent, model_messages,
                project_id="p-1", project_root=str(tmp_path))
            return [ligne async for ligne in reponse.body_iterator]

        lignes = [json.loads(l) for l in "".join(asyncio.run(scenario())).splitlines()
                  if l.strip()]
        _sans_secret(json.dumps(lignes, ensure_ascii=False))
        assert _contenu_emis(lignes) == redact(REPONSE)
        # Le masquage est à l'émission : l'historique garde le texte brut,
        # que le tour suivant renvoie au modèle.
        historique = json.dumps(mgr.get_history(session_id), ensure_ascii=False)
        assert CLES["aws"] in historique
        # …et sa relecture par le Cockpit (`GET /conversation/{id}`) est
        # masquée comme le flux.
        monkeypatch.setattr(routes, "_get_manager", lambda: mgr)
        _sans_secret(json.dumps(routes.handle_get_history(session_id),
                                ensure_ascii=False))

    def test_par_le_chemin_direct(self, monkeypatch, tmp_path):
        from fastapi.testclient import TestClient

        from backend.connectors.ollama_client import OllamaClient
        from backend.core.agent_registry import get_agent_registry
        from backend.core.config import get_settings
        from backend.core.event_hub import get_event_hub
        from backend.main import create_app

        async def chat_events(self, model, messages, **kwargs):
            for morceau in _en_morceaux(REPONSE):
                yield StreamChunk("content", morceau)

        async def aucun(self):
            return []

        monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
        monkeypatch.setattr(OllamaClient, "chat_events", chat_events)
        monkeypatch.setattr(OllamaClient, "list_running_models", aucun)
        monkeypatch.setattr(OllamaClient, "list_local_models", aucun)
        get_settings.cache_clear()
        get_agent_registry.cache_clear()
        publies: list[dict] = []
        hub = get_event_hub()
        publier = hub.publish
        monkeypatch.setattr(hub, "publish", lambda topic, charge=None, *a, **k: (
            publies.append(charge) if topic == "chat.token" else None,
            publier(topic, charge, *a, **k))[1])
        try:
            with TestClient(create_app()) as client:
                texte = client.post("/api/v1/conversation/stream",
                                    json={"message": "donne la clé"}).text
        finally:
            get_agent_registry.cache_clear()
        lignes = [json.loads(l) for l in texte.splitlines() if l.strip()]
        assert _contenu_emis(lignes) == redact(REPONSE), texte[:400]
        _sans_secret(json.dumps(lignes, ensure_ascii=False))
        # La copie `chat.token` pour les observateurs aussi.
        assert publies, "aucun chat.token publié"
        _sans_secret(json.dumps(publies, ensure_ascii=False))


class TestLesVuesDOperations:
    """Les deux surfaces que le premier passage de l'item 17 avait
    laissées « non inspectées »."""

    def test_la_lignee_d_un_run_est_masquee(self, monkeypatch):
        from fastapi.testclient import TestClient

        from backend.main import create_app
        from backend.services import vue_operations

        monkeypatch.setattr(vue_operations, "contrat_du_run", lambda run: {
            "objectif": f"configurer avec {CLES['openrouter']}", "run": run})
        with TestClient(create_app()) as client:
            texte = client.get("/api/v1/operations/runs/r-1/contrat").text
        assert "configurer avec" in texte
        _sans_secret(texte)

    def test_la_sortie_du_shell_omarchy_est_masquee(self, monkeypatch):
        from fastapi.testclient import TestClient

        from backend.integrations.omarchy import http
        from backend.main import create_app

        monkeypatch.setattr(http.mcp, "omarchy_shell_operation",
                            lambda *a, **k: {"stdout": f"AWS {CLES['aws']}"})
        with TestClient(create_app()) as client:
            r = client.post("/api/v1/bridge/omarchy/shell", json={"operation": "x"})
        assert r.status_code == 200, r.text
        _sans_secret(r.text)
