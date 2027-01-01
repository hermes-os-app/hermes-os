"""LocalInferenceClient: llama.cpp primary, Ollama fallback per model.

Names the contract `backend/connectors/inference_client.py` promises:
a tag in the llama.cpp catalog goes to llama.cpp; anything else, or a
llama.cpp failure with `ollama_fallback` allowed, goes to Ollama; a
failure that already delivered a chunk to the caller never falls back
(that would risk a duplicated answer, the same rule OllamaClient and
LlamaCppClient apply to a mid-stream drop); and when neither backend can
serve the request, the *primary* (llama.cpp) error surfaces, not a second
one that hides what actually happened.
"""
from __future__ import annotations

from typing import Any

import pytest

from backend.connectors.inference_client import LocalInferenceClient
from backend.connectors.llamacpp_client import LlamaCppUnavailableError
from backend.connectors.ollama_client import OllamaUnavailableError, StreamChunk
from backend.core.config import Settings
from backend.ral.capabilities import ChatResponse

_CATALOGUED_TAG = "gpt-oss-20b-128k"
_UNCATALOGUED_TAG = "qwen3-embedding:0.6b"


class _FakeLlamaCpp:
    def __init__(self, *, fail_at: str | None = None,
                 exc: Exception | None = None) -> None:
        self.fail_at = fail_at
        self.exc = exc or LlamaCppUnavailableError("llama-server unreachable")
        self.calls: list[str] = []

    async def chat(self, messages: list[dict[str, Any]], *, model: str | None = None) -> ChatResponse:
        self.calls.append(model or "")
        if self.fail_at == "start":
            raise self.exc
        return ChatResponse(content="from-llamacpp", metadata={"provider": "llamacpp"})

    async def chat_events(self, model, messages, **kwargs):
        self.calls.append(model)
        if self.fail_at == "start":
            raise self.exc
        yield StreamChunk("content", "chunk1")
        if self.fail_at == "after_first":
            raise self.exc
        yield StreamChunk("content", "chunk2")


class _FakeOllama:
    def __init__(self, *, fail: Exception | None = None) -> None:
        self.fail = fail
        self.calls: list[str] = []

    async def chat(self, messages: list[dict[str, Any]], *, model: str | None = None) -> ChatResponse:
        self.calls.append(model or "")
        if self.fail:
            raise self.fail
        return ChatResponse(content="from-ollama", metadata={"provider": "ollama"})

    async def chat_events(self, model, messages, **kwargs):
        self.calls.append(model)
        if self.fail:
            raise self.fail
        yield StreamChunk("content", "ollama-chunk")

    async def list_running_models(self):
        return []

    async def list_local_models(self):
        return []

    async def unload_model(self, model: str) -> None:
        pass

    async def aclose(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _catalog(monkeypatch):
    monkeypatch.setattr(
        "backend.runtime.llamacpp_catalog.list_catalog_tags",
        lambda: [_CATALOGUED_TAG],
    )


def _settings(*, ollama_fallback: bool = True) -> Settings:
    return Settings(ollama_api_url="http://127.0.0.1:11434", ollama_fallback=ollama_fallback)


def _client(*, llamacpp=None, ollama=None, ollama_fallback: bool = True) -> LocalInferenceClient:
    return LocalInferenceClient(
        _settings(ollama_fallback=ollama_fallback), timeout=5.0,
        llamacpp_client=llamacpp, ollama_client=ollama,
    )


async def test_catalogued_tag_routes_to_llamacpp():
    llamacpp = _FakeLlamaCpp()
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    response = await client.chat([{"role": "user", "content": "hi"}], model=_CATALOGUED_TAG)

    assert response.content == "from-llamacpp"
    assert llamacpp.calls == [_CATALOGUED_TAG]
    assert ollama.calls == []


async def test_uncatalogued_tag_routes_to_ollama():
    llamacpp = _FakeLlamaCpp()
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    response = await client.chat([{"role": "user", "content": "hi"}], model=_UNCATALOGUED_TAG)

    assert response.content == "from-ollama"
    assert llamacpp.calls == []
    assert ollama.calls == [_UNCATALOGUED_TAG]


async def test_chat_falls_back_to_ollama_on_llamacpp_failure():
    llamacpp = _FakeLlamaCpp(fail_at="start")
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    response = await client.chat([{"role": "user", "content": "hi"}], model=_CATALOGUED_TAG)

    assert response.content == "from-ollama"
    assert ollama.calls == [_CATALOGUED_TAG]


async def test_chat_does_not_fall_back_when_disabled():
    llamacpp = _FakeLlamaCpp(fail_at="start")
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama, ollama_fallback=False)

    with pytest.raises(LlamaCppUnavailableError):
        await client.chat([{"role": "user", "content": "hi"}], model=_CATALOGUED_TAG)

    assert ollama.calls == []


async def test_chat_surfaces_the_primary_error_when_both_backends_fail():
    llamacpp_exc = LlamaCppUnavailableError("llama-server down")
    llamacpp = _FakeLlamaCpp(fail_at="start", exc=llamacpp_exc)
    ollama = _FakeOllama(fail=OllamaUnavailableError("ollama also down"))
    client = _client(llamacpp=llamacpp, ollama=ollama)

    with pytest.raises(LlamaCppUnavailableError) as excinfo:
        await client.chat([{"role": "user", "content": "hi"}], model=_CATALOGUED_TAG)

    assert excinfo.value is llamacpp_exc


async def test_streaming_falls_back_before_any_chunk_reaches_the_caller():
    llamacpp = _FakeLlamaCpp(fail_at="start")
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    chunks = [c async for c in client.chat_events(_CATALOGUED_TAG, [{"role": "user", "content": "hi"}])]

    assert [c.text for c in chunks] == ["ollama-chunk"]


async def test_streaming_never_falls_back_after_the_first_chunk():
    """A mid-stream failure must propagate as-is: a caller that already
    received chunk1 cannot be silently handed a second, unrelated answer
    from Ollama on top of it."""
    llamacpp = _FakeLlamaCpp(fail_at="after_first")
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    received: list[str] = []
    with pytest.raises(LlamaCppUnavailableError):
        async for chunk in client.chat_events(_CATALOGUED_TAG, [{"role": "user", "content": "hi"}]):
            received.append(chunk.text)

    assert received == ["chunk1"]
    assert ollama.calls == []


async def test_streaming_success_never_touches_ollama():
    llamacpp = _FakeLlamaCpp()
    ollama = _FakeOllama()
    client = _client(llamacpp=llamacpp, ollama=ollama)

    chunks = [c async for c in client.chat_events(_CATALOGUED_TAG, [{"role": "user", "content": "hi"}])]

    assert [c.text for c in chunks] == ["chunk1", "chunk2"]
    assert ollama.calls == []


async def test_chat_stream_filters_to_content_only():
    llamacpp = _FakeLlamaCpp()
    client = _client(llamacpp=llamacpp, ollama=_FakeOllama())

    tokens = [t async for t in client.chat_stream(_CATALOGUED_TAG, [{"role": "user", "content": "hi"}])]

    assert tokens == ["chunk1", "chunk2"]


async def test_unload_model_routes_by_catalog():
    llamacpp_calls: list[str] = []
    ollama_calls: list[str] = []

    class _Unloader:
        def __init__(self, calls: list[str]) -> None:
            self._calls = calls

        async def unload_model(self, model: str) -> None:
            self._calls.append(model)

    client = LocalInferenceClient(
        _settings(), timeout=5.0,
        llamacpp_client=_Unloader(llamacpp_calls), ollama_client=_Unloader(ollama_calls),
    )

    await client.unload_model(_CATALOGUED_TAG)
    await client.unload_model(_UNCATALOGUED_TAG)

    assert llamacpp_calls == [_CATALOGUED_TAG]
    assert ollama_calls == [_UNCATALOGUED_TAG]


# ── Observation bornée (2026-09-27) ─────────────────────────────────────
# Mesuré : Ollama absent, `list_running_models` coûtait 1,5 s par appel
# (nouvelles tentatives avec attente croissante) ; le chat en fait deux
# avant son premier jeton — ~3 s mortes par tour.


class _LlamaObservable(_FakeLlamaCpp):
    async def list_running_models(self):
        return [{"name": "resident"}]

    async def list_local_models(self):
        return [{"name": "local"}]


class _OllamaAbsent(_FakeOllama):
    def __init__(self, *, delai: float = 0.0) -> None:
        super().__init__()
        self.delai = delai
        self.lectures = 0

    async def list_running_models(self):
        import asyncio

        self.lectures += 1
        await asyncio.sleep(self.delai)
        raise OllamaUnavailableError("refused")


async def test_an_absent_ollama_does_not_cost_its_retries_on_observation():
    import time

    ollama = _OllamaAbsent(delai=1.5)  # the measured retry cost
    client = _client(llamacpp=_LlamaObservable(), ollama=ollama)
    debut = time.perf_counter()
    assert await client.list_running_models() == [{"name": "resident"}]
    assert time.perf_counter() - debut < 1.0


async def test_an_observed_absence_is_remembered_not_relearned_each_turn():
    ollama = _OllamaAbsent()
    client = _client(llamacpp=_LlamaObservable(), ollama=ollama)
    await client.list_running_models()
    await client.list_running_models()
    await client.list_running_models()
    assert ollama.lectures == 1


async def test_absence_expires_so_a_later_ollama_is_seen_again(monkeypatch):
    ollama = _OllamaAbsent()
    client = _client(llamacpp=_LlamaObservable(), ollama=ollama)
    await client.list_running_models()
    client._ollama_absent_jusqu_a = 0.0  # TTL elapsed
    await client.list_running_models()
    assert ollama.lectures == 2


async def test_a_present_ollama_is_still_observed():
    class _OllamaPresent(_FakeOllama):
        async def list_running_models(self):
            return [{"name": "ollama-model"}]

    client = _client(llamacpp=_LlamaObservable(), ollama=_OllamaPresent())
    assert await client.list_running_models() == [{"name": "resident"}, {"name": "ollama-model"}]


@pytest.mark.asyncio
async def test_l_absence_d_ollama_vaut_pour_tout_le_processus(monkeypatch):
    """Constat gardé par instance : `/runtime/resources/loaded-models` en construit une par lecture et repayait
    0,5 s à chaque fois (515 ms mesurés le 2026-12-23, cinq écrans la relisent)."""
    from types import SimpleNamespace

    from backend.connectors import inference_client as ic

    monkeypatch.setattr(ic, "_ABSENCES_OLLAMA", {})
    essais = []

    class Absent:
        async def list_running_models(self):
            essais.append(1)
            raise ConnectionError("refusé")

    monkeypatch.setattr(ic.LocalInferenceClient, "_ollama_client", lambda self: Absent())
    reglages = SimpleNamespace(ollama_api_url="http://127.0.0.1:11434", ollama_fallback=True)
    for _ in range(3):
        client = ic.LocalInferenceClient(reglages, timeout=1.0, llamacpp_client=object())
        assert await client._observer_ollama("list_running_models") == []
    assert len(essais) == 1


@pytest.mark.asyncio
async def test_la_forme_imposee_atteint_llama_cpp():
    """La relecture de nuit passait `schema` à un client qui ne le connaissait pas : `TypeError` au premier appel, « 0 lue » chaque nuit
    du 27 au 30 décembre. Ses tests lui donnaient un faux client qui acceptait tout."""
    from types import SimpleNamespace

    from backend.connectors.llamacpp_client import LlamaCppClient

    vus = []

    class Llama(LlamaCppClient):
        def __init__(self):
            pass

        async def chat_events(self, model, messages, **kw):
            vus.append(kw)
            yield SimpleNamespace(kind="content", text="{}", data=None)

    client = _client(llamacpp=Llama(), ollama=_FakeOllama())
    client._catalogued = lambda model: True
    await client.chat([{"role": "user", "content": "x"}], model="m", schema={"type": "object"})
    await client.chat([{"role": "user", "content": "x"}], model="m")
    assert vus[0]["schema"] == {"type": "object"} and "schema" not in vus[1]
