"""I2/I3 (Factory v4) : leçons par rôle et type de mission, au plus 8 actives, archivées jamais supprimées.

Incident empêché : un conseil appris sur un site web (« vérifie le rendu dans Chromium ») servi à un script CLI, et une
liste de pièges qui grossissait sans fin jusqu'à noyer la consigne du rôle.
"""
from __future__ import annotations

from backend.factory import lecons


def test_une_lecon_ne_sert_que_son_role_et_son_type(tmp_path):
    f = tmp_path / "l.json"
    lecons.ajouter("FACTORY_BUILDER", "type:site_web", "Vérifie le rendu", "retour", chemin=f)
    assert lecons.actives("FACTORY_BUILDER", "type:site_web", chemin=f) == ["Vérifie le rendu"]
    assert lecons.actives("FACTORY_BUILDER", "type:script", chemin=f) == []
    assert lecons.actives("CODE_REVIEW", "type:site_web", chemin=f) == []
    assert lecons.portee("script", "p1", depot_existant=True) == "projet:p1"
    assert lecons.portee("script", "p1") == "type:script"


def test_au_plus_huit_actives_la_plus_ancienne_archivee_jamais_supprimee(tmp_path):
    f = tmp_path / "l.json"
    for i in range(10):
        lecons.ajouter("R", "type:x", f"leçon {i}", "banc", chemin=f, maintenant=1000.0 + i)
    toutes = lecons.lister(chemin=f)
    assert len(toutes) == 10
    assert sum(l["etat"] == "active" for l in toutes) == 8
    assert {l["texte"] for l in toutes if l["etat"] == "archivee"} == {"leçon 0", "leçon 1"}


def test_inutilisee_trente_jours_archivee_puis_reactivable(tmp_path):
    f = tmp_path / "l.json"
    l = lecons.ajouter("R", "type:x", "vieille", "retour", chemin=f, maintenant=0.0)
    assert lecons.entretenir(chemin=f, maintenant=31 * 86400.0) == [l["id"]]
    assert lecons.actives("R", "type:x", chemin=f) == []
    lecons.changer_etat(l["id"], "active", chemin=f)
    assert lecons.actives("R", "type:x", chemin=f) == ["vieille"]
