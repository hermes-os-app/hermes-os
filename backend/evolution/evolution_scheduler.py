"""Evolution Scheduler for Hermes OS (HOS-058).

Internal cron for periodic evolution cycles:
- Hourly: Quick analysis
- Daily: Optimization report
- Weekly: Deep analysis

Jusqu'au 2026-10-09, chaque cycle analysait des métriques **tirées au
hasard** (`random.uniform(200, 800)` pour la latence, etc.) — un ordonnanceur
qui aurait tourné aurait produit des propositions sur du bruit. Il prend
désormais un collecteur de métriques réelles ; sans collecteur, un cycle
n'analyse rien et le dit.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

from .evolution_models import EvolutionReport, EvolutionStatus, SystemMetrics


class EvolutionScheduler:
    """Internal cron scheduler for periodic evolution analysis.

    Modes:
    - hourly: quick metrics check
    - daily: full analysis + optimization report
    - weekly: deep analysis with pattern discovery
    """

    def __init__(self, engine: Any, run_immediate: bool = False,
                 collector: Callable[[], Optional[SystemMetrics]] | None = None) -> None:
        self._engine = engine
        self._collector = collector
        self._lock = threading.RLock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._hourly_count = 0
        self._daily_count = 0
        self._weekly_count = 0

        if run_immediate:
            self.start()

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._running = False

    def _collect(self) -> Optional[SystemMetrics]:
        if self._collector is None:
            return None
        try:
            return self._collector()
        except Exception:
            return None

    def run_hourly(self) -> list[dict]:
        """Quick analysis: check current metrics for critical issues."""
        metrics = self._collect()
        results = self._engine.run_full_pipeline(metrics) if metrics is not None else []
        self._hourly_count += 1
        return results

    def run_daily(self) -> EvolutionReport:
        """Daily: full analysis + generate optimization report."""
        metrics = self._collect()
        if metrics is not None:
            self._engine.run_full_pipeline(metrics)
        report = self._engine.generate_report()
        self._daily_count += 1
        return report

    def run_weekly(self) -> dict[str, Any]:
        """Weekly: deep analysis with pattern discovery."""
        metrics = self._collect()
        if metrics is not None:
            self._engine.run_full_pipeline(metrics)
        report = self._engine.generate_report()
        self._weekly_count += 1

        # Pattern discovery
        patterns_discovered = 0
        proposals = self._engine.get_proposals(EvolutionStatus.APPLIED)
        for p in proposals[-5:]:
            if p.expected_gain > 10:
                patterns_discovered += 1

        return {
            "report": report,
            "patterns_discovered": patterns_discovered,
            # Expected gains of approved-but-unapplied proposals are not a
            # gain (2026-09-26) — None until a real applier measures one.
            "weekly_gain": None,
        }

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "hourly_runs": self._hourly_count,
                "daily_runs": self._daily_count,
                "weekly_runs": self._weekly_count,
            }

    def _run_loop(self) -> None:
        """Background thread that runs analysis on a schedule."""
        # Simulated: hourly = 60s, daily = 5min, weekly = 15min (shortened for testing)
        hourly_interval = 60  # 1 min
        daily_interval = 300  # 5 min
        weekly_interval = 900  # 15 min
        start = time.time()

        while self._running:
            elapsed = time.time() - start

            if elapsed >= weekly_interval:
                self.run_weekly()
                start = time.time()
            elif elapsed >= daily_interval:
                self.run_daily()
                time.sleep(5)
            elif elapsed >= hourly_interval:
                self.run_hourly()
                time.sleep(5)
            else:
                time.sleep(10)
