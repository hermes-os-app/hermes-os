"""La campagne du Catalogue mesuré (2026-10-09).

`BenchStore.record()` n'était appelé que par les tests avant ce module —
`verser_run` est le premier pont réel vers la Hermes Benchmark Suite, et
`CampagneCatalogue` le premier enchaîneur qui lance la totalité des
rôles manquants sans dupliquer `BenchmarkEngine` (un run à la fois, la
campagne attend plutôt que de passer en force).
"""
from __future__ import annotations

import time

import pytest
from fastapi import HTTPException

from backend.benchmark_suite.engine import BenchmarkAlreadyRunningError
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.model_intelligence.bench_store import BenchStore
from backend.model_intelligence.campagne_catalogue import (
    AXES_DEPUIS_SUITE, CampagneCatalogue, CampagneDejaEnCoursError,
    ROLES_DEPUIS_SUITE, verser_run,
)


# ═══ verser_run — le pont, sans dépendre d'une vraie base Suite ═══════════

class _FakeSuiteStore:
    def __init__(self, run: dict | None, taches: list[dict]) -> None:
        self._run = run
        self._taches = taches

    def get_run(self, run_id):
        return self._run

    def get_task_results(self, run_id):
        return self._taches


@pytest.fixture
def bench_db(tmp_path):
    engine = make_engine(str(tmp_path / "bench.db"))
    init_db(engine)
    return BenchStore(make_session_factory(engine))


def test_un_run_non_termine_ne_verse_rien(bench_db):
    suite = _FakeSuiteStore({"status": "running", "role": "code", "model": "m"}, [])

    assert verser_run("r1", suite_store=suite, bench_store=bench_db) == []
    assert bench_db.for_model("m") == {}


def test_un_role_sans_axe_catalogue_ne_verse_rien(bench_db):
    suite = _FakeSuiteStore(
        {"status": "completed", "role": "orchestrator", "model": "m", "mode": "quick"}, [])

    assert verser_run("r1", suite_store=suite, bench_store=bench_db) == []


def test_un_run_micro_verse_les_deux_axes_quil_nourrit(bench_db):
    taches = [
        {"category": "tool_use", "passed": True},
        {"category": "tool_use", "passed": False},
        {"category": "extraction", "passed": True},
        {"category": "extraction", "passed": True},
        {"category": "instruction_following", "passed": True},  # sans axe : ignorée
    ]
    suite = _FakeSuiteStore(
        {"status": "completed", "role": "micro", "model": "lfm2.5-8b-a1b-128k",
         "mode": "quick", "runtime": "llamacpp"},
        taches,
    )

    ecrites = verser_run("bench_x", suite_store=suite, bench_store=bench_db)

    assert set(ecrites) == {"agentique", "extraction"}
    mesures = bench_db.for_model("lfm2.5-8b-a1b-128k")
    assert mesures["agentique"]["verdict"] == "1/2"
    assert mesures["extraction"]["verdict"] == "2/2"
    assert mesures["extraction"]["runtime_version"] == "llamacpp"
    assert mesures["agentique"]["detail"]["run_id"] == "bench_x"


def test_un_run_dont_la_categorie_nest_pas_representee_ne_verse_pas_cet_axe(bench_db):
    """`micro` sans tâche `tool_use` dans l'échantillon (improbable mais
    possible en Quick) ne doit pas écrire un faux 0/0 pour `agentique`."""
    taches = [{"category": "extraction", "passed": True}]
    suite = _FakeSuiteStore(
        {"status": "completed", "role": "micro", "model": "m", "mode": "quick"}, taches)

    ecrites = verser_run("r1", suite_store=suite, bench_store=bench_db)

    assert ecrites == ["extraction"]
    assert "agentique" not in bench_db.for_model("m")


def test_un_run_code_verse_un_verdict_en_fraction(bench_db):
    taches = [{"category": "generation", "passed": True},
              {"category": "debugging", "passed": False}]
    suite = _FakeSuiteStore(
        {"status": "completed", "role": "code", "model": "m", "mode": "full"}, taches)

    verser_run("r1", suite_store=suite, bench_store=bench_db)

    assert bench_db.for_model("m")["code"]["verdict"] == "1/2"


def test_reverser_le_meme_run_remplace_la_mesure_sans_la_dupliquer(bench_db):
    taches = [{"category": "generation", "passed": True}]
    suite = _FakeSuiteStore(
        {"status": "completed", "role": "code", "model": "m", "mode": "quick"}, taches)

    verser_run("r1", suite_store=suite, bench_store=bench_db)
    verser_run("r1", suite_store=suite, bench_store=bench_db)

    assert len(bench_db.for_model("m")) == 1


# ═══ les axes couverts, pour mémoire (documente le gap capacite/long_contexte) ═══

def test_capacite_et_long_contexte_restent_hors_de_la_couverture():
    """Hors de portée : la Suite sert un rôle à sa fenêtre configurée, pas
    en escalier de contextes — gap documenté, jamais simulé."""
    assert "capacite" not in AXES_DEPUIS_SUITE
    assert "long_contexte" not in AXES_DEPUIS_SUITE


def test_micro_est_le_seul_role_double():
    roles = [r for r, _ in AXES_DEPUIS_SUITE.values()]
    assert roles.count("micro") == 2
    assert set(ROLES_DEPUIS_SUITE) == {"code", "micro", "reasoning", "vision"}


# ═══ CampagneCatalogue — l'enchaîneur ══════════════════════════════════

class _FakeBenchmarkEngine:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.cancelled: list[str] = []
        self._actif = False
        self._refuser_une_fois: set[str] = set()
        self._run_id_n = 0

    def refuser_le_prochain_demarrage(self, role: str) -> None:
        self._refuser_une_fois.add(role)

    def start(self, *, role, mode, model, request_source=""):
        role_val = role.value if hasattr(role, "value") else role
        if role_val in self._refuser_une_fois:
            self._refuser_une_fois.discard(role_val)
            raise BenchmarkAlreadyRunningError("occupé")
        self._run_id_n += 1
        run_id = f"fake_{self._run_id_n}"
        self.started.append(role_val)
        self._actif = True
        return run_id

    def active(self):
        if self._actif:
            self._actif = False  # la "tâche" se termine au prochain sondage
            return {"run_id": "en cours"}
        return None

    def cancel(self, run_id):
        self.cancelled.append(run_id)
        self._actif = False
        return True


class _FakeBenchmarkEngineAvecCourseADemarrage(_FakeBenchmarkEngine):
    """Reproduit la course réelle du 2026-10-10 : `active()` lit encore
    `None` juste après `start()`, le temps que le thread de fond écrive
    `create_run()` — avant de devenir vrai, puis de redevenir `None` à la
    fin du rôle, comme le vrai `BenchmarkEngine`. Séquence par rôle :
    None (course), puis vu, puis None (fini)."""

    def start(self, *, role, mode, model, request_source=""):
        run_id = super().start(role=role, mode=mode, model=model, request_source=request_source)
        self._actif = False  # le parent le mettrait "vu" dès le 1er sondage
        self._phase = "course"
        return run_id

    def active(self):
        if self._phase == "course":
            self._phase = "vu"
            return None
        if self._phase == "vu":
            self._phase = "fini"
            return {"run_id": "en cours"}
        return None


class _SuiteFauxLieeAuMoteur:
    """Ne dit « terminé » qu'une fois le moteur passé par sa phase « vu »
    — comme le vrai magasin, qui ne voit le run qu'après que le thread de
    fond a appelé `create_run()`."""

    def __init__(self, moteur: "_FakeBenchmarkEngineAvecCourseADemarrage") -> None:
        self._moteur = moteur

    def get_run(self, run_id):
        if getattr(self._moteur, "_phase", "fini") == "fini":
            return {"run_id": run_id, "status": "completed"}
        return None


class _MagasinFaux:
    def __init__(self, deja: dict) -> None:
        self._deja = deja

    def for_model(self, model):
        return dict(self._deja)


class _SuiteFauxToujoursComplet:
    """Évite de toucher la vraie base du Benchmark Suite pendant les
    tests de l'enchaîneur : chaque run fictif est vu comme terminé."""

    def get_run(self, run_id):
        return {"run_id": run_id, "status": "completed"}


def _attendre_fin(campagne: CampagneCatalogue, *, timeout=2.0) -> None:
    fin = time.time() + timeout
    while time.time() < fin:
        etat = campagne.etat_actuel()
        if etat is not None and etat.statut != "en_cours":
            return
        time.sleep(0.01)
    raise AssertionError("la campagne n'a pas terminé à temps")


def test_aucun_axe_manquant_termine_immediatement_sans_lancer_de_run(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    deja = {axe: {} for axe in AXES_DEPUIS_SUITE}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux(deja))

    etat = campagne.lancer("m")

    assert etat.statut == "terminee"
    assert etat.a_faire == []
    assert moteur.started == []


def test_seuls_les_roles_dont_un_axe_manque_sont_programmes(monkeypatch):
    # "code" mesuré, "micro" seulement à moitié (agentique manquant) :
    # les deux doivent être repris, "reasoning"/"vision" aussi (jamais vus).
    moteur = _FakeBenchmarkEngine()
    deja = {"code": {}, "extraction": {}}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux(deja), intervalle_s=0.01, suite_store=_SuiteFauxToujoursComplet())

    etat = campagne.lancer("m")
    _attendre_fin(campagne)

    assert set(etat.fait) == {"micro", "reasoning", "vision"}
    assert "code" not in moteur.started


def test_la_course_juste_apres_start_ne_fait_pas_perdre_un_role(monkeypatch):
    """HOS, 2026-10-10 : `active()` peut encore lire `None` juste après
    `start()` (le run existe en mémoire, pas encore dans le magasin que
    `active()` relit) — avant le correctif, chaque rôle finissait
    « introuvable » malgré un run réel et complet. Un seul rôle suffit à
    le montrer."""
    moteur = _FakeBenchmarkEngineAvecCourseADemarrage()
    deja = {axe: {} for axe in AXES_DEPUIS_SUITE if axe != "code"}
    campagne = CampagneCatalogue(
        moteur, bench_store=_MagasinFaux(deja), intervalle_s=0.01,
        suite_store=_SuiteFauxLieeAuMoteur(moteur))

    etat = campagne.lancer("m")
    _attendre_fin(campagne)

    assert etat.fait == ["code"]
    assert etat.statut == "terminee"
    assert not etat.erreur, f"le rôle n'aurait pas dû être perdu : {etat.erreur!r}"


def test_force_relance_meme_les_axes_deja_mesures(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    deja = {axe: {} for axe in AXES_DEPUIS_SUITE}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux(deja), intervalle_s=0.01, suite_store=_SuiteFauxToujoursComplet())

    campagne.lancer("m", force=True)
    _attendre_fin(campagne)

    assert sorted(moteur.started) == sorted(ROLES_DEPUIS_SUITE)


def test_une_campagne_deja_en_cours_est_refusee(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    moteur._actif = True  # le premier rôle ne finira jamais tout seul
    moteur.active = lambda: {"run_id": "bloque"}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01, suite_store=_SuiteFauxToujoursComplet())

    campagne.lancer("m")
    try:
        with pytest.raises(CampagneDejaEnCoursError):
            campagne.lancer("m")
    finally:
        campagne.annuler()
        _attendre_fin(campagne)


def test_annuler_arrete_la_campagne_et_le_run_en_cours(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    moteur.active = lambda: {"run_id": "bloque"}  # ne finit jamais seul
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01, suite_store=_SuiteFauxToujoursComplet())

    campagne.lancer("m")
    time.sleep(0.05)  # laisser le thread démarrer le premier rôle
    annulee = campagne.annuler()
    _attendre_fin(campagne)

    assert annulee is True
    assert campagne.etat_actuel().statut == "annulee"
    assert moteur.cancelled  # le run en cours a bien reçu l'annulation


def test_un_run_individuel_concurrent_fait_patienter_la_campagne(monkeypatch):
    """Un run lancé à la main pendant la campagne refuse `start()` une
    fois — la campagne doit attendre son tour, pas abandonner le rôle."""
    moteur = _FakeBenchmarkEngine()
    moteur.refuser_le_prochain_demarrage("code")
    deja = {axe: {} for axe, (r, _) in AXES_DEPUIS_SUITE.items() if r != "code"}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux(deja), intervalle_s=0.01, suite_store=_SuiteFauxToujoursComplet())

    etat = campagne.lancer("m")
    _attendre_fin(campagne)

    assert etat.statut == "terminee"
    assert "code" in moteur.started


def test_annuler_sans_campagne_active_rend_faux():
    campagne = CampagneCatalogue(_FakeBenchmarkEngine(), bench_store=_MagasinFaux({}))

    assert campagne.annuler() is False


# ═══ Les routes — la campagne déjà construite est le seul objet testé,  ═══
# ═══ jamais une nouvelle construction (le singleton réel ouvrirait la   ═══
# ═══ vraie base de la Suite et le vrai BenchmarkEngine).                ═══

from backend.model_intelligence import routes  # noqa: E402


def test_route_post_campagne_relaie_vers_l_enchaineur(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    campagne = CampagneCatalogue(
        moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01,
        suite_store=_SuiteFauxToujoursComplet())
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.get_campagne_catalogue",
        lambda: campagne)

    reponse = routes.handle_post_campagne("m", "quick", False)

    assert reponse["success"] is True
    assert reponse["model"] == "m"
    _attendre_fin(campagne)


def test_route_post_campagne_409_si_deja_en_cours(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    moteur.active = lambda: {"run_id": "bloque"}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01,
                                  suite_store=_SuiteFauxToujoursComplet())
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.get_campagne_catalogue",
        lambda: campagne)
    routes.handle_post_campagne("m", "quick", False)

    try:
        with pytest.raises(HTTPException) as exc:
            routes.handle_post_campagne("m", "quick", False)
        assert exc.value.status_code == 409
    finally:
        campagne.annuler()
        _attendre_fin(campagne)


def test_route_get_campagne_sans_campagne_rend_actif_faux(monkeypatch):
    campagne = CampagneCatalogue(_FakeBenchmarkEngine(), bench_store=_MagasinFaux({}))
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.get_campagne_catalogue",
        lambda: campagne)

    assert routes.handle_get_campagne() == {"success": True, "actif": False}


def test_route_get_campagne_rend_l_etat_courant(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    moteur.active = lambda: {"run_id": "bloque"}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01,
                                  suite_store=_SuiteFauxToujoursComplet())
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.get_campagne_catalogue",
        lambda: campagne)
    routes.handle_post_campagne("m", "quick", False)

    try:
        reponse = routes.handle_get_campagne()
        assert reponse["actif"] is True
        assert reponse["model"] == "m"
        assert reponse["statut"] == "en_cours"
    finally:
        campagne.annuler()
        _attendre_fin(campagne)


def test_route_post_annuler_relaie_le_resultat(monkeypatch):
    moteur = _FakeBenchmarkEngine()
    moteur.active = lambda: {"run_id": "bloque"}
    campagne = CampagneCatalogue(moteur, bench_store=_MagasinFaux({}), intervalle_s=0.01,
                                  suite_store=_SuiteFauxToujoursComplet())
    monkeypatch.setattr(
        "backend.model_intelligence.campagne_catalogue.get_campagne_catalogue",
        lambda: campagne)
    routes.handle_post_campagne("m", "quick", False)

    reponse = routes.handle_post_campagne_annuler()

    assert reponse == {"success": True, "annulee": True}
    _attendre_fin(campagne)


def test_les_routes_de_campagne_sont_montees():
    chemins = [r.path for r in routes.router.routes]

    assert "/models/catalogue/campagne" in chemins
    assert "/models/catalogue/campagne/annuler" in chemins
