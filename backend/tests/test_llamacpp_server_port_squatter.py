"""`LlamaServerManager` must never silently keep talking to a stale process.

Regression for a real, live-observed bug (2026-09-24, HOS benchmark suite
calibration): restarting the backend while llama-server was running
orphaned it (`start_new_session=True` detaches the child into its own
session, so it outlives a killed parent). The next `ensure()` call spawned
a *new* llama-server that failed to bind the already-occupied port and
crashed near-instantly, but `_start_locked`'s health-check loop only ever
checked "does something answer /health", so it kept hitting the surviving
orphan and concluded the newly requested profile had loaded. Telemetry
from a full 10-profile calibration campaign confirmed it: `vram_peak_mb`
sat at ~3.86-3.91 GB across profiles ranging from a 2.6B to a 27B model —
every run after the first had silently been served by the same stuck
2.6B process, under a completely different model's name, with no error
anywhere in the reported "success" run.
"""
from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from backend.runtime.llamacpp_catalog import LlamaCppProfile
from backend.runtime.llamacpp_server import LlamaServerManager

_FAKE_SERVER_SRC = """
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = int(sys.argv[sys.argv.index("--port") + 1])

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")
    def log_message(self, *a):
        pass

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def fake_server_script(tmp_path: Path) -> Path:
    script = tmp_path / "fake_server.py"
    script.write_text(_FAKE_SERVER_SRC, encoding="utf-8")
    return script


@pytest.fixture
def manager(fake_server_script: Path) -> LlamaServerManager:
    port = _free_port()
    return LlamaServerManager(binary=sys.executable, host="127.0.0.1", port=port, startup_timeout=10.0)


def _profile(binary_script: Path) -> LlamaCppProfile:
    return LlamaCppProfile(
        tag="fake-tag", model_path=str(binary_script), ctk="f16", ctv="f16", context=4096,
    )


class _RealFakeArgvManager(LlamaServerManager):
    """`_start_locked` always puts `self._binary` first in argv; to run our
    fake server script under `sys.executable` we need `[python, script,
    ...same flags...]`, so this subclass just prepends the script path."""

    def __init__(self, *, script: Path, **kwargs):
        super().__init__(**kwargs)
        self._script = script

    async def _start_locked(self, profile):
        await self._kill_foreign_squatter()
        argv = [
            self._binary, str(self._script),
            "-m", profile.model_path, "-ngl", "999", "-dev", "ROCm0", "-sm", "none",
            "-fa", "on", "-ctk", profile.ctk, "-ctv", profile.ctv, "-c", str(profile.context),
            "--host", self._host, "--port", str(self._port),
        ]
        import logging
        logging.getLogger(__name__).info("starting fake server: %s", argv)
        log_fh = self.log_path.open("w", encoding="utf-8")
        self._process = subprocess.Popen(argv, stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)
        self._profile = None

        import asyncio
        import httpx

        deadline = time.monotonic() + self._startup_timeout
        async with httpx.AsyncClient(timeout=3.0) as client:
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    from backend.runtime.llamacpp_server import LlamaServerStartError
                    raise LlamaServerStartError(f"fake server exited: {self._tail()}")
                try:
                    response = await client.get(f"{self.base_url}/health")
                    if response.status_code == 200:
                        self._profile = profile
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.2)
        raise TimeoutError("fake server never answered /health")


@pytest.fixture
def fake_manager(fake_server_script: Path) -> _RealFakeArgvManager:
    port = _free_port()
    return _RealFakeArgvManager(
        script=fake_server_script, binary=sys.executable,
        host="127.0.0.1", port=port, startup_timeout=10.0,
    )


@pytest.mark.asyncio
async def test_kill_foreign_squatter_frees_a_port_it_does_not_own(manager: LlamaServerManager):
    squatter = subprocess.Popen(
        [sys.executable, "-c", (
            f"import socket,time;"
            f"s=socket.socket();s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1);"
            f"s.bind(('127.0.0.1',{manager._port}));s.listen(1);time.sleep(30)"
        )],
    )
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and manager._pid_on_port() != squatter.pid:
            time.sleep(0.1)
        assert manager._pid_on_port() == squatter.pid, "squatter never bound the port"

        await manager._kill_foreign_squatter()

        assert manager._pid_on_port() is None
    finally:
        if squatter.poll() is None:
            squatter.kill()
            squatter.wait()


@pytest.mark.asyncio
async def test_ensure_kills_a_stale_orphan_before_believing_the_new_profile_loaded(
    fake_manager: _RealFakeArgvManager, fake_server_script: Path,
):
    """The exact bug: a process this manager does not track (self._process
    is None) is already answering on the port when ensure() is called. The
    fix must kill it, not treat its 200 as proof the requested profile is
    now being served.
    """
    orphan = subprocess.Popen(
        [sys.executable, str(fake_server_script), "--port", str(fake_manager._port)],
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and fake_manager._pid_on_port() != orphan.pid:
            time.sleep(0.1)
        assert fake_manager._pid_on_port() == orphan.pid, "orphan never bound the port"

        reloaded = await fake_manager.ensure(_profile(fake_server_script))

        assert reloaded is True
        assert fake_manager.current_profile is not None
        assert fake_manager._process is not None
        assert fake_manager._process.pid != orphan.pid
        assert fake_manager._pid_on_port() == fake_manager._process.pid
        assert orphan.poll() is not None, "the orphan must be dead, not just superseded"
    finally:
        await fake_manager.stop()
        if orphan.poll() is None:
            orphan.kill()
            orphan.wait()
