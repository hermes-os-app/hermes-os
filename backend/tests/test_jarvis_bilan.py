"""Le bilan du soir, le briefing dit en entier et la « mauvaise réponse » (2026-12-27)."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from backend.jarvis import bilan, cerveau, erreurs, meteo
from backend.jarvis import carnet as module_carnet
from backend.voice import jarvis_quotidien as q

SOIR = datetime(2026, 12, 27, 21, 5)


@pytest.fixture(autouse=True)
def donnees(tmp_path, monkeypatch):
    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: tmp_path.joinpath(*p))
    (tmp_path / "jarvis").mkdir()
    module_carnet.remplacer(None)

    async def muette(_ville):
        raise meteo.MeteoIndisponible("coupée")

    monkeypatch.setattr(meteo, "previsions", muette)
    monkeypatch.setattr(bilan, "_plat_du", lambda _j: "")
    yield
    module_carnet.remplacer(None)


def _lire(reponses):
    async def lire(chemin):
        r = reponses[chemin]
        if isinstance(r, Exception):
            raise r
        return r
    return lire


def test_le_bilan_dit_la_journee_demain_et_ce_qui_attend(monkeypatch):
    monkeypatch.setattr(bilan, "_plat_du", lambda _j: "un gratin")
    midi = datetime(2026, 12, 27, 12).timestamp()
    c = module_carnet.carnet()
    monkeypatch.setattr(c, "evenements", lambda d, f: [{"debut": datetime(2026, 12, 28, 14).timestamp(), "titre": "dentiste"}])
    dit, lignes = asyncio.run(bilan.composer(SOIR, _lire({
        "/factory/travaux": [{"titre": "Page de contact", "statut": "COMPLETED", "modifie_le": midi},
                             {"titre": "Vieux", "statut": "COMPLETED", "modifie_le": midi - 200_000}],
        "/studio/night": {"en_cours": False, "rapport": {"fin": midi, "compte": {"retenu": 3, "echoue": 1}}},
        "/quotidien/mails": {"messages": [{"classe": "repondre", "de": "Ana"}, {"classe": "lire", "de": "EDF"}]},
        "/security/approvals": [{"status": "pending", "description": "envoyer un mail"}]})))
    for attendu in ("Page de contact", "3 rendus retenus", "1 échec", "dentiste", "un gratin", "envoyer un mail", "1 mail attend ta réponse, dont celui de Ana"):
        assert attendu in dit
    assert "Vieux" not in dit
    assert lignes


def test_une_source_muette_se_tait_sans_couper_le_bilan():
    dit, _ = asyncio.run(bilan.composer(SOIR, _lire({"/factory/travaux": OSError("x"), "/studio/night": OSError("x"),
                                                     "/security/approvals": []})))
    assert "Rien à l'agenda demain" in dit


def test_des_accords_illisibles_ne_deviennent_pas_rien_n_attend():
    dit, _ = asyncio.run(bilan.composer(SOIR, _lire({"/factory/travaux": [], "/studio/night": {}, "/security/approvals": OSError("x")})))
    assert "Rien n'attend" not in dit


def test_le_bilan_s_annonce_une_fois_par_soir_et_dans_l_heure():
    c = module_carnet.carnet()
    c.regler({"silence_debut": ""})
    assert bilan.ANNONCE in c.annonces(SOIR)
    assert bilan.ANNONCE not in c.annonces(SOIR)
    assert bilan.ANNONCE not in c.annonces(datetime(2026, 12, 28, 23, 30))


def test_l_heure_du_bilan_se_regle_et_se_coupe():
    c = module_carnet.carnet()
    c.regler({"bilan_du_soir": ""})
    assert bilan.ANNONCE not in c.annonces(SOIR)
    with pytest.raises(ValueError):
        c.regler({"bilan_du_soir": "25:00"})


@pytest.mark.parametrize("phrase, bilan_, briefing", [
    ("fais moi le bilan", True, False), ("donne moi le bilan de la journee", True, False), ("lis moi le briefing", False, True),
    ("tu peux me lire le briefing", False, True), ("fais moi le bilan comptable de hina", False, False),
    ("le briefing parlait de jeux video", False, False)])
def test_ce_qui_declenche_le_bilan_et_le_briefing(phrase, bilan_, briefing):
    assert bool(q._BILAN.search(phrase)) is bilan_
    assert bool(q._BRIEFING.search(phrase)) is briefing


def test_mon_briefing_n_est_plus_le_point_du_jour():
    assert not q._POINT.search("lis moi mon briefing")


def test_une_mauvaise_reponse_corrige_l_aiguilleur_au_tour_suivant():
    assert erreurs.consigne() == ""
    erreurs.noter("Mon assurance expire quand ?", "D'après internet…", "web")
    erreurs.noter("Mon assurance expire quand ?", "D'après internet…", "foyer")
    erreurs.noter("Allume la télé", "…", "entendu")
    assert erreurs.epreuves() == [("Mon assurance expire quand ?", "foyer")]
    assert "« Mon assurance expire quand ? » foyer" in erreurs.consigne()


@pytest.mark.parametrize("question, attendu", [("", "foyer"), ("Salut", "n'importe quoi")])
def test_une_correction_incomplete_est_refusee(question, attendu):
    with pytest.raises(ValueError):
        erreurs.noter(question, "x", attendu)


def test_une_correction_ne_propose_que_ce_que_l_aiguilleur_sait_rendre():
    assert set(erreurs.ATTENDUS) - {"entendu", "faux"} <= set(cerveau.INTENTIONS)


def test_explique_moi_ne_joint_pas_le_dossier_moi(tmp_path):
    from backend.jarvis import fiche

    (tmp_path / "Moi").mkdir()
    (tmp_path / "Moi" / "Ma façon.md").write_text("# Moi et ma façon de travailler\nCe que Moi range ici, histoire comprise.", encoding="utf-8")
    assert fiche.notes_du_tour("Explique-moi comment fonctionne une éolienne.", tmp_path) == ""
    assert fiche.notes_du_tour("C'est quoi ma façon de travailler ?", tmp_path)
