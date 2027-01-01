"""§9.3 A-5 — économies équivalent-cloud.

Incidents que ces tests empêchent :

* **un run cloud compté comme une économie** — il a coûté, il n'a rien
  épargné ; ni un tour de conversation servi par OpenRouter ;
* **un tarif inventé** quand le catalogue est injoignable ou que la
  référence a disparu : l'économie est alors `None`, pas un chiffre gardé
  de mémoire ;
* **un fournisseur inconnu présumé local** : il est compté à part ;
* **un total tronqué sans le dire** — `list_records` plafonne à 1000 ;
  la somme de l'audit ne doit pas.
"""
from __future__ import annotations

import pytest

from backend.runs.economies import economies, prix_de_reference

_CATALOGUE = [
    {"id": "~anthropic/claude-sonnet-latest", "pricing": {"prompt": "0.000002", "completion": "0.00001"}},
    {"id": "gratuit", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "illisible", "pricing": {"prompt": "n/a", "completion": "0.1"}},
]


def test_les_tarifs_viennent_du_catalogue_ou_ne_viennent_pas() -> None:
    prix = prix_de_reference(
        ("~anthropic/claude-sonnet-latest", "gratuit", "illisible", "disparu"),
        charger=lambda: _CATALOGUE)

    assert prix["~anthropic/claude-sonnet-latest"] == {"entree": 2e-06, "sortie": 1e-05}
    assert prix["gratuit"] == {"entree": 0.0, "sortie": 0.0}
    assert prix["illisible"] is None
    assert prix["disparu"] is None


def test_catalogue_injoignable_aucun_tarif() -> None:
    def panne():
        raise OSError("réseau")

    assert prix_de_reference(("~anthropic/claude-sonnet-latest",), charger=panne) == {
        "~anthropic/claude-sonnet-latest": None}


def test_seuls_les_jetons_locaux_sont_une_economie() -> None:
    runs = [
        {"fournisseur": "local", "cout": 0, "jetons_entree": 1000, "jetons_sortie": 200},
        {"fournisseur": "llamacpp,local", "cout": 0, "jetons_entree": 500, "jetons_sortie": 100},
        {"fournisseur": "openrouter", "cout": 0, "jetons_entree": 9999, "jetons_sortie": 9999},
        {"fournisseur": "", "cout": 0.25, "jetons_entree": 9999, "jetons_sortie": 9999},
        {"fournisseur": "fournisseur-mystere", "cout": 0, "jetons_entree": 7, "jetons_sortie": 7},
    ]
    chat = {"ornith-1.5-9b-mtp-192k": 300, "anthropic/claude-sonnet-5": 5000, "": 50}
    prix = {"ref": {"entree": 2e-06, "sortie": 1e-05}, "absente": None}

    r = economies(runs, chat, prix)

    assert r["jetons_locaux"] == {"entree": 1500, "sortie": 650,
                                  "dont_conversation_sortie": 350}
    assert r["runs"] == {"local": 2, "cloud": 2, "non_attribue": 1}
    assert r["cout_cloud_reel_usd"] == 0.25
    assert r["equivalent_cloud_usd"]["ref"] == pytest.approx(1500 * 2e-06 + 650 * 1e-05)
    assert r["equivalent_cloud_usd"]["absente"] is None
    assert r["plancher"] is True


def test_la_somme_de_l_audit_n_a_pas_le_plafond_de_list_records(tmp_path, monkeypatch) -> None:
    from datetime import datetime

    from backend.core import audit_log
    from backend.memory.db import init_db, make_engine, make_session_factory

    engine = make_engine(str(tmp_path / "a.db"))
    init_db(engine)
    session = make_session_factory(engine)()
    for i in range(1205):
        session.add(audit_log.AuditRecord(
            id=f"a{i}", timestamp=datetime(2026, 9, 29), agent="hermes_prime",
            tokens_used=2,
            routing_decision='{"model_selected": "ornith"}' if i % 2 else "null"))
    session.commit()

    totaux = audit_log.jetons_de_reponse_par_modele(session)

    assert sum(totaux.values()) == 2410
    assert totaux["ornith"] == 1204
    assert len(audit_log.list_records(session, limit=5000)) == 1000
