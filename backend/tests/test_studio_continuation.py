"""Continuation sans couture (Seed Hunter v3.5, validée par l'opérateur le 2026-12-12)."""

import subprocess
from types import SimpleNamespace

import pytest

from backend.studio import continuation, workflows
from backend.studio.relecteur import ffmpeg


def _clip(chemin, taille, images, son=False):
    ff = ffmpeg()
    entrees = ["-f", "lavfi", "-i", f"testsrc=size={taille}:rate=24", "-frames:v", str(images)]
    if son:
        entrees = ["-f", "lavfi", "-i", f"testsrc=size={taille}:rate=24", "-f", "lavfi", "-i", "sine=f=440:r=48000",
                   "-frames:v", str(images), "-shortest"]
    subprocess.run([ff, "-v", "error", *entrees, "-pix_fmt", "yuv420p", "-y", str(chemin)], check=True)


def _images(chemin):
    return continuation._sonde(str(chemin))


def test_la_consigne_dit_que_le_debut_est_deja_filme():
    c = continuation.consigne_de_continuation("She lowers her arm slowly.", 22)
    assert c.startswith("One single continuous shot") and "At 00:00.917, She lowers her arm slowly." in c
    assert continuation.consigne_de_continuation("At 00:01.000, she turns.", 22) == "At 00:01.000, she turns."
    structuree = "summary:\nx\n\ndetailed_description:\n[Shot 1] She lowers her arm."
    c = continuation.consigne_de_continuation(structuree, 22)
    assert c.startswith("summary:") and "[Shot 1] One single continuous shot" in c and "At 00:00.917, She lowers" in c


def test_le_clip_a_prolonger_est_reduit_a_la_taille_du_plan_et_decoupe():
    """Le plan de Furie agrandi en 2176×3840 doit s'encoder en 544×960 : le clip est lu par VHS à la taille du plan."""
    g = workflows.composer("h3_brouillon", "suite", suite="furie.mp4", recouvrement_images=22, suite_debut_s=1, suite_fin_s=4)
    v = g["clip_suite_images"]
    assert v["class_type"] == "VHS_LoadVideo" and v["inputs"]["video"] == "furie.mp4"
    assert (v["inputs"]["custom_width"], v["inputs"]["custom_height"]) == (g["cond"]["inputs"]["width"], g["cond"]["inputs"]["height"])
    assert (v["inputs"]["skip_first_frames"], v["inputs"]["frame_load_cap"]) == (24, 72)
    assert g["clip_suite_fin"]["inputs"]["batch_index"] == -22 and "clip_suite" not in g
    assert "At 00:00.917" in str(g)


def test_recoller_met_la_source_avant_le_recouvrement_puis_la_suite(tmp_path):
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "source.mp4", "272x480", 72, son=True)
    _clip(tmp_path / "suite.mp4", "136x240", 48)
    r = continuation.recoller(str(tmp_path / "source.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "out.mp4"), recouvrement=22)
    assert (r["raccord_image"], r["agrandi"]) == (50, True)
    s = _images(tmp_path / "out.mp4")
    assert (s["largeur"], s["hauteur"], s["images"], s["son"]) == (272, 480, 50 + 48, True)
    r = continuation.recoller(str(tmp_path / "source.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "o2.mp4"),
                              recouvrement=22, debut_s=0.5, fin_s=2.5)
    assert r["raccord_image"] == 60 - 12 - 22 and _images(tmp_path / "o2.mp4")["images"] == 26 + 48
    with pytest.raises(ValueError):
        continuation.recoller(str(tmp_path / "source.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "o3.mp4"),
                              recouvrement=22, fin_s=0.5)


def test_le_brouillon_qui_prolonge_ajoute_son_fichier_recolle(tmp_path):
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "source.mp4", "272x480", 72)
    _clip(tmp_path / "suite_00001-audio.mp4", "272x480", 48, son=True)
    plan = SimpleNamespace(gabarit="h3_brouillon", parametres={"suite": str(tmp_path / "source.mp4"), "recouvrement_images": 22},
                           fichiers=[str(tmp_path / "suite_00001-audio.mp4")], raison="")
    continuation.recoller_si_continuation(plan)
    assert plan.fichiers[-1] == str(tmp_path / "suite_00001_recolle.mp4") and "raccord à 2.08 s" in plan.raison
    sans = SimpleNamespace(gabarit="h3_brouillon", parametres={"suite": str(tmp_path / "source.mp4"), "recoller": False},
                           fichiers=[str(tmp_path / "suite_00001-audio.mp4")], raison="")
    continuation.recoller_si_continuation(sans)
    assert len(sans.fichiers) == 1


def test_recoller_sans_agrandissement(tmp_path):
    """2026-12-12 : « je ne ferais pas toujours de continuation sur une video deja en format 2176x3840 »."""
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "brouillon.mp4", "136x240", 72)
    _clip(tmp_path / "suite.mp4", "136x240", 48)
    r = continuation.recoller(str(tmp_path / "brouillon.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "o.mp4"), recouvrement=22)
    assert not r["agrandi"] and r["taille"] == [136, 240]
    _clip(tmp_path / "agrandi.mp4", "272x480", 72)
    r = continuation.recoller(str(tmp_path / "agrandi.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "o2.mp4"), recouvrement=22,
                              a_la_taille_de_la_suite=True)
    assert not r["agrandi"] and (_images(tmp_path / "o2.mp4")["largeur"], _images(tmp_path / "o2.mp4")["hauteur"]) == (136, 240)


def test_un_recollage_n_ecrase_jamais_le_precedent(tmp_path):
    """2026-12-12 : le recollage manuel à la taille de la suite avait écrasé le recollé automatique en 2176×3840."""
    suite = str(tmp_path / "plan_00001-audio.mp4")
    assert continuation.nom_de_sortie(suite) == str(tmp_path / "plan_00001_recolle.mp4")
    assert continuation.nom_de_sortie(suite, True) == str(tmp_path / "plan_00001_recolle_suite.mp4")
    (tmp_path / "plan_00001_recolle.mp4").write_bytes(b"x")
    assert continuation.nom_de_sortie(suite) == str(tmp_path / "plan_00001_recolle_2.mp4")


def test_le_son_du_clip_va_jusqu_au_bout_de_la_partie_gardee(tmp_path):
    """2026-12-12 : le raccord à 4,25 s coupait la fin de la réplique de la Furie (voix jusqu'à 4,8 s)."""
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    import json
    _clip(tmp_path / "source.mp4", "136x240", 72, son=True)   # 3 s de son
    _clip(tmp_path / "suite.mp4", "136x240", 48, son=True)    # 2 s, dont 22 images de recouvrement
    continuation.recoller(str(tmp_path / "source.mp4"), str(tmp_path / "suite.mp4"), str(tmp_path / "o.mp4"), recouvrement=22)
    probe = ffmpeg().replace("ffmpeg", "ffprobe")
    duree = lambda t: float(json.loads(subprocess.run([probe, "-v", "error", "-select_streams", t, "-show_entries", "stream=duration",
                                                        "-of", "json", str(tmp_path / "o.mp4")], capture_output=True, text=True).stdout)["streams"][0]["duration"])
    assert abs(duree("v:0") - (50 + 48) / 24) < 0.05
    assert abs(duree("a:0") - (72 + 26) / 24) < 0.06, "son du clip entier, puis la suite après son recouvrement"


def test_une_chaine_de_continuations_se_recolle_depuis_les_morceaux(tmp_path):
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "a.mp4", "272x480", 72, son=True)
    _clip(tmp_path / "b.mp4", "136x240", 48, son=True)
    _clip(tmp_path / "c.mp4", "136x240", 48)
    r = continuation.recoller_chaine([str(tmp_path / x) for x in ("a.mp4", "b.mp4", "c.mp4")], [22, 22], str(tmp_path / "o.mp4"))
    assert r["raccords_image"] == [50, 76] and r["images"] == 50 + 26 + 48
    s = _images(tmp_path / "o.mp4")
    assert (s["largeur"], s["hauteur"], s["images"], s["son"]) == (272, 480, 124, True)


def test_une_continuation_de_continuation_recolle_tous_les_morceaux_d_origine(tmp_path, monkeypatch):
    """La 2e suite de la Furie : visage corrigé + suite 1 + suite 2, depuis les morceaux, jamais depuis un recollé."""
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "a.mp4", "136x240", 72, son=True)
    _clip(tmp_path / "s1-audio.mp4", "136x240", 48, son=True)
    _clip(tmp_path / "s2-audio.mp4", "136x240", 48, son=True)
    recettes = {str(tmp_path / "s1-audio.mp4"): {"workflow": "h3_brouillon", "parametres": {
        "continuation_morceaux": [str(tmp_path / "a.mp4"), str(tmp_path / "s1-audio.mp4")], "continuation_recouvrements": [22]}}}
    monkeypatch.setattr(continuation, "_recettes", lambda: recettes)
    plan = SimpleNamespace(gabarit="h3_brouillon", parametres={"suite": str(tmp_path / "s1-audio.mp4"), "recouvrement_images": 22},
                           fichiers=[str(tmp_path / "s2-audio.mp4")], raison="")
    continuation.recoller_si_continuation(plan)
    assert "3 morceaux" in plan.raison, plan.raison
    assert _images(plan.fichiers[-1])["images"] == 50 + 26 + 48
    assert plan.parametres["continuation_morceaux"][-1] == str(tmp_path / "s2-audio.mp4")


def test_un_morceau_plus_petit_prend_sa_version_agrandie(tmp_path, monkeypatch):
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "a.mp4", "272x480", 72, son=True)
    _clip(tmp_path / "s1-audio.mp4", "136x240", 48, son=True)
    _clip(tmp_path / "s1_agrandi.mp4", "272x480", 48)
    recettes = {str(tmp_path / "s1_agrandi.mp4"): {"workflow": "recavsr", "parametres": {"agrandit": str(tmp_path / "s1-audio.mp4")}}}
    monkeypatch.setattr(continuation, "_recettes", lambda: recettes)
    assert continuation.agrandi_de(str(tmp_path / "s1-audio.mp4")) == str(tmp_path / "s1_agrandi.mp4")
    plan = SimpleNamespace(gabarit="h3_brouillon", parametres={}, fichiers=[], raison="")
    continuation._assembler_avec(plan, [str(tmp_path / "a.mp4"), str(tmp_path / "s1-audio.mp4")], [22], str(tmp_path / "s1-audio.mp4"), {})
    assert "étiré" not in plan.raison and _images(plan.fichiers[-1])["son"]


def test_la_file_ajoute_l_agrandissement_d_une_continuation_de_clip_agrandi(tmp_path):
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    _clip(tmp_path / "grand.mp4", "544x1920", 24)
    _clip(tmp_path / "petit.mp4", "272x480", 24)
    b = continuation.ajouter_agrandissements([{"identifiant": "s2", "gabarit": "h3_brouillon", "parametres": {
        "suite": str(tmp_path / "grand.mp4"), "hauteur": 480, "prefixe": "Studio-sans-projet/brouillons/s2"}}])
    assert [x["identifiant"] for x in b] == ["s2", "s2_agrandi"]
    assert b[0]["parametres"]["recoller_apres_agrandissement"] and b[1]["depend_de"] == "s2"
    assert b[1]["parametres"]["echelle"] == 4.0 and b[1]["parametres"]["prefixe"] == "Studio-sans-projet/agrandis/s2_agrandi"
    meme = continuation.ajouter_agrandissements([{"identifiant": "s", "gabarit": "h3_brouillon", "parametres": {
        "suite": str(tmp_path / "petit.mp4"), "hauteur": 480}}])
    assert len(meme) == 1, "clip de la taille du brouillon : rien à agrandir"
    coupe = continuation.ajouter_agrandissements([{"identifiant": "s", "gabarit": "h3_brouillon", "parametres": {
        "suite": str(tmp_path / "grand.mp4"), "hauteur": 480, "agrandir_suite": False}}])
    assert len(coupe) == 1


def test_les_couleurs_de_la_suite_sont_calees_sur_le_recouvrement(tmp_path):
    """2026-12-12 : la luminance tombait de 51,7 à 48,8 au raccord de la Furie."""
    if not ffmpeg():
        pytest.skip("ffmpeg absent")
    ff = ffmpeg()
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=136x240:rate=24", "-frames:v", "72",
                    "-pix_fmt", "yuv420p", "-y", str(tmp_path / "a.mp4")], check=True)
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=136x240:rate=24", "-frames:v", "48",
                    "-vf", "eq=brightness=-0.06", "-pix_fmt", "yuv420p", "-y", str(tmp_path / "b.mp4")], check=True)
    c = continuation.calage_couleurs(str(tmp_path / "a.mp4"), 72, str(tmp_path / "b.mp4"), 22)
    assert c is not None and c[0][0] * 100 + c[1][0] > 100 + 3, "la luminance de la suite assombrie est relevée"
    assert all(g == 1.0 for g in c[0][1:]), "chromas : décalage seul"
    r = continuation.recoller_chaine([str(tmp_path / "a.mp4"), str(tmp_path / "b.mp4")], [22], str(tmp_path / "o.mp4"))
    y = lambda v, n: float(continuation._images_reduites(v, n, 1, "yuv444p")[..., 0].mean())
    assert y(str(tmp_path / "o.mp4"), 50) > y(str(tmp_path / "b.mp4"), 0) + 5, "la correction passe le filter_complex"
    assert continuation.calage_couleurs(str(tmp_path / "a.mp4"), 72, str(tmp_path / "a.mp4"), 22) is None


def test_la_chaine_se_remonte_par_les_recettes_et_depuis_un_clip_agrandi(tmp_path, monkeypatch):
    """2026-12-12 : la recette de la 2e suite de la Furie, écrite avant `continuation_morceaux`, ne rendait qu'un morceau ;
    et prolonger la version agrandie d'une suite doit repartir de sa chaîne."""
    a, s1, s2, g2 = (str(tmp_path / n) for n in ("a.mp4", "s1-audio.mp4", "s2-audio.mp4", "s2_agrandi.mp4"))
    for f in (a, s1, s2, g2):
        open(f, "wb").close()
    recettes = {s1: {"workflow": "h3_brouillon", "parametres": {"suite": a, "recouvrement_images": 22}},
                s2: {"workflow": "h3_brouillon", "parametres": {"suite": s1, "recouvrement_images": 39}},
                g2: {"workflow": "recavsr", "parametres": {"agrandit": s2}}}
    assert continuation.chaine_de(s2, recettes) == ([a, s1, s2], [22, 39])
    assert continuation.chaine_de(g2, recettes) == ([a, s1, s2], [22, 39])
    assert continuation.chaine_de(a, recettes) == ([a], [])


def test_une_copie_deposee_dans_comfyui_ramene_au_rush_d_origine(tmp_path):
    """La recette d'un brouillon nomme la copie déposée (`studio_<nom>_<empreinte>.mp4`), pas le rush."""
    import hashlib
    import os
    rush = tmp_path / "furie_suite_00001-audio.mp4"
    rush.write_bytes(b"x")
    marque = hashlib.sha1(f"{rush}:{os.path.getmtime(rush)}".encode()).hexdigest()[:8]
    copie = f"/entree/studio_furie_suite_00001-audio_{marque}.mp4"
    assert continuation.origine(copie, {str(rush): {}}) == str(rush)
    assert continuation.origine("/entree/autre.mp4", {str(rush): {}}) == "/entree/autre.mp4"


def _rendu(tmp_path, nom, **parametres):
    """Un brouillon de continuation tel que le journal des rendus le garde : le rush et son recollé, une seule recette."""
    rush, colle = str(tmp_path / f"{nom}-audio.mp4"), str(tmp_path / f"{nom}_recolle.mp4")
    for f in (rush, colle):
        open(f, "wb").close()
    r = {"workflow": "h3_brouillon", "fichiers": [rush, colle], "parametres": parametres}
    return rush, colle, {rush: r, colle: r}


def test_prolonger_un_recolle_ne_repete_pas_le_debut(tmp_path):
    """2026-12-14 : prolonger le fichier recollé donnait A + (A+B) + C, puis le double à chaque suite (3 286 images au lieu
    de 634 pour six morceaux). La chaîne repart du rush que ce recollé a ajouté, jamais du recollé."""
    a = str(tmp_path / "a-audio.mp4")
    open(a, "wb").close()
    s1, s1_colle, r1 = _rendu(tmp_path, "s1", suite=a, continuation_morceaux=[a, str(tmp_path / "s1-audio.mp4")],
                              continuation_recouvrements=[22])
    assert continuation.chaine_de(s1_colle, r1) == ([a, s1], [22])
    assert continuation.chaine_de(s1, r1) == ([a, s1], [22])


def test_une_chaine_deja_notee_avec_des_recolles_est_assainie(tmp_path):
    """Les recettes écrites entre le 12 et le 16 décembre nomment des recollés au milieu de la chaîne."""
    a = str(tmp_path / "a-audio.mp4")
    open(a, "wb").close()
    s1, s1_colle, r1 = _rendu(tmp_path, "s1", suite=a, continuation_morceaux=[a, str(tmp_path / "s1-audio.mp4")],
                              continuation_recouvrements=[22])
    s2, s2_colle, r2 = _rendu(tmp_path, "s2", suite=s1_colle, continuation_recouvrements=[22, 39],
                              continuation_morceaux=[a, s1_colle, str(tmp_path / "s2-audio.mp4")])
    s3, s3_colle, r3 = _rendu(tmp_path, "s3", suite=s2_colle, continuation_recouvrements=[22, 39, 5],
                              continuation_morceaux=[a, s1_colle, s2_colle, str(tmp_path / "s3-audio.mp4")])
    recettes = {**r1, **r2, **r3}
    for clip in (s3, s3_colle):
        assert continuation.chaine_de(clip, recettes) == ([a, s1, s2, s3], [22, 39, 5])


def test_un_recolle_sans_chaine_notee_remonte_par_son_rush(tmp_path):
    """Recettes d'avant `continuation_morceaux` : même répétition par l'autre branche."""
    a = str(tmp_path / "a-audio.mp4")
    open(a, "wb").close()
    s1, s1_colle, r1 = _rendu(tmp_path, "s1", suite=a, recouvrement_images=22)
    assert continuation.chaine_de(s1_colle, r1) == ([a, s1], [22])


def test_un_recolle_qu_on_ne_sait_pas_redecouper_vaut_pour_un_seul_morceau(tmp_path):
    """Clip découpé avant d'être prolongé, ou morceau effacé du disque : le recollé contient déjà tout, une seule fois."""
    import os
    a = str(tmp_path / "a-audio.mp4")
    open(a, "wb").close()
    _, decoupe, r1 = _rendu(tmp_path, "s1", suite=a, suite_fin_s=3.0)
    assert continuation.chaine_de(decoupe, r1) == ([decoupe], [])
    s2, s2_colle, r2 = _rendu(tmp_path, "s2", suite=a, continuation_morceaux=[a, str(tmp_path / "s2-audio.mp4")],
                              continuation_recouvrements=[22])
    os.remove(a)
    assert continuation.chaine_de(s2_colle, r2) == ([s2_colle], [])
