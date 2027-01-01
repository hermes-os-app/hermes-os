from __future__ import annotations

from pathlib import Path

import pytest

from backend.runtime.resources.vram_physique import occupation_physique_linux, vram_total_linux
from backend.runtime.resources.gpu_monitor import GPUMonitor


def _fake_sysfs(tmp_path: Path, used: int = 4_000, total: int = 16_000) -> Path:
    device = tmp_path / "sys" / "class" / "drm" / "card0" / "device"
    device.mkdir(parents=True)
    (device / "mem_info_vram_used").write_text(str(used), encoding="utf-8")
    (device / "mem_info_vram_total").write_text(str(total), encoding="utf-8")
    return tmp_path / "sys" / "class" / "drm"


def test_linux_probe_reads_amdgpu_sysfs(tmp_path: Path) -> None:
    root = _fake_sysfs(tmp_path, used=5_000, total=16_000)

    assert occupation_physique_linux(sysfs_root=root) == 5_000
    assert vram_total_linux(sysfs_root=root) == 16_000


def test_linux_probe_returns_none_when_metrics_missing(tmp_path: Path) -> None:
    root = tmp_path / "sys" / "class" / "drm"
    root.mkdir(parents=True)

    assert occupation_physique_linux(sysfs_root=root) is None
    assert vram_total_linux(sysfs_root=root) is None


def test_linux_monitor_uses_physical_probe_when_rocm_is_unavailable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fake_sysfs(tmp_path, used=8_000, total=16_000)
    monitor = GPUMonitor()

    monkeypatch.setattr("backend.runtime.resources.gpu_monitor.os.name", "posix")
    monkeypatch.setattr("backend.runtime.resources.vram_physique.occupation_physique_octets", lambda: 8_000)
    monkeypatch.setattr("backend.runtime.resources.vram_physique.vram_total_linux", lambda: 16_000)
    monkeypatch.setattr(monitor, "_try_rocm_smi", lambda: None)
    monkeypatch.setattr(monitor, "_try_nvidia_smi", lambda: None)
    monkeypatch.setattr(monitor, "_avec_temperature", lambda info: info)

    result = monitor._poll_now()

    assert result.available is True
    assert result.occupation_mesuree is True
    assert result.vram_total_bytes == 16_000
    assert result.vram_used_bytes == 8_000
    assert result.vram_free_bytes == 8_000
