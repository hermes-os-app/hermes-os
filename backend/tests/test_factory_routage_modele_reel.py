"""Le modèle qui sert un rôle de la Factory est celui que l'éditeur annonce.

Test du site de présentation, 2026-10-21 : l'éditeur affichait SPEC_WRITER →
qwen3.8-27b-iq2s et MISSION_PLANNING → lfm2.5-24b, mais le routeur, laissé
seul quand aucun override n'était posé, a servi frognano-4b puis ornith. Les
résultats de l'essai ne mesuraient pas les modèles qu'on croyait mesurer.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from backend.factory import modeles
from backend.factory.execution import ExecuteurParMission
from backend.factory.orchestrateur import DemandeRole, Orchestrateur, ResultatRole
from backend.factory.roles import registre
from backend.runtime.role_overrides import RoleOverrideStore
from backend.tests.test_software_factory import SPEC_COMPLETE, _travail, store  # noqa: F401  (fixture)


@pytest.fixture(autouse=True)
def magasin(tmp_path, modeles_sur_le_disque):
    modeles.utiliser_pour_tests(RoleOverrideStore(tmp_path / "factory.json"))
    yield
    modeles.utiliser_pour_tests(None)


def _executer_avec_missions_factices(monkeypatch, role_id, servi):
    from backend.mission import routes

    vus = {}

    async def create_mission(corps):
        vus["metadata"] = corps["metadata"]
        return {"mission_id": "m1"}

    async def start_mission(mid, detache=False):
        return {}

    noeud = SimpleNamespace(title="t", result_summary="ok", status="completed", resultat="sortie",
                            model_used=servi)
    monkeypatch.setattr(routes, "create_mission", create_mission)
    monkeypatch.setattr(routes, "start_mission", start_mission)
    monkeypatch.setattr(routes, "get_mission_by_id",
                        lambda mid: SimpleNamespace(mission_id=mid, nodes=[noeud], metadata={}))
    d = DemandeRole(travail_id="f1", cycle=1, role=registre().role(role_id), prompt="p", workspace="/tmp",
                    projet_id="p", titre="t", portee_session="s", taches=[])
    return asyncio.run(ExecuteurParMission().executer(d)), vus["metadata"]


def test_sans_override_le_modele_affiche_est_quand_meme_demande(monkeypatch):
    role = registre().role("SPEC_WRITER")
    assert modeles.modele_impose("SPEC_WRITER") is None
    _, metadata = _executer_avec_missions_factices(monkeypatch, "SPEC_WRITER", "x")
    assert metadata["routage"] == {"modele": modeles.modele_par_defaut(role)}


def test_un_override_prime_sur_le_defaut(monkeypatch):
    role = registre().role("CODE_REVIEW")
    autre = next(t for t in modeles.candidats() if t != modeles.modele_par_defaut(role))
    modeles.assigner("CODE_REVIEW", autre)
    _, metadata = _executer_avec_missions_factices(monkeypatch, "CODE_REVIEW", autre)
    assert metadata["routage"] == {"modele": autre}


def test_le_resultat_porte_le_modele_demande_a_cote_du_modele_servi(monkeypatch):
    res, metadata = _executer_avec_missions_factices(monkeypatch, "SPEC_WRITER", "frognano-4b-bf16-mtp-128k")
    assert res.modele == "frognano-4b-bf16-mtp-128k"
    assert res.modele_demande == metadata["routage"]["modele"] != res.modele


def test_un_ecart_entre_modele_demande_et_servi_est_dit_sur_l_intervention(store, tmp_path):  # noqa: F811
    from backend.tests.test_software_factory import FauxExecuteur

    class Ecart(FauxExecuteur):
        async def executer(self, d):
            if d.role.id == "SPEC_WRITER":
                self.appels.append(d)
                return ResultatRole(statut="termine", sortie=SPEC_COMPLETE, mission_id="m1",
                                    modele="frognano-4b-bf16-mtp-128k", modele_demande="qwen3.8-27b-iq2s-mtp-128k")
            return await super().executer(d)

    t = _travail(store, tmp_path)
    orch = Orchestrateur(store, Ecart(), checkpoint=lambda w, tid: "cp1")
    try:
        asyncio.run(orch.derouler(t["id"]))
    except Exception:  # noqa: BLE001 - la spécification factice est illisible : seul l'écart compte ici
        pass
    spec = next(e for e in store.executions(t["id"]) if e["role"] == "SPEC_WRITER")
    assert "≠ modèle demandé" in spec["erreur"] and "frognano" in spec["erreur"]


def test_le_budget_de_la_mission_vaut_le_delai_du_role(monkeypatch):
    """Carnet (fact_45f0e4fc68b7, 2026-10-30) : la Factory accordait 7200 s au rôle mais la mission gardait son budget
    par défaut de 3600 s. t3 fut coupée à 3600 s pile, t5 refusée à « 5582 s consommées sur 3600 s », travail bloqué."""
    from backend.mission import routes
    from backend.factory.execution import ATTENTE_CARTE_MAX_S, DELAI_ROLE_S

    mission = SimpleNamespace(mission_id="m1", nodes=[], metadata={}, max_duration_seconds=3600.0)

    async def create_mission(corps):
        return {"mission_id": "m1"}

    async def start_mission(mid, detache=False):
        return {}

    monkeypatch.setattr(routes, "create_mission", create_mission)
    monkeypatch.setattr(routes, "start_mission", start_mission)
    monkeypatch.setattr(routes, "get_mission_by_id", lambda mid: mission)
    d = DemandeRole(travail_id="f1", cycle=1, role=registre().role("FACTORY_BUILDER"), prompt="p", workspace="/tmp",
                    projet_id="p", titre="t", portee_session="s", taches=[])
    asyncio.run(ExecuteurParMission().executer(d))
    # Plus l'attente de la carte (m9 du 2026-11-07) : la surveillance ne la compte pas dans le délai du rôle, et un
    # budget de mission égal au délai coupait un rôle qui avait attendu son tour.
    assert mission.max_duration_seconds == float(DELAI_ROLE_S) + ATTENTE_CARTE_MAX_S
