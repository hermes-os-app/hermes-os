"""GPU/VRAM monitoring for the centralized runtime resource manager.

The monitor never substitutes Ollama's model-weight counter for physical VRAM.
On Linux/Omarchy it can use native AMDGPU sysfs accounting even when ROCm's
CLI is unavailable; on Windows it retains the existing adapter counter path.
"""

from __future__ import annotations

import os
import subprocess
import threading
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Optional

from backend.runtime.resources import materiel, vram_physique
from backend.runtime.resources.resource_models import GPUInfo


class GPUMonitor:
    """Monitor GPU resources (VRAM, temperature, utilisation).

    All VRAM providers exposed here use physical GPU accounting. If a GPU is
    present but occupancy cannot be measured, ``occupation_mesuree`` is false
    and admission must fail closed.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._info: GPUInfo = GPUInfo()
        self._last_update: Optional[datetime] = None
        self._update_interval_s: float = 2.0
        self._on_alert: Optional[Callable[[GPUInfo], None]] = None

    def set_alert_handler(self, handler: Callable[[GPUInfo], None]) -> None:
        self._on_alert = handler

    def poll(self) -> GPUInfo:
        with self._lock:
            now = datetime.now(timezone.utc)
            if self._last_update and (now - self._last_update).total_seconds() < self._update_interval_s:
                return self._info
            self._info = self._poll_now()
            self._last_update = now
            return self._info

    def _poll_now(self) -> GPUInfo:
        info = self._try_rocm_smi()
        if info is None:
            info = self._try_nvidia_smi()
        if info is None and os.name != "nt":
            info = self._try_physical_linux()
        if info is None and os.name == "nt":
            info = self._try_compteurs_windows()
        if info is None:
            info = self._non_mesure()
        return self._avec_temperature(info)

    @staticmethod
    def _avec_temperature(info: GPUInfo) -> GPUInfo:
        if not info.available:
            return info
        from backend.runtime.resources import temperature_gpu
        releve = temperature_gpu.temperatures()
        if releve is None:
            return info
        return replace(
            info,
            temperature_celsius=(info.temperature_celsius if info.temperature_celsius is not None else releve.edge),
            temperature_hotspot_celsius=releve.hotspot,
        )

    def _non_mesure(self) -> GPUInfo:
        nom, total = self._adapter_vram_total()
        if not total and os.name != "nt":
            total = vram_physique.vram_total_linux()
        if not total:
            return GPUInfo(available=False)
        if nom or os.name == "nt":
            nom, constructeur = nom or "unknown", "AMD" if "AMD" in nom.upper() else "unknown"
        else:
            nom, constructeur = self._identite_linux()
        return GPUInfo(
            name=nom,
            vendor=constructeur,
            vram_total_bytes=total,
            vram_used_bytes=0,
            vram_free_bytes=0,
            available=True,
            occupation_mesuree=False,
        )

    @staticmethod
    def _identite_linux() -> tuple[str, str]:
        """Nom et marque de la carte de service. « AMD » était écrit en dur : une RTX au pilote muet s'affichait AMD."""
        cartes = materiel.cartes_de_service(materiel.cartes_linux()) if os.name != "nt" else ()
        if cartes and cartes[0].constructeur != materiel.AMD:
            return cartes[0].modele, cartes[0].constructeur
        return "AMD GPU (amdgpu)", "AMD"

    def _try_physical_linux(self) -> Optional[GPUInfo]:
        """Use the kernel's (AMD) or driver's (NVIDIA) physical VRAM accounting without ROCm CLI."""
        used = vram_physique.occupation_physique_octets()
        total = vram_physique.vram_total_linux()
        if used is None or total is None or total <= 0:
            return None
        used = min(used, total)
        nom, constructeur = self._identite_linux()
        return GPUInfo(
            name=nom,
            vendor=constructeur,
            vram_total_bytes=total,
            vram_used_bytes=used,
            vram_free_bytes=max(total - used, 0),
            available=True,
            occupation_mesuree=True,
        )

    def _try_rocm_smi(self) -> Optional[GPUInfo]:
        """Attempt to query AMD GPU via rocm-smi."""
        try:
            result = subprocess.run(
                ["rocm-smi", "--showmeminfo", "vram", "--json"],
                capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace",
            )
            if result.returncode != 0:
                return None
            import json
            data = json.loads(result.stdout)
            for card_id, card_data in data.items():
                vram_total = _find_int(card_data, "VRAM Total Memory (B)", "VRAM Total")
                vram_used = _find_int(card_data, "VRAM Total Used Memory (B)", "VRAM Used")
                return GPUInfo(
                    name=f"AMD-{card_id}", vendor="AMD",
                    vram_total_bytes=vram_total,
                    vram_used_bytes=vram_used,
                    vram_free_bytes=max(0, vram_total - vram_used), available=True,
                )
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
            pass
        return None

    def _try_nvidia_smi(self) -> Optional[GPUInfo]:
        """La carte NVIDIA qui servirait un modèle, par NVML puis `nvidia-smi` (`materiel.cartes_nvidia`).

        Une carte dont l'occupation est illisible rend `None` : la suite de la chaîne dira sa capacité et
        `occupation_mesuree=False`, donc l'admission refusera."""
        cartes = materiel.cartes_de_service(materiel.cartes_nvidia())
        if not cartes or cartes[0].vram_occupee is None:
            return None
        c = cartes[0]
        total, occupee = c.vram_totale or 0, c.vram_occupee
        return GPUInfo(name=c.modele, vendor=materiel.NVIDIA, vram_total_bytes=total, vram_used_bytes=occupee,
                       vram_free_bytes=max(total - occupee, 0), temperature_celsius=c.temperature,
                       utilization_pct=c.utilisation, available=True)

    def _try_compteurs_windows(self) -> Optional[GPUInfo]:
        occupation = vram_physique.occupation_physique_octets()
        if occupation is None:
            return None
        nom, total = self._adapter_vram_total()
        if not total:
            return None
        occupation = min(occupation, total)
        return GPUInfo(
            name=nom or "unknown",
            vendor="AMD" if nom and "AMD" in nom.upper() else "unknown",
            vram_total_bytes=total,
            vram_used_bytes=occupation,
            vram_free_bytes=max(total - occupation, 0),
            available=True,
        )

    @staticmethod
    def _adapter_vram_total() -> tuple[str, int]:
        return max(materiel.adaptateurs_windows(), key=lambda a: a[1], default=("", 0))


class NoopGPUMonitor(GPUMonitor):
    """GPU monitor that returns empty data (for testing/CI)."""

    def _poll_now(self) -> GPUInfo:
        return GPUInfo(available=False)


def _find_int(data: dict, *keys: str) -> int:
    for key in keys:
        value = data.get(key)
        if value is None:
            continue
        try:
            return int(float(value))
        except (TypeError, ValueError):
            continue
    raise KeyError(keys[0])
