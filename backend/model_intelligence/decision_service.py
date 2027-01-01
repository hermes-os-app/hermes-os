"""Le service de décision : une décision par exécution, journalisée, puis apprise.

## Ce qu'il possède

* **L'unicité.** Une exécution (une tâche, une tentative) reçoit *une*
  décision, construite une fois par `AdaptiveRouter`, et tout le pipeline
  — modèle, fenêtre, runtime, journal — la relit. Une reprise est une
  décision **nouvelle et liée** (`kind="retry"`, `parent_id`), qui écarte
  le modèle qui vient d'échouer ; un repli cloud→local aussi
  (`kind="cloud_fallback"`). Avant, `_local_fallback_for` reclassait de son
  côté et la reprise gardait le `num_ctx` de la première décision avec le
  modèle de la seconde.
* **Le journal.** Chaque décision est écrite dans `intel_decision` : la
  tâche, le budget de contexte, les candidats et leur décomposition, les
  rejets et leurs raisons, Pareto, la configuration servie, la politique de
  score, l'état des ressources, la confiance (brute et calibrée).
* **L'apprentissage.** Le résultat réel revient ici : il s'attache à sa
  décision, alimente les mesures par configuration, calcule le regret,
  écrit les relations du graphe et les règles procédurales, et surveille la
  dérive comportementale. Ce que l'apprentissage a changé est écrit à côté
  (`learning`), pour que « l'apprentissage influence-t-il le routage ? » ait
  une réponse relisible.

## Ce qu'il ne possède pas

Il ne classe rien (`AdaptiveRouter`), n'admet rien (`ResourceManager`), ne
réserve rien (`ModelRuntimeBroker`), ne choisit pas le runtime d'exécution
(`ral.arbitrage`). Il ne remplace pas le profileur : c'est
`ModelProfiler.update_performance` qui reste la mémoire de performance que
le score lit, et ce service l'appelle comme avant.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
import weakref
from typing import Any, Callable, Optional

from . import calibration as _calibration
from . import config_measures as _measures
from . import drift as _drift
from .model_intelligence_models import ModelDecision, ModelPerformanceRecord, TaskType
from .regret import evaluer_regret, historique, sante_du_routage

logger = logging.getLogger("hermes_os.model_intelligence.decisions")

REL_MODEL_USED_FOR_TASK = "MODEL_USED_FOR_TASK"
REL_MODEL_OUTPERFORMED_MODEL = "MODEL_OUTPERFORMED_MODEL"
REL_MODEL_RECOMMENDED_BY_CONTEXT = "MODEL_RECOMMENDED_BY_CONTEXT"

#: Combien de décisions jugées relire pour l'historique du regret et la
#: calibration. Borné : la décision courante doit rester rapide.
#: Ce que ce service publie — lu par `event_wiring.collect_known_topics`.
INTELLIGENCE_EVENTS = {
    "outcome_recorded": "intelligence.outcome_recorded",
    "drift_detected": "intelligence.drift_detected",
}

FENETRE_HISTORIQUE = 500
CALIBRATION_TTL_S = 60.0


def _imputable(cause: str) -> bool:
    from .model_profiler import _imputable_au_modele

    return _imputable_au_modele(cause)


class _ParIdentite:
    """Des décisions rangées par **instance** de tâche, jamais par contenu.

    Jusqu'au 2026-12-30 c'était un `WeakKeyDictionary` : `TaskExecution` est une dataclass comparable, donc sans empreinte, et chaque
    rangement levait un `TypeError` avalé. 2 321 décisions journalisées, aucune avec son résultat, et le routeur rappelé à chaque
    lecture. Une tâche non référençable faiblement (dict de test) reste sans cache."""

    def __init__(self) -> None:
        self._d: dict[int, tuple[Any, dict]] = {}

    def get(self, tache: Any) -> Optional[dict]:
        trouve = self._d.get(id(tache))
        return trouve[1] if trouve is not None and trouve[0]() is tache else None

    def ranger(self, tache: Any, cle: tuple[int, bool], decision: Any) -> None:
        deja = self.get(tache)
        if deja is None:
            n, deja = id(tache), {}

            def oublier(ref: Any) -> None:
                # L'identifiant peut déjà servir à une tâche neuve : on n'efface que la sienne.
                if (courant := self._d.get(n)) is not None and courant[0] is ref:
                    del self._d[n]

            try:
                self._d[n] = (weakref.ref(tache, oublier), deja)
            except TypeError:
                return
        deja[cle] = decision


class DecisionService:
    def __init__(self, router: Any, store: Any, *, profiler: Any = None,
                 on_event: Optional[Callable[..., None]] = None) -> None:
        """``router`` : un `AdaptiveRouter`, ou un appelable qui le rend —
        résolu à chaque décision, pour que le routeur du conteneur (ou celui
        qu'un test substitue) soit toujours celui qui décide."""
        self._router_ou_fournisseur = router
        self._store = store
        self._profiler = profiler
        self._on_event = on_event
        self._lock = threading.RLock()
        # tâche → {(tentative, local_seulement): décision} : la même instance traverse les lectures d'un cycle d'exécution.
        self._par_tache = _ParIdentite()
        self._calibration: Optional[dict[str, Any]] = None
        self._calibration_at = 0.0
        self._shadow: Any = None

    @property
    def store(self) -> Any:
        return self._store

    @property
    def _router(self) -> Any:
        r = self._router_ou_fournisseur
        return r() if callable(r) and not hasattr(r, "recommend_for_text") else r

    def set_shadow(self, shadow: Any) -> None:
        self._shadow = shadow

    # ── décider ──────────────────────────────────────────────────────

    def decide_for_task(self, task: Any, *, max_vram_mb: int,
                        task_type_hint: Optional[str] = None,
                        contexte_requis: Optional[int] = None,
                        modele_prefere: Optional[str] = None,
                        runtime_cible: Optional[str] = None,
                        budget: Optional[dict[str, Any]] = None,
                        local_only: bool = False,
                        resources: Optional[dict[str, Any]] = None,
                        routage: Any = None) -> Optional[ModelDecision]:
        """La décision de cette tentative de `task`, construite une seule fois.

        `local_only` : le repli après un échec cloud. `task.retries > 0` :
        une reprise, qui écarte les modèles déjà essayés et échoués."""
        title = getattr(task, "title", "") or ""
        if not title:
            return None
        tentative = int(getattr(task, "retries", 0) or 0)
        cle = (tentative, bool(local_only))
        deja = self._par_tache.get(task)
        if deja is not None and cle in deja:
            return deja[cle]

        kind = "primary"
        parent = None
        exclus: tuple[str, ...] = ()
        parent_id = ""
        if deja:
            anterieures = [d for (t, _), d in sorted(deja.items(), key=lambda kv: kv[0]) if t <= tentative]
            parent = anterieures[-1] if anterieures else None
            parent_id = parent.decision_id if parent is not None else ""
        elif tentative > 0 or local_only:
            # Une reprise portée par un autre objet tâche : le journal fait
            # le lien, par identifiant de tâche.
            precedentes = self._precedentes_du_journal(task)
            parent_id = precedentes[0]["decision_id"] if precedentes else ""
        if tentative > 0:
            kind = "retry"
            exclus = tuple(sorted(self._echoues(task)))
        if local_only:
            kind = "cloud_fallback"

        decision = self._router.recommend_for_text(
            title, max_vram_mb=max_vram_mb, allow_cloud=not (local_only or tentative > 0),
            task_type_hint=task_type_hint, contexte_requis=contexte_requis,
            modele_prefere=modele_prefere, runtime_cible=runtime_cible,
            exclude_models=exclus, routage=routage,
        )
        self._journaliser(decision, task=task, kind=kind, parent_id=parent_id,
                          budget=budget, resources=resources)
        self._par_tache.ranger(task, cle, decision)
        return decision

    def cached_for_task(self, task: Any, *, local_only: bool = False) -> Optional[ModelDecision]:
        tentative = int(getattr(task, "retries", 0) or 0)
        return (self._par_tache.get(task) or {}).get((tentative, bool(local_only)))

    def advisory(self, description: str, *, max_vram_mb: int, language: str = "python",
                 task_type_hint: Optional[str] = None) -> ModelDecision:
        """Une recommandation demandée par l'opérateur (`POST /models/recommend`).
        Journalisée `advisory` : elle ne s'exécute pas et n'entre ni dans la
        calibration ni dans le regret."""
        decision = self._router.recommend_for_text(
            description, language, max_vram_mb, task_type_hint=task_type_hint)
        self._journaliser(decision, task=None, kind="advisory", parent_id="",
                          budget=None, resources={"vram_free_mb": max_vram_mb},
                          title=description)
        return decision

    def _precedentes_du_journal(self, task: Any) -> list[dict[str, Any]]:
        task_id = str(getattr(task, "task_id", "") or "")
        if not task_id:
            return []
        try:
            return self._store.decisions(task_id=task_id, limit=20)
        except Exception:
            return []

    def _echoues(self, task: Any) -> set[str]:
        """Les modèles qui ont servi cette tâche et échoué par leur faute —
        d'après le journal, qui survit à l'objet tâche et au redémarrage."""
        echoues: set[str] = set()
        for d in self._precedentes_du_journal(task):
            sortie = d.get("outcome") or {}
            if sortie.get("success") is False and _imputable(sortie.get("cause") or ""):
                echoues.add(sortie.get("executed_model") or (d.get("selected") or {}).get("model_id", ""))
        echoues.discard("")
        return echoues

    def _journaliser(self, decision: ModelDecision, *, task: Any, kind: str,
                     parent_id: str, budget: Optional[dict[str, Any]],
                     resources: Optional[dict[str, Any]], title: str = "") -> None:
        decision.decision_id = uuid.uuid4().hex[:20]
        rapport = self.calibration()
        confiance = getattr(decision, "confidence", None)
        decision.calibrated_confidence = (_calibration.confiance_calibree(rapport, confiance)
                                          if confiance is not None else None)
        servi = getattr(decision, "served", None) or {}
        derive = None
        if servi and decision.model_id:
            try:
                derive = _drift.observe(self._store, decision.model_id, servi)
            except Exception:
                logger.debug("observation de dérive impossible", exc_info=True)
            if derive:
                self._emit("intelligence.drift_detected", derive)
        contexte_tache = getattr(decision, "task_context", None)
        tt = contexte_tache.task_type.value if contexte_tache is not None else ""
        _v = lambda x: getattr(x, "value", x)  # noqa: E731 — énumération ou chaîne
        donnees = {
            "decision_id": decision.decision_id, "created_at": time.time(),
            "kind": kind, "parent_id": parent_id,
            "task": {
                "task_id": getattr(task, "task_id", "") if task is not None else "",
                "mission_id": getattr(task, "mission_id", "") if task is not None else "",
                "title": (getattr(task, "title", "") if task is not None else title)[:300],
                "task_type": tt,
            },
            "context_budget": budget,
            "context": getattr(decision, "context", {}),
            "candidates": getattr(decision, "candidates", []),
            "rejected": getattr(decision, "rejected", []),
            "pareto": getattr(decision, "pareto", {}),
            "selected": {
                "model_id": decision.model_id,
                "runtime": _v(getattr(decision, "runtime", "")),
                "quantization": _v(getattr(decision, "quantization", "")),
                "served_quantization": getattr(decision, "served_quantization", None),
                "quantization_source": getattr(decision, "quantization_source", ""),
                "num_ctx": getattr(decision, "num_ctx", 0), "served": servi,
            },
            "alternatives": getattr(decision, "alternatives", []),
            "policy_version": getattr(decision, "policy_version", None),
            "confidence": confiance,
            "calibrated_confidence": decision.calibrated_confidence,
            "calibration_verdict": rapport.get("verdict"),
            "reason": getattr(decision, "reason", ""),
            "estimates": {
                "source": getattr(decision, "estimates_source", "ESTIMATED"),
                "latency_ms": getattr(decision, "estimated_latency_ms", None),
                "tokens_per_second": getattr(decision, "estimated_tokens_per_second", None),
                "vram_mb": getattr(decision, "estimated_vram_mb", None),
            },
            "resources": resources or {},
            "drift": derive,
        }
        try:
            self._store.save_decision(donnees)
        except Exception:
            # Un journal qui ferait échouer la tâche qu'il décrit serait
            # pire que pas de journal — même règle que la comptabilité.
            logger.warning("décision %s non journalisée", decision.decision_id, exc_info=True)
            return
        if decision.model_id and tt:
            try:
                self._store.add_relation(REL_MODEL_RECOMMENDED_BY_CONTEXT, decision.model_id, tt,
                                         {"decision_id": decision.decision_id, "kind": kind,
                                          "confidence": confiance,
                                          "required_context": (getattr(decision, "context", None)
                                                               or {}).get("required")})
            except Exception:
                logger.debug("relation de recommandation non écrite", exc_info=True)

    # ── apprendre ────────────────────────────────────────────────────

    def record_outcome(self, task: Any, *, executed_model: str, success: bool,
                       duration_ms: float, completion_tokens: int = 0, cause: str = "",
                       runtime_id: str = "", details: Optional[dict[str, Any]] = None,
                       task_type: Optional[TaskType] = None) -> Optional[dict[str, Any]]:
        """Rattacher le résultat réel à sa décision, et en tirer les leçons.

        Rend le résultat enregistré, ou `None` si aucune décision ne couvre
        cette exécution (chemin non routé : rien n'est inventé)."""
        details = details or {}
        # La décision de cette tentative : le repli cloud→local s'il a servi
        # (son modèle est celui qui a tourné), sinon la décision principale.
        repli = self.cached_for_task(task, local_only=True)
        decision = (repli if repli is not None and repli.model_id == executed_model
                    else self.cached_for_task(task) or repli)
        if decision is None or not decision.decision_id:
            return None
        donnees = self._store.decision(decision.decision_id) or {}
        selectionne = decision.model_id
        physique = details.get("ressources") or getattr(task, "ressources_physiques", None) or {}
        energie = details.get("energie") or {}
        sortie: dict[str, Any] = {
            "at": time.time(), "executed_model": executed_model,
            "executed_runtime": runtime_id, "success": bool(success),
            "cause": cause or "", "imputable": bool(success) or _imputable(cause or ""),
            "duration_ms": round(float(duration_ms or 0.0), 1),
            "completion_tokens": int(completion_tokens or 0),
            "tokens_reported": bool(completion_tokens),
            "physical": physique, "energy": energie,
        }
        if executed_model and selectionne and executed_model != selectionne:
            sortie["override"] = {"selected": selectionne, "executed": executed_model,
                                  "reason": details.get("override_reason")
                                  or "remplacé à l'exécution (garde agentique ou fenêtre)"}

        apprentissage: dict[str, Any] = {}
        profil_avant = self._profil(executed_model)
        if self._profiler is not None and executed_model and task_type is not None:
            self._profiler.update_performance(ModelPerformanceRecord(
                model_id=executed_model, task_type=task_type,
                duration_ms=round(duration_ms), tokens_used=completion_tokens,
                success=success, error_type=cause,
            ))
            profil_apres = self._profil(executed_model)
            if profil_avant or profil_apres:
                apprentissage["profile"] = {"model": executed_model, "before": profil_avant,
                                            "after": profil_apres}

        conf = (getattr(decision, "served", None) or {}) if executed_model == selectionne else {}
        exclusif = physique.get("exclusif") is True
        try:
            agg = _measures.record_execution(
                self._store, model=executed_model,
                runtime=runtime_id or str(getattr(getattr(decision, "runtime", ""), "value", "") or ""),
                quantization=(conf or {}).get("weights_quantization"),
                num_ctx=getattr(decision, "num_ctx", None) if executed_model == selectionne else None,
                fingerprint=(conf or {}).get("fingerprint"), success=success,
                imputable=sortie["imputable"], duration_ms=duration_ms,
                completion_tokens=completion_tokens,
                vram_peak_bytes=(physique.get("vram_machine_pic_octets") if exclusif else None),
                energy_j=(energie.get("energy_j") if exclusif else None),
                energy_per_token_j=(energie.get("energy_j_per_token") if exclusif else None))
            apprentissage["config_measure"] = {"key": agg["key"], "executions": agg["n"]}
        except Exception:
            logger.debug("mesure de configuration non enregistrée", exc_info=True)

        tt = (donnees.get("task") or {}).get("task_type") or (task_type.value if task_type else "")
        try:
            self._store.add_relation(REL_MODEL_USED_FOR_TASK, executed_model, tt,
                                     {"success": bool(success), "decision_id": decision.decision_id,
                                      "imputable": sortie["imputable"]})
            apprentissage["relation"] = REL_MODEL_USED_FOR_TASK
            self._renforcer_regle(tt, executed_model, success, sortie["imputable"])
            apprentissage["rule"] = f"task:{tt}"
        except Exception:
            logger.debug("relation d'usage non écrite", exc_info=True)

        historiques = self._store.decisions(limit=FENETRE_HISTORIQUE, with_outcome=True,
                                            kinds=("primary", "retry", "cloud_fallback"))
        cache_hist: dict[tuple[str, str], dict[str, Any]] = {}

        def _hist(model: str, ttype: str) -> dict[str, Any]:
            if (model, ttype) not in cache_hist:
                cache_hist[(model, ttype)] = historique(historiques, model, ttype)
            return cache_hist[(model, ttype)]

        shadows = self._store.shadows(decision_id=decision.decision_id)
        regret = evaluer_regret({**donnees, "candidates": donnees.get("candidates") or []},
                                sortie, _hist, shadows=[s for s in shadows if s.get("comparable")])
        sortie["regret"] = regret
        for opp in regret.get("opportunities") or []:
            if opp["basis"] == "shadow_measured":
                self._store.add_relation(REL_MODEL_OUTPERFORMED_MODEL, opp["model"], executed_model,
                                         {"kind": opp["kind"], "task_type": tt,
                                          "basis": "shadow_measured", "decision_id": decision.decision_id})

        derive = None
        try:
            derive = _drift.detect_behavioral(self._store, executed_model,
                                              [d for d in historiques
                                               if (d.get("outcome") or {}).get("executed_model") == executed_model])
        except Exception:
            logger.debug("dérive comportementale non évaluée", exc_info=True)
        if derive:
            apprentissage["drift"] = derive["drift_id"]
            self._emit("intelligence.drift_detected", derive)

        sortie["learning"] = apprentissage
        self._store.save_outcome(decision.decision_id, sortie)
        with self._lock:
            self._calibration = None
        self._emit("intelligence.outcome_recorded", {
            "decision_id": decision.decision_id, "model": executed_model,
            "success": bool(success), "regret": regret.get("regret"),
            "basis": regret.get("basis")})
        if self._shadow is not None:
            try:
                self._shadow.consider(decision, donnees, sortie)
            except Exception:
                logger.debug("shadow non planifié", exc_info=True)
        return sortie

    def _profil(self, model: str) -> Optional[dict[str, Any]]:
        if self._profiler is None or not model:
            return None
        p = self._profiler.get_profile(model)
        if p is None:
            return None
        return {"success_rate": round(p.success_rate, 4), "total_runs": p.total_runs,
                "tokens_per_second": round(p.tokens_per_second, 2)}

    def _renforcer_regle(self, task_type: str, model: str, success: bool, imputable: bool) -> None:
        """Règle procédurale « pour ce type de tâche, ce modèle » : compteurs
        réels de succès et d'échecs imputables. Elle documente ce qui marche
        — elle ne décide pas : le score reste la seule autorité."""
        if not task_type or not model:
            return
        motif = f"task:{task_type}"
        regle = self._store.rule(motif) or {"pattern": motif, "task_type": task_type,
                                            "models": {}, "created_at": time.time()}
        stats = regle["models"].setdefault(model, {"successes": 0, "failures": 0})
        if success:
            stats["successes"] += 1
        elif imputable:
            stats["failures"] += 1
        juges = {m: s for m, s in regle["models"].items() if s["successes"] + s["failures"] >= 3}
        regle["best_model"] = (max(juges, key=lambda m: juges[m]["successes"]
                                   / (juges[m]["successes"] + juges[m]["failures"]))
                               if juges else None)
        regle["updated_at"] = time.time()
        self._store.save_rule(motif, regle)

    # ── lire ─────────────────────────────────────────────────────────

    def calibration(self) -> dict[str, Any]:
        with self._lock:
            if self._calibration is not None and time.monotonic() - self._calibration_at < CALIBRATION_TTL_S:
                return self._calibration
        decisions = self._store.decisions(limit=FENETRE_HISTORIQUE, with_outcome=True,
                                          kinds=("primary", "retry", "cloud_fallback"))
        rapport = _calibration.calibrer(_calibration.paires(decisions))
        with self._lock:
            self._calibration, self._calibration_at = rapport, time.monotonic()
        return rapport

    def routing_health(self) -> dict[str, Any]:
        decisions = self._store.decisions(limit=FENETRE_HISTORIQUE, with_outcome=True,
                                          kinds=("primary", "retry", "cloud_fallback"))
        sante = sante_du_routage(decisions)
        overrides = sum(1 for d in decisions if (d.get("outcome") or {}).get("override"))
        sante["overrides"] = overrides
        sante["override_rate"] = round(overrides / len(decisions), 3) if decisions else None
        reussis = [d for d in decisions if (d.get("outcome") or {}).get("success")]
        sante["success_rate"] = round(len(reussis) / len(decisions), 3) if decisions else None
        return sante

    def learning_trend(self, buckets: int = 4) -> list[dict[str, Any]]:
        """Taux de réussite et regret par tranche chronologique de décisions
        jugées — la seule réponse mesurée à « Hermes s'améliore-t-il ? »."""
        decisions = list(reversed(self._store.decisions(
            limit=FENETRE_HISTORIQUE, with_outcome=True, kinds=("primary", "retry", "cloud_fallback"))))
        if not decisions:
            return []
        taille = max(1, len(decisions) // buckets)
        tranches = []
        for i in range(0, len(decisions), taille):
            lot = decisions[i:i + taille]
            reussis = sum(1 for d in lot if d["outcome"].get("success"))
            regrets = [d["outcome"]["regret"]["regret"] for d in lot
                       if (d["outcome"].get("regret") or {}).get("regret") is not None]
            tranches.append({
                "from": lot[0]["created_at"], "to": lot[-1]["created_at"], "decisions": len(lot),
                "success_rate": round(reussis / len(lot), 3),
                "mean_regret": round(sum(regrets) / len(regrets), 3) if regrets else None,
            })
        return tranches

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(topic, payload, severity="info")
        except Exception:
            logger.debug("événement d'intelligence non émis", exc_info=True)


__all__ = ["DecisionService", "REL_MODEL_OUTPERFORMED_MODEL",
           "REL_MODEL_RECOMMENDED_BY_CONTEXT", "REL_MODEL_USED_FOR_TASK"]
