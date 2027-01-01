"""Les runs de suites reconnues (§9.3 A-4) — une table à eux.

Pas `benchmark_suite_run` : celle-ci porte un rôle et une batterie S1-S8,
et l'`evidence` que le routeur lit en dépend. Une suite reconnue se
compare aux chiffres publiés, pas à une batterie de rôle ; les mélanger
ferait lire un score ToolCall-15 comme une évidence de rôle.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Optional

from sqlalchemy import Float, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.memory.db import Base


class SuiteReconnueRow(Base):
    __tablename__ = "benchmark_suite_reconnue"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    suite: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    config_json: Mapped[str] = mapped_column(Text, default="{}")
    resultat_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[float] = mapped_column(Float, default=0.0)
    finished_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


def _dict(row: SuiteReconnueRow, *, avec_traces: bool) -> dict[str, Any]:
    resultat = json.loads(row.resultat_json or "{}")
    if not avec_traces:
        for r in resultat.get("resultats", []):
            r.pop("trace", None)
    return {"run_id": row.run_id, "suite": row.suite, "model": row.model,
            "status": row.status, "config": json.loads(row.config_json or "{}"),
            "resultat": resultat, "error": row.error,
            "started_at": row.started_at, "finished_at": row.finished_at}


class SuitesReconnuesStore:
    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.benchmark_suite.store import BenchmarkStore

            session_factory = BenchmarkStore()._session_factory
        self._session_factory = session_factory
        self._lock = threading.Lock()

    def creer(self, *, suite: str, model: str, config: dict[str, Any]) -> str:
        run_id = f"rec_{uuid.uuid4().hex[:12]}"
        with self._lock, self._session_factory() as db:
            db.add(SuiteReconnueRow(run_id=run_id, suite=suite, model=model,
                                    status="running", started_at=time.time(),
                                    config_json=json.dumps(config, default=str)))
            db.commit()
        return run_id

    def terminer(self, run_id: str, *, status: str,
                 resultat: Optional[dict[str, Any]] = None, error: str = "") -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(SuiteReconnueRow, run_id)
            if row is None:
                return
            row.status = status
            row.error = error
            row.finished_at = time.time()
            if resultat is not None:
                row.resultat_json = json.dumps(resultat, default=str, ensure_ascii=False)
            db.commit()

    def progresser(self, run_id: str, resultats: list[dict[str, Any]]) -> None:
        """Les tâches déjà jouées, écrites à mesure. τ² et Terminal-Bench
        durent des heures : sans ça, rien n'était visible avant la fin, et
        un redémarrage perdait tout ce qui avait été mesuré."""
        with self._lock, self._session_factory() as db:
            row = db.get(SuiteReconnueRow, run_id)
            if row is None or row.status != "running":
                return
            row.resultat_json = json.dumps({"resultats": resultats, "complet": False},
                                           default=str, ensure_ascii=False)
            db.commit()

    def lire(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(SuiteReconnueRow, run_id)
            return _dict(row, avec_traces=True) if row else None

    def historique(self, *, suite: Optional[str] = None, limite: int = 50) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            stmt = select(SuiteReconnueRow).order_by(SuiteReconnueRow.started_at.desc())
            if suite:
                stmt = stmt.where(SuiteReconnueRow.suite == suite)
            return [_dict(r, avec_traces=False)
                    for r in db.execute(stmt.limit(limite)).scalars()]

    def marquer_interrompus(self) -> int:
        """Un run `running` à l'ouverture a perdu son processus : le dire."""
        with self._lock, self._session_factory() as db:
            rows = list(db.execute(select(SuiteReconnueRow).where(
                SuiteReconnueRow.status == "running")).scalars())
            for row in rows:
                row.status = "interrupted"
                row.finished_at = time.time()
            db.commit()
            return len(rows)
