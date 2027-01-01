"""Les défauts du test Icare (montage complet fait par l'écran du Studio, 2026-12-13), chacun nommé par son incident."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from backend.studio import avis, montage, progression, reglages, relance, routes, visages
from backend.studio.file_de_nuit import Etat, Plan, derouler
from backend.studio.relecteur import duree_s, ffmpeg


def _ff(*args):
    subprocess.run([ffmpeg(), "-v", "error", "-y", *map(str, args)], check=True)


def _son(chemin, duree, frequence=440):
    _ff("-f", "lavfi", "-i", f"sine=f={frequence}:r=48000:d={duree}", chemin)


def _clip(chemin, duree, son=True):
    _ff("-f", "lavfi", "-i", f"testsrc=size=64x112:rate=24:d={duree}",
        *(["-f", "lavfi", "-i", f"sine=f=300:r=48000:d={duree}", "-shortest"] if son else []), "-pix_fmt", "yuv420p", chemin)


def _niveau(chemin, debut, duree):
    """Le niveau moyen (dB) d'une tranche, lu dans le fichier rendu."""
    r = subprocess.run([ffmpeg(), "-hide_banner", "-ss", str(debut), "-t", str(duree), "-i", str(chemin), "-af", "volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(r.split("mean_volume:")[1].split("dB")[0])


@pytest.fixture
def generations(tmp_path, monkeypatch):
    monkeypatch.setattr(routes.emplacements, "generations", lambda: str(tmp_path))
    monkeypatch.setattr("backend.studio.controle.sans_verdict_ok", lambda plans: [])
    return tmp_path


# ── 16. La réplique de Dédale, dite à l'image, n'avait aucun sous-titre ──

def _seg(debut, fin, texte, sur=-0.05):
    mots = texte.split()
    pas = (fin - debut) / len(mots)
    return SimpleNamespace(start=debut, end=fin, text=texte, avg_logprob=sur,
                           words=[SimpleNamespace(start=debut + i * pas, end=debut + (i + 1) * pas, word=m) for i, m in enumerate(mots)])


@pytest.fixture
def whisper(monkeypatch):
    import sys
    entendu = {}

    class Modele:
        def __init__(self, *a, **k): ...

        def transcribe(self, chemin, **k):
            return iter(entendu.get(chemin.rsplit("/", 1)[-1], [])), None
    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=Modele))
    return entendu


def test_la_parole_des_plans_est_sous_titree_a_son_instant(whisper):
    whisper["voix.wav"] = [_seg(0, 1, "He flies.")]
    whisper["p2.mp4"] = [_seg(0.5, 2, "Not too low.")]
    st, ecartes = montage.sous_titres_du_montage([("/v/voix.wav", 0.6)], [("/p/p1.mp4", 0, 7.0), ("/p/p2.mp4", 7.0, 4.0)], "en")
    assert [(s["texte"], round(s["debut"], 1)) for s in st] == [("He flies.", 0.6), ("Not too low.", 7.5)]
    assert ecartes == []


def test_le_vent_et_les_cris_ne_deviennent_pas_des_phrases(whisper):
    # Mesuré sur les plans d'Icare : « What happened to you? » lu dans du vent, à -1,18.
    whisper["p3.mp4"] = [_seg(6, 7, "What happened to you?", sur=-1.18)]
    st, ecartes = montage.sous_titres_du_montage([], [("/p/p3.mp4", 0, 7.0)], "en")
    assert st == [] and ecartes == ["p3.mp4 « What happened to you? »"], "écarté, mais dit"


def test_un_plan_rendu_sur_la_voix_off_ne_la_sous_titre_pas_deux_fois(whisper):
    whisper["voix.wav"] = [_seg(1, 2, "The sky was wide.")]
    whisper["p1.mp4"] = [_seg(1.1, 2.1, "the sky was wide")]
    st, _ = montage.sous_titres_du_montage([("/v/voix.wav", 0)], [("/p/p1.mp4", 0, 4.0)], "en")
    assert [s["texte"] for s in st] == ["The sky was wide."]


def test_les_sous_titres_se_font_sans_voix_off(generations, whisper):
    _clip(generations / "p1.mp4", 2)
    whisper["p1.mp4"] = [_seg(0.2, 1.5, "Not too low.")]
    r = routes.assembler_montage({"plans": [str(generations / "p1.mp4")], "sortie": "m.mp4", "sous_titres": True, "normaliser": False})
    assert r["success"] and r["sous_titres"], r
    assert "Not too low." in (generations / "m.srt").read_text()


# ── 18. Placer trois répliques demandait un ffmpeg à la main ──

def test_chaque_replique_s_entend_sous_son_plan_et_le_silence_reste_entre(generations):
    for n, d in (("p1", 2), ("p2", 3)):
        _clip(generations / f"{n}.mp4", d, son=False)
    _son(generations / "a.wav", 0.5)
    _son(generations / "b.wav", 0.5)
    r = routes.assembler_montage({"plans": [str(generations / "p1.mp4"), str(generations / "p2.mp4")], "sortie": "m.mp4", "normaliser": False,
                                  "repliques": [{"chemin": str(generations / "a.wav"), "plan": 1, "debut_s": 0.5},
                                                {"chemin": str(generations / "b.wav"), "plan": 2, "debut_s": 1}]})
    assert r["success"] and not r["avertissements"], r
    m = generations / "m.mp4"
    assert abs(duree_s(str(m)) - 5) < 0.2
    assert _niveau(m, 0.6, 0.3) > -30 and _niveau(m, 3.1, 0.3) > -30
    assert _niveau(m, 1.2, 1.6) < -60, "rien ne se dit entre les deux"


def test_repliques_qui_debordent_ou_se_chevauchent_sont_annoncees(tmp_path):
    _son(tmp_path / "a.wav", 2)
    a = str(tmp_path / "a.wav")
    m = montage.placer_repliques([(a, 0), (a, 1), (a, 3)], 4.0, str(tmp_path / "s.wav"))
    assert m.reussi and len(m.avertissements) == 2
    assert "avant la fin" in m.avertissements[0] and "coupée" in m.avertissements[1]
    assert "après la fin" in montage.placer_repliques([(a, 9)], 4.0, str(tmp_path / "s.wav")).erreur


def test_une_replique_sous_un_plan_absent_ou_hors_des_generations_est_refusee(generations):
    _clip(generations / "p1.mp4", 1)
    base = {"plans": [str(generations / "p1.mp4")], "sortie": "m.mp4"}
    assert "plan 3" in routes.assembler_montage({**base, "repliques": [{"chemin": "a.wav", "plan": 3}]})["error"]
    assert "introuvable" in routes.assembler_montage({**base, "repliques": [{"chemin": "/etc/hostname", "plan": 1}]})["error"]


# ── 17. Le montage sortait dans Studio-sans-projet ──

def test_le_montage_se_range_dans_le_projet_choisi(generations):
    _clip(generations / "p1.mp4", 1)
    base = {"plans": [str(generations / "p1.mp4")], "sortie": "Studio-sans-projet/montage/m.mp4", "normaliser": False}
    r = routes.assembler_montage({**base, "projet": "Essai-Icare"})
    assert r["success"] and (generations / "Projets/Essai-Icare/montage/m.mp4").is_file()
    assert routes.assembler_montage({**base, "projet": "../dehors"})["raison"] == "projet_invalide"


# ── 14. Caméra Blender de 5,17 s pour un plan de 7,29 s ──

def test_la_video_de_reference_couvre_tout_le_plan(monkeypatch):
    from backend.studio.gabarits import composer
    monkeypatch.setattr(reglages, "duree_media", lambda nom: 5.1667)
    lecteur = composer("h3_brouillon", "x", reference_video="previs.mp4", secondes=7.3)["ref_video_images"]["inputs"]
    assert lecteur["frame_load_cap"] == 90, "17n + 5 images : le nœud H3 ne jette rien de la fin du mouvement"
    assert int(5.1667 * lecteur["force_rate"]) >= 90, "assez d'images lues, sinon le nœud redescend à 73"
    libre = composer("h3_brouillon", "x", reference_video="previs.mp4", secondes=7.3, caler_reference_video=False)
    assert libre["ref_video_images"]["inputs"]["force_rate"] == 12


@pytest.mark.parametrize("duree,images", [(5.1667, 124), (0.0, 175), (2.0, 175), (30.0, 124)])
def test_rien_n_est_cale_quand_les_durees_vont_ou_sont_trop_loin(duree, images):
    assert reglages.calage_reference(duree, images) == {}


def test_l_ecart_de_duree_se_dit_avant_le_rendu(monkeypatch):
    monkeypatch.setattr(reglages, "duree_media", lambda nom: 5.1667 if nom else 0.0)
    p = {"reference_video": "previs.mp4", "secondes": 7.3}
    assert avis.donner("h3_brouillon", p)[0]["niveau"] == "info" and "71 %" in avis.donner("h3_brouillon", p)[0]["texte"]
    assert "seule la consigne" in avis.donner("h3_brouillon", {**p, "caler_reference_video": False})[0]["texte"]
    assert avis.donner("h3_brouillon", {**p, "secondes": 5.16}) == [] == avis.donner("h3_brouillon", {"secondes": 7.3})


# ── 19. Le correcteur de visages a tourné 11 min sans rien changer ──

def _vu(monkeypatch, *visages_, images=20, hauteur=1080):
    monkeypatch.setattr("backend.studio.continuation._chemin_de", lambda v: __file__ if v else None)
    appels = []

    def detecter(chemin, modifie, confiance, debut, nombre, pas):
        appels.append(pas)
        return {"hauteur": hauteur, "images": images, "visages": [[i, t] for i, t in enumerate(visages_)]}
    monkeypatch.setattr(visages, "_detecter", detecter)
    return appels


def test_sans_visage_la_soumission_est_refusee_avant_la_carte(monkeypatch):
    appels = _vu(monkeypatch)
    r = routes.nuit({"plans": [{"identifiant": "v", "gabarit": "h3_visages", "parametres": {"video": "p3.mp4", "photo": "x.png"}}]})
    assert r["raison"] == "sans_visage" and "aucun visage" in r["error"]
    assert appels == [visages.PAS_REPERAGE, 1], "« aucun visage » n'est affirmé qu'après avoir regardé chaque image"


def test_des_visages_tous_trop_grands_sont_annonces(monkeypatch):
    _vu(monkeypatch, 700, 720, hauteur=3840)
    assert visages.rien_a_corriger({"video": "p.mp4"}) == ""
    assert "640 px" in visages.rien_a_corriger({"video": "p.mp4", "tous_les_visages": False})


def test_un_detecteur_absent_n_empeche_rien(monkeypatch):
    monkeypatch.delenv("HERMES_COMFYUI_PYTHON", raising=False)
    visages._detecter.cache_clear()
    monkeypatch.setattr("backend.studio.continuation._chemin_de", lambda v: __file__)
    assert visages.reperer({"video": "p.mp4"}) is None and visages.rien_a_corriger({"video": "p.mp4"}) == ""


def test_dans_une_file_enchainee_l_agrandissement_recoit_la_video_d_origine(monkeypatch, tmp_path):
    _vu(monkeypatch)
    monkeypatch.setattr("backend.studio.file_de_nuit.deposer", lambda source, gabarit="": source)
    soumis = []
    plans = [Plan("b", "x", gabarit="h3_brouillon"), Plan("v", "", gabarit="h3_visages", depend_de="b"),
             Plan("g", "", gabarit="recavsr", depend_de="v")]
    derouler(plans, soumettre=lambda g, *a: soumis.append(g) or "id", composer=lambda gab, c, **p: {"gab": gab, **p},
             attendre=lambda i, *a: SimpleNamespace(acheve=True, fichiers=["/r/b.mp4"], duree_s=1, pic_vram_octets=0, erreur=""))
    assert [g["gab"] for g in soumis] == ["h3_brouillon", "recavsr"], "le correcteur n'a pas pris la carte"
    assert plans[1].etat is Etat.INDETERMINE and "pas rendu" in plans[1].raison and soumis[1]["video"] == "/r/b.mp4"


# ── Barre figée et plan échoué à refaire à la main, après le plantage de ComfyUI ──

def test_la_barre_ne_reste_pas_sur_un_rendu_mort():
    etat = {"prompt_id": "mort", "valeur": 6, "max": 6}
    progression.rejoindre(etat, None, None)
    assert etat["fini"] is True
    etat = {"prompt_id": "vivant", "fini": True, "valeur": 3}
    progression.rejoindre(etat, "vivant", {})
    assert "fini" not in etat and etat["valeur"] == 3, "seule la connexion avait lâché"


def test_un_rendu_coupe_par_l_arret_du_backend_est_dit_echoue(monkeypatch, tmp_path):
    journal = tmp_path / "rapport.json"
    journal.write_text(json.dumps({"debut": 1, "fin": 0.0, "plans": [{"identifiant": "a", "etat": "en_cours"}, {"identifiant": "b", "etat": "en_attente"}]}))
    monkeypatch.setattr(routes, "JOURNAL_NUIT", str(journal))
    monkeypatch.setattr(routes, "_nuit", None)
    file_comfy = {"en_cours": 0}
    monkeypatch.setattr(routes, "_comfy", lambda: SimpleNamespace(file=lambda: file_comfy))
    assert [p["etat"] for p in routes.rapport_nuit()["rapport"]["plans"]] == ["echoue", "abandonne"]
    file_comfy["en_cours"] = 1
    assert routes.rapport_nuit()["rapport"]["plans"][0]["etat"] == "en_cours", "un script lancé à côté rend encore"


def test_relancer_reprend_les_reglages_et_les_plans_qui_attendaient():
    plans = [{"identifiant": "p1", "etat": "echoue", "gabarit": "h3_brouillon", "consigne": "vol", "parametres": {"graine": 7, "prefixe": "Projets/I/brouillons/p1"}, "minutes": 60},
             {"identifiant": "p1_x4", "etat": "abandonne", "gabarit": "recavsr", "depend_de": "p1", "parametres": {"prefixe": "Projets/I/agrandis/p1_x4"}},
             {"identifiant": "p1_agrandi", "etat": "abandonne", "gabarit": "recavsr", "depend_de": "p1", "parametres": {"continuation_de": "p1"}},
             {"identifiant": "p2", "etat": "indetermine", "gabarit": "h3_brouillon", "parametres": {}}]
    a, b = relance.a_relancer("p1", plans, {})
    assert (a["identifiant"], a["consigne"], a["minutes"], a["parametres"]) == ("p1_r2", "vol", 60, {"graine": 7, "prefixe": "Projets/I/brouillons/p1_r2"})
    assert (b["identifiant"], b["depend_de"]) == ("p1_x4_r2", "p1_r2")
    with pytest.raises(ValueError):
        relance.a_relancer("p2", plans, {})


def test_relancer_un_morceau_de_visages_refait_la_correction_entiere():
    p = {"identifiant": "v_m2", "etat": "echoue", "gabarit": "h3_visages", "parametres": {
        "video": "x.mp4", "photo": "f.png", "debut_image": 83, "images_max": 107, "visages_de": "v", "visages_source": "/g/x.mp4",
        "visages_ancre": 107, "prefixe": "Projets/I/visages/v_16074117_m2"}}
    (b,) = relance.a_relancer("v_m2", [p], {})
    assert b["identifiant"] == "v_r2" and b["parametres"] == {"video": "/g/x.mp4", "photo": "f.png", "prefixe": "Projets/I/visages/v_r2"}


# ── Après une coupure, le modèle restait chargé dans ComfyUI sans bouton pour le décharger (Camille, 2026-12-16) ──

def _comfy_factice(monkeypatch, en_cours=0, revient=True):
    relances = []
    monkeypatch.setattr(routes, "_comfy", lambda: SimpleNamespace(
        file=lambda: {"en_cours": en_cours, "en_attente": 0}, relancer_et_attendre=lambda: relances.append(1) or revient))
    monkeypatch.setattr(routes, "_nuit", None)
    monkeypatch.setattr(routes, "_DERNIER_RENDU", {})
    mesures = iter([14 * 2**30, 2**30])
    monkeypatch.setattr("backend.runtime.resources.vram_physique.occupation_physique_octets", lambda: next(mesures))
    return relances


def test_redemarrer_comfyui_dit_ce_que_la_carte_a_rendu(monkeypatch):
    relances = _comfy_factice(monkeypatch)
    assert routes.redemarrer_comfyui({}) == {"success": True, "vram_avant": 14 * 2**30, "vram_apres": 2**30}
    assert relances == [1]


def test_un_rendu_n_est_coupe_qu_apres_confirmation(monkeypatch):
    relances = _comfy_factice(monkeypatch, en_cours=1)
    r = routes.redemarrer_comfyui({})
    assert r["raison"] == "rendu_en_cours" and "perdu" in r["error"] and relances == []
    assert routes.redemarrer_comfyui({"forcer": True})["success"] and relances == [1]


def test_dans_la_file_le_plan_qui_repart_est_nomme(monkeypatch):
    _comfy_factice(monkeypatch, en_cours=1)
    monkeypatch.setattr(routes, "_nuit", SimpleNamespace(is_alive=lambda: True))
    monkeypatch.setattr(routes, "_file", SimpleNamespace(plans=[Plan("p1", "x", etat=Etat.INDETERMINE), Plan("p2", "x", etat=Etat.EN_COURS)]))
    assert "« p2 » repartira de zéro" in routes.redemarrer_comfyui({})["error"]


def test_un_comfyui_qui_ne_revient_pas_n_est_pas_un_succes(monkeypatch):
    _comfy_factice(monkeypatch, revient=False)
    assert routes.redemarrer_comfyui({})["raison"] == "comfyui_muet"
