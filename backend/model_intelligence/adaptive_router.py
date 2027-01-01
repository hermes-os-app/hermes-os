"""Adaptive Model Router for Hermes OS (HOS-065).

Selects the best model, runtime, and configuration for each task
based on model profiles, performance history, and resource constraints.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable

from .model_intelligence_models import (
    ModelDecision,
    ModelPerformanceRecord,
    ModelProfile,
    Quantization,
    RuntimeBackend,
    TaskContext,
    TaskType,
)
from backend.benchmark_suite.evidence import QualificationStatus
from backend.core.keyword_matching import any_whole_word

from .model_predictor import ModelPredictor
from .model_profiler import ModelProfiler
from .model_runtime_optimizer import ModelRuntimeOptimizer
from .pareto import etiquettes, frontiere
from .performance_analyzer import PerformanceAnalyzer
from .served_config import context_windows
from .served_config import served_configuration as _served_configuration

logger = logging.getLogger(__name__)


#: ``(role_name, model_tag) -> QualificationVerdict`` (backend.benchmark_suite.
#: qualification) — see ``set_evidence_gate()``. Typed loosely to avoid a
#: module-level import of ``qualification.py`` itself (only its
#: ``QualificationVerdict.status`` is read); ``QualificationStatus`` alone is
#: imported since every gate check compares against it directly.
EvidenceGate = Callable[[str, str], Any]

#: A candidate must never be silently recommended in either of these states
#: when the caller marked its task ``require_qualified`` — see recommend()'s
#: qualification filter and its docstring.
_NOT_ELIGIBLE = frozenset({
    QualificationStatus.DISQUALIFIED, QualificationStatus.NOT_MEASURED,
    QualificationStatus.UNKNOWN,
})


@dataclass(frozen=True)
class CloudGate:
    """What AdaptiveRouter needs to consider a cloud (OpenRouter free-model)
    escalation, injected so it never depends on Aegis or OpenRouter directly
    — see ``set_cloud()`` and model_intelligence/routes.py's ``_get_router()``.

    ``authorized``/``has_quota`` are cheap/cached by the caller (Aegis's
    evaluate() is pure/local; CloudModelCatalog.has_budget() caches its own
    /key check) — recommend() may call either once per candidate task, so
    neither should perform a slow network call directly. ``refresh_catalog``
    is the one call allowed to be slow the *first* time (CloudModelCatalog's
    own TTL makes every call after that a no-op) — deliberately triggered
    from here, on first real cloud-eligible recommendation, rather than
    blocking process bootstrap for a discovery call that a purely-local
    deployment would never need.
    """

    authorized: Callable[[], bool]
    has_quota: Callable[[], bool]
    refresh_catalog: Callable[[], None]


def _rejet(profile: ModelProfile, code: str, raison: str) -> dict:
    return {"model_id": profile.model_id, "code": code, "reason": raison}


def _sans_prefixe_cloud(modele: str) -> str:
    """`openrouter:x/y:free` et `x/y:free` nomment le même modèle cloud."""
    m = (modele or "").strip()
    return m[len("openrouter:"):] if m.lower().startswith("openrouter:") else m


class AdaptiveRouter:
    """L'autorité cognitive du routage : quel modèle, sous quelle fenêtre,
    pour cette tâche.

    Il ne réserve rien (le Broker matérialise la réservation), n'admet rien
    (`ResourceManager` décide de ce qui tient physiquement) et ne choisit
    pas le runtime d'exécution (Hermes Agent sur le chemin missionnel,
    `ral.arbitrage` pour la précédence). Chaque appel à `recommend` produit
    **une** décision complète — candidats, rejets, Pareto, fenêtres,
    configuration servie — que `DecisionService` journalise et réutilise
    pour toute l'exécution.
    """

    def __init__(self, profiler: ModelProfiler | None = None,
                 analyzer: PerformanceAnalyzer | None = None,
                 predictor: ModelPredictor | None = None,
                 cloud: CloudGate | None = None,
                 runtime_optimizer: ModelRuntimeOptimizer | None = None,
                 evidence_gate: EvidenceGate | None = None) -> None:
        self._profiler = profiler or ModelProfiler()
        self._analyzer = analyzer or PerformanceAnalyzer()
        self._predictor = predictor or ModelPredictor()
        self._cloud = cloud
        self._runtime_optimizer = runtime_optimizer
        self._evidence_gate = evidence_gate
        self._lock = threading.RLock()
        self._decisions: list[ModelDecision] = []
        self._max_history = 500
        # `model -> Optional[bool]` : verdict agentique mesuré (T-29). None
        # (défaut) : aucun filtre agentique, comportement d'avant.
        self._agentic_verdict: Callable[[str], Any] | None = None
        # `model -> Optional[dict]` : la configuration mesurée la plus
        # échantillonnée (`config_measures.best_measured`). None : aucune.
        self._measured_config: Callable[[str], Any] | None = None
        # `model -> dict` : la configuration servie (`served_config`).
        # Injectable pour les tests ; le défaut lit le catalogue.
        self._served_config: Callable[[str], dict] | None = None

    def set_agentic_verdict(self, verdict: Callable[[str], Any] | None) -> None:
        self._agentic_verdict = verdict

    def set_measured_config(self, provider: Callable[[str], Any] | None) -> None:
        self._measured_config = provider

    def set_served_config(self, provider: Callable[[str], dict] | None) -> None:
        self._served_config = provider

    def set_cloud(self, cloud: CloudGate | None) -> None:
        """Wire (or clear) cloud escalation after construction — mirrors the
        set_model_adapter()/set_runtime_orchestrator() pattern the bootstrap
        already uses elsewhere. None (the default) keeps recommend() 100%
        local, unchanged from before this feature existed."""
        self._cloud = cloud

    def set_evidence_gate(self, evidence_gate: EvidenceGate | None) -> None:
        """Wire (or clear) Benchmark Suite qualification (Phase 4) after
        construction, same pattern as ``set_cloud``/``set_runtime_optimizer``.
        None (the default) makes every ``require_qualified`` task fall back
        to the pre-Phase-4 ranking unfiltered — see ``_filter_qualified``:
        a caller cannot opt into a gate that was never wired."""
        self._evidence_gate = evidence_gate

    def _filter_qualified(self, profiles: list[ModelProfile], task: TaskContext,
                          rejected: list[dict] | None = None) -> list[ModelProfile]:
        """Drop DISQUALIFIED/NOT_MEASURED/UNKNOWN candidates when the task
        both names a benchmark_role and sets require_qualified — a no-op in
        every other case (no role named, gate not required, or no gate
        wired), which is what keeps this filter from changing any existing
        caller's behaviour."""
        if not task.require_qualified or not task.benchmark_role or self._evidence_gate is None:
            return profiles
        kept = []
        for profile in profiles:
            try:
                verdict = self._evidence_gate(task.benchmark_role, profile.model_id)
                status = verdict.status
            except Exception:
                logger.debug("evidence gate failed for %s/%s", task.benchmark_role,
                            profile.model_id, exc_info=True)
                status = QualificationStatus.UNKNOWN
            if status not in _NOT_ELIGIBLE:
                kept.append(profile)
            elif rejected is not None:
                rejected.append(_rejet(profile, "NOT_QUALIFIED",
                                       f"rôle {task.benchmark_role!r} : {getattr(status, 'value', status)}"))
        return kept

    def _filter_contexte(self, profiles: list[ModelProfile], task: TaskContext,
                         rejected: list[dict] | None = None) -> list[ModelProfile]:
        """Drop candidates whose catalogued context ceiling is below what
        the task's runtime requires (smoke test 2026-10-07: Hermes Agent
        handed `lightonocr-2-1b`, 8192 max, for a 64K requirement).

        The ceiling — not ``profile.context_window``, which is the *role's*
        operational num_ctx: `lfm2.5-2.6b-125k` routes at 32768 but serves
        up to 128000, and rejecting it on the role's number would be a
        false refusal. Unknown ceiling (not llama.cpp-catalogued) is kept,
        same reason. No-op when the task names no requirement."""
        if not task.contexte_requis:
            return profiles
        from backend.runtime.capacite_contexte import evaluer

        kept = []
        for p in profiles:
            verdict = evaluer(p.model_id, int(task.contexte_requis))
            if verdict.compatible:
                kept.append(p)
            elif rejected is not None:
                rejected.append(_rejet(p, verdict.code or "CONTEXT", verdict.raison))
        return kept

    def _filter_agentique(self, profiles: list[ModelProfile], task: TaskContext,
                          rejected: list[dict]) -> list[ModelProfile]:
        """Écarter ce qui est **mesuré** incapable de piloter Hermes Agent.

        Seul un verdict `False` écarte : un modèle jamais sondé reste
        candidat (T-29 — échanger un inconnu contre un autre ne réduit
        aucun risque). Avant ce filtre, le routeur choisissait un modèle
        que l'exécuteur remplaçait ensuite : deux décisions pour une tâche,
        et le journal ne disait que la première."""
        if task.runtime_cible != "hermes-agent" or self._agentic_verdict is None:
            return profiles
        kept = []
        for p in profiles:
            try:
                verdict = self._agentic_verdict(p.model_id)
            except Exception:
                verdict = None
            if verdict is False:
                rejected.append(_rejet(p, "AGENTIC_MEASURED_INCAPABLE",
                                       "mesuré incapable de piloter la boucle d'outils de Hermes Agent"))
            else:
                kept.append(p)
        return kept

    def set_runtime_optimizer(self, runtime_optimizer: ModelRuntimeOptimizer | None) -> None:
        """Wire (or clear) the real model+runtime+quantization co-optimizer
        (HOS-071 Phase D). ModelRuntimeOptimizer already existed with real,
        working combinatorial scoring across every viable runtime/
        quantization pair — it was simply never consulted by recommend(),
        which picked runtime and quantization with two small, independent
        heuristics instead (_select_runtime/_select_quantization below).
        None (the default) keeps those heuristics, unchanged."""
        self._runtime_optimizer = runtime_optimizer

    def recommend(self, task: TaskContext, *, allow_cloud: bool = True) -> ModelDecision:
        """Recommend the best model for a given task context.

        Local-first by construction: a cloud (OpenRouter free-model) profile
        is only even considered when no local model is viable for this task,
        or the task explicitly opted in (``task.cloud_escalation_allowed`` —
        mirrors how reasoning_escalation/advanced_analysis are deliberate,
        named local tiers rather than something a heuristic silently
        triggers). Even then, cloud is used only if Aegis authorizes it and
        real quota remains right now — otherwise this falls straight through
        to the same local ranking as before, which is the automatic
        cloud-exhausted-or-unauthorized -> local fallback.
        """
        # chat_capable excludes embedding-only models (nomic-embed-text):
        # Ollama's /api/chat returns 400 for them. Found by actually running
        # a mission through this recommendation end to end — every other
        # ranking signal starts at its neutral untrained default, so the
        # smallest-VRAM embedding model was winning every single time.
        #
        # Chantier Intelligence (2026-10-09) : chaque filtre **dit** ce qu'il
        # écarte et pourquoi (`rejected`). Avant, un candidat disparaissait
        # sans trace, et « pourquoi pas ce modèle ? » n'avait pas de réponse.
        rejected: list[dict] = []
        local_profiles = []
        for p in self._profiler.list_profiles():
            if RuntimeBackend.OPENROUTER in p.available_backends:
                continue  # candidat cloud, classé à part plus bas
            if not p.chat_capable:
                rejected.append(_rejet(p, "NOT_CHAT_CAPABLE",
                                       "modèle d'embedding — /api/chat le refuse"))
                continue
            local_profiles.append(p)
        if task.exclude_models:
            restants = [p for p in local_profiles if p.model_id not in task.exclude_models]
            if restants:
                rejected.extend(_rejet(p, "EXCLUDED_AFTER_FAILURE",
                                       "vient d'échouer sur cette tâche — une reprise essaie un autre modèle")
                                for p in local_profiles if p.model_id in task.exclude_models)
                local_profiles = restants
        # Phase 4 — a no-op unless task.require_qualified and a role are
        # both set (see _filter_qualified): applied here, before VRAM
        # viability, so it also constrains the fallback-to-smallest path
        # below and _fallback_decision's own floor, not just the main
        # ranked recommendation.
        local_profiles = self._filter_qualified(local_profiles, task, rejected)
        local_profiles = self._filter_contexte(local_profiles, task, rejected)
        local_profiles = self._filter_agentique(local_profiles, task, rejected)
        records = self._get_records_for_task(task.task_type)

        # Filter by VRAM — local candidates only; cloud profiles carry no
        # local VRAM cost and are ranked separately below.
        local_viable = []
        for p in local_profiles:
            if p.vram_required_mb <= task.max_vram_mb:
                local_viable.append(p)
            else:
                rejected.append(_rejet(p, "VRAM_OVER_BUDGET",
                                       f"empreinte déclarée {p.vram_required_mb} Mo > "
                                       f"{task.max_vram_mb} Mo libres"))

        cloud_eligible = allow_cloud and self._cloud is not None and (
            not local_viable or task.cloud_escalation_allowed or task.cloud_prefere
        )
        if cloud_eligible:
            cloud_decision = self._try_cloud_recommendation(
                task, records, no_local_viable=not local_viable,
            )
            if cloud_decision is not None:
                cloud_decision.rejected = rejected
                self._log_decision(cloud_decision)
                return cloud_decision
            # Cloud unavailable right now (unauthorized, no quota, or no
            # cloud profiles registered) — fall through to local exactly as
            # if allow_cloud had been False. This is the automatic
            # cloud-exhausted -> local fallback requirement.

        viable = local_viable
        if not viable:
            # Fallback: find the smallest local model that can fit
            viable = sorted(local_profiles, key=lambda p: p.vram_required_mb)
            if not viable:
                decision = self._fallback_decision(task)
                decision.rejected = rejected
                self._log_decision(decision)
                return decision

        # Rank using predictor
        ranked = self._predictor.rank_models(viable, records, task)
        if not ranked:
            decision = self._fallback_decision(task)
            decision.rejected = rejected
            self._log_decision(decision)
            return decision
        classes = {r["model_id"] for r in ranked}
        rejected.extend(_rejet(p, "LATENCY_OVER_BUDGET",
                               f"latence prédite au-delà de {task.max_latency_ms} ms")
                        for p in viable if p.model_id not in classes)

        best = self._preference_du_plan(ranked, task) or ranked[0]
        profile = self._profiler.get_profile(best["model_id"])
        candidates = self._decrire_candidats(ranked, records)
        pareto = frontiere(candidates)
        for c in candidates:
            c["tags"] = etiquettes(c["model_id"], pareto)

        alternatives = []
        for alt in [r for r in ranked if r["model_id"] != best["model_id"]][:3]:
            alternatives.append({
                "model_id": alt["model_id"],
                "name": alt["name"],
                "score": alt["score"],
                "reason": alt.get("reason", ""),
                "tags": etiquettes(alt["model_id"], pareto),
            })

        decision = ModelDecision(
            model_id=best["model_id"],
            model_name=best["name"],
            runtime=RuntimeBackend.OLLAMA,
            quantization=Quantization.Q4_K_M,
            confidence=best["confidence"],
            reason=best["reason"],
            alternatives=alternatives,
            estimated_latency_ms=best["estimated_latency_ms"],
            estimated_tokens_per_second=best["estimated_tps"],
            estimated_vram_mb=best["estimated_vram_mb"],
            task_context=task,
            num_ctx=profile.context_window if profile else 0,
            policy_version=self._analyzer.policy.version,
            candidates=candidates,
            rejected=rejected,
            pareto=pareto,
        )
        self._materialiser(decision, profile, task)

        self._log_decision(decision)
        return decision

    def _decrire_candidats(self, ranked: list[dict],
                           records: list[ModelPerformanceRecord]) -> list[dict]:
        """Chaque candidat classé, avec la décomposition de son score par
        l'unique formule et ses dimensions Pareto (`None` = non mesuré)."""
        candidats = []
        for r in ranked:
            profile = self._profiler.get_profile(r["model_id"])
            if profile is None:
                continue
            model_records = [x for x in records if x.model_id == profile.model_id]
            breakdown = self._analyzer.score_breakdown(profile, model_records)
            facteurs = breakdown["factors"]
            mesure = None
            if self._measured_config is not None:
                try:
                    mesure = self._measured_config(profile.model_id)
                except Exception:
                    mesure = None
            jpt = (mesure or {}).get("energy_j_per_token")
            candidats.append({
                "model_id": r["model_id"], "score": r["score"],
                "task_score": r.get("task_score"), "confidence": r["confidence"],
                "general_score": round(breakdown["score"], 4),
                "factors": facteurs, "coverage": breakdown["coverage"],
                "dims": {
                    "quality": facteurs["quality"]["value"],
                    "speed": facteurs["speed"]["value"],
                    "reliability": facteurs["reliability"]["value"],
                    "resource_efficiency": facteurs["resource_efficiency"]["value"],
                    # 1/(1+J/jeton) : seul l'ordre compte pour Pareto ; None
                    # sans capteur ou sans run exclusif — NO SENSOR ≠ 0.
                    "energy_efficiency": round(1.0 / (1.0 + jpt), 4) if jpt is not None else None,
                },
                "measured": mesure,
                "reason": r.get("reason", ""),
            })
        return candidats

    def _materialiser(self, decision: ModelDecision, profile: ModelProfile | None,
                      task: TaskContext) -> None:
        """Runtime, quantification et fenêtre : ce qui sera **servi**.

        Pour un modèle du catalogue llama.cpp, la quantification est celle
        du GGUF et le runtime est llama.cpp — aucune heuristique ne les
        « choisit ». L'optimiseur heuristique ne répond que pour un tag
        hors catalogue, et la décision le dit (`quantization_source`)."""
        conf: dict = {}
        try:
            conf = (self._served_config or _served_configuration)(decision.model_id) or {}
        except Exception:
            logger.debug("configuration servie illisible pour %s", decision.model_id, exc_info=True)
        decision.served = conf
        if conf.get("source") == "catalogue llamacpp":
            decision.runtime = RuntimeBackend.LLAMACPP
            decision.served_quantization = conf.get("weights_quantization")
            try:
                decision.quantization = Quantization((decision.served_quantization or "").lower())
            except ValueError:
                decision.quantization = Quantization.OTHER
            decision.quantization_source = "gguf"
        else:
            decision.runtime, decision.quantization = self._select_runtime_and_quantization(profile, task)
            decision.quantization_source = "estimated_heuristic"

        # Fenêtres. `served` dépend du runtime qui exécute : Hermes Agent
        # se voit servir le contexte d'agent du catalogue ; un appel direct,
        # le `num_ctx` opérationnel du rôle — l'élargir alourdirait le
        # cache KV sans raison.
        servi_base = (conf.get("served_context") if task.runtime_cible == "hermes-agent"
                      else (profile.context_window if profile else None))
        fenetres = context_windows({**conf, "served_context": servi_base}, task.contexte_requis)
        decision.context = fenetres
        if fenetres.get("effective"):
            decision.num_ctx = int(fenetres["effective"])

        mesure = next((c.get("measured") for c in decision.candidates
                       if c["model_id"] == decision.model_id), None)
        if mesure and mesure.get("sufficient"):
            decision.estimates_source = "MEASURED"
            if mesure.get("tokens_per_second"):
                decision.estimated_tokens_per_second = mesure["tokens_per_second"]
            if mesure.get("avg_duration_ms"):
                decision.estimated_latency_ms = int(mesure["avg_duration_ms"])

    def _preference_du_plan(self, ranked: list[dict], task: TaskContext) -> dict | None:
        """Le modèle de rôle du planificateur, quand rien de mesuré ne le
        contredit.

        Sans note mesurée (`task_scores`, versées depuis le magasin de
        bancs par `profils_mesures`), le classement ne dispose que de la
        vitesse, de la fiabilité et de l'empreinte — et la fiabilité n'est
        que « a rendu sans erreur », pas « a produit le livrable ». Mesuré
        le 2026-10-07 sur cette machine, magasin de bancs vide :
        lfm2.5-8b (0,78) battait le 27B (0,45) sur **tous** les types de
        tâche, faute de débit enregistré pour le second ; une mission
        « site vitrine » entière a tourné sur lfm2.5, sans un appel
        d'outil, et a rendu six tâches « terminées » au-dessus d'un
        workspace vide. Le choix par rôle, lui, vient des campagnes de
        mesure. Dès qu'une note mesurée existe pour ce type de tâche, le
        classement reprend la main.
        """
        if not task.modele_prefere:
            return None
        choisi = next((r for r in ranked if r["model_id"] == task.modele_prefere), None)
        if choisi is None:
            # Pas viable ici (VRAM, fenêtre, qualification) : le
            # classement décide, comme avant.
            return None
        cle = task.task_type.value
        for r in ranked:
            profil = self._profiler.get_profile(r["model_id"])
            if profil is not None and cle in (profil.task_scores or {}):
                return None
        return {**choisi, "reason": (
            f"modèle de rôle du plan — aucune note mesurée ne départage "
            f"les candidats pour « {cle} »")}

    def _try_cloud_recommendation(
        self, task: TaskContext, records: list[ModelPerformanceRecord],
        *, no_local_viable: bool,
    ) -> ModelDecision | None:
        """None means "cloud isn't a real option right now" — every caller
        treats that as "fall through to local", never as an error."""
        assert self._cloud is not None
        try:
            # The one call here allowed to be slow the first time — see
            # CloudGate's docstring. Read profiles fresh afterwards (not a
            # snapshot from before this call) so a first-time discovery is
            # actually visible to this same recommendation.
            self._cloud.refresh_catalog()
        except Exception:
            logger.debug("cloud catalogue refresh failed", exc_info=True)

        cloud_profiles = [p for p in self._profiler.list_profiles()
                          if p.chat_capable and RuntimeBackend.OPENROUTER in p.available_backends]
        if not cloud_profiles:
            return None
        try:
            if not self._cloud.authorized():
                return None
            if not self._cloud.has_quota():
                return None
        except Exception:
            # A broken gate must not crash recommend() — it must behave as
            # if cloud were simply unavailable, same as no quota/no auth.
            return None

        ranked = self._predictor.rank_models(cloud_profiles, records, task)
        if not ranked:
            return None

        best = ranked[0]
        if task.modele_cloud_prefere:
            # Le modèle nommé par la politique ou l'exécution, s'il est
            # parmi les candidats cloud réellement servis.
            voulu = _sans_prefixe_cloud(task.modele_cloud_prefere)
            best = next((r for r in ranked if _sans_prefixe_cloud(r["model_id"]) == voulu), best)
        profile = self._profiler.get_profile(best["model_id"])
        alternatives = [
            {"model_id": alt["model_id"], "name": alt["name"],
             "score": alt["score"], "reason": alt.get("reason", "")}
            for alt in ranked if alt["model_id"] != best["model_id"]
        ][:3]
        reason = best.get("reason") or "task fit"
        why = ("no local model was viable" if no_local_viable
               else task.raison_routage or "task opted in")
        return ModelDecision(
            model_id=best["model_id"],
            model_name=best["name"],
            runtime=RuntimeBackend.OPENROUTER,
            quantization=Quantization.NONE,
            confidence=best["confidence"],
            reason=f"cloud escalation ({reason}) — {why}",
            alternatives=alternatives,
            estimated_latency_ms=best["estimated_latency_ms"],
            estimated_tokens_per_second=best["estimated_tps"],
            estimated_vram_mb=0,
            task_context=task,
            num_ctx=profile.context_window if profile else 0,
        )

    def recommend_for_text(self, task_description: str,
                           language: str = "python",
                           max_vram_mb: int = 8192,
                           *, allow_cloud: bool = True,
                           task_type_hint: TaskType | str | None = None,
                           contexte_requis: int | None = None,
                           modele_prefere: str | None = None,
                           runtime_cible: str | None = None,
                           exclude_models: tuple[str, ...] = (),
                           routage: Any = None) -> ModelDecision:
        """Recommend model from a text description of the task.

        ``task_type_hint``: a caller-supplied, already-structured task type
        (e.g. a mission node's own ``type`` field, HOS-070) takes priority
        over re-inferring one from keyword-matching ``task_description`` —
        found via audit that a real, more precise signal existed and was
        silently discarded in favour of a weaker one. Falls back to keyword
        inference when absent or unrecognised, unchanged from before.
        """
        if task_type_hint:
            try:
                task_type = (task_type_hint if isinstance(task_type_hint, TaskType)
                            else TaskType(task_type_hint))
            except ValueError:
                task_type = self._infer_task_type(task_description)
        else:
            task_type = self._infer_task_type(task_description)
        complexity = self._infer_complexity(task_description)
        task = TaskContext(
            task_type=task_type,
            complexity=complexity,
            language=language,
            max_vram_mb=max_vram_mb,
            contexte_requis=contexte_requis,
            modele_prefere=modele_prefere or None,
            runtime_cible=runtime_cible,
            exclude_models=tuple(exclude_models or ()),
        )
        if routage is not None:
            # `(Politique, Preference)` de `ral/routage_hybride` : la seule
            # entrée de la politique dans le routeur. Elle peut interdire ou
            # préférer le cloud ; elle ne classe aucun modèle.
            from backend.ral import routage_hybride

            pol, pref = routage
            choix = routage_hybride.choisir(pol, task_type=task_type.value, complexite=complexity,
                                            contexte_requis=contexte_requis, pref=pref)
            allow_cloud = allow_cloud and choix.autoriser_cloud
            task.cloud_prefere = choix.preferer_cloud
            task.modele_cloud_prefere = choix.modele_cloud
            task.raison_routage = choix.raison
        decision = self.recommend(task, allow_cloud=allow_cloud)
        if routage is not None and task.raison_routage:
            decision.reason = f"{decision.reason} [routage : {task.raison_routage}]"
        return decision

    def _select_runtime_and_quantization(
        self, profile: ModelProfile | None, task: TaskContext,
    ) -> tuple[RuntimeBackend, Quantization]:
        """The real combinatorial search (HOS-071 Phase D) when
        ModelRuntimeOptimizer is wired — every viable runtime/quantization
        pair, scored together against this task's real VRAM ceiling, not
        two independent single-shot heuristics guessing at each dimension
        separately. Falls back to those heuristics when unwired (bare
        construction, hermetic tests) or when the optimizer finds nothing
        viable (e.g. profile has no available_backends registered)."""
        if self._runtime_optimizer is not None and profile is not None:
            best = self._runtime_optimizer.get_best(
                profile, task, system_vram_mb=task.max_vram_mb, has_gpu=True,
            )
            if best is not None:
                return best.runtime, best.quantization
        return self._select_runtime(profile, task), self._select_quantization(profile, task)

    def _select_runtime(self, profile: ModelProfile | None,
                        task: TaskContext) -> RuntimeBackend:
        if not profile or not profile.available_backends:
            return RuntimeBackend.OLLAMA
        backends = profile.available_backends
        if task.priority == "high" and RuntimeBackend.VLLM in backends:
            return RuntimeBackend.VLLM
        return backends[0]

    def _select_quantization(self, profile: ModelProfile | None,
                              task: TaskContext) -> Quantization:
        if not profile:
            return Quantization.Q4_K_M
        if task.max_vram_mb < profile.vram_required_mb * 0.7:
            return Quantization.Q4_0
        if task.max_vram_mb < profile.vram_required_mb * 0.9:
            return Quantization.Q4_K_M
        if task.priority == "high":
            return Quantization.F16
        return Quantization.Q5_K_M

    def _infer_task_type(self, text: str) -> TaskType:
        # Chantier Laya (2026-09-27) : `mot in text_lower` est un test de
        # sous-chaîne, pas de mot — "fix" matchait "prefix", "doc"
        # matchait "document", "check" matchait à peu près tout ce qui
        # contient ces lettres. `any_whole_word` (backend/core/
        # keyword_matching.py) exige une frontière de mot des deux côtés.
        #
        # Chantier Laya, repli Mission : les règles explicites du résolveur
        # commun (backend/core/task_type_resolver.py, celles de Chat et
        # Voice) passent d'abord, traduites en `TaskType`. Les mots-clés
        # ci-dessous ne jugent plus que ce que ces règles ne savent pas
        # traduire. Laya n'est pas appelé ici : ce chemin sert `model_for`
        # à chaque tâche, et un appel réseau par tâche n'y a pas sa place.
        from backend.core.task_type_resolver import classify_by_rules
        from .correspondance_types import task_type_depuis_routage

        regle = classify_by_rules(text)
        traduit = task_type_depuis_routage(regle[0]) if regle else None
        if traduit:
            return TaskType(traduit)
        text_lower = text.lower()
        # More specific intents first (order matters for keyword overlap)
        if any_whole_word(text_lower, ["debug", "bug", "fix", "error", "erreur"]):
            return TaskType.DEBUG
        if any_whole_word(text_lower, ["refactor", "restructure", "clean up", "clean"]):
            return TaskType.REFACTOR
        if any_whole_word(text_lower, ["review", "revue", "vérifie", "check"]):
            return TaskType.CODE_REVIEW
        if any_whole_word(text_lower, ["reason", "pense", "réfléchis", "logic"]):
            return TaskType.REASONING
        if any_whole_word(text_lower, ["analyse", "analyze", "explain", "comprendre"]):
            return TaskType.ANALYSIS
        if any_whole_word(text_lower, ["optimise", "optimize", "performance"]):
            return TaskType.OPTIMIZATION
        if any_whole_word(text_lower, ["document", "doc", "readme"]):
            return TaskType.DOCUMENTATION
        if any_whole_word(text_lower, ["write", "create", "generate", "implement",
                                        "codage", "crée", "écris", "code"]):
            return TaskType.CODE_GENERATION
        if any_whole_word(text_lower, ["chat", "discute", "parle", "question"]):
            return TaskType.CHAT
        return TaskType.GENERAL

    def _infer_complexity(self, text: str) -> float:
        words = len(text.split())
        if words > 30:
            return 0.8
        if words > 15:
            return 0.5
        return 0.3

    def _get_records_for_task(self, task_type: TaskType) -> list[ModelPerformanceRecord]:
        """G-13 : rendait `[]` en dur, quel que soit l'historique réel —
        `compute_model_score`/`predict_success_probability` calculaient
        alors toujours qualité et fiabilité sur un historique vide.
        `rank_models` filtre par `model_id` avant d'utiliser ces
        enregistrements (plusieurs modèles pour un seul type de tâche)."""
        return self._profiler.get_records_for_task(task_type)

    def _fallback_decision(self, task: TaskContext) -> ModelDecision:
        # This named a fixed model_id ("llama3.2-3b") that has never been
        # installed in any deployment of this project — the one path meant
        # to always succeed recommended a model that could not run. The
        # lightest *real*, chat-capable profile the profiler actually knows
        # about (from config/models.yaml) is the honest fallback: still real
        # if nothing scored above the caller's constraints. chat_capable
        # matters here too — this path is exactly as reachable as recommend()'s
        # main path when every candidate is filtered out by VRAM/latency.
        # Local only, deliberately (not another cloud gate), and every
        # cloud profile carries vram_required_mb=0, which would win min()
        # outright and silently skip the auth/quota checks recommend()
        # otherwise always applies before choosing a cloud model.
        profiles = [p for p in self._profiler.list_profiles()
                   if p.chat_capable and RuntimeBackend.OPENROUTER not in p.available_backends]
        # Phase 4: this floor must not silently hand out a DISQUALIFIED
        # model either — a caller that required qualification and got
        # nothing qualified needs to know that honestly (model_id=""),
        # not receive a disqualified "fallback" it never asked to accept.
        profiles = self._filter_qualified(profiles, task)
        # Same floor discipline for the context requirement: an empty
        # answer (model_id="") is honest, an incompatible "fallback" is not.
        profiles = self._filter_contexte(profiles, task)
        lightest = min(profiles, key=lambda p: p.vram_required_mb) if profiles else None

        reason = "No optimal model found, using the lightest known profile" if lightest else (
            f"No model is QUALIFIED for role {task.benchmark_role!r} — required, none available"
            if task.require_qualified and task.benchmark_role
            else f"NO_COMPATIBLE_MODEL: no model serves the {task.contexte_requis} "
                 "context tokens this task's runtime requires"
            if task.contexte_requis
            else "No model profiles are registered"
        )
        # HOS-2026-09-26 (mega-prompt §5, llama.cpp-first): this used to
        # hardcode RuntimeBackend.OLLAMA regardless of what actually serves
        # `lightest` — the one path meant to always succeed for a local
        # model could report a backend that isn't primary. resolved_backend_for
        # is the same single source of truth task_executor.py and
        # model_runtime_broker.py already use for "who really serves this
        # model" (llama.cpp catalog first, Ollama only when the tag isn't
        # catalogued). Falls back to OLLAMA when there's no model to
        # resolve a backend for (the "nothing available" branch).
        fallback_runtime = RuntimeBackend.OLLAMA
        if lightest:
            from backend.connectors.inference_client import resolved_backend_for
            from backend.core.config import get_settings

            resolved = resolved_backend_for(get_settings(), lightest.model_id)
            fallback_runtime = RuntimeBackend.LLAMACPP if resolved == "llamacpp" else RuntimeBackend.OLLAMA
        return ModelDecision(
            model_id=lightest.model_id if lightest else "",
            model_name=f"{lightest.name} (fallback)" if lightest else "no model available",
            runtime=fallback_runtime,
            quantization=Quantization.Q4_K_M,
            confidence=0.5 if lightest else 0.0,
            reason=reason,
            alternatives=[],
            estimated_vram_mb=lightest.vram_required_mb if lightest else 0,
            task_context=task,
            num_ctx=lightest.context_window if lightest else 0,
        )

    def _log_decision(self, decision: ModelDecision) -> None:
        self._decisions.append(decision)
        if len(self._decisions) > self._max_history:
            self._decisions = self._decisions[-self._max_history:]

    def get_decision_history(self, limit: int = 20) -> list[dict[str, Any]]:
        return [
            {
                "model_id": d.model_id,
                "model_name": d.model_name,
                "runtime": d.runtime.value,
                "confidence": d.confidence,
                "reason": d.reason,
                "estimated_latency_ms": d.estimated_latency_ms,
            }
            for d in self._decisions[-limit:]
        ]
