"""Historique des campagnes de qualification — immuable une fois clos.

Trois tables dans la base SQLite commune (pas une seconde base) :
campagne → exécutions (un benchmark × un mode × un niveau sur un modèle)
→ items (réponse brute, note, trace, mesures). Les runs S1-S8 restent
dans `benchmark_suite_run` : jamais migrés, jamais réinterprétés.

Immuabilité : une exécution ou une campagne en état terminal refuse toute
écriture (`HistoriqueImmuable`). Une campagne Quick postérieure n'écrase
donc pas une qualification Deep : elle s'ajoute, et c'est l'attribution
qui choisit, par niveau et par fraîcheur, quelle preuve fait foi.

Les items sont écrits au fil de l'eau (une exécution interrompue garde ce
qu'elle a mesuré) ; leur note est posée à l'évaluation, tant que
l'exécution est en cours.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Iterable, Optional

from sqlalchemy import Boolean, Float, Integer, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.benchmark_suite.qualif.modele import (
    STATUTS_TERMINAUX, ResultatItem, StatutCampagne, StatutExecution,
)
from backend.memory.db import Base

#: Réponse brute et trace gardées pour l'audit, plafonnées : une campagne
#: de 300 items d'un modèle verbeux ne doit pas peser des centaines de Mo.
MAX_SORTIE = 16384
MAX_TRACE = 32768

CAMPAGNES_TERMINALES = frozenset(set(StatutCampagne) - {StatutCampagne.EN_COURS})


class HistoriqueImmuable(RuntimeError):
    """Écriture refusée sur une campagne ou une exécution close."""


class QualifCampagneRow(Base):
    __tablename__ = "qualif_campagne"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    modele: Mapped[str] = mapped_column(String(200), index=True)
    niveau: Mapped[str] = mapped_column(String(24), index=True)
    statut: Mapped[str] = mapped_column(String(16), index=True)
    roles_json: Mapped[str] = mapped_column(Text, default="[]")
    modes_json: Mapped[str] = mapped_column(Text, default="[]")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    options_json: Mapped[str] = mapped_column(Text, default="{}")
    protocole: Mapped[str] = mapped_column(String(24), default="")
    catalogue_empreinte: Mapped[str] = mapped_column(String(64), default="")
    origine: Mapped[str] = mapped_column(String(40), default="")
    erreur: Mapped[str] = mapped_column(Text, default="")
    cree_le: Mapped[float] = mapped_column(Float, default=0.0)
    fini_le: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class QualifExecutionRow(Base):
    __tablename__ = "qualif_execution"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    campagne_id: Mapped[str] = mapped_column(String(40), index=True)
    modele: Mapped[str] = mapped_column(String(200), index=True)
    benchmark: Mapped[str] = mapped_column(String(64), index=True)
    benchmark_version: Mapped[str] = mapped_column(String(24), default="")
    mode: Mapped[str] = mapped_column(String(24), index=True)
    niveau: Mapped[str] = mapped_column(String(24), index=True)
    statut: Mapped[str] = mapped_column(String(16), index=True)
    officiel: Mapped[bool] = mapped_column(Boolean, default=False)
    items_empreinte: Mapped[str] = mapped_column(String(64), default="")
    items_prevus: Mapped[int] = mapped_column(Integer, default=0)
    runtime_json: Mapped[str] = mapped_column(Text, default="{}")
    runner_json: Mapped[str] = mapped_column(Text, default="{}")
    licence_json: Mapped[str] = mapped_column(Text, default="{}")
    agregat_json: Mapped[str] = mapped_column(Text, default="{}")
    bail_json: Mapped[str] = mapped_column(Text, default="{}")
    raison: Mapped[str] = mapped_column(Text, default="")
    erreur: Mapped[str] = mapped_column(Text, default="")
    debut: Mapped[float] = mapped_column(Float, default=0.0)
    fin: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


class QualifItemRow(Base):
    __tablename__ = "qualif_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    execution_id: Mapped[str] = mapped_column(String(40), index=True)
    item_id: Mapped[str] = mapped_column(String(200))
    categorie: Mapped[str] = mapped_column(String(80), default="")
    issue: Mapped[str] = mapped_column(String(24), index=True)
    score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    modele_execute: Mapped[str] = mapped_column(String(200), default="")
    sortie: Mapped[str] = mapped_column(Text, default="")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    trace_json: Mapped[str] = mapped_column(Text, default="[]")
    mesures_json: Mapped[str] = mapped_column(Text, default="{}")
    artefacts_json: Mapped[str] = mapped_column(Text, default="[]")
    erreur: Mapped[str] = mapped_column(Text, default="")
    duree_s: Mapped[Optional[float]] = mapped_column(Float, nullable=True)


def _j(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def _l(t: Optional[str], defaut: Any) -> Any:
    try:
        return json.loads(t) if t else defaut
    except ValueError:
        return defaut


def nouvel_id(prefixe: str) -> str:
    return f"{prefixe}_{uuid.uuid4().hex[:12]}"


class StoreQualification:
    def __init__(self, session_factory: Any = None) -> None:
        if session_factory is None:
            from backend.core.config import get_settings
            from backend.memory.db import init_db, make_engine, make_session_factory

            engine = make_engine(get_settings().sqlite_path)
            init_db(engine)
            session_factory = make_session_factory(engine)
        self._sf = session_factory
        self._verrou = threading.RLock()

    # ── campagnes ────────────────────────────────────────────────────

    def creer_campagne(self, *, modele: str, niveau: str, roles: list[str], modes: list[str],
                       plan: dict[str, Any], options: dict[str, Any], protocole: str,
                       catalogue_empreinte: str, origine: str) -> str:
        cid = nouvel_id("qcamp")
        with self._verrou, self._sf() as db:
            db.add(QualifCampagneRow(
                id=cid, modele=modele, niveau=niveau, statut=StatutCampagne.EN_COURS.value,
                roles_json=_j(roles), modes_json=_j(modes), plan_json=_j(plan),
                options_json=_j(options), protocole=protocole,
                catalogue_empreinte=catalogue_empreinte, origine=origine, cree_le=time.time()))
            db.commit()
        return cid

    def clore_campagne(self, cid: str, statut: StatutCampagne, erreur: str = "") -> None:
        with self._verrou, self._sf() as db:
            row = db.get(QualifCampagneRow, cid)
            if row is None:
                return
            if row.statut in {s.value for s in CAMPAGNES_TERMINALES}:
                raise HistoriqueImmuable(f"campagne {cid} déjà close ({row.statut})")
            row.statut = statut.value
            row.erreur = erreur
            row.fini_le = time.time()
            db.commit()

    # ── exécutions ───────────────────────────────────────────────────

    def creer_execution(self, *, campagne_id: str, modele: str, benchmark: str,
                        benchmark_version: str, mode: str, niveau: str, officiel: bool,
                        licence: dict[str, Any], raison: str,
                        statut: StatutExecution = StatutExecution.EN_COURS,
                        erreur: str = "") -> str:
        eid = nouvel_id("qexec")
        terminal = statut in STATUTS_TERMINAUX
        with self._verrou, self._sf() as db:
            db.add(QualifExecutionRow(
                id=eid, campagne_id=campagne_id, modele=modele, benchmark=benchmark,
                benchmark_version=benchmark_version, mode=mode, niveau=niveau,
                statut=statut.value, officiel=officiel, licence_json=_j(licence),
                raison=raison, erreur=erreur, debut=time.time(),
                fin=time.time() if terminal else None))
            db.commit()
        return eid

    def _execution_ouverte(self, db: Any, eid: str) -> QualifExecutionRow:
        row = db.get(QualifExecutionRow, eid)
        if row is None:
            raise KeyError(eid)
        if row.statut != StatutExecution.EN_COURS.value:
            raise HistoriqueImmuable(f"exécution {eid} close ({row.statut}) : historique immuable")
        return row

    def poser_preparation(self, eid: str, *, runtime: dict[str, Any], runner: dict[str, Any],
                          items_empreinte: str, items_prevus: int, bail: dict[str, Any]) -> None:
        with self._verrou, self._sf() as db:
            row = self._execution_ouverte(db, eid)
            row.runtime_json = _j(runtime)
            row.runner_json = _j(runner)
            row.items_empreinte = items_empreinte
            row.items_prevus = items_prevus
            row.bail_json = _j(bail)
            db.commit()

    def ecrire_items(self, eid: str, resultats: Iterable[ResultatItem]) -> None:
        """Insère ou remplace (par `item_id`) — tant que l'exécution est ouverte."""
        with self._verrou, self._sf() as db:
            self._execution_ouverte(db, eid)
            existants = {r.item_id: r for r in db.execute(
                select(QualifItemRow).where(QualifItemRow.execution_id == eid)).scalars()}
            for r in resultats:
                row = existants.get(r.item_id) or QualifItemRow(execution_id=eid, item_id=r.item_id)
                row.categorie = r.categorie
                row.issue = r.issue.value
                row.score = r.score
                row.modele_execute = r.modele_execute or ""
                row.sortie = (r.sortie_brute or "")[:MAX_SORTIE]
                row.detail_json = _j(r.detail)
                row.trace_json = _j(r.trace)[:MAX_TRACE]
                row.mesures_json = _j(r.mesures)
                row.artefacts_json = _j(r.artefacts)
                row.erreur = r.erreur or ""
                row.duree_s = r.duree_s
                if r.item_id not in existants:
                    db.add(row)
            db.commit()

    def clore_execution(self, eid: str, statut: StatutExecution, *, agregat: Optional[dict[str, Any]] = None,
                        erreur: str = "") -> None:
        if statut == StatutExecution.EN_COURS:
            raise ValueError("clore exige un statut terminal")
        with self._verrou, self._sf() as db:
            row = self._execution_ouverte(db, eid)
            row.statut = statut.value
            row.agregat_json = _j(agregat or {})
            row.erreur = erreur
            row.fin = time.time()
            db.commit()

    def marquer_interrompues(self) -> int:
        """Au démarrage du processus : ce qui est encore « en cours » a perdu
        son porteur. Marqué sur cette preuve, jamais sur un délai."""
        n = 0
        with self._verrou, self._sf() as db:
            for row in db.execute(select(QualifExecutionRow).where(
                    QualifExecutionRow.statut == StatutExecution.EN_COURS.value)).scalars():
                row.statut = StatutExecution.INTERROMPUE.value
                row.fin = row.fin or time.time()
                row.erreur = row.erreur or "processus porteur disparu (redémarrage)"
                n += 1
            for row in db.execute(select(QualifCampagneRow).where(
                    QualifCampagneRow.statut == StatutCampagne.EN_COURS.value)).scalars():
                row.statut = StatutCampagne.INTERROMPUE.value
                row.fini_le = row.fini_le or time.time()
                n += 1
            db.commit()
        return n

    # ── lecture ──────────────────────────────────────────────────────

    def campagne(self, cid: str) -> Optional[dict[str, Any]]:
        with self._sf() as db:
            row = db.get(QualifCampagneRow, cid)
            if row is None:
                return None
            execs = db.execute(select(QualifExecutionRow).where(
                QualifExecutionRow.campagne_id == cid).order_by(QualifExecutionRow.debut)).scalars()
            return {**_campagne(row), "executions": [_execution(e) for e in execs]}

    def campagnes(self, *, modele: Optional[str] = None, limite: int = 50) -> list[dict[str, Any]]:
        with self._sf() as db:
            q = select(QualifCampagneRow).order_by(QualifCampagneRow.cree_le.desc()).limit(limite)
            if modele:
                q = q.where(QualifCampagneRow.modele == modele)
            return [_campagne(r) for r in db.execute(q).scalars()]

    def execution(self, eid: str) -> Optional[dict[str, Any]]:
        with self._sf() as db:
            row = db.get(QualifExecutionRow, eid)
            return _execution(row) if row is not None else None

    def executions(self, *, modele: Optional[str] = None, benchmark: Optional[str] = None,
                   statuts: Optional[Iterable[str]] = None) -> list[dict[str, Any]]:
        with self._sf() as db:
            q = select(QualifExecutionRow).order_by(QualifExecutionRow.debut.desc())
            if modele:
                q = q.where(QualifExecutionRow.modele == modele)
            if benchmark:
                q = q.where(QualifExecutionRow.benchmark == benchmark)
            if statuts:
                q = q.where(QualifExecutionRow.statut.in_(list(statuts)))
            return [_execution(r) for r in db.execute(q).scalars()]

    def items(self, eid: str) -> list[dict[str, Any]]:
        with self._sf() as db:
            rows = db.execute(select(QualifItemRow).where(
                QualifItemRow.execution_id == eid).order_by(QualifItemRow.id)).scalars()
            return [{"item_id": r.item_id, "categorie": r.categorie, "issue": r.issue,
                     "score": r.score, "modele_execute": r.modele_execute, "sortie": r.sortie,
                     "detail": _l(r.detail_json, {}), "trace": _l(r.trace_json, []),
                     "mesures": _l(r.mesures_json, {}), "artefacts": _l(r.artefacts_json, []),
                     "erreur": r.erreur, "duree_s": r.duree_s} for r in rows]

    def durees_observees(self, benchmark: str, mode: str, niveau: str, modele: str) -> list[float]:
        """Durées réelles des exécutions closes comparables — la seule base
        d'une estimation. Aucune ne s'invente.

        Du même modèle seulement : le 2026-10-14, le plan de gpt-oss-20b
        affichait « ~9 min » pour IFBench, durée de lfm2.5-2.6b à 117 tok/s
        — un 27B à 42 tok/s s'y serait vu promettre le même temps."""
        with self._sf() as db:
            rows = db.execute(select(QualifExecutionRow).where(
                QualifExecutionRow.modele == modele,
                QualifExecutionRow.benchmark == benchmark, QualifExecutionRow.mode == mode,
                QualifExecutionRow.niveau == niveau,
                QualifExecutionRow.statut == StatutExecution.TERMINEE.value)).scalars()
            return [r.fin - r.debut for r in rows if r.fin]


def _campagne(r: QualifCampagneRow) -> dict[str, Any]:
    return {"id": r.id, "modele": r.modele, "niveau": r.niveau, "statut": r.statut,
            "roles": _l(r.roles_json, []), "modes": _l(r.modes_json, []),
            "plan": _l(r.plan_json, {}), "options": _l(r.options_json, {}),
            "protocole": r.protocole, "catalogue_empreinte": r.catalogue_empreinte,
            "origine": r.origine, "erreur": r.erreur, "cree_le": r.cree_le, "fini_le": r.fini_le}


def _execution(r: QualifExecutionRow) -> dict[str, Any]:
    return {"id": r.id, "campagne_id": r.campagne_id, "modele": r.modele,
            "benchmark": r.benchmark, "benchmark_version": r.benchmark_version, "mode": r.mode,
            "niveau": r.niveau, "statut": r.statut, "officiel": r.officiel,
            "items_empreinte": r.items_empreinte, "items_prevus": r.items_prevus,
            "runtime": _l(r.runtime_json, {}), "runner": _l(r.runner_json, {}),
            "licence": _l(r.licence_json, {}), "agregat": _l(r.agregat_json, {}),
            "bail": _l(r.bail_json, {}), "raison": r.raison, "erreur": r.erreur,
            "debut": r.debut, "fin": r.fin}
