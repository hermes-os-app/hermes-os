"""Le rendu d'un site se mesure dans le navigateur ; il ne s'estime pas.

Rejeu fact_5fc1b42e3c38 (2026-10-22) : les revues d'interface jugeaient sur la description d'une image par un modèle de
vision (« contraste correct », « mise en page propre ») et sur le diff. Le contraste, le débordement, les images
cassées, l'alt et les cibles tactiles sont des faits que Chromium donne exactement.
"""
from __future__ import annotations

import pytest

from backend.factory.vision import formater_mesures

PAGE_PIEGEE = """<!doctype html><html><head><title>t</title></head><body style="background:#fff">
<h1>Titre</h1><h1>Deux</h1><p style="color:#bbb;font-size:10px">texte pâle et petit</p>
<img src="absente.png"><button></button><div style="width:2000px">large</div></body></html>"""
PAGE_SAINE = """<!doctype html><html lang="fr"><head><title>t</title><meta name="viewport" content="width=device-width">
</head><body style="background:#fff;color:#111"><h1>Titre</h1><p style="font-size:16px">texte lisible</p></body></html>"""


def test_formater_ne_detaille_que_les_ecarts():
    texte = formater_mesures([
        {"page": "a.html", "vue": "bureau", "largeur": 1440, "h1": 1, "langue": "fr", "viewport": True},
        {"page": "a.html", "vue": "mobile", "largeur": 390, "h1": 1, "langue": "fr", "viewport": True,
         "debordement_horizontal": True, "largeur_contenu": 700, "contrastes_faibles": 2, "textes_mesures": 30,
         "exemples_contraste": [{"texte": "pied", "ratio": 2.1}], "cibles_tactiles_petites": 3}])
    assert "a.html (bureau 1440 px) : aucun écart mesuré" in texte
    assert "débordement horizontal (contenu 700 px pour 390 px)" in texte and "« pied » 2.1:1" in texte
    assert "3 cible(s) tactile(s) sous 24 px" in texte
    assert formater_mesures([]) == ""


def _chromium_ou_skip():
    pytest.importorskip("playwright")


def test_chromium_mesure_les_defauts_d_une_page_piegee(tmp_path):
    _chromium_ou_skip()
    from backend.mission import site_statique

    (tmp_path / "index.html").write_text(PAGE_PIEGEE, encoding="utf-8")
    r = site_statique.capturer(str(tmp_path), ["index.html"])
    if not r or not r.get("ran"):
        pytest.skip(f"Chromium indisponible : {(r or {}).get('reason')}")
    bureau = next(m for m in r["mesures"] if m["vue"] == "bureau")
    assert bureau["debordement_horizontal"] is True
    assert bureau["images_cassees"] == 1 and bureau["h1"] == 2 and bureau["boutons_sans_nom"] == 1
    assert bureau["contrastes_faibles"] >= 1 and bureau["police_min_px"] == 10
    assert not bureau["langue"] and not bureau["viewport"]


def test_chromium_ne_signale_rien_sur_une_page_saine(tmp_path):
    _chromium_ou_skip()
    from backend.mission import site_statique

    (tmp_path / "index.html").write_text(PAGE_SAINE, encoding="utf-8")
    r = site_statique.capturer(str(tmp_path), ["index.html"])
    if not r or not r.get("ran"):
        pytest.skip(f"Chromium indisponible : {(r or {}).get('reason')}")
    for m in r["mesures"]:
        assert not m["debordement_horizontal"] and not m["images_cassees"] and not m["contrastes_faibles"], m
        assert m["h1"] == 1 and m["langue"] == "fr" and m["viewport"]


def test_la_comparaison_ne_liste_que_ce_que_la_reparation_a_change():
    from backend.factory.vision import comparer_mesures

    avant = [{"page": "i.html", "vue": "mobile", "contrastes_faibles": 4, "images_cassees": 1, "h1": 1,
              "debordement_horizontal": True}]
    apres = [{"page": "i.html", "vue": "mobile", "contrastes_faibles": 0, "images_cassees": 1, "h1": 1,
              "debordement_horizontal": False}]
    texte = comparer_mesures(avant, apres)
    assert "textes sous le contraste WCAG 4 → 0" in texte and "débordement horizontal résolu" in texte
    assert "images cassées" not in texte
    assert comparer_mesures(apres, apres) == "" and comparer_mesures([], apres) == ""


PAGE_M5 = """<!doctype html><html lang="fr"><head><title>t</title><meta name="viewport" content="width=device-width">
</head><body style="margin:0"><header style="padding:0 16px"><nav class="site-nav"><ul class="nav-list"
style="display:flex;white-space:nowrap;gap:24px;margin:0;padding:0;list-style:none"><li>Accueil</li><li>Notre histoire</li>
<li>Horaires et accès</li><li>Réservation en ligne</li><li>Contact</li></ul></nav></header>
<main><h1>Titre</h1><p style="max-width:62ch">Un max-width ne fait jamais déborder.</p></main></body></html>"""


def test_m5_le_debordement_nomme_l_element_qui_deborde_a_la_source(tmp_path):
    """m5 du 2026-11-13 : « contenu large de 563 px » sans plus ; le diagnostic a accusé un `max-width: 62ch` par calcul de
    tête, la barre de navigation est restée trop large après deux réparations et le travail s'est bloqué."""
    _chromium_ou_skip()
    from backend.factory import lancement
    from backend.mission import site_statique

    (tmp_path / "index.html").write_text(PAGE_M5, encoding="utf-8")
    r = site_statique.capturer(str(tmp_path), ["index.html"])
    if not r or not r.get("ran"):
        pytest.skip(f"Chromium indisponible : {(r or {}).get('reason')}")
    mobile = next(m for m in r["mesures"] if m["vue"] == "mobile")
    assert mobile["debordement_horizontal"] is True
    assert [e["element"] for e in mobile["elements_debordants"]] == ["ul.nav-list > li"]
    defaut = lancement.defauts_de_rendu([mobile])[0]
    assert "déborde à la source : `ul.nav-list > li`" in defaut and "main" not in defaut
    assert "à la source : `ul.nav-list > li`" in formater_mesures([mobile])
