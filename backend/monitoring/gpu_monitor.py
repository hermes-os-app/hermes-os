"""Hardware monitoring (cahier des charges §21): GPU VRAM/temperature/
load, loaded models via Ollama's own `/api/ps` (reused through
AgentRegistry's shared OllamaClient rather than opening a second
connection to the same server), CPU/RAM/swap, disk via stdlib.

Non-agent infrastructure, like MessageBus/WorkflowEngine/ProjectStore: no
LLM call is involved, so this isn't declared in config/agents.yaml —
reached via get_gpu_monitor() instead.

Two platform backends, picked via `platform.system()` (injectable as
`platform_name` for tests):

- **Linux**: `rocm-smi` for GPU, `/proc/meminfo` for RAM/swap,
  `os.getloadavg()` for CPU. Built and tested first, against the
  Ubuntu+ROCm target the cahier des charges assumes.
- **Windows**: confirmed necessary against real hardware — the actual
  target machine turned out to run Ollama natively on Windows, not
  Ubuntu+ROCm. No `rocm-smi` equivalent ships with Windows, so GPU VRAM
  comes from the registry (`HardwareInformation.qwMemorySize`, the
  usual trick since `Win32_VideoController.AdapterRAM` is capped at
  32-bit and misreports anything over ~4GB) and GPU load/dedicated
  memory from Windows' own cross-vendor `GPU Engine`/`GPU Adapter
  Memory` performance counters (built into Windows since 10 1809+, no
  vendor tool required), read straight from `pdh.dll` since 2027-01-01
  (`compteurs_windows.py`); PowerShell is only the fallback. GPU **temperature** has no equivalent here: stock
  Windows exposes no cross-vendor thermal counter without a vendor
  tool (HWiNFO, AIDA64, ...) this project doesn't require installing,
  so `GpuStats.temp_c` is `None` on Windows rather than a misleading
  0.0 — alerts on it are simply skipped, never fabricated.

Every OS command is invoked through an injectable command runner rather
than shelling out directly, so tests can fake either platform's tools
without them actually being present. This sandbox has neither an AMD
GPU nor Windows (see README's "Important" note) — GpuMonitor.snapshot()
degrades gracefully to gpu=None whenever a command is missing or fails,
the same honesty this project has applied to every module built without
the real target hardware available. The Windows path in particular is
built from documented Windows APIs, not exercised end-to-end here —
verify it against a real machine before relying on its exact numbers.
"""
from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from functools import lru_cache
from typing import Protocol

from backend.connectors.ollama_client import OllamaClientProtocol
from backend.core.agent_registry import get_agent_registry
from backend.core.config import Settings, get_settings
from backend.runtime.resources import compteurs_windows, materiel, vram_physique


class CommandRunner(Protocol):
    def __call__(self, args: list[str]) -> str | None: ...


def _run_command(args: list[str]) -> str | None:
    """Runs a command, returns stdout on success, None if the binary is
    missing or it fails — both just mean "no GPU telemetry available"."""
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


@dataclass
class GpuStats:
    vram_used_gb: float
    vram_total_gb: float
    # None on Windows: no cross-vendor thermal reading is available
    # without a vendor tool this project doesn't require (see module
    # docstring) — never fabricated as 0.0, which would misleadingly
    # read as "GPU is cold" rather than "not measured".
    temp_c: float | None
    load_pct: float


@dataclass
class SystemSnapshot:
    gpu: GpuStats | None
    loaded_models: list[dict]
    cpu_load_pct: float
    ram_used_gb: float
    ram_total_gb: float
    swap_used_gb: float
    swap_total_gb: float
    disk_free_gb: float
    disk_total_gb: float
    alerts: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "gpu": None
            if self.gpu is None
            else {
                "vram_used_gb": self.gpu.vram_used_gb,
                "vram_total_gb": self.gpu.vram_total_gb,
                "vram_used_pct": (
                    round(100 * self.gpu.vram_used_gb / self.gpu.vram_total_gb, 1)
                    if self.gpu.vram_total_gb
                    else 0.0
                ),
                "temp_c": self.gpu.temp_c,
                "load_pct": self.gpu.load_pct,
            },
            "loaded_models": self.loaded_models,
            "cpu_load_pct": self.cpu_load_pct,
            "ram_used_gb": self.ram_used_gb,
            "ram_total_gb": self.ram_total_gb,
            "swap_used_gb": self.swap_used_gb,
            "swap_total_gb": self.swap_total_gb,
            "disk_free_gb": self.disk_free_gb,
            "disk_total_gb": self.disk_total_gb,
            "alerts": self.alerts,
        }


class GpuMonitor:
    def __init__(
        self,
        ollama_client: OllamaClientProtocol,
        settings: Settings,
        *,
        run_command: CommandRunner = _run_command,
        disk_path: str = ".",
        platform_name: str = platform.system(),
    ) -> None:
        self._ollama = ollama_client
        self._settings = settings
        self._run_command = run_command
        self._disk_path = disk_path
        self._platform_name = platform_name
        self._lent: SystemSnapshot | None = None
        self._lent_a = 0.0

    async def snapshot_rapide(self) -> SystemSnapshot:
        """Le relevé du canal `system.metrics`, rafraîchi toutes les 0,5 s (demande du 2026-10-28).

        `snapshot` coûte ~155 ms (Ollama, `rocm-smi`, disque) : à cette cadence il saturerait un cœur. Ce qui
        bouge vite (VRAM, température, charge de la carte, RAM, CPU) est relu à chaque appel dans sysfs et
        /proc ; ce qui bouge peu (modèles chargés, disque, alertes) garde un relevé complet de moins de 2 s.
        Windows suit le même chemin depuis le 2027-01-01 : il refaisait le relevé complet à chaque fois, quatre PowerShell
        de 3 à 4 s, et les barres n'avançaient que toutes les dix secondes."""
        maintenant = time.monotonic()
        lent = getattr(self, "_lent", None)
        if lent is None or maintenant - self._lent_a > 2.0:
            lent = await self.snapshot()
            self._lent, self._lent_a = lent, time.monotonic()
            return lent
        gpu = await asyncio.to_thread(self._lire_gpu_rapide)
        if gpu is None:
            return lent
        ram_u, ram_t, swap_u, swap_t = await asyncio.to_thread(self._read_memory)
        cpu = await asyncio.to_thread(self._read_cpu_load)
        return replace(lent, gpu=gpu, cpu_load_pct=cpu, ram_used_gb=ram_u, ram_total_gb=ram_t,
                       swap_used_gb=swap_u, swap_total_gb=swap_t)

    def _lire_gpu_rapide(self) -> GpuStats | None:
        from backend.runtime.resources import temperature_gpu, vram_physique

        if self._platform_name == "Windows":
            return self._lire_gpu_windows_direct()
        total = vram_physique.vram_total_linux()
        used = vram_physique.occupation_physique_linux()
        if total is None or used is None or total <= 0:
            return None
        releve = temperature_gpu.temperatures()
        charge = 0.0
        for f in sorted(Path("/sys/class/drm").glob("card[0-9]/device/gpu_busy_percent")):
            try:
                charge = float(f.read_text(encoding="utf-8").strip())
                break
            except (OSError, ValueError):
                continue
        used = min(used, total)
        nvidia = self._carte_nvidia()
        if nvidia is not None:
            return self._stats_nvidia(nvidia, used, total)
        return GpuStats(vram_used_gb=round(used / 1e9, 2), vram_total_gb=round(total / 1e9, 2),
                        temp_c=releve.edge if releve else None, load_pct=charge)

    @staticmethod
    def _carte_nvidia() -> materiel.Carte | None:
        """La carte de service si c'est une NVIDIA : `gpu_busy_percent` et hwmon n'existent que chez amdgpu, et sans
        cette lecture le cockpit affichait une charge de 0 % sur une RTX au travail."""
        cartes = materiel.cartes_de_service(materiel.cartes_linux())
        return cartes[0] if cartes and cartes[0].constructeur == materiel.NVIDIA else None

    @staticmethod
    def _stats_nvidia(carte: materiel.Carte, used: int, total: int) -> GpuStats:
        return GpuStats(vram_used_gb=round(used / 1e9, 2), vram_total_gb=round(total / 1e9, 2),
                        temp_c=carte.temperature, load_pct=carte.utilisation or 0.0)

    async def snapshot(self) -> SystemSnapshot:
        gpu = await asyncio.to_thread(self._read_gpu)
        loaded_models, ollama_alert = await self._read_loaded_models()
        cpu_load_pct = await asyncio.to_thread(self._read_cpu_load)
        ram_used_gb, ram_total_gb, swap_used_gb, swap_total_gb = await asyncio.to_thread(
            self._read_memory)
        disk = shutil.disk_usage(self._disk_path)

        alerts = self._build_gpu_alerts(gpu)
        if ollama_alert:
            alerts.append(ollama_alert)

        return SystemSnapshot(
            gpu=gpu,
            loaded_models=loaded_models,
            cpu_load_pct=cpu_load_pct,
            ram_used_gb=ram_used_gb,
            ram_total_gb=ram_total_gb,
            swap_used_gb=swap_used_gb,
            swap_total_gb=swap_total_gb,
            disk_free_gb=round(disk.free / 1e9, 2),
            disk_total_gb=round(disk.total / 1e9, 2),
            alerts=alerts,
        )

    async def _read_loaded_models(self) -> tuple[list[dict], str | None]:
        try:
            return await self._ollama.list_running_models(), None
        except Exception:
            return [], "Ollama is unreachable — loaded-model info unavailable."

    def _read_gpu(self) -> GpuStats | None:
        if self._platform_name == "Windows":
            return self._read_gpu_windows()
        info = self._read_gpu_linux()
        if info is not None:
            return info
        return self._read_gpu_linux_sysfs()

    def _read_gpu_linux(self) -> GpuStats | None:
        output = self._run_command(
            ["rocm-smi", "--showtemp", "--showuse", "--showmeminfo", "vram", "--json"]
        )
        if output is None:
            return None
        try:
            data = json.loads(output)
        except json.JSONDecodeError:
            return None
        card = next(iter(data.values()), None)
        if not card:
            return None
        try:
            vram_used_gb = float(card["VRAM Total Used Memory (B)"]) / 1e9
        except (KeyError, TypeError, ValueError):
            return None
        try:
            vram_total_gb = float(card["VRAM Total Memory (B)"]) / 1e9
        except (KeyError, TypeError, ValueError):
            vram_total_gb = self._settings.gpu_vram_total_gb
        temp_c = self._first_float(
            card, ["Temperature (Sensor edge) (C)", "Temperature (Sensor junction) (C)"], default=0.0
        )
        load_pct = self._first_float(card, ["GPU use (%)"], default=0.0)
        return GpuStats(
            vram_used_gb=round(vram_used_gb, 2),
            vram_total_gb=round(vram_total_gb, 2),
            temp_c=temp_c,
            load_pct=load_pct,
        )

    def _read_gpu_linux_sysfs(self) -> GpuStats | None:
        """Fallback Linux VRAM telemetry: DRM sysfs (AMD) or the NVIDIA driver."""
        from backend.runtime.resources import vram_physique

        total = vram_physique.vram_total_linux()
        used = vram_physique.occupation_physique_linux()

        if total is None or used is None or total <= 0:
            return None

        used = min(used, total)
        nvidia = self._carte_nvidia()
        if nvidia is not None:
            return self._stats_nvidia(nvidia, used, total)

        return GpuStats(
            vram_used_gb=round(used / 1e9, 2),
            vram_total_gb=round(total / 1e9, 2),
            temp_c=None,
            load_pct=0.0,
        )

    def _lire_gpu_windows_direct(self) -> GpuStats | None:
        """Le pilote NVIDIA, sinon les compteurs de Windows, sans lancer PowerShell. `None` : rien ne répond ainsi."""
        if self._run_command is not _run_command:
            return None
        # Le pilote NVIDIA dit tout en quelques millisecondes, température comprise ; les PowerShell en coûtent cinq mille, et
        # l'écran relit ces jauges en continu (18 processus en 20 s, mesuré le 2026-12-28).
        cartes = [c for c in materiel.cartes_nvidia() if c.vram_totale and c.vram_occupee is not None]
        if cartes:
            carte = max(cartes, key=lambda c: c.vram_totale or 0)
            return self._stats_nvidia(carte, carte.vram_occupee or 0, carte.vram_totale or 0)
        releve, total = compteurs_windows.relever(), compteurs_windows.vram_totale()
        if releve is None or not total:
            return None
        return GpuStats(vram_used_gb=round(min(releve.vram_occupee, total) / 1e9, 2), vram_total_gb=round(total / 1e9, 2),
                        temp_c=None, load_pct=round(releve.charge_pct or 0.0, 1))

    def _read_gpu_windows(self) -> GpuStats | None:
        direct = self._lire_gpu_windows_direct()
        if direct is not None:
            return direct
        total_output = self._run_command(
            [
                "powershell", "-NoProfile", "-Command",
                "0..9 | ForEach-Object { "
                "$p = \"HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
                "{4d36e968-e325-11ce-bfc1-08002be10318}\\000$_\"; "
                "if (Test-Path $p) { try { "
                "(Get-ItemProperty -Path $p -Name 'HardwareInformation.qwMemorySize' "
                "-ErrorAction Stop).'HardwareInformation.qwMemorySize' } catch {} } }",
            ]
        )
        if total_output is None:
            return None
        sizes = [self._parse_float(line) for line in total_output.splitlines()]
        sizes = [s for s in sizes if s is not None and s > 0]
        if not sizes:
            return None
        vram_total_gb = max(sizes) / 1e9

        occupation = vram_physique.occupation_physique_octets(
            executer=lambda requete: self._run_command(
                ["powershell", "-NoProfile", "-Command", requete]),
            platform_name=self._platform_name,
        )
        vram_used_gb = (occupation / 1e9) if occupation is not None else 0.0

        load_output = self._run_command(
            [
                "powershell", "-NoProfile", "-Command",
                "(Get-Counter '\\GPU Engine(*engtype_3D)\\Utilization Percentage' -ErrorAction Stop)"
                ".CounterSamples | Measure-Object -Property CookedValue -Sum "
                "| Select-Object -ExpandProperty Sum",
            ]
        )
        load_pct = min(100.0, self._parse_float(load_output) or 0.0) if load_output else 0.0

        return GpuStats(
            vram_used_gb=round(vram_used_gb, 2),
            vram_total_gb=round(vram_total_gb, 2),
            temp_c=None,
            load_pct=round(load_pct, 1),
        )

    @staticmethod
    def _first_float(card: dict, keys: list[str], *, default: float) -> float:
        for key in keys:
            if key in card:
                try:
                    return float(card[key])
                except (TypeError, ValueError):
                    continue
        return default

    @staticmethod
    def _parse_float(text: str | None) -> float | None:
        if text is None:
            return None
        try:
            return float(text.strip())
        except ValueError:
            return None

    def _read_cpu_load(self) -> float:
        if self._platform_name == "Windows":
            return self._read_cpu_load_windows()
        return self._read_cpu_load_linux()

    def _read_cpu_load_linux(self) -> float:
        try:
            load_1min = os.getloadavg()[0]
        except (OSError, AttributeError):
            return 0.0
        cpu_count = os.cpu_count() or 1
        return round(min(100.0, 100.0 * load_1min / cpu_count), 1)

    def _read_cpu_load_windows(self) -> float:
        if self._run_command is _run_command:
            import psutil

            return round(psutil.cpu_percent(interval=0.1), 1)
        output = self._run_command(
            [
                "powershell", "-NoProfile", "-Command",
                "(Get-CimInstance Win32_Processor | Measure-Object -Property "
                "LoadPercentage -Average -ErrorAction Stop).Average",
            ]
        )
        value = self._parse_float(output)
        return round(min(100.0, value), 1) if value is not None else 0.0

    def _read_memory(self) -> tuple[float, float, float, float]:
        if self._platform_name == "Windows":
            return self._read_memory_windows()
        return self._read_memory_linux()

    def _read_memory_linux(self) -> tuple[float, float, float, float]:
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                lines = f.readlines()
        except FileNotFoundError:
            return 0.0, 0.0, 0.0, 0.0
        info: dict[str, int] = {}
        for line in lines:
            key, _, rest = line.partition(":")
            fields = rest.strip().split()
            if not fields:
                continue
            info[key] = int(fields[0])
        mem_total_gb = info.get("MemTotal", 0) / 1e6
        mem_available_gb = info.get("MemAvailable", 0) / 1e6
        swap_total_gb = info.get("SwapTotal", 0) / 1e6
        swap_free_gb = info.get("SwapFree", 0) / 1e6
        return (
            round(max(0.0, mem_total_gb - mem_available_gb), 2),
            round(mem_total_gb, 2),
            round(max(0.0, swap_total_gb - swap_free_gb), 2),
            round(swap_total_gb, 2),
        )

    def _read_memory_windows(self) -> tuple[float, float, float, float]:
        if self._run_command is _run_command:
            import psutil

            ram, echange = psutil.virtual_memory(), psutil.swap_memory()
            lus = (ram.total - ram.available, ram.total, echange.used, echange.total)
            return tuple(round(v / 1024 / 1e6, 2) for v in lus)  # type: ignore[return-value]
        os_output = self._run_command(
            [
                "powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_OperatingSystem | Select-Object "
                "TotalVisibleMemorySize,FreePhysicalMemory | ConvertTo-Json -Compress",
            ]
        )
        mem_total_gb = mem_used_gb = 0.0
        if os_output is not None:
            try:
                info = json.loads(os_output)
                total_kb = float(info["TotalVisibleMemorySize"])
                free_kb = float(info["FreePhysicalMemory"])
                mem_total_gb = total_kb / 1e6
                mem_used_gb = max(0.0, (total_kb - free_kb) / 1e6)
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                pass

        pf_output = self._run_command(
            [
                "powershell", "-NoProfile", "-Command",
                "Get-CimInstance Win32_PageFileUsage | Select-Object "
                "AllocatedBaseSize,CurrentUsage | ConvertTo-Json -Compress",
            ]
        )
        swap_total_gb = swap_used_gb = 0.0
        if pf_output is not None:
            try:
                entries = json.loads(pf_output)
                if isinstance(entries, dict):
                    entries = [entries]
                swap_total_gb = sum(float(e["AllocatedBaseSize"]) for e in entries) / 1000
                swap_used_gb = sum(float(e["CurrentUsage"]) for e in entries) / 1000
            except (json.JSONDecodeError, KeyError, TypeError, ValueError):
                pass

        return (
            round(mem_used_gb, 2),
            round(mem_total_gb, 2),
            round(swap_used_gb, 2),
            round(swap_total_gb, 2),
        )

    def _build_gpu_alerts(self, gpu: GpuStats | None) -> list[str]:
        if gpu is None:
            return []
        alerts = []
        if gpu.temp_c is not None:
            if gpu.temp_c >= self._settings.gpu_critical_temp_c:
                alerts.append(
                    f"GPU temperature {gpu.temp_c:.0f}°C at or above the "
                    f"critical threshold {self._settings.gpu_critical_temp_c:.0f}°C "
                    "— consider pausing generation."
                )
            elif gpu.temp_c >= self._settings.gpu_alert_temp_c:
                alerts.append(
                    f"GPU temperature {gpu.temp_c:.0f}°C at or above the "
                    f"alert threshold {self._settings.gpu_alert_temp_c:.0f}°C."
                )
        if gpu.vram_total_gb:
            vram_pct = 100 * gpu.vram_used_gb / gpu.vram_total_gb
            if vram_pct >= self._settings.gpu_vram_warning_pct:
                alerts.append(
                    f"VRAM usage {vram_pct:.0f}% at or above the warning "
                    f"threshold {self._settings.gpu_vram_warning_pct:.0f}%."
                )
        return alerts


@lru_cache
def get_gpu_monitor() -> GpuMonitor:
    return GpuMonitor(get_agent_registry().ollama_client, get_settings())