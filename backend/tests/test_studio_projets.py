"""Les rendus rangés par projet et pilotés depuis l'écran (2026-12-12, demande de l'opérateur).

Tout tombait dans `studio/<étape>/` quel que soit le film, et déplacer un rush à la main lui faisait perdre sa recette.
"""
from __future__ import annotations

import json
import os

import pytest

from backend.studio import emplacements, projets, rendus
from backend.studio import routes


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    return tmp_path


def _rendu(racine, relatif, ident="p"):
    from backend.studio.file_de_nuit import Plan
    f = racine / relatif
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    rendus.memoriser(Plan(identifiant=ident, consigne="c", gabarit="h3_brouillon", fichiers=[str(f)],
                          parametres={"graine": 1}, duree_s=60, fin=1.0))
    return f


def test_le_registre_et_le_travail_sont_caches_sous_point_travail(racine):
    assert rendus.chemin() == str(racine / ".travail" / "nuit" / "rendus.jsonl")
    assert routes.JOURNAL_NUIT.endswith("/.travail/nuit/rapport.json")


def test_un_plan_de_projet_part_dans_son_dossier():
    assert projets.prefixe_pour("Studio-sans-projet/brouillons/s1", "Orphee") == "Projets/Orphee/brouillons/s1"
    assert projets.prefixe_pour("Studio-sans-projet/brouillons/s1", "") == "Studio-sans-projet/brouillons/s1"
    with pytest.raises(projets.ProjetInvalide):
        projets.prefixe_pour("Studio-sans-projet/cles/x", "../etc")


def test_les_gabarits_ecrivent_sans_projet_par_defaut():
    from backend.studio import workflows
    for nom in ("h3_brouillon", "h3_image_cle", "recavsr", "h3_visages", "krea2_image"):
        defaut = workflows.parametres(nom)["prefixe"]["defaut"]
        assert defaut.startswith("Studio-sans-projet/"), (nom, defaut)


def test_la_file_range_le_plan_dans_son_projet(racine, monkeypatch):
    from backend.tests.test_studio_routes_nuit import _sans_thread
    from backend.studio import file_de_nuit
    _sans_thread(monkeypatch)
    vus = {}

    class Espion(file_de_nuit.Plan):
        def __init__(self, **kw):
            vus.update(kw)
            super().__init__(**kw)
    monkeypatch.setattr(file_de_nuit, "Plan", Espion)
    r = routes.nuit({"plans": [{"identifiant": "s1", "gabarit": "h3_brouillon", "consigne": "x", "projet": "Orphee",
                                "parametres": {"prefixe": "Studio-sans-projet/brouillons/s1"}}]})
    assert r["success"] is True, r
    assert vus["parametres"]["prefixe"] == "Projets/Orphee/brouillons/s1"
    monkeypatch.setattr(routes, "_nuit", None)
    r = routes.nuit({"plans": [{"identifiant": "s2", "gabarit": "h3_brouillon", "consigne": "x", "projet": "../x",
                                "parametres": {"prefixe": "Studio-sans-projet/brouillons/s2"}}]})
    assert r["raison"] == "projet_invalide"


def test_creer_renommer_et_la_recette_suit(racine):
    assert projets.creer("Orphee") == "Orphee"
    assert (racine / "Projets" / "Orphee" / "brouillons").is_dir()
    f = _rendu(racine, "Projets/Orphee/brouillons/s1-audio.mp4")
    projets.renommer("Orphee", "Orphee-film")
    neuf = racine / "Projets" / "Orphee-film" / "brouillons" / "s1-audio.mp4"
    assert neuf.is_file() and not f.exists()
    assert rendus.lire()[0]["fichiers"] == [str(neuf)]
    with pytest.raises(projets.ProjetInvalide):
        projets.creer("Orphee-film")


def test_deplacer_un_rush_emmene_jumelle_vignette_et_recette(racine):
    projets.creer("Achille")
    f = _rendu(racine, "Studio-sans-projet/brouillons/d1-audio.mp4")
    for n in ("d1.mp4", "d1.png", "d10-audio.mp4"):
        (f.parent / n).write_bytes(b"x")
    chemins = projets.deplacer("Studio-sans-projet/brouillons/d1-audio.mp4", "Achille")
    assert sorted(chemins) == ["Projets/Achille/brouillons/d1-audio.mp4", "Projets/Achille/brouillons/d1.mp4",
                               "Projets/Achille/brouillons/d1.png"]
    assert (f.parent / "d10-audio.mp4").is_file(), "un autre rendu au nom voisin ne part pas"
    assert rendus.lire()[0]["fichiers"] == [str(racine / "Projets/Achille/brouillons/d1-audio.mp4")]
    rushes = routes.rushes(projet="Achille")["fichiers"]
    assert [r["chemin"] for r in rushes] == ["Projets/Achille/brouillons/d1-audio.mp4"]
    assert rushes[0]["projet"] == "Achille" and rushes[0]["recette"]["identifiant"] == "p"
    assert [r["chemin"] for r in routes.rushes(projet="-")["fichiers"]] == ["Studio-sans-projet/brouillons/d10-audio.mp4"]


def test_deplacer_refuse_de_sortir_ou_d_ecraser(racine):
    projets.creer("A")
    _rendu(racine, "Studio-sans-projet/cles/x.png")
    _rendu(racine, "Projets/A/cles/x.png")
    with pytest.raises(projets.ProjetInvalide, match="déjà présent"):
        projets.deplacer("Studio-sans-projet/cles/x.png", "A")
    with pytest.raises(projets.ProjetInvalide):
        projets.deplacer("../secret.png", "A")
    with pytest.raises(projets.ProjetInvalide, match="introuvable"):
        projets.deplacer("Studio-sans-projet/cles/x.png", "Inconnu")


def test_les_rushes_ignorent_le_reste_du_dossier_youtube(racine):
    for rel in ("Episodes/ep1.mp4", "2026-12-04_K2.png", ".travail/latents/a.png", "Bibliotheque/decors/d.png"):
        (racine / rel).parent.mkdir(parents=True, exist_ok=True)
        (racine / rel).write_bytes(b"x")
    assert [f["chemin"] for f in routes.rushes()["fichiers"]] == ["Bibliotheque/decors/d.png"]


def test_tout_rendu_se_retrouve_au_choix_d_un_plan(racine):
    """2026-12-13 : le choix du plan à corriger s'arrêtait aux 60 derniers rendus, sur près d'un millier ; un essai
    d'un mois ne se retrouvait plus. Un dossier racine se parcourt en entier, le total dit ce qui reste à afficher."""
    import os
    for i, rel in enumerate(("Essais/a/e1.mp4", "Essais/e2.mp4", "Archives/vieux.mp4", "Episodes/hors.mp4")):
        (racine / rel).parent.mkdir(parents=True, exist_ok=True)
        (racine / rel).write_bytes(b"x")
        os.utime(racine / rel, (1000 + i, 1000 + i))
    essais = routes.rushes(dossier="Essais", genre="video", limite=1)
    assert [f["chemin"] for f in essais["fichiers"]] == ["Essais/e2.mp4"] and essais["total"] == 2
    assert [f["chemin"] for f in routes.rushes(dossier="Archives")["fichiers"]] == ["Archives/vieux.mp4"]
    # Ni un dossier hors du Studio, ni une remontée.
    assert routes.rushes(dossier="Episodes")["fichiers"] == []
    assert routes.rushes(dossier="../etc")["fichiers"] == []
    # Les Archives ne se mêlent pas au reste sans être demandées.
    assert "Archives/vieux.mp4" not in [f["chemin"] for f in routes.rushes()["fichiers"]]


def test_lister_les_projets(racine):
    projets.creer("B"), projets.creer("A")
    _rendu(racine, "Projets/A/cles/x.png")
    assert [p["nom"] for p in routes.projets_lister()["projets"]] == ["A", "B"]
    # Un projet se présente par son dernier rendu visible ; une voix ou un fichier caché n'en est pas un.
    dossier = racine / "Projets" / "A" / "cles"
    os.utime(dossier / "x.png", (50, 50))
    for nom, date in (("vieux.png", 100), ("neuf.mp4", 200), ("voix.wav", 300), (".cache.png", 400)):
        (dossier / nom).parent.mkdir(parents=True, exist_ok=True)
        (dossier / nom).write_bytes(b"x")
        os.utime(dossier / nom, (date, date))
    a, b = projets.lister()
    assert (a["fichiers"], a["modifie"], a["apercu"]) == (4, 200, str(dossier / "neuf.mp4"))
    assert (b["fichiers"], b["modifie"], b["apercu"]) == (0, None, None)
    # L'accueil dit où en est chaque film : un plan gardé de côté ne compte pas, un plan est prêt quand sa vidéo est choisie.
    assert (b["plans"], b["prets"]) == (0, 0)
    bloc = lambda plan, choisi: {"plan": plan, "choisi": choisi}
    (racine / "Projets" / "A" / ".studio.json").write_text(json.dumps({
        "plans": [{"id": "1"}, {"id": "2"}, {"id": "3", "ecarte": True}],
        "blocs": [bloc("1", "/g/a.png"), bloc("1", "/g/a.mp4"), bloc("2", "/g/b.png"), bloc("3", "/g/c.mp4")]}))
    assert [(p["plans"], p["prets"]) for p in projets.lister()] == [(2, 1), (0, 0)]
    (racine / "Projets" / "A" / ".studio.json").write_text("{illisible")
    assert projets.lister()[0]["plans"] == 0, "un tableau abîmé ne doit pas vider l'accueil"
    (racine / "Projets" / "XXX").mkdir()
    (racine / "Projets" / "XXX" / "a.png").write_bytes(b"x")
    assert projets.lister()[2]["apercu"] is None, "l'accueil n'affiche pas l'image d'un projet privé"
    assert routes.projets_creer({"nom": "a/b"})["success"] is False


def test_la_purge_du_travail_attend_son_reglage(tmp_path, monkeypatch):
    """Supprimer les latents attend l'accord de l'opérateur : sans réglage, rien ne part."""
    import os
    import time

    from backend.studio import etapes
    vieux = tmp_path / ".travail" / "latents" / "abc_video_00001_.latent"
    neuf = tmp_path / ".travail" / "conditionnement" / "abc_0_00001_.safetensors"
    for f in (vieux, neuf):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    os.utime(vieux, (time.time() - 8 * 86400,) * 2)
    monkeypatch.delenv("HERMES_STUDIO_PURGE_TRAVAIL_JOURS", raising=False)
    assert etapes.purger_travail(str(tmp_path)) == 0 and vieux.exists()
    monkeypatch.setenv("HERMES_STUDIO_PURGE_TRAVAIL_JOURS", "7")
    assert etapes.purger_travail(str(tmp_path)) == 1
    assert not vieux.exists() and neuf.exists()


def test_un_studio_encore_sans_dossier_n_est_pas_une_panne(monkeypatch, tmp_path):
    """2026-12-31 : le Foyer d'une installation neuve disait « Studio illisible » avant le premier rendu."""
    from backend.studio import emplacements, routes

    absent = str(tmp_path / "pas-encore")
    monkeypatch.setattr(emplacements, "generations", lambda: absent)
    monkeypatch.setattr(emplacements, "choisi", lambda: "")
    assert "error" not in routes.rushes()
    monkeypatch.setattr(emplacements, "choisi", lambda: absent)  # un disque choisi à la main et débranché, lui, se dit
    assert "introuvable" in routes.rushes()["error"]
