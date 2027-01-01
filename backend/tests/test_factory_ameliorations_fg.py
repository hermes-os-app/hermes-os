"""F et G (Factory v4) : changements à l'essai, retirés sur régression, adoptés s'ils sont nettement meilleurs.

Incidents empêchés : un réglage automatique gardé sans mesure (le « gain » d'un seul run chanceux), une Factory qui
s'améliore seule alors que l'opérateur ne l'a pas allumée, et un banc de nuit qui déborde sur le briefing de 5 h.
"""
from __future__ import annotations

from datetime import datetime

from backend.factory import ameliorations as am

REF = {"m2": {"juge": 1.0, "erreurs": 2, "duree_s": 1000}}


def _poser(f, applique):
    am.basculer(True, chemin=f)
    return am.essayer("modele_role", "FACTORY_BUILDER", "tiel", "gyro", "challenger",
                      appliquer=applique.append, chemin=f)


def test_coupe_par_defaut_rien_ne_change(tmp_path):
    f = tmp_path / "a.json"
    applique = []
    assert am.actif(chemin=f) is False
    assert am.essayer("conduite", "x", 1, 2, "r", appliquer=applique.append, chemin=f) is None
    assert applique == []


def test_regression_retire_et_retablit(tmp_path):
    f = tmp_path / "a.json"
    applique, retablis = [], []
    e = _poser(f, applique)
    assert applique == ["gyro"]
    tr = am.noter_run({"mission": "m2", "juge": 0.6, "erreurs": 2, "duree_s": 900}, REF, retablir=retablis.append, chemin=f)
    assert tr[0]["etat"] == "retire" and "déjà réussie" in tr[0]["verdict"] and retablis[0]["id"] == e["id"]
    assert am.choisis_par_la_factory(chemin=f) == {}


def test_adopte_seulement_nettement_meilleur_apres_trois_runs(tmp_path):
    f = tmp_path / "a.json"
    _poser(f, [])
    vite = {"mission": "m2", "juge": 1.0, "erreurs": 1, "duree_s": 700}
    assert am.noter_run(vite, REF, retablir=lambda e: None, chemin=f) == []
    assert "FACTORY_BUILDER" in am.choisis_par_la_factory(chemin=f)  # G1 : visible pendant l'essai
    am.noter_run(vite, REF, retablir=lambda e: None, chemin=f)
    tr = am.noter_run(vite, REF, retablir=lambda e: None, chemin=f)
    assert tr[0]["etat"] == "adopte"
    # Un gain de 10 % seulement ne suffit pas : l'ancien réglage revient.
    g = tmp_path / "b.json"
    _poser(g, [])
    retablis = []
    for _ in range(3):
        tr = am.noter_run({"mission": "m2", "juge": 1.0, "erreurs": 2, "duree_s": 900}, REF, retablir=retablis.append, chemin=g)
    assert tr[0]["etat"] == "retire" and len(retablis) == 1


def test_annulation_d_un_clic(tmp_path):
    f = tmp_path / "a.json"
    e = _poser(f, [])
    retablis = []
    assert am.annuler(e["id"], retablir=retablis.append, chemin=f)["etat"] == "annule"
    assert len(retablis) == 1 and am.etat(chemin=f)["journal"][-1]["evenement"] == "essai_annule"


def test_nuit_rotation_et_challenger_une_nuit_sur_deux():
    assert am.dans_la_nuit(datetime(2026, 11, 14, 23, 5)) and am.dans_la_nuit(datetime(2026, 11, 15, 4, 29))
    assert not am.dans_la_nuit(datetime(2026, 11, 15, 4, 30))
    assert am.fin_de_nuit(datetime(2026, 11, 14, 23, 5)) == datetime(2026, 11, 15, 4, 30)
    m = ["m2", "m3", "m4", "m7", "m9"]
    a = am.missions_de_la_nuit(m, datetime(2026, 11, 14, 23, 0))
    b = am.missions_de_la_nuit(m, datetime(2026, 11, 15, 23, 0))
    assert len(a) == 3 and a != b
    assert am.missions_de_la_nuit(m, datetime(2026, 11, 15, 3, 0)) == a  # 3 h appartient à la nuit de la veille
    roles = {"FACTORY_BUILDER": "tiel", "CODE_REVIEW": "saluki"}
    cat = ["tiel", "saluki", "gyro"]
    nuits = [am.challenger(roles, cat, datetime(2026, 11, d, 23, 0)) for d in (14, 15)]
    assert sum(x is None for x in nuits) == 1  # une nuit sur deux
    c = next(x for x in nuits if x)
    assert c["apres"] in cat and c["apres"] != c["avant"]
