"""Model Intelligence Integration Tests (HOS-065B).

Tests integration with Evolution Engine and Memory.
"""

from __future__ import annotations

import threading


from backend.model_intelligence.model_evolution_adapter import ModelEvolutionAdapter
from backend.model_intelligence.model_intelligence_models import (
    PREDEFINED_MODELS,
    ModelPerformanceRecord,
    TaskType,
)
from backend.model_intelligence.model_memory_adapter import ModelMemoryAdapter
from backend.model_intelligence.model_profiler import ModelProfiler


#: Un modele reel du catalogue, choisi a l'execution plutot qu'ecrit en dur.
#:
#: Ces tests utilisaient « qwen3.6:27b » comme identifiant opaque de modele
#: de code. Le tri des modeles a renomme 21 tags en 11 en inscrivant le
#: contexte mesure dans chaque nom ; PREDEFINED_MODELS a suivi, ces tests
#: non — et rien ne l'a signale, parce que pytest.ini ne declarait que
#: backend/tests. Dix-huit tests etaient rouges sans que personne ne les
#: lance. Lire le catalogue evite que le prochain renommage recommence.
MODELE_REEL = next(m for m, spec in PREDEFINED_MODELS.items()
                   if spec.get('chat_capable'))



# ═══════════════════════════════════════════════════════════════
# Evolution et mémoire (l'adaptateur de l'ancien moteur autonome est retiré)
# ═══════════════════════════════════════════════════════════════


class TestModelEvolutionAdapter:
    def test_analyze_model_performance_found(self):
        adapter = ModelEvolutionAdapter()
        # Add some performance data
        adapter.record_execution(ModelPerformanceRecord(
            model_id=MODELE_REEL, task_type=TaskType.CODE_GENERATION,
            duration_ms=500, tokens_used=100, success=True,
        ))
        result = adapter.analyze_model_performance(MODELE_REEL)
        assert result["found"] is True
        assert result["total_runs"] >= 1

    def test_analyze_model_performance_not_found(self):
        adapter = ModelEvolutionAdapter()
        result = adapter.analyze_model_performance("nonexistent")
        assert result["found"] is False

    def test_get_weights_default(self):
        adapter = ModelEvolutionAdapter()
        weights = adapter.get_weights()
        assert abs(sum(weights.values()) - 1.0) < 0.01
        assert "quality" in weights
        assert "speed" in weights

    def test_update_weights(self):
        adapter = ModelEvolutionAdapter()
        adapter.update_weights({"quality": 0.50, "speed": 0.30})
        weights = adapter.get_weights()
        assert abs(sum(weights.values()) - 1.0) < 0.01

    def test_detect_underperforming_models(self):
        adapter = ModelEvolutionAdapter()
        # Register a model with failures in the profiler
        profiler = adapter._profiler
        # Create a profile for failing model with 10 runs, 0 successes
        from backend.model_intelligence.model_intelligence_models import ModelProfile
        failing_profile = ModelProfile(
            model_id="test-failing", name="Test Failing Model",
            total_runs=10, successful_runs=0,
            vram_required_mb=1000,
        )
        profiler.register_model(failing_profile)
        under = adapter.detect_underperforming_models(threshold=0.5)
        failing = [m for m in under if m["model_id"] == "test-failing"]
        assert len(failing) >= 1

    def test_suggest_model_replacement(self):
        adapter = ModelEvolutionAdapter()
        suggestion = adapter.suggest_model_replacement(MODELE_REEL)
        assert suggestion is not None
        assert suggestion["current_model"]["model_id"] == MODELE_REEL

    def test_suggest_model_replacement_nonexistent(self):
        adapter = ModelEvolutionAdapter()
        suggestion = adapter.suggest_model_replacement("nonexistent")
        assert suggestion is None

    def test_get_evolution_summary(self):
        adapter = ModelEvolutionAdapter()
        summary = adapter.get_evolution_summary()
        assert summary["total_models"] >= 5
        assert "current_weights" in summary
        assert "underperforming_count" in summary


# ═══════════════════════════════════════════════════════════════
# Memory Adapter Tests
# ═══════════════════════════════════════════════════════════════


class TestModelMemoryAdapter:
    def test_store_execution_episode(self):
        adapter = ModelMemoryAdapter()
        record = ModelPerformanceRecord(
            model_id="test-model", task_type=TaskType.DEBUG,
            duration_ms=500, tokens_used=100, success=True,
        )
        adapter.store_execution_episode(record)
        results = adapter.query_episodic_memory(model_id="test-model")
        assert len(results) >= 1
        assert results[0]["success"] is True

    def test_store_decision_episode(self):
        adapter = ModelMemoryAdapter()
        from backend.model_intelligence.model_intelligence_models import (
            ModelDecision, RuntimeBackend, Quantization,
        )
        decision = ModelDecision(
            model_id=MODELE_REEL, model_name="Qwen3-Coder",
            runtime=RuntimeBackend.OLLAMA, quantization=Quantization.Q4_K_M,
            confidence=0.9, reason="Best for code",
        )
        adapter.store_decision_episode(decision, "Refactor code")
        results = adapter.query_episodic_memory()
        assert len(results) >= 1
        assert results[-1]["model_id"] == MODELE_REEL

    def test_learn_and_reinforce_rule(self):
        adapter = ModelMemoryAdapter()
        adapter.learn_effective_rule("python refactoring", {
            "model_id": "deepseek-r1:14b",
            "confidence": 0.85,
        })
        results = adapter.query_procedural_memory("python refactoring")
        assert len(results) >= 1
        # Initial confidence: 1 success / (1 success + 0 failures) = 1.0, but capped by recommendation confidence 0.85
        # Actually the stored confidence is the recommendation confidence, then update_rule adjusts
        assert results[0]["confidence"] == 0.85  # Initial confidence from recommendation

        adapter.reinforce_rule("python refactoring", 0, success=True)
        results2 = adapter.query_procedural_memory("python refactoring")
        # After reinforce: 2 success / (2 + 0) = 1.0
        assert results2[0]["confidence"] == 2.0 / 2.0

    def test_query_procedural_memory_fuzzy(self):
        adapter = ModelMemoryAdapter()
        adapter.learn_effective_rule("javascript optimization", {
            "model_id": MODELE_REEL, "confidence": 0.9,
        })
        # Fuzzy match on "optimization"
        results = adapter.query_procedural_memory("code optimization")
        assert len(results) >= 1

    def test_knowledge_graph_relations(self):
        adapter = ModelMemoryAdapter()
        adapter.record_model_for_task(MODELE_REEL, "code_generation", True)
        adapter.record_model_for_task("deepseek-r1:14b", "debug", True)
        adapter.record_outperformance(MODELE_REEL, "devstral", "code review")

        relations = adapter.query_knowledge_graph()
        assert len(relations) >= 3

        task_rels = adapter.query_knowledge_graph(relation_type="MODEL_USED_FOR_TASK")
        assert len(task_rels) >= 2

    def test_get_best_model_for_task(self):
        adapter = ModelMemoryAdapter()
        adapter.record_model_for_task("model-a", "code_generation", True)
        adapter.record_model_for_task("model-a", "code_generation", True)
        adapter.record_model_for_task("model-a", "code_generation", True)
        adapter.record_model_for_task("model-b", "code_generation", False)

        best = adapter.get_best_model_for_task("code_generation")
        assert best == "model-a"

    def test_get_best_model_for_task_insufficient_data(self):
        adapter = ModelMemoryAdapter()
        adapter.record_model_for_task("model-x", "rare_task", True)
        # Only 1 use, need 3 minimum
        best = adapter.get_best_model_for_task("rare_task")
        assert best is None

    def test_get_stats(self):
        adapter = ModelMemoryAdapter()
        stats = adapter.get_stats()
        assert "episodic_entries" in stats
        assert "procedural_patterns" in stats
        assert "knowledge_graph_relations" in stats

    def test_thread_safety(self):
        adapter = ModelMemoryAdapter()
        errors: list[Exception] = []

        def worker(i: int) -> None:
            try:
                record = ModelPerformanceRecord(
                    model_id=f"model-{i}", task_type=TaskType.CHAT,
                    duration_ms=100, tokens_used=10, success=True,
                )
                adapter.store_execution_episode(record)
                adapter.record_model_for_task(f"model-{i}", f"task-{i}", True)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        stats = adapter.get_stats()
        assert stats["episodic_entries"] >= 10
        assert stats["knowledge_graph_relations"] >= 10
