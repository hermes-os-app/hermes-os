"""Le serveur du Studio en canevas (2026-12-16) : tableau des plans, corbeille, coupes du montage, propositions, caméra.

Les vidéos et les sons sont de vrais fichiers fabriqués par ffmpeg : une coupe se juge sur la durée du fichier sorti.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.studio import camera, corbeille, emplacements, programme, projets, propositions, rendus, tableau
from backend.studio.montage import assembler, chronologie
from backend.studio.relecteur import duree_s, ffmpeg

besoin_ffmpeg = pytest.mark.skipif(not ffmpeg(), reason="ffmpeg absent")


@pytest.fixture()
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    projets.creer("Film")
    return tmp_path


@pytest.fixture()
def client(racine):
    from backend.studio.routes import router

    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _poser(racine, relatif: str, contenu: bytes = b"x") -> str:
    p = racine / relatif
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(contenu)
    return str(p)


def _recette(identifiant: str, workflow: str, fichier: str, **parametres) -> None:
    rendus.memoriser(SimpleNamespace(fin=time.time(), identifiant=identifiant, gabarit=workflow, consigne=f"consigne {identifiant}",
                                     parametres=parametres, jeton="", fichiers=[fichier], duree_s=60.0))


def _ff(*args: str) -> None:
    subprocess.run([ffmpeg(), "-v", "error", "-y", *args], check=True, timeout=60)


def _clip(chemin: str, secondes: float, source: str = "testsrc2", son: bool = True) -> str:
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    _ff("-f", "lavfi", "-i", f"{source}=s=96x160:r=24:d={secondes}" if "=" not in source else source,
        *(["-f", "lavfi", "-i", f"sine=440:d={secondes}", "-shortest"] if son else []), "-pix_fmt", "yuv420p", chemin)
    return chemin


# ── Le tableau ───────────────────────────────────────────────────────────


def test_ranger_met_chaque_rendu_sur_la_ligne_de_ce_dont_il_part(racine):
    cle = _poser(racine, "Projets/Film/cles/main.png")
    video = _poser(racine, "Projets/Film/brouillons/main_video.mp4")
    suite = _poser(racine, "Projets/Film/brouillons/main_suite.mp4")
    hd = _poser(racine, "Projets/Film/agrandis/main_hd.mp4")
    autre = _poser(racine, "Projets/Film/cles/lyre.png")
    ailleurs = _poser(racine, "Studio-sans-projet/cles/essai.png")
    _recette("main_cle", "h3_image_cle", cle)
    # La file donne à ComfyUI une copie de l'image clé : seul le nom de cette copie relie encore les deux.
    _recette("main_video", "h3_brouillon", video, premiere_image="studio_main_0a1b2c3d.png")
    _recette("main_suite", "h3_brouillon", suite, suite=video)
    _recette("main_hd", "recavsr", hd, video=suite)
    _recette("lyre_cle", "h3_image_cle", autre)
    _recette("essai", "h3_image_cle", ailleurs)

    r = tableau.ranger("Film")
    t = r["tableau"]
    assert r["ajoutes"] == 5 and [p["nom"] for p in t["plans"]] == ["Main", "Lyre"]
    main = [b for b in t["blocs"] if b["plan"] == t["plans"][0]["id"]]
    assert [b["colonne"] for b in main] == ["image", "video", "suite", "finition"]
    assert [b["source"] for b in main] == ["", main[0]["id"], main[1]["id"], main[2]["id"]]
    assert tableau.ranger("Film")["ajoutes"] == 0, "ranger deux fois ne double rien"


def test_une_planche_et_un_decor_vont_dans_la_bibliotheque(racine):
    for nom, l, h in (("orphee_planche", 1920, 1088), ("remontee", 2560, 1088), ("decor_trone", 1088, 1920)):
        _recette(nom, "krea2_image", _poser(racine, f"Projets/Film/krea/{nom}.png"), largeur=l, hauteur=h)
    t = tableau.ranger("Film")["tableau"]
    assert t["blocs"] == [] and [(x["nom"], x["genre"]) for x in t["bibliotheque"]] == [
        ("Orphee planche", "personnage"), ("Remontee", "decor"), ("Decor trone", "decor")]
    assert tableau.ranger("Film")["ajoutes"] == 0


def test_une_ecriture_perimee_est_refusee(racine):
    t = {**tableau.vide(), "plans": [{"id": "p1", "nom": "Un"}]}
    assert tableau.ecrire("Film", t, 0) == {"success": True, "revision": 1}
    r = tableau.ecrire("Film", tableau.vide(), 0)
    assert r["raison"] == "perime" and tableau.lire("Film")["plans"], "le téléphone n'efface pas le travail de l'ordinateur"


@pytest.mark.parametrize("bloc", [{"id": "b", "plan": "inconnu", "colonne": "image"}, {"id": "b", "plan": "p1", "colonne": "autre"}, "b"])
def test_un_tableau_mal_forme_est_refuse(racine, bloc):
    with pytest.raises(tableau.TableauInvalide):
        tableau.ecrire("Film", {**tableau.vide(), "plans": [{"id": "p1"}], "blocs": [bloc]}, 0)


def test_un_rendu_fini_ecran_ferme_rejoint_son_bloc(racine):
    tableau.ecrire("Film", {**tableau.vide(), "plans": [{"id": "p1", "nom": "Un"}],
                            "blocs": [{"id": "b1", "plan": "p1", "colonne": "image", "rendus": ["un_cle"]}]}, 0)
    f = _poser(racine, "Projets/Film/cles/un.png")
    _recette("un_cle", "h3_image_cle", f)
    b = tableau.lire("Film")["blocs"][0]
    assert b["fichiers"] == [f] and b["choisi"] == f


def test_le_tableau_suit_un_rush_deplace_et_un_projet_renomme(racine):
    f = _poser(racine, "Projets/Film/cles/un.png")
    tableau.ecrire("Film", {**tableau.vide(), "plans": [{"id": "p1", "nom": "Un"}],
                            "blocs": [{"id": "b1", "plan": "p1", "colonne": "image", "fichiers": [f], "choisi": f}]}, 0)
    nouveau = projets.renommer_rush("Projets/Film/cles/un.png", "devant hades")
    assert nouveau == "Projets/Film/cles/devant hades.png"
    projets.renommer("Film", "Orphee")
    b = tableau.lire("Orphee")["blocs"][0]
    assert b["choisi"] == str(racine / "Projets/Orphee/cles/devant hades.png") and os.path.isfile(b["choisi"])
    assert {p["nom"]: p["fichiers"] for p in projets.lister()}["Orphee"] == 1, "le tableau ne compte pas comme un rendu"


# ── La corbeille ─────────────────────────────────────────────────────────


def test_jeter_puis_reprendre_rend_tout_a_sa_place(racine):
    sonore, muet, vignette = (_poser(racine, f"Projets/Film/brouillons/{n}") for n in ("a-audio.mp4", "a.mp4", "a.png"))
    _recette("a", "h3_brouillon", sonore)
    tableau.ecrire("Film", {**tableau.vide(), "plans": [{"id": "p1", "nom": "Un"}],
                            "blocs": [{"id": "b1", "plan": "p1", "colonne": "video", "fichiers": [sonore], "choisi": sonore}]}, 0)
    jeton = corbeille.jeter("Projets/Film/brouillons/a-audio.mp4")
    assert not any(map(os.path.exists, (sonore, muet, vignette)))
    t = tableau.lire("Film")
    assert t["blocs"][0]["fichiers"] == []
    tableau.ecrire("Film", t, t["revision"])  # l'écran enregistre pendant que le rush est à la corbeille
    element = corbeille.lister()[0]
    assert (element["nom"], element["projet"], element["jours_restants"]) == ("a-audio.mp4", "Film", 29)
    corbeille.reprendre(jeton)
    assert all(map(os.path.isfile, (sonore, muet, vignette))) and corbeille.lister() == []
    assert tableau.lire("Film")["blocs"][0]["choisi"] == sonore


def test_jeter_une_image_n_emporte_pas_la_video_du_meme_nom(racine):
    """Néon range `scene3.png` (image clé) et `scene3.mp4` (son plan) côte à côte : ce sont deux rushes."""
    image, video = (_poser(racine, f"Projets/Film/scene3.{e}") for e in ("png", "mp4"))
    corbeille.jeter("Projets/Film/scene3.png")
    assert os.path.isfile(video) and not os.path.exists(image)


def test_la_corbeille_refuse_ce_que_la_file_attend_et_ce_qui_n_est_pas_un_rush(racine):
    f = _poser(racine, "Projets/Film/cles/un.png")
    with pytest.raises(projets.ProjetInvalide, match="sert à un plan"):
        corbeille.jeter("Projets/Film/cles/un.png", [f])
    _poser(racine, ".travail/nuit/rapport.json")
    for dehors in (".travail/nuit/rapport.json", "../../etc/hostname", "Projets/Film/absent.png"):
        with pytest.raises(projets.ProjetInvalide):
            corbeille.jeter(dehors)
    assert os.path.isfile(f)


def test_la_corbeille_se_vide_apres_trente_jours_et_pas_avant(racine, monkeypatch):
    _poser(racine, "Projets/Film/cles/un.png")
    corbeille.jeter("Projets/Film/cles/un.png")
    maintenant = time.time()
    monkeypatch.setattr(corbeille.time, "time", lambda: maintenant + 29 * 86400)
    assert len(corbeille.lister()) == 1
    monkeypatch.setattr(corbeille.time, "time", lambda: maintenant + 31 * 86400)
    assert corbeille.lister() == [] and os.listdir(emplacements.travail("corbeille")) == []


def test_reprendre_n_ecrase_pas_un_fichier_arrive_depuis(racine):
    _poser(racine, "Projets/Film/cles/un.png", b"ancien")
    jeton = corbeille.jeter("Projets/Film/cles/un.png")
    f = _poser(racine, "Projets/Film/cles/un.png", b"nouveau")
    with pytest.raises(projets.ProjetInvalide, match="a pris sa place"):
        corbeille.reprendre(jeton)
    assert open(f, "rb").read() == b"nouveau" and len(corbeille.lister()) == 1


def test_vider_la_corbeille_demande_des_noms(client, racine):
    _poser(racine, "Projets/Film/cles/un.png")
    jeton = client.post("/studio/outputs/trash", json={"chemins": ["Projets/Film/cles/un.png"]}).json()["jetons"][0]
    assert client.post("/studio/trash/empty", json={}).json()["success"] is False
    assert len(client.get("/studio/trash").json()["elements"]) == 1
    assert client.post("/studio/trash/empty", json={"jetons": [jeton]}).json() == {"success": True, "octets": 1}


# ── Le montage ───────────────────────────────────────────────────────────


@besoin_ffmpeg
def test_les_coupes_et_les_fondus_donnent_la_duree_annoncee(racine):
    a, b, c = (_clip(str(racine / f"Projets/Film/brouillons/{n}.mp4"), 3, son=n != "b") for n in "abc")
    coupes, fondus = [(0.5, 2.5), None, (1.0, 3.0)], [0.5, 0]
    _, departs, joints, total = chronologie([a, b, c], coupes, fondus)
    assert departs == [0.0, 1.5, pytest.approx(4.5, abs=0.06)] and joints == [0.5, 0.0] and total == pytest.approx(6.5, abs=0.06)
    m = assembler([a, b, c], str(racine / "sortie.mp4"), coupes=coupes, fondus=fondus)
    assert m.reussi, m.erreur
    assert duree_s(m.chemin) == pytest.approx(total, abs=0.12)


@besoin_ffmpeg
def test_sans_coupe_le_filtre_reste_celui_d_avant(racine, monkeypatch):
    """Un montage sans retouche doit sortir comme avant le 2026-12-16 : une seule concaténation, aucun fondu."""
    from backend.studio import montage

    vus = []
    monkeypatch.setattr(montage, "_monter", lambda args, dossier: (vus.append(args), (False, "arrêt"))[1])
    a, b = (_clip(str(racine / f"{n}.mp4"), 1, son=False) for n in "ab")
    assembler([a, b], str(racine / "s.mp4"))
    assert vus[0][:4] == ["-i", a, "-i", b] and vus[0][5] == "[0:v:0][1:v:0]concat=n=2:v=1:a=0[v]"


@besoin_ffmpeg
def test_une_coupe_qui_ne_laisse_rien_est_refusee(client, racine):
    a = _clip(str(racine / "Projets/Film/brouillons/a.mp4"), 2, son=False)
    r = client.post("/studio/assemble", json={"plans": [a], "sortie": "Studio-sans-projet/montage/x.mp4",
                                              "coupes": [{"debut_s": 1.9, "fin_s": 2}]}).json()
    assert not r["success"] and r["raison"] == "coupe_invalide"


@besoin_ffmpeg
def test_les_repliques_decident_de_la_longueur_des_plans(racine):
    plans = [_clip(str(racine / f"{n}.mp4"), 5, son=False) for n in "ab"]
    voix = str(racine / "r1.wav")
    _ff("-f", "lavfi", "-i", "sine=300:d=2", voix)
    p = {x["id"]: x for x in propositions.proposer(plans, repliques=[{"chemin": voix, "plan": 1, "debut_s": 0.5}])}
    assert p["voix"]["coupes"][0] == {"debut_s": 0.0, "fin_s": pytest.approx(2.85, abs=0.03)}
    assert p["voix"]["coupes"][1]["fin_s"] == pytest.approx(5, abs=0.05), "un plan sans réplique garde sa longueur"
    assert p["voix"]["duree_s"] < p["voix"]["avant_s"]


@besoin_ffmpeg
def test_un_plan_fige_a_la_fin_est_raccourci_et_un_plan_anime_non(racine):
    vif = _clip(str(racine / "vif.mp4"), 4, son=False)
    fige = str(racine / "fige.mp4")
    _ff("-f", "lavfi", "-i", "testsrc2=s=96x160:r=24:d=3", "-vf", "tpad=stop_mode=clone:stop_duration=1.5", "-pix_fmt", "yuv420p", fige)
    p = {x["id"]: x for x in propositions.proposer([vif, fige], noms=["La main", "La lyre"])}
    assert p["morts"]["coupes"][1]["fin_s"] == pytest.approx(3, abs=0.25) and "La lyre" in p["morts"]["texte"]
    assert "La main" not in p["morts"]["texte"]


@besoin_ffmpeg
def test_un_saut_de_lumiere_propose_un_fondu(racine):
    clair = _clip(str(racine / "c.mp4"), 2, "color=c=0xc0c0c0:s=96x160:r=24:d=2", son=False)
    sombre = _clip(str(racine / "s.mp4"), 2, "color=c=0x202020:s=96x160:r=24:d=2", son=False)
    p = {x["id"]: x for x in propositions.proposer([clair, sombre, sombre])}
    assert p["raccord"]["fondus"] == [propositions.FONDU_S, 0.0] and "baisse" in p["raccord"]["texte"]


@besoin_ffmpeg
def test_les_coupes_tombent_sur_la_musique(racine):
    musique = str(racine / "m.wav")
    _ff("-f", "lavfi", "-i", "aevalsrc='0.6*sin(2*PI*200*t)*exp(-12*mod(t,1))':d=8:s=22050", musique)
    forts = propositions.temps_forts(musique)
    assert all(min(abs(f - k) for k in range(9)) < 0.08 for f in forts) and len(forts) >= 5
    plans = [_clip(str(racine / f"{n}.mp4"), 3, son=False) for n in "ab"]
    p = {x["id"]: x for x in propositions.proposer(plans, coupes=[(0, 2.3), (0, 3)], musique=musique)}
    assert p["musique"]["coupes"][0]["fin_s"] == pytest.approx(2, abs=0.1)


@besoin_ffmpeg
def test_publier_pose_la_couverture_et_la_legende_a_cote_du_montage(client, racine):
    v = _clip(str(racine / "Projets/Film/exports/film.mp4"), 2, son=False)
    r = client.post("/studio/montage/publish", json={"chemin": v, "legende": "Orphée\n#mythologie", "couverture_s": 1}).json()
    assert r["success"] and os.path.getsize(r["couverture"]) > 500 and "#mythologie" in open(r["legende"], encoding="utf-8").read()


# ── La caméra Blender ────────────────────────────────────────────────────


def test_la_camera_refuse_un_lieu_qui_n_est_pas_propose(racine):
    dehors = _poser(racine, "ailleurs.blend")
    with pytest.raises(camera.CameraImpossible, match="lieu inconnu"):
        camera.apercu({"lieu": dehors})
    chez_lui = _poser(racine, "Projets/Film/plateau/cap_tenare.blend")
    assert camera.lieux("Film") == [{"nom": "cap tenare", "chemin": chez_lui, "projet": "Film"}]


def test_la_demande_est_bornee_et_suit_la_grille_de_h3(racine):
    d = camera._borner({"mouvement": "grue", "secondes": 5, "largeur": 1536, "hauteur": 2720, "focale": "nan",
                        "depart": {"distance": -4}, "personnages": [{"x": 1, "y": 2}]})
    assert (d["images"] - 5) % 17 == 0 and d["hauteur"] <= 960 and d["largeur"] % 2 == 0
    assert d["depart"]["distance"] == 0.6 and d["arrivee"]["hauteur"] == 6.5 and d["focale"] == 28
    assert d["personnages"][0]["vers_x"] == 1, "sans arrivée, il reste sur place"


@pytest.mark.skipif(not camera.blender() or not ffmpeg(), reason="Blender absent")
def test_le_plateau_rendu_dure_exactement_le_plan(racine):
    r = camera.rendre({"mouvement": "orbite", "secondes": 0.9, "largeur": 96, "hauteur": 160, "projet": "Film"})
    assert r["images"] == 22 and duree_s(r["chemin"]) == pytest.approx(22 / 24, abs=0.06)
    assert os.path.dirname(r["chemin"]) == str(racine / "Projets/Film/plateau") and "<Video 1>" in r["consigne"]
    # La caméra du plateau nu partait 1,74 m trop haut : le mannequin se prenait pour le sol (2026-12-16).
    assert r["trajet"][0][2] == pytest.approx(1.6, abs=0.05)


# ── Le départ de nuit et les notifications ───────────────────────────────


def test_un_depart_programme_part_une_fois_a_l_heure(racine, monkeypatch):
    monkeypatch.setattr(programme, "demarrer", lambda: None)
    a, partis = time.time() + 60, []
    programme.programmer([{"identifiant": "un"}], a)
    lancer = lambda p: (partis.append(p), {"success": True})[1]  # noqa: E731
    assert not programme.passer(a - 1, lancer) and programme.passer(a + 1, lancer) and not programme.passer(a + 30, lancer)
    assert partis == [{"plans": [{"identifiant": "un"}], "ajouter": True}]


def test_un_depart_refuse_ou_manque_garde_ses_plans(racine, monkeypatch):
    monkeypatch.setattr(programme, "demarrer", lambda: None)
    a = time.time() + 60
    programme.programmer([{"identifiant": "un"}], a)
    assert not programme.passer(a + 1, lambda p: {"success": False, "error": "fichier introuvable"})
    assert programme.lire()["erreur"] == "fichier introuvable" and programme.annuler() == [{"identifiant": "un"}]
    programme.programmer([{"identifiant": "un"}], a)
    assert not programme.passer(a + programme.RETARD_MAX_S + 1, lambda p: pytest.fail("parti en plein jour"))
    assert "éteinte" in programme.lire()["erreur"]


@pytest.mark.parametrize("quand, attendus", [("chaque", 3), ("fin", 2), ("echec", 1), ("jamais", 0), (None, 3)])
def test_le_telephone_suit_le_choix_fait_dans_la_file(racine, monkeypatch, quand, attendus):
    if quand:
        p = emplacements.travail("nuit", "notifications.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"quand": quand}, f)
    envois = []
    monkeypatch.setattr("backend.core.event_hub.get_event_hub", lambda: SimpleNamespace(publish=lambda t, d: envois.append(t)))
    for etat, reste in (("indetermine", 2), ("echoue", 1), ("indetermine", 0)):
        rendus.prevenir(SimpleNamespace(etat=etat, parametres={}, identifiant="x", gabarit="recavsr", duree_s=1, raison=""), reste)
    assert len(envois) == attendus
