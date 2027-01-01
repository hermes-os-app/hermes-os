"""H4 (Factory v4) : un travail à la fois, les autres en file ordonnée (Jarvis, opérateur, banc ; puis le rang choisi).

Incident empêché : deux travaux déroulés ensemble, le second évinçait le constructeur 27B du premier en plein rôle.
"""
from __future__ import annotations

from backend.factory import file_travaux


def _t(tid, origine, entree, rang=None, statut="RECEIVED"):
    return {"id": tid, "statut": statut,
            "changements": {"file": {"origine": origine, "entree_le": entree, "rang": rang}}}


def test_jarvis_puis_operateur_puis_banc_puis_arrivee():
    travaux = [_t("b", "banc", 1), _t("o2", "operateur", 3), _t("j", "jarvis", 9), _t("o1", "operateur", 2),
               {"id": "x", "statut": "BUILDING", "changements": {}}]
    assert [t["id"] for t in file_travaux.en_attente(travaux)] == ["j", "o1", "o2", "b"]


def test_l_operateur_reordonne_sans_passer_devant_une_priorite_superieure():
    travaux = [_t("j", "jarvis", 9), _t("o1", "operateur", 1), _t("o2", "operateur", 2)]
    rangs = file_travaux.reordonner(travaux, ["o2", "inconnu", "o1"])
    assert rangs == {"o2": 0, "o1": 1}
    for t in travaux:
        if t["id"] in rangs:
            t["changements"]["file"]["rang"] = rangs[t["id"]]
    assert [t["id"] for t in file_travaux.en_attente(travaux)] == ["j", "o2", "o1"]


def test_origine_inconnue_vaut_operateur():
    assert file_travaux.entree("pirate", 5.0)["origine"] == "operateur"
