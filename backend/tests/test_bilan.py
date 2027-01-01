"""Le bilan de la semaine (audit E10) : des faits, une seule proposition, et jamais une source muette passée sous silence."""
from __future__ import annotations

import json
import time
from datetime import datetime

import pytest

from backend.bilan import semaine as S
from backend.core import etat

JOUR = 86_400


@pytest.fixture(autouse=True)
def seul(tmp_path, monkeypatch):
    from backend.ecrans import audit

    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path / "-".join(p))
    monkeypatch.setattr(audit, "dernier", lambda: None)
    monkeypatch.setattr(S, "SOURCES", {"studio": lambda d: (["3 rendus au Studio"], [])})
    monkeypatch.setattr(S, "ACTIVITES", {})
    return tmp_path


def _usage(tmp, **jours):
    (tmp / "usage-ecrans.json").write_text(json.dumps({k: time.time() - v * JOUR for k, v in jours.items()}), encoding="utf-8")


def test_un_ecran_n_est_dit_inutile_qu_apres_deux_semaines_de_releve(seul):
    _usage(seul, depuis=5, studio=0)
    assert S.bilan()["ecrans_non_ouverts"] == []
    _usage(seul, depuis=20, **{v: 1 for v in S.LIEUX if v != "voice"})
    b = S.bilan()
    assert b["ecrans_non_ouverts"] == ["Voix"] and b["proposition"]["vue"] == "voice"


def test_un_ecran_degrade_passe_avant_un_echec_et_une_seule_proposition_sort(monkeypatch):
    from backend.ecrans import audit

    monkeypatch.setattr(S, "SOURCES", {"studio": lambda d: ([], ["Studio, plan_3 : mémoire pleine"])})
    assert "plan_3" in S.bilan()["proposition"]["texte"]
    monkeypatch.setattr(audit, "dernier", lambda: {"le": time.time(), "pires": [{"ecran": "neural", "quoi": "presque vide"}]})
    p = S.bilan()["proposition"]
    assert p["vue"] == "neural" and "Mémoire" in p["texte"]


def test_une_source_en_panne_se_dit_et_n_efface_pas_les_autres(monkeypatch):
    def panne(d):
        raise OSError("disque débranché")

    monkeypatch.setattr(S, "SOURCES", {"studio": panne, "atelier": lambda d: (["1 travail livré"], [])})
    b = S.bilan()
    assert b["faits"] == ["1 travail livré"] and b["illisibles"] == ["studio"]


def test_noter_un_ecran_ne_garde_que_sa_date(seul):
    S.noter("studio")
    S.noter("<script>")
    assert set(json.loads((seul / "usage-ecrans.json").read_text())) == {"depuis", "studio"}


@pytest.mark.parametrize("quand, attendu", [
    (datetime(2026, 12, 23, 12), datetime(2026, 12, 27, 18)), (datetime(2026, 12, 27, 17), datetime(2026, 12, 27, 18)),
    (datetime(2026, 12, 27, 18, 1), datetime(2027, 1, 3, 18))])
def test_l_annonce_tombe_le_dimanche_a_18_h(quand, attendu):
    assert S.prochain(quand) == attendu


def test_chaque_jour_compte_ce_qui_s_y_est_passe_et_une_source_muette_n_est_pas_un_zero(monkeypatch):
    def panne(d):
        raise OSError("base verrouillée")

    fin = datetime(2026, 12, 28, 12).timestamp()
    monkeypatch.setattr(S, "ACTIVITES", {"rendus": panne, "conversations": lambda d: [
        datetime(2026, 12, 28, 0, 5).timestamp(), datetime(2026, 12, 27, 23, 55).timestamp(), datetime(2026, 12, 27, 8).timestamp(),
        datetime(2026, 12, 1).timestamp()]})
    jours = S.bilan(fin)["jours"]
    assert [j["jour"][-2:] for j in jours] == ["22", "23", "24", "25", "26", "27", "28"]
    assert [j["conversations"] for j in jours] == [0, 0, 0, 0, 0, 2, 1]
    assert {j["rendus"] for j in jours} == {None}


def test_une_erreur_de_programme_se_lit_en_francais():
    """Le Foyer proposait de « Reprendre ce qui a échoué : URLError: <urlopen error [Errno 111] Connection refused> » (2026-12-28)."""
    assert S.en_clair("URLError: <urlopen error [Errno 111] Connection refused>") == "le serveur d'images était arrêté"
    assert S.en_clair("Visage méconnaissable") == "Visage méconnaissable"
