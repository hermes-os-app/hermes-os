"""`GET /cockpit/overview` — la situation que lit le Cockpit (2026-10-08).

Chaque test nomme l'incident qu'il empêche :

* le Cockpit lisait `/missions`, qui annonçait `RUNNING` pour une mission
  qu'aucune marche ne portait plus — « en cours » pour toujours, au-dessus
  d'un processus redémarré depuis des jours ;
* un objectif annulé gardait des nœuds `running` : le montrer avec une
  « tâche courante » ferait croire qu'il travaille encore ;
* la recommandation du planificateur (`recommande`) n'est pas le modèle
  qui a tourné — seul le routage enregistré peut se dire « décision » ;
* une approbation Aegis sans exécution reliée ne doit pas être rattachée à
  une exécution au hasard ;
* une vue d'observation qui accepterait autre chose que `GET` deviendrait
  un second chemin vers l'état.
"""

from __future__ import annotations

import pytest


def _ligne(identifiant: str, phase: str, vivant: bool = False, mode: str = "mission") -> dict:
    return {"id": identifiant, "mode": mode, "titre": identifiant, "statut": "x",
            "phase": phase, "vivant": vivant, "cree_le": "2026-10-08T00:00:00",
            "progression": 0.0, "taches": 1, "projet": ""}


def _projection(identifiant: str, phase: str, *, taches=None, courante=None,
                approbations=(), qualite="non_mesuree", verification=None) -> dict:
    return {
        "id": identifiant, "mode": "mission", "mission_id": identifiant, "goal_id": "",
        "titre": identifiant, "statut": "x", "phase": phase, "vivant": phase == "en_cours",
        "raison": "", "cree_le": None, "demarre_le": None, "fini_le": None, "projet": None,
        "plan": {"taches": taches or []}, "progression": {"total": len(taches or []), "pct": 0.0},
        "tache_courante": courante, "approbation_en_attente": None,
        "approbations": [{"id": a} for a in approbations], "porte_previsionnelle": None,
        "qualite": qualite, "verification": verification, "budget": None,
        "recuperation": [], "resultat": None,
    }


def _tache(identifiant: str, statut: str, *, routage=None, recommande="") -> dict:
    return {"id": identifiant, "titre": identifiant, "statut": statut, "modele_servi": "",
            "runtime_servi": "", "recommande": recommande, "routage": routage,
            "run": None, "erreurs": [], "tentatives": 1}


@pytest.fixture
def sources(monkeypatch):
    from backend.runs import projection

    etat: dict = {"lignes": [], "projections": {}}
    monkeypatch.setattr(projection, "lister", lambda limite=100: etat["lignes"])
    monkeypatch.setattr(projection, "projeter", lambda cle: etat["projections"].get(cle))
    return etat


def test_une_execution_sans_marche_vivante_n_est_jamais_active(sources):
    from backend.runs.situation import situation

    sources["lignes"] = [_ligne("vive", "en_cours", vivant=True), _ligne("orpheline", "interrompue")]
    sources["projections"] = {
        "vive": _projection("vive", "en_cours", taches=[_tache("t1", "running")], courante="t1"),
        "orpheline": _projection("orpheline", "interrompue", taches=[_tache("t2", "failed")]),
    }

    s = situation()

    assert [r["id"] for r in s["travail"]["actives"]] == ["vive"]
    assert [r["id"] for r in s["travail"]["interrompues"]] == ["orpheline"]
    assert s["travail"]["actives"][0]["tache"]["en_cours"] is True
    # L'interrompue dit où elle s'est arrêtée — sans prétendre y travailler.
    assert s["travail"]["interrompues"][0]["tache"]["en_cours"] is False


def test_une_execution_annulee_n_a_plus_de_tache_courante(sources):
    from backend.runs.situation import situation

    sources["lignes"] = [_ligne("annulee", "annulee")]
    sources["projections"] = {
        "annulee": _projection("annulee", "annulee", taches=[_tache("t", "running")], courante="t"),
    }

    assert situation()["travail"]["recentes"][0]["tache"] is None


def test_le_routage_cite_est_celui_qui_a_ete_enregistre(sources):
    from backend.runs.situation import situation

    enregistre = {"timestamp": "2026-10-08T05:00:00", "modele": "servi-9b",
                  "runtime_servi": "hermes-agent", "arbitrage": {"source_modele": "décideur"}}
    sources["lignes"] = [_ligne("m", "terminee")]
    sources["projections"] = {"m": _projection("m", "terminee", taches=[
        _tache("pas-encore", "pending", recommande="recommande-27b"),
        _tache("faite", "completed", routage=enregistre),
    ])}

    s = situation()

    assert s["dernier_routage_mission"]["modele"] == "servi-9b"
    assert s["dernier_routage_mission"]["arbitrage"] == {"source_modele": "décideur"}
    assert "recommande-27b" not in str(s)


def test_aucun_routage_enregistre_ne_fabrique_pas_de_decision(sources):
    from backend.runs.situation import situation

    sources["lignes"] = [_ligne("m", "terminee")]
    sources["projections"] = {"m": _projection("m", "terminee", taches=[_tache("t", "completed")])}

    assert situation()["dernier_routage_mission"] is None


def test_une_approbation_n_est_reliee_qu_a_l_execution_qui_la_porte(sources):
    from backend.runs.situation import situation

    sources["lignes"] = [_ligne("a", "attente_approbation"), _ligne("b", "terminee")]
    sources["projections"] = {
        "a": _projection("a", "attente_approbation", approbations=["appr-1"]),
        "b": _projection("b", "terminee"),
    }

    assert situation()["approbations_liees"] == {"appr-1": "a"}


def test_la_qualite_et_les_defauts_sont_lus_jamais_deduits(sources):
    from backend.runs.situation import situation

    verification = {"verdict": "echoue", "measured": True, "verified": False, "contradicted": True,
                    "summary": "1 modified", "livrable_vide": {"fichier": "x"}}
    sources["lignes"] = [_ligne("m", "terminee")]
    sources["projections"] = {"m": _projection("m", "terminee", qualite="contredite",
                                               verification=verification)}

    r = situation()["travail"]["recentes"][0]
    assert r["qualite"] == "contredite"
    assert r["verification"]["defauts"] == ["livrable_vide"]
    # Sans vérification, rien n'est inventé : `None`, pas un verdict.
    sources["projections"]["m"] = _projection("m", "terminee")
    assert situation()["travail"]["recentes"][0]["verification"] is None


def test_une_projection_illisible_ne_coute_pas_le_reste(sources, monkeypatch):
    from backend.runs import projection
    from backend.runs.situation import situation

    sources["lignes"] = [_ligne("casse", "terminee"), _ligne("bonne", "terminee")]

    def projeter(cle):
        if cle == "casse":
            raise RuntimeError("journal illisible")
        return _projection(cle, "terminee")

    monkeypatch.setattr(projection, "projeter", projeter)
    assert [r["id"] for r in situation()["travail"]["recentes"]] == ["bonne"]


def test_la_route_cockpit_est_en_lecture_seule():
    from backend.runs.routes_cockpit import router

    methodes = {m for route in router.routes for m in getattr(route, "methods", set())}
    assert methodes <= {"GET", "HEAD"}, methodes


def test_la_route_cockpit_est_montee_sous_l_api():
    from backend.main import app

    chemins = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/cockpit/overview" in chemins
