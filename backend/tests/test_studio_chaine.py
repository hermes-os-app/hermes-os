"""La chaîne de l'opérateur pilotée depuis l'écran (2026-12-11) : réglages, rendus mémorisés, fichiers et contrôles.

Jusque-là elle ne vivait que dans des scripts réglés par variables d'environnement, et l'écran n'exposait que la
consigne, le format et la graine.
"""

from __future__ import annotations

import json
import os

import pytest
from fastapi import HTTPException

from backend.studio import reglages, rendus, routes, workflows
from backend.studio.consigne import controler
from backend.studio.gabarits import GabaritInvalide, composer


# ── Les réglages ─────────────────────────────────────────────────────

@pytest.mark.parametrize("secondes,images", [(1, 39), (4.04, 107), (5.04, 124), (10, 243)])
def test_la_duree_tombe_sur_une_longueur_que_h3_accepte(secondes, images):
    assert reglages.images_h3(secondes) == images and images % 17 == 5


def test_les_defauts_sont_les_reglages_valides():
    """Ils ont coûté deux semaines de comparatifs : un défaut qui glisse se verrait sur tous les plans."""
    cle = composer("h3_image_cle", "x")
    assert (cle["cond"]["inputs"]["width"], cle["cond"]["inputs"]["height"], cle["sigmas"]["inputs"]["steps"]) == (1536, 2720, 6)
    assert cle["lora_0"]["inputs"] == {"model": ["unet", 0], "lora_name": "civitai/h3image/MH3wSh4rpD3tails.safetensors",
                                       "strength_model": 0.7}
    b = composer("h3_brouillon", "x")
    assert (b["echant"]["inputs"]["sampler_name"], b["sigmas"]["inputs"]["scheduler"], b["sigmas"]["inputs"]["steps"]) == ("euler", "beta", 4)
    a = composer("recavsr", "", video="p.mp4")["agrandir"]["inputs"]
    assert (a["scale"], a["color_fix"]) == (4.0, "wavelet") and "vae" not in a


def test_l_image_de_depart_devient_picture_1_sans_doublon():
    g = composer("h3_brouillon", "x", premiere_image="cle.png", references=["perso.png", "cle.png"])
    assert [g[f"ref{i}"]["inputs"]["image"] for i in (1, 2)] == ["cle.png", "perso.png"] and "ref3" not in g
    g = composer("h3_brouillon", "x", premiere_image="cle.png", references=["perso.png"], depart_en_reference=False)
    assert g["ref1"]["inputs"]["image"] == "perso.png" and g["guide_debut"]["inputs"]["image"] == ["img_premiere", 0]


def test_les_references_ne_vont_au_modele_video_que_sur_demande():
    """Le premier rendu du Studio différait du plan validé : le VAE, relié au conditionnement, y ajoutait trois latents de
    référence que la chaîne de l'opérateur n'a jamais donnés (2026-12-11)."""
    assert "vae" not in composer("h3_brouillon", "x", references=["p.png"])["cond"]["inputs"]
    assert composer("h3_brouillon", "x", references=["p.png"], references_ancrees=True)["cond"]["inputs"]["vae"] == ["vae", 0]
    # 2026-12-12 : une vidéo de référence sans le VAE n'avait presque aucun effet (essai caméra du pair).
    assert composer("h3_brouillon", "x", reference_video="previs.mp4")["cond"]["inputs"]["vae"] == ["vae", 0]


def test_la_video_de_reference_est_reduite_d_office():
    """2026-12-12 (essai caméra, validé par l'opérateur) : en 272×480 à 12 im/s, même suivi de la grue en 16 min au lieu
    de 38 min 41."""
    g = composer("h3_brouillon", "x", reference_video="previs.mp4")
    lecteur = g["ref_video_images"]
    assert "ref_video" not in g and lecteur["class_type"] == "VHS_LoadVideo"
    assert (lecteur["inputs"]["video"], lecteur["inputs"]["force_rate"]) == ("previs.mp4", 12)
    assert (lecteur["inputs"]["custom_width"], lecteur["inputs"]["custom_height"]) == (272, 480)
    assert g["cond"]["inputs"]["ref_videos.ref_video_0"] == ["ref_video_images", 0]
    g = composer("h3_brouillon", "x", reference_video="previs.mp4", video_pleine_taille=True)
    assert g["ref_video"]["inputs"]["file"] == "previs.mp4" and g["ref_video_images"]["class_type"] == "GetVideoComponents"
    assert "ref_video_images" not in composer("h3_brouillon", "x")


def test_une_continuation_reprend_la_fin_du_clip_et_non_son_debut():
    g = composer("h3_brouillon", "x", suite="p1.mp4")
    assert g["guide_suite"]["inputs"]["image"] == ["clip_suite_fin", 0]
    assert g["clip_suite_fin"]["inputs"]["batch_index"] == -22
    with pytest.raises(GabaritInvalide, match="pas les deux"):
        composer("h3_brouillon", "x", suite="p1.mp4", premiere_image="cle.png")


def test_les_lora_ajoutees_s_inserent_avant_l_echantillonneur():
    g = composer("h3_brouillon", "x", loras=[{"nom": "a.safetensors", "force": 0.5}, {"nom": "b.safetensors", "force": 0}])
    assert g["lora_0"]["inputs"]["model"] == ["attn", 0] and "lora_1" not in g
    assert g["guide"]["inputs"]["model"] == g["sigmas"]["inputs"]["model"] == ["lora_0", 0]


@pytest.mark.parametrize("valeurs,mot", [
    ({"largeur": 545}, "multiple"), ({"pas": 200}, "bornes"), ({"graine": "abc"}, "Graine"),
    ({"references": "a.png"}, "liste"), ({"loras": [{"nom": "a", "force": 12}]}, "bornes"),
    ({"recouvrement_images": 20}, "5, 22, 39"),
])
def test_une_valeur_impossible_est_refusee_avant_le_rendu(valeurs, mot):
    with pytest.raises(GabaritInvalide, match=mot):
        composer("h3_brouillon", "x", **valeurs)


def test_la_consigne_d_une_image_cle_recoit_les_retouches_de_la_production():
    g = composer("h3_image_cle", "A photo, film grain. She stands.", pose="pose.png")
    texte = g["p_prompt"]["inputs"]["value"]
    assert "film grain" not in texte and "Sh4rpD3tails" in texte and "<Picture 1>" in texte


def test_la_pose_est_designee_par_son_vrai_numero():
    """2026-12-11 : la pose, branchée en `image_9`, s'appelait `<Picture 10>`. Le nœud numérote sans trou : avec deux
    références c'est la troisième, et l'image clé ignorait son mannequin."""
    for consigne in ("A shot of the single character in <Picture 1>. Calm.", "Pose of <Picture 10>. Calm.", "Calm."):
        g = composer("h3_image_cle", consigne, references=["a.png", "b.png"], pose="p.png")
        texte = g["p_prompt"]["inputs"]["value"]
        assert "<Picture 3>" in texte and "<Picture 10>" not in texte, consigne
    assert texte.index("<Picture 3>") < texte.index("Calm") < texte.rindex("<Picture 3>"), "citée une seule fois, la pose était ignorée"
    images = sorted(k for k in g["cond"]["inputs"] if k.startswith("images."))
    assert len(images) == 3 and images[-1] == "images.image_9", "la pose reste la dernière"


# ── Le contrôle de consigne ──────────────────────────────────────────

def test_le_controle_releve_les_ecarts_a_la_methode_sans_toucher_aux_repliques():
    conseils = " ".join(c["mots"] for c in controler("Her eyes slowly open. <d>No, never.</d> <Picture 3>", "h3_brouillon", 2))
    assert "eyes" in conseils and "slowly" in conseils and "<Picture 3>" in conseils and "summary" in conseils
    assert "never" not in conseils
    assert controler("no eyes", "krea2_image") == []


# ── La mémoire des rendus ────────────────────────────────────────────

@pytest.fixture
def generations(tmp_path, monkeypatch):
    racine, entree = tmp_path / "gen", tmp_path / "input"
    racine.mkdir(), entree.mkdir()
    monkeypatch.setattr("backend.studio.emplacements.generations", lambda: str(racine))
    monkeypatch.setattr("backend.studio.emplacements.entree_comfy", lambda: str(entree))
    monkeypatch.setattr("backend.studio.emplacements.sous", lambda *p: os.path.join(str(racine), *p))
    monkeypatch.setattr(routes, "DOSSIER_ENTREE_COMFY", str(entree))
    return racine


def _rendre(racine, nom, **champs):
    from backend.studio.file_de_nuit import Plan
    f = racine / nom
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    rendus.memoriser(Plan(identifiant="p", consigne="un duel", gabarit="h3_brouillon", fichiers=[str(f)],
                          parametres={"graine": 9101}, duree_s=600, fin=1.0, **champs))
    return f


def test_un_rush_porte_les_reglages_qui_l_ont_fait(generations):
    # Depuis le 2026-12-12, les rendus sont rangés par projet : `Studio-sans-projet/<type>/` sans projet.
    d = "Studio-sans-projet/brouillons"
    _rendre(generations, f"{d}/p-audio.mp4", jeton="0123456789ab")
    (generations / d / "p.mp4").write_bytes(b"x")
    (generations / d / "p.png").write_bytes(b"x")
    (generations / "Essais").mkdir()
    (generations / "Essais" / "seul.png").write_bytes(b"x")
    fichiers = {f["chemin"]: f for f in routes.rushes()["fichiers"]}
    assert set(fichiers) == {f"{d}/p-audio.mp4", "Essais/seul.png"}, "la jumelle muette et l'aperçu ne sont pas des rendus"
    assert fichiers[f"{d}/p-audio.mp4"]["recette"]["parametres"] == {"graine": 9101}
    assert "recette" not in fichiers["Essais/seul.png"]
    assert [f["chemin"] for f in routes.rushes(genre="image")["fichiers"]] == ["Essais/seul.png"]
    assert routes.rushes(cherche="seul png")["fichiers"] and not routes.rushes(cherche="absent")["fichiers"]


def test_la_duree_annoncee_vient_des_derniers_rendus(generations):
    _rendre(generations, "a.mp4")
    _rendre(generations, "b.mp4")
    assert rendus.minutes_typiques() == {"h3_brouillon": 10.0}


def test_une_ligne_abimee_ne_fait_pas_perdre_la_memoire(generations):
    _rendre(generations, "a.mp4")
    with open(rendus.chemin(), "a", encoding="utf-8") as f:
        f.write('{"coup')
    assert len(rendus.lire()) == 1


# ── Les fichiers servis à l'écran ────────────────────────────────────

def test_un_fichier_hors_des_deux_dossiers_n_est_jamais_servi(generations, tmp_path):
    (tmp_path / "secret.png").write_bytes(b"x")
    for chemin, entree in [("../secret.png", ""), (str(tmp_path / "secret.png"), ""), ("", "../secret.png")]:
        with pytest.raises(HTTPException) as e:
            routes.fichier_rendu(chemin, entree)
        assert e.value.status_code == 404


def test_un_lien_de_l_entree_vers_l_exterieur_n_est_pas_servi(generations, tmp_path):
    (tmp_path / "secret.png").write_bytes(b"x")
    os.symlink(tmp_path / "secret.png", os.path.join(routes.DOSSIER_ENTREE_COMFY, "lien.png"))
    with pytest.raises(HTTPException):
        routes.fichier_rendu("", "lien.png")


def test_la_bibliotheque_liste_l_entree_de_comfyui_par_genre(generations):
    entree = routes.DOSSIER_ENTREE_COMFY
    for n in ("perso.png", "voix.wav", "note.txt"):
        open(os.path.join(entree, n), "wb").close()
    assert [f["nom"] for f in routes.entrees()["fichiers"]] == ["perso.png"]
    assert [f["nom"] for f in routes.entrees(genre="audio")["fichiers"]] == ["voix.wav"]


def test_la_vignette_est_calculee_une_fois(generations):
    from backend.studio.relecteur import ffmpeg
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    from PIL import Image
    (generations / "Studio-sans-projet" / "cles").mkdir(parents=True)
    Image.new("RGB", (1536, 2720), "red").save(generations / "Studio-sans-projet" / "cles" / "cle.png")
    r = routes.vignette("Studio-sans-projet/cles/cle.png")
    assert Image.open(r.path).size[1] == 360
    avant = os.path.getmtime(r.path)
    assert os.path.getmtime(routes.vignette("Studio-sans-projet/cles/cle.png").path) == avant
    assert not routes.rushes(genre="image", cherche="vignettes")["fichiers"]


def test_le_lecteur_recoit_une_copie_legere_des_videos_lourdes(generations):
    """2026-12-12 : les plans agrandis (2176×3840, 51 Mb/s) saccadaient dans le lecteur de l'écran, l'avant/après en lisant
    deux à la fois. L'écran lit une copie de 1920 px au plus ; un brouillon léger reste servi tel quel."""
    import subprocess
    from backend.studio.relecteur import ffmpeg
    ff = ffmpeg()
    if not ff:
        pytest.skip("ffmpeg absent")
    d = generations / "Studio-sans-projet" / "agrandis"
    d.mkdir(parents=True)
    for nom, taille in (("gros.mp4", "1088x2176"), ("leger.mp4", "272x480")):
        subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={taille}:rate=24:duration=0.5",
                        "-pix_fmt", "yuv420p", "-y", str(d / nom)], check=True)
    r = routes.apercu_video("Studio-sans-projet/agrandis/gros.mp4")
    assert r.path != str(d / "gros.mp4") and ".travail" in r.path
    taille = subprocess.run([ff.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "stream=height", "-of", "csv=p=0",
                             r.path], capture_output=True, text=True).stdout.strip()
    assert int(taille) == 1920
    assert routes.apercu_video("Studio-sans-projet/agrandis/gros.mp4").path == r.path, "calculée une seule fois"
    assert routes.apercu_video("Studio-sans-projet/agrandis/leger.mp4").path == str(d / "leger.mp4")
    assert not routes.rushes(genre="video", cherche="apercus")["fichiers"]


def test_ouvrir_dans_le_lecteur_du_bureau_sans_sortir_des_rendus(generations, monkeypatch):
    """2026-12-12 : « quand je lis les videos [dans le lecteur Omarchy] ça fonctionne parfaitement ». Le backend lance le
    lecteur par défaut sur le rendu, dans sa propre unité ; jamais sur un fichier hors des générations."""
    import subprocess
    lances = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **_: lances.append(cmd))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    d = generations / "Studio-sans-projet" / "agrandis"
    d.mkdir(parents=True)
    (d / "plan.mp4").write_bytes(b"x")
    assert routes.ouvrir_dans_le_lecteur({"chemin": str(d / "plan.mp4")}) == {"ouvert": True}
    assert lances[-1][-1] == str(d / "plan.mp4") and "xdg-open" in " ".join(lances[-1])
    with pytest.raises(HTTPException):
        routes.ouvrir_dans_le_lecteur({"chemin": "/etc/passwd"})
    assert len(lances) == 1


def test_les_prereglages_survivent_au_telephone(generations):
    assert routes.lire_carnet("prereglages") == {"valeur": {}} and routes.lire_carnet("sequence") == {"valeur": []}
    assert routes.ecrire_carnet("sequence", {"valeur": [{"workflow": "recavsr"}]})["success"]
    assert routes.lire_carnet("sequence")["valeur"] == [{"workflow": "recavsr"}]
    assert not routes.ecrire_carnet("sequence", {"valeur": {}})["success"]
    with pytest.raises(HTTPException):
        routes.lire_carnet("../rendus")


# ── La file vue de l'écran ───────────────────────────────────────────

class _Fil:
    def is_alive(self):
        return True


def test_l_ecran_voit_la_file_vivante_sans_les_graphes(generations, monkeypatch):
    """Le journal n'est écrit qu'entre deux plans : un plan ajouté pendant un brouillon de 13 min restait invisible."""
    from backend.studio.file_de_nuit import FileVivante, Plan
    journal = generations / "j.json"
    journal.write_text(json.dumps({"plans": [{"identifiant": "a", "graphe": {"1": {}}}]}))
    monkeypatch.setattr(routes, "JOURNAL_NUIT", str(journal))
    monkeypatch.setattr(routes, "_nuit", None)
    assert routes.rapport_nuit()["rapport"]["plans"] == [{"identifiant": "a"}]
    monkeypatch.setattr(routes, "_nuit", _Fil())
    monkeypatch.setattr(routes, "_file", FileVivante([Plan(identifiant="a", consigne="x", graphe={"1": {}})]))
    r = routes.nuit({"ajouter": True, "plans": [{"identifiant": "b", "gabarit": "recavsr", "depend_de": "a"}]})
    assert r["success"] and r["ajoutes"], r
    plans = routes.rapport_nuit()["rapport"]["plans"]
    assert [(p["identifiant"], p["etat"]) for p in plans] == [("a", "en_attente"), ("b", "en_attente")]
    assert all("graphe" not in p for p in plans)
    assert routes.retirer_de_la_nuit({"identifiant": "b"})["success"]
    assert not routes.retirer_de_la_nuit({"identifiant": "b"})["success"]


def test_un_plan_enchaine_mal_regle_est_refuse_a_la_soumission(generations, monkeypatch):
    monkeypatch.setattr(routes, "_nuit", None)
    r = routes.nuit({"plans": [{"identifiant": "a", "gabarit": "h3_image_cle", "consigne": "x"},
                               {"identifiant": "b", "gabarit": "h3_brouillon", "consigne": "y", "depend_de": "a",
                                "parametres": {"largeur": 545}}]})
    assert r["raison"] == "gabarit_invalide" and "plan 1" in r["error"]


def test_un_plan_dont_la_source_vient_de_finir_prend_son_resultat(generations, monkeypatch):
    """La file se ferme dès son dernier plan : un agrandissement préparé pendant le brouillon serait refusé."""
    import threading

    monkeypatch.setattr(routes, "_nuit", None)
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)
    f = _rendre(generations, "studio/b-audio.mp4")
    r = routes.nuit({"plans": [{"identifiant": "grand", "gabarit": "recavsr", "depend_de": "p"}]})
    assert r["success"], r
    (grand,) = routes._file.plans
    assert grand.depend_de == "" and grand.parametres["video"].startswith("studio_b-audio_")
    f.unlink()
    assert routes.nuit({"plans": [{"gabarit": "recavsr", "depend_de": "p"}]})["raison"] == "dependance_inconnue"
    monkeypatch.setattr(routes, "_file", None)
    monkeypatch.setattr(routes, "_nuit", None)


def test_la_file_attend_un_rendu_lance_hors_d_elle():
    from backend.studio.file_de_nuit import _attendre_comfy

    etats = iter([{"en_cours": 1}, {"en_cours": 0, "en_attente": 1}, {"en_cours": 0, "en_attente": 0}])

    class Comfy:
        vus = 0

        def file(self):
            self.vus += 1
            return next(etats)

    c = Comfy()
    _attendre_comfy(c, 60, pause_s=0)
    assert c.vus == 3


def test_un_rush_choisi_a_l_ecran_est_copie_pour_comfyui(generations):
    (generations / "cle.png").write_bytes(b"x")
    p = routes._deposer_medias("h3_brouillon", {"premiere_image": str(generations / "cle.png"), "references": ["deja.png"]})
    assert os.path.isfile(os.path.join(routes.DOSSIER_ENTREE_COMFY, p["premiere_image"])) and p["references"] == ["deja.png"]
    with pytest.raises(ValueError):
        routes._deposer_medias("h3_brouillon", {"premiere_image": "/etc/passwd"})


# ── La calibration de H3 ─────────────────────────────────────────────

def test_la_calibration_de_h3_monte_depuis_512_sans_toucher_a_celle_de_ltx(tmp_path, monkeypatch):
    """Les paliers de LTX s'arrêtent à 256 : H3 décode en 512 par défaut et n'y trouvait rien à apprendre."""
    from backend.studio import calibration
    monkeypatch.setattr(calibration, "TABLE", str(tmp_path / "t.json"))
    vus = []

    def essayer(graphe, minutes, _):
        tuile = graphe["decode"]["inputs"]["tile_size"]
        vus.append(tuile)
        return ("ok" if tuile <= 640 else "oom"), 10.0

    assert calibration.calibrer(544, 960, 124, moteur="h3", essayer=essayer)["tuile"] == 640
    assert vus == [512, 640, 768]
    assert calibration.connue(544, 960, 124, "h3") == 640 and calibration.connue(544, 960, 124) is None


def test_une_variante_de_modele_pose_des_reglages_qui_existent():
    """2026-12-17 : TriPRISM et Singularity v1.3 supprimés du disque par l'opérateur ; un menu ne propose pas un fichier disparu.
    2026-12-19 : tous les anciens cuits supprimés ; seul Singularity V3 combat reste, en modèle du fichier."""
    fiche = workflows.catalogue("")["h3_brouillon"]
    actuel, *autres = fiche["variantes"]
    assert actuel["valeurs"] == {} and autres == []
    g = workflows.composer("h3_brouillon", "un duel")
    assert g["unet"]["inputs"]["unet_name"] == "sing3_anime_combat_int8_cuit.safetensors"
