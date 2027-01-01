"""Le système de décision d'intelligence : une décision, un journal, un apprentissage.

Chaque test nomme le défaut qu'il empêche. Les défauts relevés à l'audit
du chantier Intelligence (2026-10-09) :

* **Deux autorités de score.** `ModelProfile.overall_score` avait ses
  propres poids, `ModelEvolutionAdapter` les siens, que rien ne lisait ;
  `PerformanceAnalyzer` décidait. Trois réponses à « quel est le score ».
* **Inconnu noté zéro.** Un modèle sans mesure de vitesse prenait 0,0 en
  vitesse — plus mauvais que le plus lent des modèles mesurés.
* **Historique en mémoire.** Décisions, épisodes et règles disparaissaient
  au redémarrage ; le système « apprenait » pour la durée d'un processus.
* **Une reprise qui rechoisit le modèle qui vient d'échouer.**
* **Une évolution « appliquée » sans approbation, et appliquée = vérifiée.**
* **Un simulateur aléatoire présenté comme une expérience.**
"""

from __future__ import annotations

import pytest

from backend.evolution.intelligence_evolution import (
    MIN_CANARI,
    IntelligenceEvolution,
    TransitionInterdite,
)
from backend.model_intelligence import calibration, config_measures, drift, pareto
from backend.model_intelligence.decision_service import DecisionService
from backend.model_intelligence.intelligence_store import IntelligenceStore
from backend.model_intelligence.model_intelligence_models import (
    ModelDecision,
    ModelProfile,
    Quantization,
    RuntimeBackend,
    TaskType,
)
from backend.model_intelligence.performance_analyzer import PerformanceAnalyzer
from backend.model_intelligence.scoring_policy import (
    NEUTRE,
    POLITIQUE_INTEGREE,
    PolitiqueInvalide,
    ScoringPolicyStore,
    installer_fournisseur,
)


@pytest.fixture
def store():
    return IntelligenceStore.en_memoire()


@pytest.fixture(autouse=True)
def _politique_integree():
    installer_fournisseur(None)
    yield
    installer_fournisseur(None)


class Tache:
    def __init__(self, title: str, task_id: str = "t1", retries: int = 0) -> None:
        self.title, self.task_id, self.mission_id, self.retries = title, task_id, "m1", retries


def _candidat(model: str, score: float) -> dict:
    facteurs = {f: {"value": 0.5, "effective": 0.5, "weight": w, "measured": True}
                for f, w in POLITIQUE_INTEGREE.weights.items()}
    return {"model_id": model, "score": score, "factors": facteurs, "task_score": None,
            "dims": {"quality": score, "speed": None, "reliability": score,
                     "resource_efficiency": None, "energy_efficiency": None}}


class RouteurFactice:
    """Choisit le premier modèle non exclu. Compte ses appels : une
    exécution ne doit en provoquer qu'un par tentative."""

    def __init__(self, modeles=("alpha", "beta")) -> None:
        self.modeles = list(modeles)
        self.appels = []

    def recommend_for_text(self, title, language="python", max_vram_mb=0, *, exclude_models=(),
                           **kwargs):
        self.appels.append({"title": title, "exclude": tuple(exclude_models), **kwargs})
        restants = [m for m in self.modeles if m not in exclude_models] or self.modeles
        return ModelDecision(
            model_id=restants[0], model_name=restants[0], runtime=RuntimeBackend.OLLAMA,
            quantization=Quantization.Q4_K_M, confidence=0.7, reason="factice",
            num_ctx=65536, policy_version=0,
            candidates=[_candidat(m, 0.8 - 0.1 * i) for i, m in enumerate(restants)])


# ── une autorité de score ────────────────────────────────────────────

def test_overall_score_du_profil_est_celui_de_lanalyseur():
    """Défaut : `ModelProfile.overall_score` avait ses propres poids."""
    profil = ModelProfile(model_id="m", name="m", total_runs=10, successful_runs=7,
                          historical_success_rate=0.7, tokens_per_second=30.0)
    assert profil.overall_score == PerformanceAnalyzer().compute_model_score(profil, [])


def test_politique_activee_change_le_score_et_exige_un_approbateur(store):
    ps = ScoringPolicyStore(store)
    installer_fournisseur(ps.active)
    profil = ModelProfile(model_id="m", name="m", total_runs=10, successful_runs=9,
                          historical_success_rate=0.9, tokens_per_second=5.0)
    avant = PerformanceAnalyzer(policy_provider=ps.active).compute_model_score(profil, [])
    proposee = ps.propose({"quality": 0.1, "speed": 0.55, "reliability": 0.15,
                           "resource_efficiency": 0.1, "benchmark": 0.1},
                          provenance="test", reason="vitesse")
    # Une proposition ne change rien.
    assert PerformanceAnalyzer(policy_provider=ps.active).compute_model_score(profil, []) == avant
    with pytest.raises(PolitiqueInvalide):
        ps.activate(proposee.version, approved_by="  ")
    ps.activate(proposee.version, approved_by="operateur")
    apres = PerformanceAnalyzer(policy_provider=ps.active).compute_model_score(profil, [])
    assert apres != avant
    assert ps.active().version == proposee.version


# ── inconnu ≠ zéro ───────────────────────────────────────────────────

def test_vitesse_non_mesuree_est_neutre_pas_nulle():
    """Défaut : vitesse inconnue notée 0,0."""
    profil = ModelProfile(model_id="m", name="m")
    detail = PerformanceAnalyzer().score_breakdown(profil, [])
    vitesse = detail["factors"]["speed"]
    assert vitesse["value"] is None and vitesse["measured"] is False
    assert vitesse["effective"] == NEUTRE
    assert detail["coverage"] < 1.0


def test_mesures_de_configuration_sans_echantillon_restent_inconnues(store):
    config_measures.record_execution(store, model="m", runtime="llamacpp", quantization="Q4_K_M",
                                     num_ctx=65536, fingerprint="f1", success=True, imputable=True,
                                     duration_ms=1000.0, completion_tokens=0,
                                     vram_peak_bytes=None, energy_j=None, energy_per_token_j=None)
    resume = config_measures.summarize(store.config_measures("m")[0])
    assert resume["data_source"] == "MEASURED"
    assert resume["energy_j_per_1k_tokens"] is None and resume["tokens_per_second"] is None
    assert resume["vram_peak_bytes"] is None
    assert resume["sufficient"] is False


# ── Pareto honnête ───────────────────────────────────────────────────

def test_une_dimension_non_mesuree_interdit_la_domination():
    a = {"quality": 0.9, "speed": 0.9, "reliability": 0.9}
    b = {"quality": 0.1, "speed": None, "reliability": 0.1}
    assert not pareto.domine(a, b)
    res = pareto.frontiere([{"model_id": "a", "dims": a, "score": 0.9},
                            {"model_id": "b", "dims": b, "score": 0.1}])
    assert set(res["frontier"]) == {"a", "b"}
    assert res["dominant"] is None
    assert res["best"]["best_energy_efficiency"] is None


# ── calibration ──────────────────────────────────────────────────────

def test_calibration_refuse_de_conclure_sous_le_minimum():
    rapport = calibration.calibrer([(0.9, False)] * 5)
    assert rapport["verdict"] == "insufficient_data"
    assert calibration.confiance_calibree(rapport, 0.9) is None


def test_calibration_detecte_la_surconfiance():
    rapport = calibration.calibrer([(0.9, i % 4 == 0) for i in range(40)])
    assert rapport["verdict"] == "over_confident"


# ── une décision par tentative, journalisée, persistante ────────────

def test_une_seule_decision_par_tentative(store):
    routeur = RouteurFactice()
    service = DecisionService(routeur, store)
    tache = Tache("écrire un parseur")
    d1 = service.decide_for_task(tache, max_vram_mb=16000)
    d2 = service.decide_for_task(tache, max_vram_mb=16000)
    assert d1 is d2 and len(routeur.appels) == 1
    assert store.count_decisions() == 1


def test_le_resultat_rejoint_sa_decision_avec_la_vraie_tache(store):
    """2 321 décisions sans un seul résultat (2026-12-30) : `TaskExecution` n'a pas d'empreinte, le cache par clé la refusait en
    silence. La tâche factice de ce fichier en a une, et cachait la panne."""
    from backend.execution.execution_models import TaskExecution

    routeur = RouteurFactice()
    service = DecisionService(lambda: routeur, store, profiler=None)
    tache, jumelle = (TaskExecution(task_id="t1", mission_id="m1", title="écrire un module") for _ in range(2))
    decision = service.decide_for_task(tache, max_vram_mb=8000)
    assert service.cached_for_task(tache) is decision
    assert service.decide_for_task(tache, max_vram_mb=8000) is decision and len(routeur.appels) == 1
    assert service.cached_for_task(jumelle) is None, "deux tâches de même contenu ne partagent pas une décision"
    service.record_outcome(tache, executed_model="alpha", success=True, duration_ms=1200.0)
    assert store.decision(decision.decision_id)["outcome"]["success"] is True
    del tache
    assert not service._par_tache._d, "une tâche finie ne reste pas en mémoire"


def test_le_journal_survit_au_redemarrage(tmp_path):
    """Défaut : décisions et règles en mémoire de processus seulement."""
    from backend.memory.db import init_db, make_engine, make_session_factory

    chemin = tmp_path / "intel.sqlite"

    def ouvrir():
        moteur = make_engine(str(chemin))
        init_db(moteur)
        return IntelligenceStore(make_session_factory(moteur))

    premier = ouvrir()
    service = DecisionService(RouteurFactice(), premier)
    tache = Tache("analyser un journal")
    decision = service.decide_for_task(tache, max_vram_mb=16000)
    service.record_outcome(tache, executed_model=decision.model_id, success=True,
                           duration_ms=1200.0, completion_tokens=50)

    second = ouvrir()
    relu = second.decision(decision.decision_id)
    assert relu is not None and relu["outcome"]["success"] is True
    assert second.relations(relation="MODEL_USED_FOR_TASK")


def test_echec_puis_reprise_ecarte_le_modele_fautif_et_apprend(store):
    """Chemin d'échec complet : modèle choisi → échec imputable → reprise
    qui l'écarte → succès → règle procédurale et relation persistées.
    Défaut : la reprise rechoisissait le modèle qui venait d'échouer."""
    routeur = RouteurFactice()
    service = DecisionService(routeur, store)
    tache = Tache("refactorer le module", task_id="t-echec")
    premiere = service.decide_for_task(tache, max_vram_mb=16000)
    assert premiere.model_id == "alpha"
    service.record_outcome(tache, executed_model="alpha", success=False, duration_ms=900.0,
                           cause="", task_type=TaskType.CODE_GENERATION)

    tache.retries = 1
    reprise = service.decide_for_task(tache, max_vram_mb=16000)
    assert routeur.appels[-1]["exclude"] == ("alpha",)
    assert reprise.model_id == "beta"
    journal = store.decision(reprise.decision_id)
    assert journal["kind"] == "retry" and journal["parent_id"] == premiere.decision_id

    service.record_outcome(tache, executed_model="beta", success=True, duration_ms=800.0,
                           completion_tokens=40, task_type=TaskType.CODE_GENERATION)
    utilisees = store.relations(relation="MODEL_USED_FOR_TASK")
    assert {r["source"] for r in utilisees} == {"alpha", "beta"}
    regle = store.rule("task:code_generation")
    assert regle["models"] == {"alpha": {"successes": 0, "failures": 1},
                               "beta": {"successes": 1, "failures": 0}}


def test_un_echec_non_imputable_ne_fait_pas_exclure_le_modele(store):
    routeur = RouteurFactice()
    service = DecisionService(routeur, store)
    tache = Tache("tâche", task_id="t-infra")
    service.decide_for_task(tache, max_vram_mb=16000)
    service.record_outcome(tache, executed_model="alpha", success=False, duration_ms=10.0,
                           cause="timeout_infrastructure")
    tache.retries = 1
    service.decide_for_task(tache, max_vram_mb=16000)
    assert routeur.appels[-1]["exclude"] == ()


def test_execution_sur_un_autre_modele_est_journalisee_comme_derogation(store):
    service = DecisionService(RouteurFactice(), store)
    tache = Tache("tâche", task_id="t-over")
    d = service.decide_for_task(tache, max_vram_mb=16000)
    service.record_outcome(tache, executed_model="gamma", success=True, duration_ms=10.0)
    assert store.decision(d.decision_id)["outcome"]["override"]


# ── dérive ───────────────────────────────────────────────────────────

def test_premiere_empreinte_est_une_reference_pas_une_derive(store):
    conf = {"weights_quantization": "Q4_K_M", "served_context": 65536, "fingerprint": "abc"}
    assert drift.observe(store, "m", conf) is None
    evt = drift.observe(store, "m", {**conf, "weights_quantization": "IQ3_S", "fingerprint": "def"})
    assert evt is not None and "weights_quantization" in evt["changes"]


def test_une_lecture_absente_nest_pas_une_derive(store):
    conf = {"weights_quantization": "Q4_K_M", "served_context": 65536, "fingerprint": "abc"}
    drift.observe(store, "m", conf)
    assert drift.observe(store, "m", {**conf, "fingerprint": None}) is None


def test_derive_invalide_les_mesures_sans_les_effacer(store):
    config_measures.record_execution(store, model="m", runtime="llamacpp", quantization="Q4_K_M",
                                     num_ctx=65536, fingerprint="ancien", success=True,
                                     imputable=True, duration_ms=1000.0, completion_tokens=100,
                                     vram_peak_bytes=None, energy_j=None, energy_per_token_j=None)
    assert config_measures.mark_stale(store, "m", "nouveau") == 1
    assert config_measures.measured_for(store, "m") == []
    assert len(config_measures.measured_for(store, "m", include_stale=True)) == 1


# ── évolution : statuts stricts ──────────────────────────────────────

def _decisions_jugees(n: int, version: int, succes: bool) -> list[dict]:
    return [{"decision_id": f"d{version}-{i}", "kind": "primary", "policy_version": version,
             "task": {"task_type": "code_generation"},
             "selected": {"model_id": "alpha"},
             "candidates": [_candidat("alpha", 0.8), _candidat("beta", 0.7)],
             "outcome": {"success": succes}} for i in range(n)]


@pytest.fixture
def evolution(store):
    ps = ScoringPolicyStore(store)
    installer_fournisseur(ps.active)
    return IntelligenceEvolution(store, ps, aegis_gate=lambda _d: ("require_human_validation", "test"))


POIDS = {"quality": 0.25, "speed": 0.25, "reliability": 0.25,
         "resource_efficiency": 0.15, "benchmark": 0.10}


def test_une_politique_ne_s_approuve_pas_sans_rejeu(evolution):
    rec = evolution.propose_scoring_policy(POIDS, reason="test")
    with pytest.raises(TransitionInterdite):
        evolution.approve(rec["proposal_id"], by="operateur")


def test_appliquer_exige_une_approbation_nommee(evolution):
    rec = evolution.propose_scoring_policy(POIDS, reason="test")
    evolution.simulate(rec["proposal_id"], _decisions_jugees(12, 0, True))
    with pytest.raises(TransitionInterdite):
        evolution.apply(rec["proposal_id"], by="op", decisions=[])
    with pytest.raises(TransitionInterdite):
        evolution.approve(rec["proposal_id"], by="")


def test_applique_n_est_pas_verifie_puis_canari_et_retour_arriere(evolution, store):
    rec = evolution.propose_scoring_policy(POIDS, reason="test")
    pid = rec["proposal_id"]
    version = rec["payload"]["policy_version"]
    avant = _decisions_jugees(20, 0, True)
    evolution.simulate(pid, avant)
    evolution.approve(pid, by="operateur")
    applique = evolution.apply(pid, by="operateur", decisions=avant)
    assert applique["status"] == "applied"
    assert ScoringPolicyStore(store).active().version == version

    # Fenêtre incomplète : ni vérifié, ni défait.
    en_attente = evolution.verify(pid, avant + _decisions_jugees(MIN_CANARI - 1, version, False))
    assert en_attente["status"] == "applied"
    assert en_attente["verification"]["status"] == "pending"

    # Régression mesurée : retour arrière automatique à la version d'avant.
    defait = evolution.verify(pid, avant + _decisions_jugees(MIN_CANARI, version, False))
    assert defait["status"] == "rolled_back"
    assert ScoringPolicyStore(store).active().version == 0


def test_aegis_qui_refuse_bloque_l_approbation(store):
    ps = ScoringPolicyStore(store)
    evo = IntelligenceEvolution(store, ps, aegis_gate=lambda _d: ("deny", "interdit"))
    rec = evo.propose_scoring_policy(POIDS, reason="test")
    evo.simulate(rec["proposal_id"], _decisions_jugees(12, 0, True))
    with pytest.raises(TransitionInterdite):
        evo.approve(rec["proposal_id"], by="operateur")


def test_une_detection_sans_applicateur_ne_s_applique_jamais(evolution):
    from backend.evolution.evolution_models import EvolutionProposal

    proposition = EvolutionProposal(proposal_id="p-det", description="latence élevée",
                                    target_component="runtime")
    evolution.record_detection(proposition)
    approuvee = evolution.approve("p-det", by="operateur")
    assert approuvee["simulation"]["basis"] == "ESTIMATE_ONLY"
    with pytest.raises(TransitionInterdite):
        evolution.apply("p-det", by="operateur", decisions=[])


def test_le_simulateur_est_deterministe_et_ninvente_rien():
    """Défaut : `random.uniform` présenté comme une expérience, et des
    métriques inventées quand aucune n'était fournie."""
    from backend.evolution.evolution_models import EvolutionProposal
    from backend.evolution.evolution_simulator import EvolutionSimulator

    sim = EvolutionSimulator()
    p = EvolutionProposal(proposal_id="p", description="x", expected_gain=20.0, confidence=0.5)
    a = sim.simulate(p, {"latency_ms": 1000.0})
    b = sim.simulate(p, {"latency_ms": 1000.0})
    assert a.after_metrics == b.after_metrics
    assert a.basis == "ESTIMATE_ONLY" and a.to_dict()["is_evidence"] is False
    vide = sim.simulate(p, None)
    assert vide.after_metrics == {} and vide.result == "no_change"


# ── shadow ───────────────────────────────────────────────────────────

def test_shadow_desactive_par_defaut_et_jamais_sous_un_bail(store):
    from backend.model_intelligence.shadow import ShadowController

    appels = []
    ctl = ShadowController(store, machine_idle=lambda: False,
                           runner=lambda *a: appels.append(a) or {"status": "completed"})
    donnees = {"decision_id": "d", "kind": "primary",
               "candidates": [_candidat("alpha", 0.8), _candidat("beta", 0.7)]}
    assert ctl.consider(None, donnees, {"executed_model": "alpha"}) is None
    ctl.configure(enabled=True, sample_rate=1.0)
    # Un bail actif : la production passe d'abord.
    assert ctl.consider(None, donnees, {"executed_model": "alpha"}) is None
    assert appels == []


# ── /intelligence : lire sans décider ────────────────────────────────

@pytest.fixture
def client(store, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.model_intelligence import intelligence_routes
    from backend.model_intelligence import routes as mi_routes

    routeur = RouteurFactice()
    service = DecisionService(routeur, store)
    ps = ScoringPolicyStore(store)
    monkeypatch.setattr(mi_routes, "_decision_service", service)
    monkeypatch.setattr(mi_routes, "_policy_store", ps)
    monkeypatch.setattr(intelligence_routes, "_evolution_ledger",
                        IntelligenceEvolution(store, ps, aegis_gate=lambda _d: ("require_human_validation", "t")))
    monkeypatch.setattr(intelligence_routes, "_shadow", None)
    app = FastAPI()
    app.include_router(intelligence_routes.router)
    c = TestClient(app)
    c.service, c.routeur = service, routeur
    return c


def test_la_trace_relit_le_journal_sans_rappeler_le_routeur(client):
    """Défaut évité : une vue qui recalcule une décision devient un second
    appelant du routeur, et sa réponse diverge de celle qui a servi."""
    tache = Tache("écrire un test", task_id="t-trace")
    d = client.service.decide_for_task(tache, max_vram_mb=16000)
    appels = len(client.routeur.appels)
    corps = client.get(f"/intelligence/decisions/{d.decision_id}").json()
    assert len(client.routeur.appels) == appels
    etapes = {e["step"]: e for e in corps["trace"]}
    assert etapes["outcome"]["basis"] == "PENDING"
    assert etapes["selection"]["data"]["model_id"] == "alpha"
    vue = client.get("/intelligence/overview").json()
    assert vue["recent_decisions"][0]["decision_id"] == d.decision_id
    assert vue["recent_decisions"][0]["outcome"] is None


def test_un_geste_d_evolution_sans_nom_est_refuse(client):
    rec = client.post("/intelligence/policy/propose",
                      json={"weights": POIDS, "reason": "test"}).json()
    r = client.post(f"/intelligence/evolution/{rec['proposal_id']}/approve", json={})
    assert r.status_code == 422
    r = client.post(f"/intelligence/evolution/{rec['proposal_id']}/apply", json={"by": "op"})
    assert r.status_code == 409


def test_vram_non_mesuree_est_dite_non_mesuree(client, monkeypatch):
    from backend.model_intelligence import routes as mi_routes

    monkeypatch.setattr(mi_routes, "_resource_manager", None)
    vram = client.get("/intelligence/overview").json()["vram"]
    assert vram == {"free_mb": None, "total_mb": None, "basis": "NOT_MEASURED"}
