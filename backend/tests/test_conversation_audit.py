"""§18 — l'Assistant écrit un enregistrement d'audit par tour, jamais aux
dépens de l'utilisateur.

Ces tests visaient `POST /chat`, que rien n'appelait : l'Assistant passe
par `/conversation/stream` depuis HOS-074, et ce chemin-là n'avait aucun
test d'audit — il écrivait « le même enregistrement que chat.py » sur
parole. `/chat` a été retiré le 2026-09-28 ; ses garanties d'audit sont
reportées ici, sur la route qui sert réellement. Les tests propres au
corps de `/chat` (texte brut par défaut, NDJSON sur option) sont partis
avec lui : `/conversation/stream` est toujours NDJSON.
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from backend.connectors.ollama_client import OllamaClient, StreamChunk
from backend.core import audit_log
from backend.core.agent_registry import get_agent_registry
from backend.core.config import get_settings
from backend.main import create_app
from backend.core.router import RoutingDecision
from backend.memory.db import make_engine, make_session_factory

_REPONSE = ("Hello", ", ", "world", "!")

#: Sur Windows, `time.monotonic()` avance par pas d'environ 15,6 ms.
#: Une doublure instantanée livre ses quatre morceaux dans le même pas :
#: `Timer.tokens_per_second` mesure alors un `elapsed` nul et rend `None`
#: — à juste titre, il refuse de diviser par zéro. Le test qui vérifie que
#: la mesure est réelle échouait donc sur la doublure, pas sur le code.
#: 20 ms tient au-dessus de la granularité avec de la marge ; plus court
#: rendrait ce test intermittent, ce qui serait pire que faux.
_PAS_MS = 0.020


async def _chat_events_inerte(self, model, messages, **kwargs):
    for text in _REPONSE:
        yield StreamChunk("content", text)
        await asyncio.sleep(_PAS_MS)


async def _chat_stream_inerte(self, model, messages, **kwargs):
    async for chunk in _chat_events_inerte(self, model, messages, **kwargs):
        if chunk.kind == "content":
            yield chunk.text


async def _aucun_modele_resident(self):
    """Le routeur demande qui est déjà chargé avant de choisir (§10.3).

    Neutraliser le seul `chat_*` ne suffisait pas : cet appel-là ouvrait
    encore une vraie connexion, mise en pool sur la boucle d'événements du
    premier test, et le test suivant mourait dessus en
    « Event loop is closed » — pas au moment de la faute, mais un test
    plus loin.
    """
    return []


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Aucun appel réseau — la doublure est posée sur la *classe*.

    Ce fixture porte le même nom que celui de `conftest.py`, qui injecte
    `FakeOllamaClient` et documente sur quarante lignes qu'aucun agent ne
    doit toucher au réseau. Le nom identique le masquait : chaque
    `POST /chat` de ce fichier (avant son report ici) partait vers un vrai Ollama. Quand le
    serveur mettait un modèle à charger, le test ne ralentissait pas — il
    pendait, sans limite. Deux exécutions de la suite s'y sont figées, 92
    et 15 minutes, sans jamais rendre de verdict (HOS-112).

    La doublure est posée au niveau de la classe, et non sur le registre
    de la route, parce que `test_an_answer_with_no_tokens_is_not_recorded_
    as_success` appelle `get_agent_registry()` directement : un registre
    injecté dans le seul module de route laisserait ce test-là parler au
    réseau. Patcher la classe rend inerte tout client, quel que soit le
    registre qui le détient — c'est le motif que le docstring de
    `conftest.py` désigne déjà pour ce cas.
    """
    monkeypatch.setenv("LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "hermes.db"))
    monkeypatch.setattr(OllamaClient, "chat_events", _chat_events_inerte)
    monkeypatch.setattr(OllamaClient, "chat_stream", _chat_stream_inerte)
    monkeypatch.setattr(OllamaClient, "list_running_models", _aucun_modele_resident)
    monkeypatch.setattr(OllamaClient, "list_local_models", _aucun_modele_resident)
    get_settings.cache_clear()
    get_agent_registry.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()
    get_agent_registry.cache_clear()


def _records():
    with make_session_factory(make_engine(get_settings().sqlite_path))() as s:
        return audit_log.list_records(s)


def _tour(client, message="salut", **extra):
    response = client.post("/api/v1/conversation/stream", json={"message": message, **extra})
    _ = response.text  # the stream must be drained before the record exists
    return response


def test_a_turn_leaves_one_record_with_its_routing(client):
    response = _tour(client, "bonjour")
    assert response.status_code == 200

    records = _records()
    assert len(records) == 1
    assert records[0].session_id == response.headers["X-Hermes-Session"]
    assert records[0].agent == "hermes_prime"
    assert "model_selected" in records[0].routing_decision


def test_the_measurement_is_real(client):
    """A record whose duration is null would satisfy "a row appeared" while
    leaving §22.1 exactly as unverifiable as before."""
    _tour(client)

    stored = _records()[0]
    assert stored.duration_ms is not None


def test_without_runtime_counts_no_token_figure_is_invented(client):
    """Incident du 2026-10-14 : faute de compte du runtime, l'audit notait
    les fragments du flux comme des jetons — ici 3 fragments seraient
    devenus « 3 jetons » et un débit. Sans `usage`, rien."""
    _tour(client)

    stored = _records()[0]
    assert stored.tokens_used is None
    assert stored.tokens_per_second is None


def test_runtime_counts_reach_the_audit(client, monkeypatch):
    """Les comptes de llama-server (`usage` + `timings`) sont ceux qui
    arrivent au journal, avec le débit de génération pure — pas le débit
    du tour, qui compte l'attente du premier jeton."""
    async def avec_usage(self, model, messages, **kwargs):
        async for c in _chat_events_inerte(self, model, messages, **kwargs):
            yield c
        yield StreamChunk("usage", "", data={
            "prompt_tokens": 40, "completion_tokens": 120,
            "timings": {"predicted_ms": 2000.0, "prompt_ms": 50.0}})

    monkeypatch.setattr(OllamaClient, "chat_events", avec_usage)
    response = _tour(client)

    stored = _records()[0]
    assert stored.tokens_used == 120
    assert stored.tokens_per_second == 60.0
    usages = [json.loads(l) for l in response.text.splitlines()
              if l.strip() and json.loads(l).get("kind") == "usage"]
    assert usages and usages[0]["appel"]["sortie"] == 120


def test_the_request_is_scrubbed_before_it_is_stored(client):
    _tour(client, "déploie avec API_KEY=sk-supersecret0123456789")

    assert "sk-supersecret0123456789" not in _records()[0].request


def test_a_broken_audit_log_never_costs_the_user_their_answer(client, monkeypatch):
    """Observability is not worth a 500 in the middle of a response."""
    def explode(*args, **kwargs):
        raise RuntimeError("disque plein")

    monkeypatch.setattr(audit_log, "record", explode)

    response = _tour(client)

    assert response.status_code == 200
    contenus = [json.loads(l) for l in response.text.splitlines() if l.strip()]
    assert "".join(c.get("text", "") for c in contenus if c.get("kind") == "content")
    assert _records() == []


def test_a_turn_records_its_latency(client):
    """The end-to-end point of §18: a real Assistant turn leaves a measured
    duration in the audit log.

    Lu sur l'enregistrement lui-même : `GET /logs/latency` et
    `audit_log.latency_stats`, son seul consommateur, ont été retirés au
    §9.2 (2026-09-28) faute d'appelant. La propriété — le tour est mesuré —
    ne dépendait ni de l'un ni de l'autre."""
    from backend.core import audit_log

    _tour(client)

    with audit_log.open_session() as session:
        mesures = [r for r in audit_log.list_records(session) if r.duration_ms]
    assert len(mesures) == 1
    assert mesures[0].duration_ms > 0


def test_a_turn_with_no_tokens_is_not_recorded_as_success(client, monkeypatch):
    """Observed on real hardware: a 59s turn, zero content tokens, logged
    as "success". A reasoning model can spend the whole turn in its
    thinking channel. Calling that a success is how a broken path stays
    invisible in the logs."""
    from backend.core.agent_registry import get_agent_registry

    async def nothing():
        return
        yield  # pragma: no cover - makes this an async generator

    agent = get_agent_registry().get("hermes_prime")
    decision = RoutingDecision(
        task_type="conversation", role="standard", model="fake:1b",
        tier="standard", reason="fixture", thinking=False,
    )

    async def silent(*args, **kwargs):
        return decision, nothing()

    monkeypatch.setattr(agent, "respond_events", silent)

    assert _tour(client, "x").status_code == 200

    stored = _records()[0]
    assert stored.result == "empty"
    # Aucun compte du runtime n'a été vu : `None`, pas un 0 tiré du nombre
    # de fragments (contrat du 2026-10-14).
    assert stored.tokens_used is None


def test_a_turn_publishes_chat_tokens_for_the_operator(client):
    """2026-09-28 : `/chat`, sans appelant, était le seul éditeur de
    `chat.token` ; la figure de l'opérateur, qui le guette, ne l'avait donc
    jamais reçu d'une vraie conversation."""
    from backend.core.event_hub import get_event_hub

    recus: list = []
    hub = get_event_hub()
    original = hub.publish

    def espion(topic, payload, *a, **k):
        if topic == "chat.token":
            recus.append(payload)
        return original(topic, payload, *a, **k)

    hub.publish = espion
    try:
        response = _tour(client)
    finally:
        hub.publish = original

    assert recus, "aucun chat.token publié pendant un tour de l'Assistant"
    assert "".join(p["text"] for p in recus if p["kind"] == "content")
    assert all(p["session_id"] == response.headers["X-Hermes-Session"] for p in recus)
