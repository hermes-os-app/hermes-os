"""L'encodage à part de LTX (2026-11-18).

Le 2026-11-18, LTX et son encodeur Gemma projetaient 22 Go de poids dans 31 Go de RAM : le même graphe témoin est
passé de 245 à 1 076 s d'échantillonnage, et c'est dans cet état que les purges mémoire figeaient ComfyUI. Encodé à
part, puis ComfyUI relancé, il échantillonne en 187 s. Ces tests tiennent le découpage et l'ordre des opérations.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from backend.studio import etapes, workflows


def _ltx(passes=1):
    """Un graphe audio-vidéo à encodeur séparé, réduit à ses nœuds utiles. Les workflows LTX ont quitté le dépôt le
    2026-12-11 (modèles supprimés le 2026-12-05), mais un graphe de cette forme soumis par l'agent se découpe toujours."""
    g = {
        "clip": ("CLIPLoaderGGUF", {}),
        "pos": ("CLIPTextEncode", {"clip": ["clip", 0], "text": "un combat"}),
        "neg": ("CLIPTextEncode", {"clip": ["clip", 0], "text": ""}),
        "cond": ("LTXVConditioning", {"positive": ["pos", 0], "negative": ["neg", 0]}),
        "unet": ("UnetLoaderGGUF", {}),
        "vae": ("VAELoader", {}),
        "img_depart": ("LoadImage", {"image": "depart.png"}),
        "vide": ("EmptyLTXVLatentVideo", {}),
        "ancre": ("LTXVImgToVideoInplace", {"vae": ["vae", 0], "image": ["img_depart", 0], "latent": ["vide", 0]}),
        "guide": ("CFGGuider", {"model": ["unet", 0], "positive": ["cond", 0], "negative": ["cond", 1]}),
        "passe1": ("SamplerCustomAdvanced", {"guider": ["guide", 0], "latent_image": ["ancre", 0]}),
        "sep_p1": ("LTXVSeparateAVLatent", {"av_latent": ["passe1", 0]}),
    }
    if passes == 2:
        g["passe2"] = ("SamplerCustomAdvanced", {"guider": ["guide", 0], "latent_image": ["sep_p1", 0]})
        g["sep_p2"] = ("LTXVSeparateAVLatent", {"av_latent": ["passe2", 0]})
    fin = f"sep_p{passes}"
    g |= {
        "decode": ("VAEDecodeTiled", {"samples": [fin, 0], "vae": ["vae", 0]}),
        "decode_audio": ("LTXVAudioVAEDecode", {"samples": [fin, 1]}),
        "video": ("CreateVideo", {"images": ["decode", 0], "audio": ["decode_audio", 0]}),
        "sortie": ("SaveVideo", {"video": ["video", 0]}),
    }
    return {k: {"class_type": c, "inputs": i} for k, (c, i) in g.items()}


def test_l_etape_a_n_encode_que_la_consigne():
    a, _, prefixes = etapes.separer(_ltx(), "cond", jeton="j")
    classes = {n["class_type"] for n in a.values()}
    assert "CLIPLoaderGGUF" in classes and "SaveConditioning" in classes
    assert not classes & {"UnetLoaderGGUF", "SamplerCustomAdvanced", "VAELoader"}, "l'étape A ne doit pas charger LTX"
    assert prefixes == [".travail/conditionnement/j_0", ".travail/conditionnement/j_1"]


def test_l_etape_b_n_a_plus_d_encodeur_et_relit_le_conditionnement():
    _, b, _ = etapes.separer(_ltx(), "cond", jeton="j")
    classes = [n["class_type"] for n in b.values()]
    assert "CLIPLoaderGGUF" not in classes and "CLIPTextEncode" not in classes
    assert classes.count("ConditioningLoader") == 2
    assert b["guide"]["inputs"]["positive"] == ["charge_cond_0", 0]
    assert b["guide"]["inputs"]["negative"] == ["charge_cond_1", 0]
    # Le reste du rendu est intact : l'image de départ, l'échantillonnage, la sortie.
    assert {"img_depart", "passe1", "sortie"} <= set(b)
    liens = [v[0] for n in b.values() for v in n["inputs"].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)]
    assert all(cible in b for cible in liens), "aucun lien ne pointe vers un nœud retiré"


def test_un_graphe_sans_encodeur_a_part_est_rendu_d_un_bloc():
    graphe = workflows.composer("krea2_image", "un phare")
    assert etapes.noeud_d_encodage(graphe) is None
    c = SimpleNamespace(soumis=[], soumettre=lambda g: c.soumis.append(g) or "p1")
    assert etapes.soumettre_en_etapes(c, graphe, embeddings="/x", entree="/y") == "p1"
    assert c.soumis == [graphe]


class _Comfy:
    def __init__(self, sortie, relance=True):
        self.sortie, self.relance, self.ordre, self.graphes = sortie, relance, [], {}

    def dossier_sortie(self):
        return self.sortie

    def _ecrire(self, g, classe, extension):
        for n in g.values():
            if n["class_type"] == classe:
                chemin = os.path.join(self.sortie, n["inputs"]["filename_prefix"] + "_00001_" + extension)
                os.makedirs(os.path.dirname(chemin), exist_ok=True)
                open(chemin, "wb").close()

    def soumettre(self, g):
        classes = {n["class_type"] for n in g.values()}
        etape = ("encodage" if classes & {"SaveConditioning", "HermesSauverConditionnement"} else
                 "rendu" if classes & {"SaveLatent", "HermesSauverLatent"} else "decodage")
        for classe, extension in (("SaveConditioning", ".safetensors"), ("HermesSauverConditionnement", ".safetensors"),
                                  ("SaveLatent", ".latent"), ("HermesSauverLatent", ".latent")):
            self._ecrire(g, classe, extension)
        self.ordre.append(etape)
        self.graphes[etape] = g
        return etape

    def liberer(self):
        self.ordre.append("relance")
        return self.relance


_FINI = SimpleNamespace(acheve=True, erreur="")


def _derouler(c, tmp_path, attendre=lambda i: _FINI):
    return etapes.soumettre_en_etapes(c, _ltx(), embeddings=str(tmp_path / "emb"), entree=str(tmp_path / "entree"),
                                      attendre_etape=attendre)


def test_encodeur_et_rendu_quittent_la_memoire_avant_l_etape_suivante(tmp_path):
    c = _Comfy(str(tmp_path / "sortie"))
    assert _derouler(c, tmp_path) == "decodage"
    assert c.ordre == ["encodage", "relance", "rendu", "relance", "decodage"]
    assert len(os.listdir(tmp_path / "emb")) == 2 and len(os.listdir(tmp_path / "entree")) == 2


def test_le_rendu_s_arrete_aux_latents_et_le_decodage_n_echantillonne_pas(tmp_path):
    c = _Comfy(str(tmp_path / "sortie"))
    _derouler(c, tmp_path)
    rendu = {n["class_type"] for n in c.graphes["rendu"].values()}
    decodage = {n["class_type"] for n in c.graphes["decodage"].values()}
    assert "SamplerCustomAdvanced" in rendu and not rendu & {"VAEDecodeTiled", "SaveVideo"}
    assert {"VAEDecodeTiled", "LTXVAudioVAEDecode", "SaveVideo", "LoadLatent"} <= decodage
    assert not decodage & {"SamplerCustomAdvanced", "UnetLoaderGGUF", "CLIPLoaderGGUF"}
    noms = sorted(n["inputs"]["latent"] for n in c.graphes["decodage"].values() if n["class_type"] == "LoadLatent")
    assert noms == sorted(os.listdir(tmp_path / "entree"))
    for g in c.graphes.values():
        liens = [v[0] for n in g.values() for v in n["inputs"].values()
                 if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)]
        assert all(cible in g for cible in liens)


def test_les_deux_passes_decodent_apres_la_seconde(tmp_path):
    assert etapes.noeud_de_decodage(_ltx(passes=2)) == "sep_p2"


def test_sans_relance_le_rendu_ne_part_pas(tmp_path):
    c = _Comfy(str(tmp_path / "sortie"), relance=False)
    with pytest.raises(etapes.EtapeEchouee, match="relancé"):
        _derouler(c, tmp_path)
    assert c.ordre == ["encodage", "relance"]


def test_un_encodage_en_echec_arrete_le_plan(tmp_path):
    c = _Comfy(str(tmp_path / "sortie"))
    with pytest.raises(etapes.EtapeEchouee, match="encodage"):
        _derouler(c, tmp_path, attendre=lambda i: SimpleNamespace(acheve=False, erreur="OOM"))
    assert c.ordre == ["encodage"]


def _h3(**valeurs):
    return workflows.composer("h3_brouillon", "un duel", **{"premiere_image": "cle.png", "references": ["perso.png"], **valeurs})


def test_h3_encode_ses_references_a_part_et_recree_son_latent_vide():
    """Le conditionnement de H3 porte ses images en dictionnaires : SaveConditioning les refusait."""
    g = _h3()
    assert etapes.noeud_d_encodage(g) == "cond"
    a, b, prefixes = etapes.separer(g, "cond", jeton="j")
    assert {n["class_type"] for n in a.values()} >= {"CLIPLoaderGGUF", "MiniMaxH3ReferenceToVideo", "HermesSauverConditionnement"}
    assert not {n["class_type"] for n in a.values()} & {"OTUNetLoaderW8A8", "SamplerCustomAdvanced"}
    classes = {n["class_type"] for n in b.values()}
    assert not classes & {"CLIPLoaderGGUF", "MiniMaxH3ReferenceToVideo"}
    assert b["guide_debut"]["inputs"]["positive"] == ["charge_cond_0", 0]
    assert b["passe"]["inputs"]["latent_image"] == ["latent_vide", 0]
    assert b["latent_vide"]["inputs"]["width"] == g["cond"]["inputs"]["width"]
    assert "vae" in b, "le VAE sert encore au décodage"
    assert prefixes == [".travail/conditionnement/j_0"]


def test_h3_decode_a_part_depuis_son_latent_imbrique(tmp_path):
    """Le 2026-11-18, un décodage H3 a planté après 18 min d'échantillonnage : le latent doit être sauvé avant."""
    c = _Comfy(str(tmp_path / "sortie"))
    assert etapes.soumettre_en_etapes(c, _h3(), embeddings=str(tmp_path / "emb"), entree=str(tmp_path / "entree"),
                                      attendre_etape=lambda i: _FINI) == "decodage"
    assert c.ordre == ["encodage", "relance", "rendu", "relance", "decodage"]
    rendu = {n["class_type"] for n in c.graphes["rendu"].values()}
    decodage = {n["class_type"] for n in c.graphes["decodage"].values()}
    assert "HermesSauverLatent" in rendu and not rendu & {"VAEDecodeTiled", "VHS_VideoCombine"}
    assert {"HermesLireLatent", "VAEDecodeTiled", "VAEDecodeAudio", "VHS_VideoCombine"} <= decodage
    assert not decodage & {"SamplerCustomAdvanced", "OTUNetLoaderW8A8", "CLIPLoaderGGUF"}
    assert os.listdir(tmp_path / "entree") == [n["inputs"]["latent"] for n in c.graphes["decodage"].values()
                                               if n["class_type"] == "HermesLireLatent"]


def test_l_image_cle_garde_le_latent_de_son_conditionnement():
    """H3 Image n'a pas de nœud « latent vide » : recréé à la main, il n'aurait pas la forme attendue."""
    g = workflows.composer("h3_image_cle", "un portrait", references=["perso.png"])
    a, b, prefixes = etapes.separer(g, "cond", jeton="0123456789ab")
    assert a["sauve_lat_img"]["inputs"]["samples"] == ["cond", 1]
    assert b["ech"]["inputs"]["latent_image"] == ["charge_lat_img", 0]
    assert b["charge_lat_img"]["inputs"]["latent"] == "0123456789ab_img.latent"
    assert prefixes == [".travail/conditionnement/0123456789ab_0", ".travail/latents/0123456789ab_img"]
    assert not {n["class_type"] for n in b.values()} & {"CLIPLoaderGGUF", "MiniMaxH3ImageConditioning"}


def test_un_graphe_retrouve_un_brouillon_dont_les_copies_ont_ete_purgees(tmp_path):
    """Les copies d'étape partent au bout de six heures : reprendre le latent de la veille doit rester possible."""
    jeton = "0123456789ab"
    sortie, emb, entree = tmp_path / "sortie", tmp_path / "emb", tmp_path / "entree"
    (sortie / ".travail" / "latents").mkdir(parents=True)
    (sortie / ".travail" / "conditionnement").mkdir(parents=True)
    g = {"lat": {"class_type": "HermesLireLatent", "inputs": {"latent": f"{jeton}_av.latent"}},
         "cond": {"class_type": "HermesLireConditionnement", "inputs": {"conditioning_name": f"{jeton}_0.safetensors"}}}
    with pytest.raises(etapes.EtapeEchouee):
        etapes._remettre_en_place(g, str(sortie), str(emb), str(entree))
    (sortie / ".travail" / "latents" / f"{jeton}_av_00001_.latent").write_bytes(b"l")
    (sortie / ".travail" / "conditionnement" / f"{jeton}_0_00001_.safetensors").write_bytes(b"c")
    etapes._remettre_en_place(g, str(sortie), str(emb), str(entree))
    assert (entree / f"{jeton}_av.latent").read_bytes() == b"l"
    assert (emb / f"{jeton}_0.safetensors").read_bytes() == b"c"


def test_le_jeton_d_un_rendu_en_etapes_se_retrouve(tmp_path):
    c = _Comfy(str(tmp_path / "sortie"))
    i = etapes.soumettre_en_etapes(c, _h3(), embeddings=str(tmp_path / "emb"), entree=str(tmp_path / "entree"),
                                   attendre_etape=lambda i: _FINI)
    assert os.path.isfile(tmp_path / "entree" / f"{etapes.jeton_de(i)}_av.latent")
    assert etapes.jeton_de("inconnu") == ""


def test_un_echantillonneur_dont_la_seconde_sortie_sert_n_est_pas_coupe():
    g = _h3()
    g["apercu"] = {"class_type": "PreviewAny", "inputs": {"source": ["passe", 1]}}
    assert etapes.noeud_de_decodage(g) is None


def test_les_copies_d_etape_perimees_sont_retirees_les_autres_gardees(tmp_path):
    emb = tmp_path / "emb"; emb.mkdir()
    for nom in ("0123456789ab_0.safetensors", "0123456789ab_video.latent", "mon_embedding.safetensors"):
        (emb / nom).write_bytes(b"")
        os.utime(emb / nom, (0, 0))
    (emb / "ba9876543210_1.safetensors").write_bytes(b"")  # récente : peut-être en cours d'usage
    (emb / "0123456789ab_av.latent").write_bytes(b"")
    os.utime(emb / "0123456789ab_av.latent", (0, 0))
    etapes._copies_perimees(str(emb))
    assert sorted(os.listdir(emb)) == ["ba9876543210_1.safetensors", "mon_embedding.safetensors"]


def test_le_decodage_relit_le_masque_au_lieu_de_refaire_sam3():
    """2026-12-11 : le correcteur de visages recolle avec le masque de SAM3 et le recadrage du suivi. Le décodage les
    recalculait (1 min 45 de SAM3 sur 175 images) ; ils passent maintenant par un fichier. Ce qui se charge (VAE, vidéo)
    est relu, pas écrit."""
    from backend.studio import workflows

    g = workflows.composer("h3_visages", "", video="p.mp4", photo="v.png")
    _, b, _ = etapes.separer(g, etapes.noeud_d_encodage(g), "jet")
    assert "latent_vide" not in b, "le plan encodé sert de latent : pas de latent vide"
    rendu, decodage, prefixes = etapes.separer_decodage(b, etapes.noeud_de_decodage(b), "jet")
    classes = {n["class_type"] for n in decodage.values()}
    assert not classes & {"SAM3_VideoTrack", "H3FaceTrackCrop", "CheckpointLoaderSimple"}
    assert {"VHS_LoadVideo", "VAELoader", "HermesLireObjet"} <= classes
    assert sorted(p for p in prefixes if "_obj_" in p) == [".travail/latents/jet_obj_crop_1", ".travail/latents/jet_obj_masque_0"]
    assert {n["inputs"]["valeur"][0] for n in rendu.values() if n["class_type"] == "HermesSauverObjet"} == {"crop", "masque"}
