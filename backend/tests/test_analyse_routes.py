"""§9.3 A-6 — statistiques par route (agent, modèle).

Incidents que ces tests empêchent :

* **un 100 % sur rien** — `GET /api/v1/agents` rendait `success_rate:
  100.0` pour un agent qui n'avait jamais rien exécuté
  (`vue_operations._taux_mesure`). Une route sans run terminé doit dire
  `None` ;
* **un run en cours compté comme un échec** (ou une réussite) : il n'est
  pas encore arrivé ;
* **une conversation sans décision de routage écartée** : la cacher
  embellirait le taux de la route.
"""
from __future__ import annotations

from backend.runs.analyse_routes import routes_des_runs, routes_du_chat


def _run(statut: str, *, modele: str = "ornith", agent: str = "hermes-agent",
         cause: str | None = None, debut: str | None = "2026-09-29T01:00:00",
         fin: str | None = "2026-09-29T01:00:10", sortie: int = 100,
         tentative: int = 1) -> dict:
    return {"agent": agent, "modele": modele, "runtime": "llamacpp",
            "statut": statut, "cause": cause, "demarre_le": debut,
            "fini_le": fin, "jetons_sortie": sortie, "tentative": tentative}


def test_les_routes_des_runs_comptent_seulement_ce_qui_est_arrive() -> None:
    routes = routes_des_runs([
        _run("reussi"), _run("reussi", fin="2026-09-29T01:00:30"),
        _run("echoue", cause="contexte", tentative=2),
        _run("en_cours", fin=None),
        _run("reussi", modele="gpt-oss"),
    ])
    ornith = next(r for r in routes if r["modele"] == "ornith")

    assert ornith["executions"] == 4
    assert ornith["terminees"] == 3
    assert ornith["reussies"] == 2
    assert ornith["taux_reussite"] == 66.7
    assert ornith["causes"] == {"contexte": 1}
    assert ornith["reprises"] == 1
    assert ornith["duree_p50_s"] == 10.0
    assert routes[0]["modele"] == "ornith"  # la route la plus empruntée d'abord


def test_une_route_sans_run_termine_n_a_pas_de_taux() -> None:
    [route] = routes_des_runs([_run("en_attente", debut=None, fin=None)])
    assert route["taux_reussite"] is None
    assert route["duree_p50_s"] is None
    assert route["jetons_sortie_moyens"] is None


def test_un_echec_sans_cause_est_nomme_comme_tel() -> None:
    [route] = routes_des_runs([_run("perdu")])
    assert route["causes"] == {"non_nommee": 1}


def test_les_routes_du_chat_suivent_la_decision_de_routage() -> None:
    routes = routes_du_chat([
        {"agent": "hermes_prime", "result": "success", "first_token_ms": 700,
         "tokens_per_second": 50.0, "duration_ms": 2000,
         "routing_decision": {"model_selected": "ornith"}},
        {"agent": "hermes_prime", "result": "failed", "first_token_ms": None,
         "tokens_per_second": None, "duration_ms": 500,
         "routing_decision": '{"model_selected": "ornith"}'},
        {"agent": "hermes_prime", "result": "success", "routing_decision": None},
    ])
    ornith = next(r for r in routes if r["modele"] == "ornith")
    sans = next(r for r in routes if r["modele"] == "")

    assert ornith["executions"] == 2 and ornith["taux_reussite"] == 50.0
    assert ornith["ttft_p50_s"] == 0.7
    assert ornith["debit_moyen_tps"] == 50.0
    assert sans["executions"] == 1


def test_la_vue_lit_le_registre_et_l_audit(monkeypatch) -> None:
    from backend.runs import registre
    from backend.services import vue_operations

    class _Run:
        def __init__(self, d):
            self._d = d

        def to_dict(self):
            return self._d

    class _Registre:
        def recents(self, limite):
            return [_Run(_run("reussi"))]

    monkeypatch.setattr(registre, "Registre", _Registre)
    vue = vue_operations.routes_modele_agent()

    assert vue["missions"]["disponible"] is True
    assert vue["missions"]["donnees"][0]["reussies"] == 1
    assert "conversation" in vue
