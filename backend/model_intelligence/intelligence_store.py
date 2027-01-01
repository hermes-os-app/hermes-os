"""Le magasin persistant de l'Intelligence : décisions, mesures, leçons, évolution.

## Pourquoi un magasin, et pourquoi celui-ci

Avant lui, tout ce que l'Intelligence apprenait vivait dans des listes de
processus : l'historique des décisions d'`AdaptiveRouter` (500 entrées),
le « graphe » et les « règles » de `ModelMemoryAdapter`, les propositions
d'`EvolutionEngine`, la mémoire de décisions de Runtime Intelligence. Un
redémarrage du backend — quotidien sous systemd — effaçait la totalité, et
avec elle toute possibilité de dire *pourquoi* un modèle avait été choisi
hier.

Ce module ne crée **pas** une seconde base : ses tables vivent dans la base
SQLite du projet (`settings.sqlite_path`), déclarées sur le même `Base`
que `bench_store` et la mémoire épisodique. Le graphe de connaissances de la
Mémoire unifiée reste une **projection** reconstruite au démarrage
(`memory/alimentation_graphe.py`) ; les relations d'intelligence en sont une
source de plus, pas une copie.

## La forme

Une ligne par objet, ses champs d'index en colonnes, le reste en JSON. Les
objets évoluent plus vite que le schéma : un champ ajouté à une décision ne
doit pas exiger de migration — `_add_missing_columns` ne sait ajouter que
des colonnes nullables, et c'est très bien ainsi.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Iterable, Optional

from sqlalchemy import Float, Integer, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.memory.db import Base

logger = logging.getLogger("hermes_os.model_intelligence.store")


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _load(texte: Optional[str]) -> Any:
    if not texte:
        return {}
    try:
        return json.loads(texte)
    except ValueError:
        logger.warning("ligne d'intelligence illisible, ignorée")
        return {}


class IntelPolicyRow(Base):
    __tablename__ = "intel_policy"
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelDecisionRow(Base):
    __tablename__ = "intel_decision"
    decision_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    created_at: Mapped[float] = mapped_column(Float, index=True, default=0.0)
    kind: Mapped[str] = mapped_column(String(24), default="primary")
    parent_id: Mapped[str] = mapped_column(String(40), default="")
    task_id: Mapped[str] = mapped_column(String(120), index=True, default="")
    mission_id: Mapped[str] = mapped_column(String(120), index=True, default="")
    task_type: Mapped[str] = mapped_column(String(40), default="")
    selected_model: Mapped[str] = mapped_column(String(200), index=True, default="")
    #: 1 / 0 / NULL. NULL tant qu'aucun résultat n'est revenu — jamais 0.
    success: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    outcome_at: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    outcome_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class IntelConfigMeasureRow(Base):
    """Agrégats **mesurés** par configuration modèle × runtime × quantif ×
    contexte × empreinte. Une empreinte nouvelle ouvre une nouvelle ligne :
    l'ancienne reste, marquée `stale`, traçable."""

    __tablename__ = "intel_config_measure"
    key: Mapped[str] = mapped_column(String(400), primary_key=True)
    model: Mapped[str] = mapped_column(String(200), index=True, default="")
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelRelationRow(Base):
    __tablename__ = "intel_relation"
    relation_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    relation: Mapped[str] = mapped_column(String(48), index=True, default="")
    source: Mapped[str] = mapped_column(String(200), index=True, default="")
    target: Mapped[str] = mapped_column(String(200), index=True, default="")
    created_at: Mapped[float] = mapped_column(Float, default=0.0)
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelRuleRow(Base):
    __tablename__ = "intel_rule"
    pattern: Mapped[str] = mapped_column(String(200), primary_key=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelFingerprintRow(Base):
    __tablename__ = "intel_fingerprint"
    model: Mapped[str] = mapped_column(String(200), primary_key=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelDriftRow(Base):
    __tablename__ = "intel_drift"
    drift_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    model: Mapped[str] = mapped_column(String(200), index=True, default="")
    detected_at: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(16), default="open")
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelEvolutionRow(Base):
    __tablename__ = "intel_evolution"
    proposal_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    created_at: Mapped[float] = mapped_column(Float, index=True, default=0.0)
    status: Mapped[str] = mapped_column(String(16), index=True, default="detected")
    data_json: Mapped[str] = mapped_column(Text, default="{}")


class IntelShadowRow(Base):
    __tablename__ = "intel_shadow"
    shadow_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    decision_id: Mapped[str] = mapped_column(String(40), index=True, default="")
    created_at: Mapped[float] = mapped_column(Float, default=0.0)
    data_json: Mapped[str] = mapped_column(Text, default="{}")


def _cle_detection(d: dict[str, Any]) -> Optional[tuple[str, str]]:
    if d.get("kind") != "system_detection":
        return None
    return str((d.get("payload") or {}).get("evolution_type") or ""), str(d.get("target") or "")


class IntelligenceStore:
    """Accès aux tables ci-dessus. Toutes les méthodes rendent des dicts."""

    def __init__(self, session_factory: Any = None) -> None:
        # Sans fabrique explicite, le magasin **suit** la base du projet :
        # `sqlite_path` peut changer dans la vie du processus (racine
        # d'état déplacée, réglages relus), et un moteur figé sur
        # l'ancienne base y écrirait encore — ou échouerait en lecture
        # seule si elle a disparu. Mesuré dans la suite : onze tests
        # « attempt to write a readonly database » par ce seul défaut.
        self._fabrique_fixe = session_factory
        self._chemin: Optional[str] = None
        self._fabrique_suivie: Any = None
        self._lock = threading.RLock()

    def _session_factory(self) -> Any:
        if self._fabrique_fixe is not None:
            return self._fabrique_fixe()
        from backend.core.config import get_settings

        chemin = str(get_settings().sqlite_path)
        if chemin != self._chemin:
            from backend.memory.db import init_db, make_engine, make_session_factory

            with self._lock:
                if chemin != self._chemin:
                    engine = make_engine(chemin)
                    init_db(engine)
                    self._fabrique_suivie = make_session_factory(engine)
                    self._chemin = chemin
        return self._fabrique_suivie()

    @classmethod
    def en_memoire(cls) -> "IntelligenceStore":
        """Une base SQLite en mémoire — pour les tests, et pour eux seuls."""
        from sqlalchemy import create_engine
        from sqlalchemy.pool import StaticPool

        from backend.memory.db import init_db, make_session_factory

        engine = create_engine("sqlite://", future=True,
                               connect_args={"check_same_thread": False},
                               poolclass=StaticPool)
        init_db(engine)
        return cls(make_session_factory(engine))

    # ── politiques de score ───────────────────────────────────────
    def policies(self) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            rows = db.execute(select(IntelPolicyRow).order_by(IntelPolicyRow.version)).scalars()
            return [_load(r.data_json) for r in rows]

    def policy(self, version: int) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelPolicyRow, int(version))
            return _load(row.data_json) if row else None

    def next_policy_version(self) -> int:
        with self._session_factory() as db:
            rows = list(db.execute(select(IntelPolicyRow.version)).scalars())
        return (max(rows) if rows else 0) + 1

    def save_policy(self, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelPolicyRow, int(data["version"]))
            if row is None:
                row = IntelPolicyRow(version=int(data["version"]))
                db.add(row)
            row.status = data.get("status", "proposed")
            row.data_json = _dump(data)
            db.commit()

    # ── décisions ─────────────────────────────────────────────────
    def save_decision(self, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelDecisionRow, data["decision_id"])
            if row is None:
                row = IntelDecisionRow(decision_id=data["decision_id"])
                db.add(row)
            task = data.get("task") or {}
            selected = data.get("selected") or {}
            row.created_at = float(data.get("created_at") or time.time())
            row.kind = data.get("kind", "primary")
            row.parent_id = data.get("parent_id") or ""
            row.task_id = str(task.get("task_id") or "")
            row.mission_id = str(task.get("mission_id") or "")
            row.task_type = str(task.get("task_type") or "")
            row.selected_model = str(selected.get("model_id") or "")
            row.data_json = _dump(data)
            db.commit()

    def save_outcome(self, decision_id: str, outcome: dict[str, Any]) -> bool:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelDecisionRow, decision_id)
            if row is None:
                return False
            succes = outcome.get("success")
            row.success = None if succes is None else int(bool(succes))
            row.outcome_at = float(outcome.get("at") or time.time())
            row.outcome_json = _dump(outcome)
            db.commit()
            return True

    def decision(self, decision_id: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelDecisionRow, decision_id)
            return _decision_dict(row) if row else None

    def decisions(self, *, limit: int = 50, model: str = "", task_type: str = "",
                  mission_id: str = "", task_id: str = "", with_outcome: Optional[bool] = None,
                  kinds: Iterable[str] = ()) -> list[dict[str, Any]]:
        """Les plus récentes d'abord."""
        with self._session_factory() as db:
            q = select(IntelDecisionRow)
            if model:
                q = q.where(IntelDecisionRow.selected_model == model)
            if task_type:
                q = q.where(IntelDecisionRow.task_type == task_type)
            if mission_id:
                q = q.where(IntelDecisionRow.mission_id == mission_id)
            if task_id:
                q = q.where(IntelDecisionRow.task_id == task_id)
            if with_outcome is True:
                q = q.where(IntelDecisionRow.success.is_not(None))
            elif with_outcome is False:
                q = q.where(IntelDecisionRow.success.is_(None))
            kinds = list(kinds)
            if kinds:
                q = q.where(IntelDecisionRow.kind.in_(kinds))
            q = q.order_by(IntelDecisionRow.created_at.desc()).limit(max(1, int(limit)))
            return [_decision_dict(r) for r in db.execute(q).scalars()]

    def count_decisions(self) -> int:
        with self._session_factory() as db:
            return int(db.execute(select(func.count()).select_from(IntelDecisionRow)).scalar() or 0)

    # ── mesures par configuration ─────────────────────────────────
    def config_measure(self, key: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelConfigMeasureRow, key)
            return _load(row.data_json) if row else None

    def save_config_measure(self, key: str, model: str, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelConfigMeasureRow, key)
            if row is None:
                row = IntelConfigMeasureRow(key=key, model=model)
                db.add(row)
            row.data_json = _dump(data)
            db.commit()

    def config_measures(self, model: str = "") -> list[dict[str, Any]]:
        with self._session_factory() as db:
            q = select(IntelConfigMeasureRow)
            if model:
                q = q.where(IntelConfigMeasureRow.model == model)
            return [_load(r.data_json) for r in db.execute(q).scalars()]

    # ── relations (graphe) ────────────────────────────────────────
    def add_relation(self, relation: str, source: str, target: str,
                     metadata: Optional[dict[str, Any]] = None) -> None:
        with self._lock, self._session_factory() as db:
            db.add(IntelRelationRow(relation=relation, source=source, target=target,
                                    created_at=time.time(), data_json=_dump(metadata or {})))
            db.commit()

    def count_relations(self) -> int:
        with self._session_factory() as db:
            return int(db.execute(select(func.count()).select_from(IntelRelationRow)).scalar() or 0)

    def relations(self, *, relation: str = "", source: str = "", target: str = "",
                  limit: int = 2000) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            q = select(IntelRelationRow)
            if relation:
                q = q.where(IntelRelationRow.relation == relation)
            if source:
                q = q.where(IntelRelationRow.source == source)
            if target:
                q = q.where(IntelRelationRow.target == target)
            q = q.order_by(IntelRelationRow.relation_id.desc()).limit(limit)
            return [{"type": r.relation, "source": r.source, "target": r.target,
                     "metadata": _load(r.data_json), "created_at": r.created_at}
                    for r in db.execute(q).scalars()]

    # ── règles procédurales ───────────────────────────────────────
    def rule(self, pattern: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelRuleRow, pattern)
            return _load(row.data_json) if row else None

    def save_rule(self, pattern: str, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelRuleRow, pattern)
            if row is None:
                row = IntelRuleRow(pattern=pattern)
                db.add(row)
            row.data_json = _dump(data)
            db.commit()

    def rules(self) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            return [_load(r.data_json) for r in db.execute(select(IntelRuleRow)).scalars()]

    # ── empreintes et dérive ──────────────────────────────────────
    def fingerprint(self, model: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelFingerprintRow, model)
            return _load(row.data_json) if row else None

    def save_fingerprint(self, model: str, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelFingerprintRow, model)
            if row is None:
                row = IntelFingerprintRow(model=model)
                db.add(row)
            row.data_json = _dump(data)
            db.commit()

    def save_drift(self, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelDriftRow, data["drift_id"])
            if row is None:
                row = IntelDriftRow(drift_id=data["drift_id"])
                db.add(row)
            row.model = data.get("model", "")
            row.detected_at = float(data.get("detected_at") or time.time())
            row.status = data.get("status", "open")
            row.data_json = _dump(data)
            db.commit()

    def drifts(self, *, status: str = "", model: str = "", limit: int = 100) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            q = select(IntelDriftRow)
            if status:
                q = q.where(IntelDriftRow.status == status)
            if model:
                q = q.where(IntelDriftRow.model == model)
            q = q.order_by(IntelDriftRow.detected_at.desc()).limit(limit)
            return [_load(r.data_json) for r in db.execute(q).scalars()]

    # ── évolution ─────────────────────────────────────────────────
    def save_evolution(self, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelEvolutionRow, data["proposal_id"])
            if row is None:
                row = IntelEvolutionRow(proposal_id=data["proposal_id"],
                                        created_at=float(data.get("created_at") or time.time()))
                db.add(row)
            row.status = data.get("status", "detected")
            row.data_json = _dump(data)
            db.commit()

    def evolution(self, proposal_id: str) -> Optional[dict[str, Any]]:
        with self._session_factory() as db:
            row = db.get(IntelEvolutionRow, proposal_id)
            return _load(row.data_json) if row else None

    def evolutions(self, *, status: str = "", limit: int = 200) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            q = select(IntelEvolutionRow)
            if status:
                q = q.where(IntelEvolutionRow.status == status)
            q = q.order_by(IntelEvolutionRow.created_at.desc()).limit(limit)
            return [_load(r.data_json) for r in db.execute(q).scalars()]

    def detection_ouverte(self, genre: str, cible: str) -> Optional[dict[str, Any]]:
        """La détection du système encore en attente pour ce genre et cette cible."""
        with self._session_factory() as db:
            for (brut,) in db.execute(select(IntelEvolutionRow.data_json).where(IntelEvolutionRow.status == "detected")
                                      .order_by(IntelEvolutionRow.created_at.desc())):
                d = _load(brut)
                if _cle_detection(d) == (genre, cible):
                    return d
        return None

    def regrouper_detections(self) -> int:
        """Replier les détections identiques en attente sur la plus récente, avec leur nombre. Rend le nombre retiré.

        Une proposition décidée, ou d'un autre genre qu'une détection du système, n'est jamais touchée."""
        retirees = 0
        with self._lock, self._session_factory() as db:
            gardees: dict[tuple[str, str], tuple[IntelEvolutionRow, dict[str, Any]]] = {}
            for row in db.execute(select(IntelEvolutionRow).where(IntelEvolutionRow.status == "detected")
                                  .order_by(IntelEvolutionRow.created_at.desc())).scalars().all():
                d = _load(row.data_json)
                cle = _cle_detection(d)
                if cle is None:
                    continue
                if cle not in gardees:
                    gardees[cle] = (row, d)
                    continue
                recente = gardees[cle][1]
                recente["occurrences"] = int(recente.get("occurrences") or 1) + int(d.get("occurrences") or 1)
                db.delete(row)
                retirees += 1
            if retirees:
                for row, d in gardees.values():
                    row.data_json = _dump(d)
                db.commit()
        return retirees

    # ── shadow ────────────────────────────────────────────────────
    def save_shadow(self, data: dict[str, Any]) -> None:
        with self._lock, self._session_factory() as db:
            row = db.get(IntelShadowRow, data["shadow_id"])
            if row is None:
                row = IntelShadowRow(shadow_id=data["shadow_id"],
                                     decision_id=data.get("decision_id", ""),
                                     created_at=float(data.get("created_at") or time.time()))
                db.add(row)
            row.data_json = _dump(data)
            db.commit()

    def shadows(self, *, decision_id: str = "", limit: int = 100) -> list[dict[str, Any]]:
        with self._session_factory() as db:
            q = select(IntelShadowRow)
            if decision_id:
                q = q.where(IntelShadowRow.decision_id == decision_id)
            q = q.order_by(IntelShadowRow.created_at.desc()).limit(limit)
            return [_load(r.data_json) for r in db.execute(q).scalars()]

    def purge_all(self) -> None:
        """Tests seulement : vider toutes les tables d'intelligence."""
        with self._lock, self._session_factory() as db:
            for table in (IntelPolicyRow, IntelDecisionRow, IntelConfigMeasureRow,
                          IntelRelationRow, IntelRuleRow, IntelFingerprintRow,
                          IntelDriftRow, IntelEvolutionRow, IntelShadowRow):
                db.execute(delete(table))
            db.commit()


def _decision_dict(row: IntelDecisionRow) -> dict[str, Any]:
    data = _load(row.data_json)
    data["outcome"] = _load(row.outcome_json) if row.outcome_json else None
    return data


_store: Optional[IntelligenceStore] = None
_store_lock = threading.Lock()


def get_store() -> IntelligenceStore:
    """Le magasin du processus, sur la base du projet."""
    global _store
    with _store_lock:
        if _store is None:
            _store = IntelligenceStore()
        return _store


def set_store(store: Optional[IntelligenceStore]) -> None:
    """Remplacer le magasin du processus (tests, ou réinitialisation)."""
    global _store
    with _store_lock:
        _store = store


__all__ = ["IntelligenceStore", "get_store", "set_store"]
