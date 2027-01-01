"""Nourrir le Catalogue mesuré depuis la Hermes Benchmark Suite (2026-10-09).

Le constat qui précède ce module : `BenchStore.record()` — la seule
écriture qui peuple `GET /models/catalogue` — n'était appelée que par les
tests. Aucune campagne de production n'existait. Trois sondes séparées
(`agentic_probe.py`, `code_bench.py`, `model_bench.py`) auraient pu
combler ce vide, mais deux défauts réels les disqualifient : `code_bench`
ne grade qu'une réponse déjà écrite (rien ne la génère), et `model_bench`
parle en dur à Ollama (`http://localhost:11434`) — éteint sur cette
machine, et de toute façon le backend secondaire du projet.

La Hermes Benchmark Suite (`backend/benchmark_suite/`), elle, tourne
déjà réellement contre llama.cpp, le backend primaire — 113 runs complets
existent en base au moment où ce module est écrit. Chaque tâche d'un run
porte une `category` (`backend/benchmark_suite/store.py`,
`BenchmarkTaskResultRow.category`) : certaines recoupent directement un
axe du catalogue. Ce module est le pont, au même endroit que
`benchmark_evidence_adapter.py` (qui nourrit le classement heuristique,
jamais ce catalogue) tire un `BenchmarkResult` d'une Evidence.

**La correspondance n'est pas universelle.** `capacite` et
`long_contexte` mesurent une échelle de fenêtres de contexte — la Suite
sert toujours un rôle à sa fenêtre configurée, elle ne fait pas varier le
contexte en escalier. Ces deux axes restent hors de portée de ce pont,
comme `vision`/`raisonnement` l'étaient avant lui : un vide documenté,
jamais simulé.

**Le verdict est une fraction, pas un palier.** L'axe `code` attendait un
nom (« mythique ») que seul un contenu disparu du dépôt savait produire ;
`bench_score.note_code` accepte maintenant aussi une fraction
(`note_taux`, même repli que `extraction`) — voir son docstring.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger("hermes_os.model_intelligence.campagne_catalogue")

#: axe du catalogue -> (rôle de la Suite, catégorie de tâche à filtrer ;
#: `None` = toutes les catégories du rôle comptent pour cet axe).
#: `micro` nourrit deux axes depuis un seul run — voir `verser_run`, qui
#: les écrit tous les deux plutôt que de lancer `micro` deux fois.
AXES_DEPUIS_SUITE: dict[str, tuple[str, Optional[str]]] = {
    "code": ("code", None),
    "vision": ("vision", None),
    "raisonnement": ("reasoning", None),
    "extraction": ("micro", "extraction"),
    "agentique": ("micro", "tool_use"),
}

#: Les rôles distincts à lancer pour couvrir tous les axes ci-dessus —
#: un seul run de `micro` suffit pour `extraction` et `agentique`.
ROLES_DEPUIS_SUITE: tuple[str, ...] = tuple(sorted({r for r, _ in AXES_DEPUIS_SUITE.values()}))


def verser_run(run_id: str, *, suite_store: Any = None, bench_store: Any = None) -> list[str]:
    """Écrit dans `BenchStore` tout ce qu'un run terminé de la Suite peut
    nourrir — zéro, un ou deux axes. Rend la liste des axes écrits.

    Appelé automatiquement à la fin de **chaque** run de la Suite
    (`BenchmarkEngine._run_and_clear`), qu'il ait été lancé par la
    campagne ou à la main depuis l'onglet Benchmark — un seul chemin
    d'écriture, jamais deux implémentations à maintenir en parallèle.
    """
    from backend.benchmark_suite.store import BenchmarkStore
    from backend.model_intelligence.bench_store import BenchStore

    suite_store = suite_store or BenchmarkStore()
    bench_store = bench_store or BenchStore()

    run = suite_store.get_run(run_id)
    if run is None or run.get("status") != "completed":
        return []

    axes = [axe for axe, (role, _) in AXES_DEPUIS_SUITE.items() if role == run["role"]]
    if not axes:
        return []

    taches = suite_store.get_task_results(run_id)
    ecrites: list[str] = []
    for axe in axes:
        _, categorie = AXES_DEPUIS_SUITE[axe]
        pertinentes = [t for t in taches if categorie is None or t.get("category") == categorie]
        if not pertinentes:
            continue

        par_categorie: dict[str, dict[str, int]] = {}
        for t in pertinentes:
            c = par_categorie.setdefault(t.get("category") or "", {"reussies": 0, "total": 0})
            c["total"] += 1
            if t.get("passed"):
                c["reussies"] += 1

        reussies = sum(1 for t in pertinentes if t.get("passed"))
        bench_store.record(
            run["model"], axe,
            verdict=f"{reussies}/{len(pertinentes)}",
            score=reussies / len(pertinentes),
            detail={
                "run_id": run_id, "role": run["role"], "mode": run.get("mode"),
                "categories": par_categorie,
            },
            runtime_version=run.get("runtime") or "",
        )
        ecrites.append(axe)
    return ecrites


class CampagneDejaEnCoursError(RuntimeError):
    """Refuse plutôt que de mettre en file — même discipline que
    `BenchmarkEngine.start` (un run à la fois, toute la carte à soi)."""


@dataclass
class EtatCampagne:
    campagne_id: str
    model: str
    mode: str
    a_faire: list[str]
    fait: list[str] = field(default_factory=list)
    role_en_cours: Optional[str] = None
    run_id_en_cours: Optional[str] = None
    #: en_cours | terminee | annulee | echouee
    statut: str = "en_cours"
    erreur: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "campagne_id": self.campagne_id, "model": self.model, "mode": self.mode,
            "a_faire": list(self.a_faire), "fait": list(self.fait),
            "role_en_cours": self.role_en_cours, "run_id_en_cours": self.run_id_en_cours,
            "statut": self.statut, "erreur": self.erreur,
        }


class CampagneCatalogue:
    """Enchaîne les rôles manquants de `ROLES_DEPUIS_SUITE` pour un
    modèle, un à la fois — `BenchmarkEngine` refuse déjà un second run
    concurrent, ce qui suffirait à la sûreté, mais la campagne doit aussi
    *attendre* la fin d'un rôle avant de lancer le suivant plutôt que
    d'échouer en boucle contre ce refus."""

    def __init__(self, engine: Any = None, *, bench_store: Any = None,
                 suite_store: Any = None, intervalle_s: float = 2.0) -> None:
        self._engine_force = engine
        self._bench_store_force = bench_store
        self._suite_store_force = suite_store
        self._intervalle = intervalle_s
        self._lock = threading.Lock()
        self._etat: Optional[EtatCampagne] = None
        self._annulee = threading.Event()

    def _moteur(self) -> Any:
        if self._engine_force is not None:
            return self._engine_force
        from backend.benchmark_suite.engine import get_benchmark_engine

        return get_benchmark_engine()

    def _magasin(self) -> Any:
        if self._bench_store_force is not None:
            return self._bench_store_force
        from backend.model_intelligence.bench_store import BenchStore

        return BenchStore()

    def _magasin_suite(self) -> Any:
        if self._suite_store_force is not None:
            return self._suite_store_force
        from backend.benchmark_suite.store import BenchmarkStore

        return BenchmarkStore()

    def lancer(self, model: str, *, mode: str = "quick", force: bool = False) -> EtatCampagne:
        with self._lock:
            if self._etat is not None and self._etat.statut == "en_cours":
                raise CampagneDejaEnCoursError(
                    f"une campagne tourne déjà pour {self._etat.model!r} "
                    f"({self._etat.campagne_id})")

            deja = {} if force else self._magasin().for_model(model)
            a_faire = [
                role for role in ROLES_DEPUIS_SUITE
                if any(axe not in deja for axe, (r, _) in AXES_DEPUIS_SUITE.items() if r == role)
            ]
            etat = EtatCampagne(
                campagne_id=f"camp_{uuid.uuid4().hex[:12]}", model=model, mode=mode,
                a_faire=a_faire,
            )
            if not a_faire:
                etat.statut = "terminee"
                self._etat = etat
                return etat

            self._etat = etat
            self._annulee.clear()
            thread = threading.Thread(
                target=self._executer, args=(etat,), daemon=True,
                name=f"campagne-catalogue-{etat.campagne_id}")
            thread.start()
            return etat

    def _executer(self, etat: EtatCampagne) -> None:
        moteur = self._moteur()
        suite_store = self._magasin_suite()
        for role in list(etat.a_faire):
            if self._annulee.is_set():
                with self._lock:
                    etat.statut = "annulee"
                return

            with self._lock:
                etat.role_en_cours = role

            run_id = self._demarrer_avec_reprise(moteur, role, etat)
            if run_id is None:
                # Annulée pendant l'attente d'un créneau libre, ou
                # `_demarrer_avec_reprise` a déjà posé "echouee" — ne pas
                # écraser son statut dans ce second cas.
                with self._lock:
                    if etat.statut == "en_cours":
                        etat.statut = "annulee"
                return

            with self._lock:
                etat.run_id_en_cours = run_id

            # `BenchmarkEngine.active()` relit le run depuis le magasin
            # (`self._store.get_run(...)`) plutôt que de se fier à son seul
            # pointeur en mémoire : juste après `start()`, l'écriture de
            # `create_run()` — faite par le thread de fond, pas par `start()`
            # lui-même — n'a pas forcément encore atteint la base. `active()`
            # rend alors `None` une fraction de seconde alors que le run
            # vient de démarrer, et la boucle d'attente ci-dessous le
            # prendrait pour terminé avant d'avoir commencé (constaté en
            # production le 2026-10-10 : chaque rôle de chaque modèle de la
            # campagne nocturne a fini en « introuvable » malgré des runs
            # réels et complets — `test_start_returns_a_run_id_immediately`
            # contourne déjà cette même course en sondant jusqu'à vrai).
            debut = time.monotonic() + 30
            while moteur.active() is None and time.monotonic() < debut:
                if self._annulee.is_set():
                    with self._lock:
                        etat.statut = "annulee"
                    return
                time.sleep(self._intervalle)

            while moteur.active() is not None:
                if self._annulee.is_set():
                    moteur.cancel(run_id)
                    with self._lock:
                        etat.statut = "annulee"
                    return
                time.sleep(self._intervalle)

            run = suite_store.get_run(run_id)
            with self._lock:
                if run is None or run.get("status") != "completed":
                    note = f"{role}: run {run.get('status') if run else 'introuvable'}; "
                    etat.erreur = (etat.erreur or "") + note
                etat.a_faire.remove(role)
                etat.fait.append(role)
                etat.role_en_cours = None
                etat.run_id_en_cours = None

        with self._lock:
            etat.statut = "annulee" if self._annulee.is_set() else "terminee"

    def _demarrer_avec_reprise(self, moteur: Any, role: str, etat: EtatCampagne) -> Optional[str]:
        """Un run individuel lancé à la main pendant la campagne fait
        échouer `start()` une fois (`BenchmarkAlreadyRunningError`) : la
        campagne attend son tour plutôt que d'abandonner le rôle."""
        from backend.benchmark_suite.engine import BenchmarkAlreadyRunningError
        from backend.benchmark_suite.schema import Mode, Role

        while not self._annulee.is_set():
            try:
                return moteur.start(role=Role(role), mode=Mode(etat.mode), model=etat.model,
                                     request_source="campagne_catalogue")
            except BenchmarkAlreadyRunningError:
                time.sleep(self._intervalle)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    etat.erreur = f"{role}: {exc}"
                    etat.statut = "echouee"
                return None
        return None

    def annuler(self) -> bool:
        with self._lock:
            if self._etat is None or self._etat.statut != "en_cours":
                return False
            run_id = self._etat.run_id_en_cours
        self._annulee.set()
        if run_id:
            self._moteur().cancel(run_id)
        return True

    def etat_actuel(self) -> Optional[EtatCampagne]:
        with self._lock:
            return self._etat


_campagne: Optional[CampagneCatalogue] = None


def get_campagne_catalogue() -> CampagneCatalogue:
    global _campagne
    if _campagne is None:
        _campagne = CampagneCatalogue()
    return _campagne


def reset_campagne_catalogue_for_tests() -> None:
    global _campagne
    _campagne = None
