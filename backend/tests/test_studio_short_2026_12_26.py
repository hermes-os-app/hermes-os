"""Parcours d'un Short, raccords, accroches, résultats (propositions 41 à 44, 2026-12-26).

Incidents empêchés : une comparaison illisible affichée « rien à signaler » ; une ligne « Total » comptée comme une vidéo ;
la durée de visionnage prise pour la durée du film ; un parcours perdu à l'enregistrement du canevas.
"""
from __future__ import annotations

import io
import json
import os
import zipfile

import pytest
from PIL import Image

from backend.studio import accroches, consigne, emplacements, fidelite, resultats, tableau


@pytest.fixture(autouse=True)
def _studio(tmp_path, monkeypatch):
    monkeypatch.setattr(emplacements, "generations", lambda: str(tmp_path))
    monkeypatch.setattr(consigne, "_modele", lambda: ("faux", 8192))
    (tmp_path / "Projets" / "Orion").mkdir(parents=True)
    return tmp_path


def _image(chemin):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (3000, 1200), (90, 60, 30)).save(chemin)
    return str(chemin)


@pytest.fixture
def plan(_studio):
    p = _studio / "Projets" / "Orion"
    planche, clip, cadre = _image(p / "krea" / "orion_planche_00001_.png"), _image(p / "cles" / "clip.png"), _image(_studio / "cadre.png")
    t = {**tableau.vide(), "plans": [{"id": "plan_1", "nom": "Plan 1"}], "parcours": {"valides": ["texte"]},
         "blocs": [{"id": "b1", "plan": "plan_1", "colonne": "image", "source": "", "rendus": [], "fichiers": [], "choisi": "",
                    "fiche": {"parametres": {"references": ["studio_orion_planche_00001__0a1b2c3d.png"]}}},
                   {"id": "b2", "plan": "plan_1", "colonne": "image", "source": "b1", "rendus": [], "fichiers": [clip], "choisi": clip, "fiche": {}}],
         "bibliotheque": [{"id": "f1", "genre": "personnage", "nom": "Orion", "rendus": [], "fichiers": [planche], "choisi": planche},
                          {"id": "f2", "genre": "personnage", "nom": "Artémis", "rendus": [], "fichiers": [planche.replace("orion", "artemis")], "choisi": ""}]}
    assert tableau.ecrire("Orion", t, 0)["success"]
    return clip, cadre


def test_le_parcours_survit_a_l_enregistrement(plan):
    assert tableau.lire("Orion")["parcours"] == {"valides": ["texte"]}


def test_la_planche_est_celle_que_la_chaine_du_plan_a_citee(plan):
    assert [p["nom"] for p in fidelite.planches("Orion", plan[0])] == ["Orion"]


def test_les_ecarts_sont_signales_et_aucun_verdict_n_est_ecrit(plan):
    clip, cadre = plan
    vus = {}

    def modele(_m, _c, messages, _d):
        vus["images"] = messages[1]["images"]
        return json.dumps({"ecarts": [{"image": 2, "personnage": "Orion", "sujet": "costume", "attendu": "cape rouge", "vu": "cape bleue"},
                                      {"image": 9, "sujet": "pose", "vu": "assis"}]})

    r = fidelite.comparer("Orion", clip, demander=modele, extraire=lambda _v, _n: [cadre, cadre, cadre])
    assert [e["vu"] for e in r["ecarts"]] == ["cape bleue"]
    assert len(vus["images"]) == 4
    from backend.studio import controle

    assert controle.lire(clip)["verdict"] == "absent"
    os.utime(clip, (1, 1))
    assert fidelite.lire(clip) == {"fait": False}


def test_une_reponse_illisible_n_est_pas_rien_a_signaler(plan):
    with pytest.raises(fidelite.ComparaisonImpossible):
        fidelite.comparer("Orion", plan[0], demander=lambda *a: "Tout va bien !", extraire=lambda _v, _n: [plan[1]])
    assert fidelite.lire(plan[0]) == {"fait": False}


def test_deux_accroches_au_plus_et_jamais_celle_qui_existe():
    rendu = json.dumps({"accroches": [{"texte": "Il se retourna."}, {"texte": "Pourquoi se retourner ?", "genre": "question"}]})
    r = accroches.proposer("Il se retourna. Puis rien.", "Il se retourna.", demander=lambda *a: rendu)
    assert [a["texte"] for a in r["accroches"]] == ["Pourquoi se retourner ?"]
    with pytest.raises(accroches.AccrocheImpossible):
        accroches.proposer("Un texte.", "Un texte.", demander=lambda *a: "non")


FR = ("Contenu,Titre de la vidéo,Heure de publication de la vidéo,Durée,Durée de visionnage (heures),Vues,Pourcentage moyen visionné (%)\n"
      "Total,,,,\"1,5\",1300,\n"
      "abc,\"Orion, le chasseur\",\"3 déc. 2026\",63,\"1,2\",1200,\"71,4\"\n"
      "def,Méduse,\"1 déc. 2026\",64,\"0,3\",100,\"40,1\"\n")


def test_un_export_francais_se_lit_sans_sa_ligne_total():
    v = resultats.analyser(FR.encode(), "youtube")
    assert [(x["titre"], x["vues"], x["retention"], x["duree_s"]) for x in v] == [("Orion, le chasseur", 1200, 71.4, 63.0), ("Méduse", 100, 40.1, 64.0)]


def test_l_archive_de_youtube_et_un_second_import_remplacent_les_chiffres():
    en = "Content,Video title,Duration,Views,Average percentage viewed (%)\nabc,Orion,1:03,\"2,400\",70.5\n"
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("Chart data.csv", "Date,Views\n2026-12-01,3\n")
        z.writestr("Table data.csv", en)
    resultats.importer(FR.encode())
    r = resultats.importer(tampon.getvalue())
    assert r["lues"] == 1
    assert {x["cle"]: x["vues"] for x in r["videos"]} == {"youtube:abc": 2400, "youtube:def": 100}
    assert r["reperes"] == {}, "deux vidéos ne font pas une médiane"


def test_un_short_publie_retrouve_son_projet(_studio):
    d = _studio / "Projets" / "Orion" / "exports"
    d.mkdir()
    (d / "f.mp4").write_bytes(b"x")
    (d / "f.publication.json").write_text(json.dumps({"titre": "Orion, le chasseur"}), encoding="utf-8")
    videos = {v["titre"]: v["projet"] for v in resultats.importer(FR.encode())["videos"]}
    assert videos == {"Orion, le chasseur": "Orion", "Méduse": ""}


@pytest.mark.parametrize("contenu", [b"", b"PK\x03\x04casse", b"a,b\n1,2\n"])
def test_un_mauvais_fichier_se_refuse_avec_une_raison(contenu):
    with pytest.raises(resultats.ResultatsIllisibles):
        resultats.importer(contenu)
