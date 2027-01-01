"""Correcteur de visages par morceaux (2026-12-13).

Incident : le recollé de la Furie (430 images en 2176×3840) lancé au correcteur d'un bloc demandait ~43 Gio de RAM ; la
machine en a 31, la RAM est tombée à 0 et le GPU est resté à 0 %. Un plan trop lourd est désormais découpé, puis recollé.
"""

import subprocess
from types import SimpleNamespace

from backend.studio import continuation, rendus, visages, workflows
from backend.studio.relecteur import ffmpeg


def _clip(chemin, taille, images, son=False):
    entrees = ["-f", "lavfi", "-i", f"testsrc=size={taille}:rate=24"]
    if son:
        entrees += ["-f", "lavfi", "-i", "sine=f=440:r=48000"]
    subprocess.run([ffmpeg(), "-v", "error", *entrees, "-frames:v", str(images), *(["-shortest"] if son else []),
                    "-pix_fmt", "yuv420p", "-y", str(chemin)], check=True)


def test_le_recolle_de_la_furie_ne_se_charge_plus_d_un_bloc():
    par = visages.images_par_morceau(2176, 3840)
    assert par * 2176 * 3840 * 3 * 4 <= visages.BUDGET_OCTETS
    morceaux = visages.plages(430, par)
    assert len(morceaux) > 1 and morceaux[0][0] == 0 and sum(n for _, n in morceaux) > 430
    assert morceaux[-1][0] + morceaux[-1][1] == 430
    for (d1, n1), (d2, _) in zip(morceaux, morceaux[1:]):
        assert d1 + n1 - d2 == visages.RECOUVREMENT  # voisins recouverts


def test_un_plan_qui_tient_reste_d_un_seul_morceau():
    assert visages.plages(124, visages.images_par_morceau(544, 960)) == [(0, 124)]


def test_les_coupes_couvrent_chaque_image_une_seule_fois():
    morceaux = visages.plages(430, 100)
    gardes = visages.coupes(morceaux, 430)
    globales = [d + i for (d, _), (a, z) in zip(morceaux, gardes) for i in range(a, z)]
    assert globales == list(range(430))
    assert all(0 <= a < z <= n for (_, n), (a, z) in zip(morceaux, gardes))


def test_la_plage_choisie_va_au_chargeur_de_la_video():
    g = workflows.composer("h3_visages", "", video="v.mp4", photo="p.png", debut_image=84, images_max=100,
                           visages_de="x", visages_source="/tmp/v.mp4", visages_morceaux=["x_m1"])
    v = g["vid"]["inputs"]
    assert (v["skip_first_frames"], v["frame_load_cap"]) == (84, 100)


def test_decouper_remplace_le_plan_lourd_par_ses_morceaux(tmp_path, monkeypatch):
    source = tmp_path / "furie.mp4"
    source.write_bytes(b"")
    monkeypatch.setattr(continuation, "_chemin_de", lambda v: str(source) if v else None)
    monkeypatch.setattr(continuation, "_sonde", lambda c: {"largeur": 2176, "hauteur": 3840, "images": 430, "son": True})
    brut = {"identifiant": "vis", "gabarit": "h3_visages",
            "parametres": {"video": "furie.mp4", "photo": "p.png", "prefixe": "Projets/Orphee/visages/vis"}}
    autre = {"identifiant": "b", "gabarit": "h3_brouillon", "parametres": {}}
    sortie = visages.decouper([autre, brut])
    assert sortie[0] == autre
    morceaux = sortie[1:]
    assert len(morceaux) > 1 and [m["identifiant"] for m in morceaux] == [f"vis_m{k}" for k in range(1, len(morceaux) + 1)]
    assert all(m["parametres"]["visages_source"] == str(source) for m in morceaux)
    assert "visages_morceaux" not in morceaux[0]["parametres"]
    assert morceaux[-1]["parametres"]["visages_morceaux"] == [m["identifiant"] for m in morceaux]
    assert morceaux[1]["parametres"]["prefixe"].startswith("Projets/Orphee/visages/vis_")
    assert morceaux[1]["parametres"]["prefixe"].endswith("_m2")
    assert "visages_ancre" not in morceaux[0]["parametres"] and morceaux[1]["parametres"]["visages_ancre"] == morceaux[0]["parametres"]["images_max"]
    # Une plage déjà choisie à l'écran n'est pas redécoupée.
    choisi = {**brut, "parametres": {**brut["parametres"], "images_max": 50}}
    assert visages.decouper([choisi]) == [choisi]


def test_le_dernier_morceau_recolle_tout_avec_le_son_d_origine(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    _clip(source, "64x112", 60, son=True)
    plages = visages.plages(60, 30, recouvrement=visages.RECOUVREMENT)
    fichiers = []
    for k, (d, n) in enumerate(plages, 1):
        f = tmp_path / f"vis_m{k}_00001-audio.mp4"
        _clip(f, "64x112", n)
        fichiers.append(str(f))
        (tmp_path / f"vis_m{k}_visage_00001.mp4").write_bytes(b"")
    noms = [f"vis_m{k}" for k in range(1, len(plages) + 1)]
    recettes = [{"identifiant": noms[k], "fichiers": [fichiers[k]],
                 "parametres": {"debut_image": d, "images_max": n}} for k, (d, n) in enumerate(plages[:-1])]
    monkeypatch.setattr(rendus, "lire", lambda: recettes)
    d, n = plages[-1]
    plan = SimpleNamespace(gabarit="h3_visages", identifiant=noms[-1], raison="",
                           fichiers=[str(tmp_path / f"vis_m{len(plages)}_visage_00001.mp4"), fichiers[-1]],
                           parametres={"debut_image": d, "images_max": n, "visages_source": str(source),
                                       "visages_morceaux": noms, "prefixe": f"Essais/vis_m{len(plages)}"})
    visages.recoller_si_morceaux(plan)
    recolle = plan.fichiers[-1]
    assert recolle.endswith("vis_complet.mp4"), plan.raison
    info = continuation._sonde(recolle)
    assert info["images"] == 60 and info["son"] and (info["largeur"], info["hauteur"]) == (64, 112)
    assert "morceaux recollés" in plan.raison


def test_un_morceau_manquant_ne_fait_pas_echouer_le_plan(tmp_path, monkeypatch):
    monkeypatch.setattr(rendus, "lire", lambda: [])
    plan = SimpleNamespace(gabarit="h3_visages", identifiant="vis_m2", raison="", fichiers=[],
                           parametres={"visages_source": "/x.mp4", "visages_morceaux": ["vis_m1", "vis_m2"]})
    visages.recoller_si_morceaux(plan)
    assert plan.fichiers == [] and "introuvable" in plan.raison


def test_un_morceau_ancre_reprend_les_visages_corriges_du_precedent(monkeypatch, tmp_path):
    """Essai du 2026-12-13 : coupé net, le visage de la Furie sautait à l'image 99 ; fondu, il se dédoublait (3,8 à
    4,5 s). Le morceau 2 lit donc ses 24 premières images dans la sortie du morceau 1 et ne les redessine pas."""
    from backend.studio import emplacements
    monkeypatch.setattr(emplacements, "generations", lambda: str(tmp_path))
    (tmp_path / "Essais").mkdir()
    (tmp_path / "Essais" / "x_13_m1_00001.mp4").write_bytes(b"")
    g = workflows.composer("h3_visages", "", video="v.mp4", photo="p.png", debut_image=83, images_max=107,
                           visages_ancre=107, prefixe="Essais/x_13_m2")
    r = visages.RECOUVREMENT
    assert (g["vid"]["inputs"]["skip_first_frames"], g["vid"]["inputs"]["frame_load_cap"]) == (83 + r, 107 - r)
    assert (g["vid_son"]["inputs"]["skip_first_frames"], g["vid_son"]["inputs"]["frame_load_cap"]) == (83, 107)
    p = g["prec"]["inputs"]
    assert p["video"] == str(tmp_path / "Essais" / "x_13_m1_00001.mp4") and (p["skip_first_frames"], p["frame_load_cap"]) == (107 - r, r)
    assert g["crop"]["inputs"]["images"] == ["base", 0] and g["colle"]["inputs"]["base_images"] == ["base", 0]
    assert g["aenc"]["inputs"]["audio"] == ["vid_son", 2]
    assert g["net"]["inputs"]["masks"] == ["m_ancre", 0] and g["m_zero"]["inputs"]["batch_size"] == r
    assert g["colle"]["inputs"]["masks"] == ["masque", 0]  # le recollage garde le vrai masque du visage
    sans = workflows.composer("h3_visages", "", video="v.mp4", photo="p.png", debut_image=0, images_max=107)
    assert "prec" not in sans and sans["crop"]["inputs"]["images"] == ["vid", 0]


def test_un_morceau_sans_visage_garde_la_source_et_le_recollage_se_fait(tmp_path, monkeypatch):
    """Furie, 2026-12-13 : les images 383 à 430 n'avaient aucun visage, le dernier morceau échouait (« No face
    detected ») et les sept autres ne se recollaient jamais. Sa plage reprend maintenant les images de la source."""
    plan = SimpleNamespace(gabarit="h3_visages", identifiant="vis_m2", raison="", fichiers=[],
                           parametres={"visages_de": "vis", "visages_source": "/x.mp4", "debut_image": 83,
                                       "images_max": 47, "visages_morceaux": ["vis_m1", "vis_m2"]})
    assert visages.sans_visage(plan, "EtapeEchouee: H3FaceTrackCrop#crop : No face detected in any frame.")
    assert not visages.sans_visage(SimpleNamespace(gabarit="h3_visages", parametres={}), "No face detected")
    m1 = tmp_path / "vis_m1_00001.mp4"
    m1.write_bytes(b"")
    monkeypatch.setattr(rendus, "lire", lambda: [{"identifiant": "vis_m1", "fichiers": [str(m1)],
                                                  "parametres": {"debut_image": 0, "images_max": 107}}])
    vus = {}
    monkeypatch.setattr(visages, "recoller", lambda source, morceaux, plages_, sortie: vus.update(
        morceaux=morceaux, plages=plages_) or {"chemin": sortie, "images": 130, "raccords_image": [91]})
    visages.recoller_si_morceaux(plan)
    assert vus["morceaux"] == [str(m1), None] and vus["plages"] == [(0, 107), (83, 47)]
    assert plan.fichiers and "recollés" in plan.raison


def test_apres_un_morceau_sans_visage_le_suivant_n_est_pas_ancre(monkeypatch, tmp_path):
    from backend.studio import emplacements
    monkeypatch.setattr(emplacements, "generations", lambda: str(tmp_path))
    g = workflows.composer("h3_visages", "", video="v.mp4", photo="p.png", debut_image=83, images_max=107,
                           visages_ancre=107, prefixe="Essais/x_13_m2")
    assert "prec" not in g and g["crop"]["inputs"]["images"] == ["vid", 0]
