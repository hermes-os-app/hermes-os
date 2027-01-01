"""Model Profiler for Hermes OS (HOS-065).

Creates and manages profiles for all available models,
tracking performance, resource usage, and task suitability.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from .model_intelligence_models import (
    ModelArchitecture,
    ModelPerformanceRecord,
    ModelProfile,
    PREDEFINED_MODELS,
    Quantization,
    RuntimeBackend,
    TaskType,
    _infer_architecture,
    _infer_parameters_b,
)
from .performance_analyzer import PerformanceAnalyzer

from backend.core.ecriture_atomique import ecrire_texte


#: Les causes d'échec qui disent quelque chose du **modèle** (HOS-231).
#:
#: Courte, et c'est délibéré. Le reste — VRAM, quota, fournisseur, outil,
#: politique, sécurité — décrit la machine, le réseau ou une décision
#: humaine, jamais la compétence de ce qui a été appelé.
#:
#: `contexte` n'y est **pas**, et c'est le cas le mieux documenté :
#: CLAUDE.md dit qu'une réponse tronquée n'est pas une erreur de
#: raisonnement. Le départage de code a coupé qwen3.6-35b en plein milieu
#: et l'a noté comme une faute, alors que c'était le réglage de la
#: fenêtre qui était en cause.
#:
#: `inconnue` n'y est pas non plus. Sur huit défauts de mesure trouvés
#: pendant la construction du catalogue, **cinq produisaient de faux
#: échecs** : attribuer au modèle ce qu'on n'a pas su expliquer est
#: exactement la façon dont on a déjà disqualifié des modèles compétents.
CAUSES_IMPUTABLES_AU_MODELE: frozenset[str] = frozenset({
    "modele", "semantique", "verification",
})


def _imputable_au_modele(cause: str) -> bool:
    """Cet échec dit-il quelque chose de la compétence du modèle ?

    Une cause **vide** compte, et c'est voulu : elle signifie « personne
    n'a transmis de cause », c'est-à-dire un appelant d'avant HOS-231, et
    le comportement d'alors doit être conservé pour lui. Une cause
    `inconnue` ne compte pas : elle signifie qu'on a cherché sans
    trouver, ce qui n'est pas la même phrase.
    """
    if not (cause or "").strip():
        return True
    return cause.strip().lower() in CAUSES_IMPUTABLES_AU_MODELE


class ModelProfiler:
    """Creates, updates, and manages model performance profiles."""

    def __init__(self, analyzer: Any = None) -> None:
        """``analyzer`` (a PerformanceAnalyzer, HOS-071 Phase B): ranking
        (list_profiles/get_top_models) always sorts by its
        compute_model_score() — the one formula that matches the documented
        Quality/Reliability/Speed/Efficiency/Benchmark weights — rather than
        ModelProfile.overall_score's own, separately-maintained property,
        whose per-factor math reads different data (e.g. reliability from
        this profiler's own history vs. success_rate, benchmark from a
        benchmarks list vs. a static field) and can diverge from
        compute_model_score even at identical weights. None (the default)
        builds a private PerformanceAnalyzer rather than falling back to
        that property — callers who share the container's real analyzer
        (routes.py's _get_profiler()) get its real benchmark history too;
        callers who don't (bare construction in tests/other adapters) still
        get the one correct formula, just without cross-model benchmark
        data to draw on.

        Persistence of `_performance_history` (G-13) is opt-in via
        `charger_historique_persiste()`/`persist_history`, called only by
        `routes._get_profiler()`'s shared instance — same reasoning as
        `appliquer_depuis_le_magasin` just above it: several other modules
        construct their own bare `ModelProfiler()` (tests included), and a
        disk read/write in `__init__` or on every `update_performance()`
        would make all of them touch the same on-disk history for a
        service most of them never asked for."""
        self._lock = threading.RLock()
        self._profiles: dict[str, ModelProfile] = {}
        self._performance_history: list[ModelPerformanceRecord] = []
        self._max_history = 1000
        self._analyzer = analyzer or PerformanceAnalyzer()
        self._persister_historique = False
        self._load_predefined()

    def _load_predefined(self) -> None:
        for model_id, data in PREDEFINED_MODELS.items():
            arch = ModelArchitecture(data.get("architecture", "other"))
            quant = Quantization(data.get("quantization", "q4_k_m"))
            backends = [RuntimeBackend(b) for b in data.get("available_backends", ["ollama"])]
            task_scores = data.get("task_scores", {})

            profile = ModelProfile(
                model_id=model_id,
                name=data.get("name", model_id),
                architecture=arch,
                parameters_b=data.get("parameters_b", 0.0),
                quantization=quant,
                vram_required_mb=data.get("vram_required_mb", 0),
                ram_required_mb=data.get("ram_required_mb", 0),
                context_window=data.get("context_window", 4096),
                tokens_per_second=data.get("tokens_per_second", 0.0),
                task_scores=task_scores,
                available_backends=backends,
                tags=data.get("tags", []),
                chat_capable=data.get("chat_capable", True),
            )
            self._profiles[model_id] = profile

    def register_model(self, profile: ModelProfile) -> None:
        with self._lock:
            self._profiles[profile.model_id] = profile

    def sync_catalog(self, ollama_api_url: str, *, timeout: float = 5.0) -> int:
        """Register any locally-installed model not already known — either
        backend (HOS-073, then llama.cpp-primary pass) — before this,
        PREDEFINED_MODELS only ever contained the tags assigned a role in
        config/models.yaml, so a model the user pulled/downloaded manually
        (to try it, or to benchmark it) never appeared in Model
        Intelligence at all: no ranking row, no way to select it for a
        benchmark. Best-effort and silent on failure per backend (either
        being unreachable/uninstalled must not break whatever page
        triggered this). Returns the number of newly-registered profiles.
        """
        return self._sync_llamacpp_catalog() + self._sync_from_ollama(ollama_api_url, timeout=timeout)

    def sync_from_ollama(self, ollama_api_url: str, *, timeout: float = 5.0) -> int:
        """Ollama only, same as always — kept for callers/tests that want
        exactly that. `sync_catalog` is the new, both-backends entry point
        the Cockpit itself now calls; this name would be misleading if it
        started returning llama.cpp counts too."""
        return self._sync_from_ollama(ollama_api_url, timeout=timeout)

    def _sync_llamacpp_catalog(self) -> int:
        """The llama.cpp half of sync_catalog: every catalogued tag not
        already known, from config/models.yaml's `llamacpp:` section
        rather than a runtime call — llama.cpp has no /api/tags-equivalent
        to ask, see runtime/local_models.py's module docstring."""
        from backend.runtime.llamacpp_catalog import list_catalog_tags
        from backend.runtime.local_models import capabilities as llamacpp_capabilities

        new_count = 0
        with self._lock:
            for tag in list_catalog_tags():
                if tag in self._profiles:
                    continue
                caps = llamacpp_capabilities(tag) or {}
                try:
                    arch = ModelArchitecture(_infer_architecture(tag))
                except ValueError:
                    arch = ModelArchitecture.OTHER
                self._profiles[tag] = ModelProfile(
                    model_id=tag,
                    name=tag,
                    architecture=arch,
                    parameters_b=caps.get("parameters_b", _infer_parameters_b(tag)),
                    # No measured campaign for a tag nobody assigned a role
                    # to — 0 is this project's existing "unknown" sentinel
                    # for this field (see _build_predefined_models above),
                    # never a guessed figure.
                    vram_required_mb=0,
                    available_backends=[RuntimeBackend.LLAMACPP],
                    tags=["auto-discovered"],
                    chat_capable=bool(caps.get("chat_capable", True)),
                    context_window=int(caps.get("supported_context") or 8192),
                )
                new_count += 1
        return new_count

    def _sync_from_ollama(self, ollama_api_url: str, *, timeout: float = 5.0) -> int:
        import httpx

        try:
            with httpx.Client(base_url=ollama_api_url.rstrip("/"), timeout=timeout) as client:
                response = client.get("/api/tags")
                response.raise_for_status()
                payload = response.json()
        except Exception:
            return 0

        new_count = 0
        with self._lock:
            for entry in payload.get("models") or []:
                tag = str(entry.get("name") or entry.get("model") or "")
                if not tag or tag in self._profiles:
                    continue
                details = entry.get("details") or {}
                try:
                    arch = ModelArchitecture(_infer_architecture(tag))
                except ValueError:
                    arch = ModelArchitecture.OTHER
                is_embedding = (
                    "embed" in tag.lower()
                    or "embed" in str(details.get("family") or "").lower()
                )
                self._profiles[tag] = ModelProfile(
                    model_id=tag,
                    name=tag,
                    architecture=arch,
                    parameters_b=_infer_parameters_b(tag),
                    vram_required_mb=max(1, int(entry.get("size") or 0) // (1024 * 1024)),
                    available_backends=[RuntimeBackend.OLLAMA],
                    tags=["auto-discovered"],
                    chat_capable=not is_embedding,
                )
                new_count += 1
        return new_count

    def get_profile(self, model_id: str) -> ModelProfile | None:
        with self._lock:
            return self._profiles.get(model_id)

    def _score(self, profile: ModelProfile) -> float:
        """The one real ranking score for a profile (HOS-071 Phase B) —
        always analyzer.compute_model_score(), fed this profiler's own real
        performance history for the given model."""
        records = [r for r in self._performance_history if r.model_id == profile.model_id]
        return self._analyzer.compute_model_score(profile, records)

    def score_breakdown(self, profile: ModelProfile) -> dict[str, Any]:
        """Le même score que `_score`, décomposé facteur par facteur — ce
        que le Cockpit affiche, pour que le chiffre montré et le chiffre qui
        classe soient le même calcul."""
        with self._lock:
            records = [r for r in self._performance_history if r.model_id == profile.model_id]
        return self._analyzer.score_breakdown(profile, records)

    def list_profiles(self) -> list[ModelProfile]:
        with self._lock:
            return sorted(self._profiles.values(), key=lambda p: -self._score(p))

    def update_performance(self, record: ModelPerformanceRecord) -> None:
        with self._lock:
            self._appliquer_enregistrement(record)
            if self._persister_historique:
                self._sauvegarder_historique()

    def charger_historique_persiste(self) -> None:
        """Active la persistance (G-13) et rejoue ce qui a déjà été
        enregistré. À appeler une fois, juste après construction, sur
        l'instance partagée réelle — jamais dans `__init__` (voir sa
        docstring) ni sur un profileur de test."""
        with self._lock:
            self._persister_historique = True
            self._charger_historique_persiste()

    def _appliquer_enregistrement(self, record: ModelPerformanceRecord) -> None:
        """La seule formule d'agrégation, jouée en direct par
        `update_performance` et au chargement par
        `_charger_historique_persiste` — pas de moyenne recalculée à part
        qui pourrait diverger de celle-ci."""
        self._performance_history.append(record)
        if len(self._performance_history) > self._max_history:
            self._performance_history = self._performance_history[-self._max_history:]

        profile = self._profiles.get(record.model_id)
        if profile:
            # HOS-231 : un échec qui n'est pas imputable au modèle est
            # gardé dans l'historique — il a eu lieu — mais **ne
            # compte pas** dans son taux de réussite.
            #
            # Avant, un refus d'admission VRAM, un quota épuisé et une
            # mauvaise réponse arrivaient tous sous la forme
            # `success=False` et abaissaient identiquement la note.
            # Un modèle qui n'a pas pu tourner parce que la carte
            # était pleine n'est pas un modèle qui a échoué, et
            # CLAUDE.md le dit déjà pour le cas le plus net : « une
            # réponse tronquée n'est pas une erreur de raisonnement et
            # ne doit pas se noter comme telle ».
            if record.success or _imputable_au_modele(record.error_type):
                profile.total_runs += 1
                if record.success:
                    profile.successful_runs += 1
                profile.historical_success_rate = (
                    profile.successful_runs / profile.total_runs
                ) if profile.total_runs > 0 else 0.0
            profile.last_used = datetime.now(timezone.utc).isoformat()

            # tokens_per_second starts at the honest 0.0 (never measured)
            # and is now a running average of real completions — not the
            # random.uniform() BenchmarkScheduler fabricates and never
            # persists (see its docstring). A single slow/fast outlier
            # is smoothed rather than replacing the estimate outright.
            if record.success and record.duration_ms > 0 and record.tokens_used > 0:
                observed_tps = record.tokens_used / (record.duration_ms / 1000.0)
                profile.tokens_per_second = (
                    observed_tps if profile.tokens_per_second <= 0
                    else profile.tokens_per_second * 0.7 + observed_tps * 0.3
                )

    def get_records_for_task(self, task_type: TaskType, limit: int = 200) -> list[ModelPerformanceRecord]:
        """G-13 : la pioche par type de tâche qu'`AdaptiveRouter._get_records_for_task`
        rendait `[]` en dur, quel que soit l'historique réel. Rend des
        enregistrements bruts de **plusieurs** modèles (le routeur classe
        encore des candidats à ce stade) — un appelant qui nourrit
        `compute_model_score(profile, records)` pour un profil donné doit
        filtrer par `model_id` lui-même, comme `_score()` ci-dessus le
        fait déjà, sous peine de mélanger l'historique d'un modèle dans la
        note d'un autre."""
        with self._lock:
            records = [r for r in self._performance_history if r.task_type == task_type]
        return records[-limit:]

    def _chemin_historique(self) -> Path:
        from backend.core.etat import chemin

        return chemin("db", "model_performance_history.json")

    def _sauvegarder_historique(self) -> None:
        """Best-effort, comme `agentic_probe._enregistrer` : perdre une
        écriture ne doit jamais casser une mission en cours. Réécrit tout
        le fichier (borné à `_max_history`, 1000 lignes) plutôt que
        d'accumuler un fichier sans fin."""
        try:
            chemin = self._chemin_historique()
            donnees = [
                {
                    "model_id": r.model_id, "task_type": r.task_type.value,
                    "duration_ms": r.duration_ms, "tokens_used": r.tokens_used,
                    "success": r.success, "human_rating": r.human_rating,
                    "error_type": r.error_type, "vram_used_mb": r.vram_used_mb,
                    "timestamp": r.timestamp,
                }
                for r in self._performance_history
            ]
            ecrire_texte(chemin, json.dumps(donnees))
        except Exception:
            logger.debug("écriture de l'historique de performance modèle échouée", exc_info=True)

    def _charger_historique_persiste(self) -> None:
        try:
            chemin = self._chemin_historique()
            brut = chemin.read_text(encoding="utf-8")
        except OSError:
            return
        try:
            donnees = json.loads(brut)
        except json.JSONDecodeError:
            logger.debug("historique de performance modèle illisible, ignoré")
            return
        for entree in donnees:
            try:
                record = ModelPerformanceRecord(
                    model_id=entree["model_id"],
                    task_type=TaskType(entree["task_type"]),
                    duration_ms=entree["duration_ms"],
                    tokens_used=entree["tokens_used"],
                    success=entree["success"],
                    human_rating=entree.get("human_rating", 0.0),
                    error_type=entree.get("error_type", ""),
                    vram_used_mb=entree.get("vram_used_mb", 0),
                    timestamp=entree.get("timestamp", ""),
                )
            except (KeyError, ValueError):
                continue
            self._appliquer_enregistrement(record)

    def get_models_for_task(self, task_type: TaskType,
                            max_vram_mb: int = 8192,
                            min_quality: float = 0.3) -> list[ModelProfile]:
        with self._lock:
            suitable = []
            for profile in self._profiles.values():
                if profile.vram_required_mb > max_vram_mb:
                    continue
                task_score = profile.task_scores.get(task_type.value, 0.5)
                if task_score < min_quality:
                    continue
                suitable.append(profile)
            return sorted(suitable, key=lambda p: -p.task_scores.get(task_type.value, 0.0))

    def get_top_models(self, task_type: TaskType | None = None,
                       limit: int = 5) -> list[ModelProfile]:
        with self._lock:
            profiles = list(self._profiles.values())
            if task_type:
                profiles = [p for p in profiles
                           if task_type.value in p.task_scores]
            return sorted(profiles, key=lambda p: -self._score(p))[:limit]

    def get_performance_history(self, model_id: str | None = None,
                                 limit: int = 100) -> list[dict[str, Any]]:
        records = self._performance_history
        if model_id:
            records = [r for r in records if r.model_id == model_id]
        return [
            {
                "model_id": r.model_id,
                "task_type": r.task_type.value,
                "duration_ms": r.duration_ms,
                "tokens_used": r.tokens_used,
                "success": r.success,
                "human_rating": r.human_rating,
                "error_type": r.error_type,
                "timestamp": r.timestamp,
            }
            for r in records[-limit:]
        ]

    def get_stats(self) -> dict[str, Any]:
        with self._lock:
            total_models = len(self._profiles)
            total_runs = sum(p.total_runs for p in self._profiles.values())
            # Moyenne sur les seuls modèles qui ont tourné. Sur tous, un
            # modèle jamais lancé comptait pour 0 % : la Flotte affichait
            # « Succès ∅ 36 % » pour 40 runs sur 4 modèles tous réussis et
            # 7 modèles jamais essayés (tour des vues, 2026-09-28). Aucun
            # modèle mesuré → None, que l'écran dit « non mesuré ».
            mesures = [p for p in self._profiles.values() if p.total_runs > 0]
            avg_success = (
                round(sum(p.success_rate for p in mesures) / len(mesures), 3)
                if mesures else None
            )
            return {
                "total_models": total_models,
                "total_runs": total_runs,
                "measured_models": len(mesures),
                "average_success_rate": avg_success,
                "models": [
                    {
                        "id": p.model_id,
                        "name": p.name,
                        "parameters_b": p.parameters_b,
                        "vram_mb": p.vram_required_mb,
                        "tps": round(p.tokens_per_second, 1),
                        "score": round(self._score(p), 3),
                        "success_rate": round(p.success_rate, 3),
                    }
                    for p in sorted(self._profiles.values(), key=lambda x: -self._score(x))
                ],
            }
