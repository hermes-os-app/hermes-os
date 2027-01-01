"""backend/embeddings/client.py — the circuit that replaced Ollama in
EchoAgent's real memory path (G-46, 2026-09-27).

Regression for a real bug: `/memory/index` and `/memory/search` returned
500 (`httpx.ConnectError: Connection refused`) on this llama.cpp-primary
deployment, because `OllamaEmbeddingFunction` called Ollama's
`/api/embeddings` and Ollama is not installed here. This pins the
replacement's contract: a plain HTTP call to the CPU-resident
`hermes-os-embedding.service`, in vector-index order, and a real failure
(`EmbeddingServiceError`) rather than a silent fallback when it can't be
reached — never trading a loud 500 for a quiet wrong answer.
"""
from __future__ import annotations

import httpx
import pytest

from backend.embeddings.client import (
    EmbeddingClient,
    EmbeddingServiceError,
    LlamaCppEmbeddingFunction,
)


def _transport(handler):
    return httpx.MockTransport(handler)


def _ok_embeddings(vectors: dict[int, list[float]]):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "data": [{"index": i, "embedding": v} for i, v in vectors.items()],
        })
    return handler


@pytest.fixture
def client_factory(monkeypatch):
    # Bound once, before any wrapping: calling `client_factory` a second
    # time within one test must swap the handler, not wrap the previous
    # wrapper (which would keep re-applying the first handler's
    # transport, since it overwrites `kwargs["transport"]` unconditionally).
    pristine = httpx.Client

    def _install(handler):
        def _client(*args, **kwargs):
            kwargs["transport"] = _transport(handler)
            return pristine(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", _client)

    return _install


def test_embed_returns_vectors_in_input_order_not_arrival_order(client_factory):
    """/v1/embeddings does not promise arrival order, only the original
    `index` — measured against the real service during the CPU/GPU bench
    (experiments/specialises-cpu-vs-gpu). A naive `[d["embedding"] for d
    in data]` would silently mismatch text to vector under any reordering."""
    client_factory(_ok_embeddings({1: [0.2, 0.2], 0: [0.1, 0.1]}))

    vectors = EmbeddingClient("http://127.0.0.1:8095").embed(["premier", "second"])

    assert vectors == [[0.1, 0.1], [0.2, 0.2]]


def test_embed_of_empty_input_makes_no_request(client_factory):
    calls = []
    client_factory(lambda request: calls.append(1) or httpx.Response(200, json={"data": []}))

    assert EmbeddingClient("http://127.0.0.1:8095").embed([]) == []
    assert calls == []


def test_unreachable_service_raises_a_named_error_not_a_silent_fallback(client_factory):
    """The bug this module fixes was a 500 nobody explained. The fix must
    not trade it for the opposite mistake — a caller that swallows the
    failure and hands back an empty or fabricated vector, the "false
    success" half of CLAUDE.md's rule."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client_factory(handler)

    with pytest.raises(EmbeddingServiceError):
        EmbeddingClient("http://127.0.0.1:8095").embed(["texte"])


def test_disponible_is_true_only_on_a_real_200(client_factory):
    client_factory(lambda request: httpx.Response(200))
    assert EmbeddingClient("http://127.0.0.1:8095").disponible() is True

    client_factory(lambda request: httpx.Response(503))
    assert EmbeddingClient("http://127.0.0.1:8095").disponible() is False

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client_factory(unreachable)
    assert EmbeddingClient("http://127.0.0.1:8095").disponible() is False


def test_llamacpp_embedding_function_satisfies_the_chromadb_protocol(client_factory):
    """EchoAgent hands this to DocumentStore/ChromaDB, which requires a
    real chromadb.EmbeddingFunction subclass — not just a __call__ — to
    get its default embed_query() (OllamaEmbeddingFunction's docstring
    names the same requirement)."""
    client_factory(_ok_embeddings({0: [0.1, 0.2, 0.3]}))
    fn = LlamaCppEmbeddingFunction("http://127.0.0.1:8095")

    # chromadb wraps a subclass's __call__ to validate/coerce its return
    # into its own array type, so a plain `== [[...]]` is not meaningful
    # here — compare element by element instead.
    resultat = fn(["un passage"])
    assert len(resultat) == 1
    assert list(resultat[0]) == [0.1, 0.2, 0.3]
    assert fn.name() == "hermes_llamacpp_embedding"
    rebuilt = LlamaCppEmbeddingFunction.build_from_config(fn.get_config())
    assert rebuilt.get_config() == fn.get_config()


def test_un_long_document_part_en_lots_bornes_pas_en_un_bloc(client_factory):
    """Incident du 2026-10-16 : les morceaux d'une note de 53 Ko partaient
    en une requête, qui dépassait le délai de 30 s sous la charge d'une
    campagne ; l'import Obsidian, arrêté au premier service « injoignable »,
    ne dépassait jamais cette note. Chaque requête porte désormais au plus
    un morceau plein, et les vecteurs reviennent dans l'ordre des textes."""
    from backend.embeddings.client import LOT_CARACTERES

    tailles = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        lot = json.loads(request.content)["input"]
        tailles.append(sum(len(t) for t in lot))
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": [float(len(t))]} for i, t in reversed(list(enumerate(lot)))]})

    client_factory(handler)
    textes = ["a" * 1000, "b" * 1500, "c" * 900, "d" * 5000, "e" * 10]
    vecteurs = EmbeddingClient("http://embed").embed(textes)
    assert vecteurs == [[1000.0], [1500.0], [900.0], [5000.0], [10.0]]
    assert len(tailles) == 4
    assert all(t <= LOT_CARACTERES for t in tailles if t != 5000)


def test_le_delai_d_une_requete_suit_la_taille_du_lot(client_factory):
    """Suite de l'incident du 2026-10-16 : découpé en lots, un morceau
    plein de 3 000 caractères dépassait encore les 30 s sous charge. Une
    recherche courte garde le délai de base ; un lot long reçoit plus."""
    delais = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        delais.append(request.extensions["timeout"]["read"])
        lot = json.loads(request.content)["input"]
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.0]} for i in range(len(lot))]})

    client_factory(handler)
    client = EmbeddingClient("http://embed", timeout=30.0)
    client.embed(["requête courte"])
    client.embed(["x" * 3000])
    assert delais[0] < 31
    assert delais[1] >= 30 + 3 * 15


def test_l_indexation_de_fond_cede_a_la_voix_mais_pas_une_recherche(monkeypatch):
    """Whisper passait de 0,4 à 1,8 s derrière 12 fils d'embedding : le fond attend, la requête d'un opérateur non."""
    import threading

    from backend.embeddings import client as module

    appels: list[str] = []

    class Reponse:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict:
            return {"data": [{"index": 0, "embedding": [1.0]}]}

    class Http:
        def __init__(self, **_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def post(self, _url, json, timeout):
            appels.append(json["input"][0])
            return Reponse()

    monkeypatch.setattr(module.httpx, "Client", Http)
    c = module.EmbeddingClient(base_url="http://x")

    def fond() -> None:
        with module.de_fond():
            c.embed(["de fond"])

    module.ceder_a_la_voix(True)
    try:
        f = threading.Thread(target=fond)
        f.start()
        c.embed(["recherche"])
        f.join(0.1)
        assert appels == ["recherche"] and f.is_alive()
    finally:
        module.ceder_a_la_voix(False)
    f.join(2)
    assert appels == ["recherche", "de fond"]
