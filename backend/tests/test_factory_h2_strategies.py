"""H2 (Factory v4) : deux autres stratégies, tracées, avant BLOCKED.

Incident empêché : un travail bloqué sur « reprises épuisées » alors que la même tâche passait en session neuve ou sur un
autre modèle (m3 du 2026-11-07, m9) ; l'opérateur relançait à la main ce que la Factory pouvait tenter seule.
"""
from __future__ import annotations

from backend.factory import strategies


def _t(**ch):
    return {"id": "t1", "cycle": 2, "changements": ch,
            "plan": [{"id": "a", "titre": "A", "objectif": "o", "livrables": ["x.py", "y.py"]}]}


def test_les_strategies_se_suivent_puis_le_blocage_tient():
    t = _t()
    a = strategies.suivante(t, "reprises_epuisees", "2 reprises", repli=lambda *_: "tiel")
    assert a["strategie"] == "session_neuve" and a["reprises"] == 0
    assert a["changements"]["h2"]["generation"] == 1
    t = {**t, "changements": a["changements"]}
    b = strategies.suivante(t, "stagnation", repli=lambda *_: "tiel")
    assert b["strategie"] == "autre_modele" and b["changements"]["h2"]["modele"] == "tiel"
    t = {**t, "changements": b["changements"]}
    assert strategies.suivante(t, "stagnation", repli=lambda *_: "tiel") is None  # deux essais, pas trois
    assert [e["strategie"] for e in strategies.essais(t)] == ["session_neuve", "autre_modele"]


def test_une_strategie_inapplicable_est_sautee_et_un_autre_blocage_n_en_declenche_aucune():
    t = {**_t(h2={"essais": [{"strategie": "session_neuve"}]})}
    c = strategies.suivante(t, "increment_en_echec", repli=lambda *_: None)
    assert c["strategie"] == "tache_decoupee" and all(len(x["livrables"]) == 1 for x in c["plan"])
    assert strategies.suivante(_t(), "contexte_obligatoire") is None


def test_session_et_modele_imposes():
    t = _t(h2={"generation": 2, "modele": "tiel"})
    assert strategies.portee("t1:FACTORY_BUILDER", t) == "t1:FACTORY_BUILDER:h2-2"
    assert strategies.portee("t1:X", _t()) == "t1:X"
    assert strategies.modele_impose(t, True) == "tiel" and strategies.modele_impose(t, False) == ""


def test_autre_modele_ne_reprend_pas_le_modele_deja_servi():
    """m4 du 2026-11-15 : Gyro refusé faute de RAM, Tiel servi à sa place ; « autre modèle » calculait le repli de Gyro,
    retombait sur Tiel, et le travail passait son second essai sur le modèle qui venait d'échouer."""
    t = _t(h2={"essais": [{"strategie": "session_neuve"}]})
    vus = []
    c = strategies.suivante(t, "stagnation", repli=lambda servis: vus.append(servis) or "tiel", servis=("tiel",))
    assert vus == [("tiel",)]
    assert c["strategie"] == "tache_decoupee"  # le seul repli est le modèle déjà servi : la stratégie est sautée
    d = strategies.suivante(t, "stagnation", repli=lambda servis: "qwen-27b", servis=("tiel",))
    assert d["strategie"] == "autre_modele" and d["changements"]["h2"]["modele"] == "qwen-27b"
