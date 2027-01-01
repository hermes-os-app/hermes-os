"""`LlamaServerManager.last_load_time_s`/`.version` (2026-09-26 llama.cpp
chantier §10/§11): a real timed measurement of the actual `_start_locked`
health-check loop, not an estimate — Runtime Center reads this rather than
fabricating a load time. Exercises the real method, not a test-only
override, via a fake "llama-server" binary that only understands
`--version` and `--port` and ignores every other flag `_start_locked`
passes it, same trick `test_llamacpp_server_port_squatter.py` uses for its
own fake server.
"""
from __future__ import annotations

import socket
import stat
import sys
import time
from pathlib import Path

import pytest

from backend.runtime.llamacpp_catalog import LlamaCppProfile
from backend.runtime.llamacpp_server import LlamaServerManager

_FAKE_BINARY_SRC = f"""#!{sys.executable}
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

if "--version" in sys.argv:
    print("fake-llama-server version 0.0.0-test")
    sys.exit(0)

port = int(sys.argv[sys.argv.index("--port") + 1])

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{{}}")
    def log_message(self, *a):
        pass

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_binary(tmp_path: Path) -> Path:
    script = tmp_path / "fake-llama-server"
    script.write_text(_FAKE_BINARY_SRC, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


@pytest.fixture
def manager(fake_binary: Path) -> LlamaServerManager:
    port = _free_port()
    return LlamaServerManager(
        binary=str(fake_binary), host="127.0.0.1", port=port, startup_timeout=10.0,
    )


def _profile() -> LlamaCppProfile:
    return LlamaCppProfile(
        tag="fake-tag", model_path="/fake.gguf", ctk="f16", ctv="f16", context=4096,
    )


@pytest.mark.asyncio
async def test_load_time_is_none_before_any_load(manager: LlamaServerManager):
    assert manager.last_load_time_s is None


@pytest.mark.asyncio
async def test_a_real_load_records_a_positive_measured_duration(manager: LlamaServerManager):
    try:
        started = time.monotonic()
        await manager.ensure(_profile())
        wall_clock = time.monotonic() - started

        assert manager.last_load_time_s is not None
        assert 0 < manager.last_load_time_s <= wall_clock + 0.5
    finally:
        await manager.stop()


@pytest.mark.asyncio
async def test_version_calls_the_real_binary_and_is_cached(manager: LlamaServerManager):
    first = manager.version
    assert first == "fake-llama-server version 0.0.0-test"
    # Cached: a second read must not spawn the binary again — same
    # instance attribute, not re-invoked.
    assert manager.version is first


def test_version_is_none_for_an_unusable_binary():
    manager = LlamaServerManager(binary="/no/such/binary-anywhere", port=_free_port())
    assert manager.version is None


# 2026-09-28 : le llama-server système, compilé sans
# GGML_CUDA_FA_ALL_QUANTS, servait l'IQ3_S en q4_0/f16 avec l'attention sur
# le CPU — 4,9 tok/s au lieu de 23,5, sans une ligne d'erreur. Le lancement
# le dit tant que la table de symboles n'a pas prouvé le contraire.
@pytest.mark.asyncio
async def test_a_mixed_kv_pair_is_announced_at_launch(manager: LlamaServerManager, caplog):
    import dataclasses
    import logging

    mixte = dataclasses.replace(_profile(), ctk="q4_0", ctv="f16")
    try:
        with caplog.at_level(logging.WARNING, logger="backend.runtime.llamacpp_server"):
            await manager.ensure(mixte)
    finally:
        await manager.stop()
    assert any("GGML_CUDA_FA_ALL_QUANTS" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_a_symmetric_kv_pair_launches_silently(manager: LlamaServerManager, caplog):
    import logging

    try:
        with caplog.at_level(logging.WARNING, logger="backend.runtime.llamacpp_server"):
            await manager.ensure(_profile())
    finally:
        await manager.stop()
    assert not any("GGML_CUDA_FA_ALL_QUANTS" in r.getMessage() for r in caplog.records)


# Le même jour, l'avertissement s'est révélé inconditionnel : il criait aussi
# sur le binaire recompilé, qui sert la paire mixte sur le GPU. Un avertissement
# qui sonne toujours apprend à l'ignorer.
@pytest.mark.asyncio
async def test_a_mixed_kv_pair_is_silent_on_a_binary_with_the_kernels(
        fake_binary: Path, caplog):
    import dataclasses
    import logging

    from backend.runtime.llamacpp_binary import _MARQUEUR_FA, _MARQUEUR_MIXTE

    (fake_binary.parent / "libggml-hip.so").write_bytes(
        b"\0" + _MARQUEUR_FA + b"\0" + _MARQUEUR_MIXTE + b"\0")
    manager = LlamaServerManager(binary=str(fake_binary), port=_free_port(),
                                 startup_timeout=10.0)
    mixte = dataclasses.replace(_profile(), ctk="q4_0", ctv="f16")
    try:
        with caplog.at_level(logging.WARNING, logger="backend.runtime.llamacpp_server"):
            await manager.ensure(mixte)
    finally:
        await manager.stop()
    assert not any("GGML_CUDA_FA_ALL_QUANTS" in r.getMessage() for r in caplog.records)
