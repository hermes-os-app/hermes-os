"""Workflows ComfyUI du Studio (2026-11-13) : le fichier JSON est la source, le Studio ne fait que remplir.

Ces tests ne lancent pas ComfyUI. La conformité aux schémas réels des nœuds se vérifie hors suite,
avec `.scratch/studio-workflows/valide.py` sur un relevé fait sans GPU.

2026-12-11 : les dix-huit workflows dont les modèles ont quitté la machine (LTX, Z-Image, ACE-Step, anciens H3) sont
retirés du dépôt. Les tests qui décrivaient leur contenu sont partis avec eux ; ceux qui tiennent le contrat de
remplissage portent maintenant sur la chaîne de l'opérateur.
"""

from __future__ import annotations

import json
import os

import pytest

from backend.studio import workflows
from backend.studio.gabarits import GabaritInvalide, composer

#: Le strict nécessaire pour composer chaque workflow.
CHAINE = {
    "h3_image_cle": {}, "h3_brouillon": {}, "ltx_video": {"premiere_image": "i.png"}, "recavsr": {"video": "p.mp4"},
    "krea2_image": {}, "krea2_retouche": {"scene": "s.png"},
    "krea2_passe": {"image": "i.png"}, "h3_visages": {"video": "p.mp4", "photo": "visage.png"},
    "kandinsky_image": {"image": "i.png"}, "recavsr_image": {"image": "i.png"},
}


def _liens_resolus(graphe: dict) -> bool:
    return all(
        v[0] in graphe
        for n in graphe.values()
        for v in n["inputs"].values()
        if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)
    )


def test_chaque_workflow_livre_est_decrit_et_teste():
    """Un fichier ajouté sans fiche s'afficherait sous son nom technique, dans aucun nœud du canevas."""
    assert set(workflows.lister()) == set(CHAINE) == set(workflows.DESCRIPTIONS)


@pytest.mark.parametrize("nom", sorted(CHAINE))
def test_un_workflow_rempli_n_a_ni_lien_mort_ni_titre(nom):
    graphe = composer(nom, "un phare dans la brume", **CHAINE[nom])
    assert _liens_resolus(graphe)
    assert not any("_meta" in n for n in graphe.values())


def test_la_consigne_arrive_dans_le_prompt():
    graphe = composer("krea2_image", "un phare", graine=7)
    assert graphe["p_prompt"]["inputs"]["value"] == "un phare"
    assert graphe["passe"]["inputs"]["seed"] == graphe["passe2"]["inputs"]["seed"] == 7


def test_h3_ne_garde_que_les_images_fournies():
    graphe = composer("h3_brouillon", "x", references=["perso.png"])
    assert "ref1" in graphe and "ref2" not in graphe and "img_premiere" not in graphe
    assert graphe["guide"]["inputs"]["conditioning"] == ["cond", 0], "les ancrages sans image s'effacent"


def test_un_parametre_requis_absent_est_refuse():
    with pytest.raises(GabaritInvalide, match="scene"):
        composer("krea2_retouche", "x")


def test_un_parametre_inconnu_est_refuse_pas_ignore():
    with pytest.raises(GabaritInvalide, match="inconnu"):
        composer("krea2_image", "x", etapes=30)


def test_le_fichier_n_est_jamais_modifie_par_un_remplissage():
    avant = workflows.parametres("h3_brouillon")
    composer("h3_brouillon", "x", premiere_image="a.png", graine=3)
    assert workflows.parametres("h3_brouillon") == avant


def test_le_format_vertical_met_l_image_debout():
    d = {k: v["defaut"] for k, v in workflows.parametres("krea2_image").items()}
    assert d["largeur"] > d["hauteur"]
    graphe = composer("krea2_image", "x", format="9:16")
    assert (graphe["p_largeur"]["inputs"]["value"], graphe["p_hauteur"]["inputs"]["value"]) == (d["hauteur"], d["largeur"])


def test_un_format_inconnu_est_refuse():
    with pytest.raises(GabaritInvalide, match="format"):
        composer("krea2_image", "x", format="4:3")


def test_un_modele_absent_est_nomme_avant_le_rendu(tmp_path):
    """Les trois anciens gabarits chargeaient des modèles absents de cette machine :
    l'échec n'arrivait qu'à l'exécution dans ComfyUI."""
    (tmp_path / "vae").mkdir()
    (tmp_path / "vae" / "krea2RealVae_v10.safetensors").write_bytes(b"")
    absents = workflows.manquants(composer("krea2_image", "x"), str(tmp_path))
    assert "krea2RealVae_v10.safetensors" not in absents and absents


def test_un_modele_en_sous_dossier_n_est_pas_declare_absent(tmp_path):
    """Une LoRA rangée sous `loras/civitai/h3image/` est nommée par ComfyUI avec son sous-dossier : le Studio la
    disait absente et refusait le rendu (Sharp Details, 2026-12-07)."""
    (tmp_path / "loras" / "civitai" / "h3image").mkdir(parents=True)
    (tmp_path / "loras" / "civitai" / "h3image" / "sharp.safetensors").write_bytes(b"")
    graphe = {"l": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "civitai/h3image/sharp.safetensors"}}}
    assert workflows.manquants(graphe, str(tmp_path)) == []
    graphe["l"]["inputs"]["lora_name"] = "civitai/autre/sharp.safetensors"
    assert workflows.manquants(graphe, str(tmp_path)) == ["civitai/autre/sharp.safetensors"]


def test_le_catalogue_decrit_chaque_workflow(tmp_path):
    fiches = workflows.catalogue(str(tmp_path))
    assert all(f["titre"] and f["etape"] and f["parametres"] and f["pret"] is False for f in fiches.values())


def test_le_catalogue_dit_a_l_ecran_comment_dessiner_chaque_reglage():
    """Sans libellé ni genre, un réglage ne se règle qu'en connaissant le nom du nœud."""
    for nom, fiche in workflows.catalogue("").items():
        for cle, p in fiche["parametres"].items():
            if cle in ("prompt", "prefixe"):
                continue
            assert p.get("libelle") and p.get("genre") and p.get("groupe"), f"{nom}.{cle}"


def test_une_installation_inconnue_ne_declare_rien_manquant():
    assert workflows.manquants(composer("krea2_image", "x"), "") == []
    assert all(f["pret"] is None for f in workflows.catalogue("").values())


def test_chaque_etape_dit_ce_qu_elle_recoit_de_la_precedente():
    assert workflows.parametre_de_depart("h3_brouillon") == "premiere_image"
    assert workflows.enchainement("recavsr") == ("video", "video")
    assert workflows.enchainement("krea2_image") is None and workflows.parametre_de_depart("recavsr") is None


def test_la_file_enchaine_un_brouillon_sur_son_image_cle():
    from backend.studio.file_de_nuit import Etat, Plan, derouler

    plans = [Plan(identifiant="a", consigne="x", gabarit="h3_image_cle", parametres={}),
             Plan(identifiant="b", consigne="y", gabarit="h3_brouillon", parametres={}, depend_de="a")]

    class Rendu:
        acheve, fichiers, duree_s, pic_vram_octets, erreur = True, ["/r/a.png"], 1.0, 0, ""

    r = derouler(plans, soumettre=lambda g: "id", attendre=lambda i: Rendu(),
                 composer=composer, preparer_depart=lambda image, nom, **taille: f"{nom}.png")
    assert r.plans[1].etat is not Etat.ECHOUE, r.plans[1].raison
    assert r.plans[1].graphe["img_premiere"]["inputs"]["image"] == "depart_b.png"
    assert r.plans[1].graphe["ref1"]["inputs"]["image"] == "depart_b.png", "l'image clé est aussi <Picture 1>"


def _graphes():
    for chemin in sorted(workflows.DOSSIER.glob("*.api.json")):
        yield os.path.basename(chemin).removesuffix(".api.json"), json.loads(chemin.read_text(encoding="utf-8"))


def test_aucun_workflow_ne_decode_une_video_d_un_seul_bloc():
    """Défaut 3 du 2026-11-15 : un GPU Hang au décodage du tout premier rendu.

    `VAEDecode` décode l'image entière d'un coup ; la version tuilée borne le pic. Depuis le 2026-12-11 la règle porte
    sur les vidéos : les images clés d'Orphée et les planches Krea 2 sont toutes passées par le décodage d'un bloc.
    """
    for nom, graphe in _graphes():
        if workflows.DESCRIPTIONS[nom]["sortie"] == "video":
            assert "VAEDecode" not in {n["class_type"] for n in graphe.values()}, nom


@pytest.mark.parametrize("nom", ["h3_brouillon", "h3_image_cle"])
def test_h3_calcule_avec_l_attention_rdna2_en_bf16(nom):
    """H3 en fp16 sort des NaN (aucun fichier) ; l'attention `bmm` l'échantillonne en 276 s au lieu de 404 (2026-11-18)."""
    g = composer(nom, "un duel", **CHAINE[nom])
    nid, att = next((k, n) for k, n in g.items() if n["class_type"] == "RDNA2Attention")
    assert att["inputs"]["backend"] == "bmm"
    source = g[att["inputs"]["model"][0]]
    while source["class_type"] != "ModelComputeDtype":
        source = g[source["inputs"]["model"][0]]
    assert source["inputs"]["dtype"] == "bf16"
    assert any(v == [nid, 0] for n in g.values() for v in n["inputs"].values()), "l'attention RDNA2 n'est branchée à rien"


def test_recavsr_est_le_seul_agrandissement():
    """Décision de l'opérateur (2026-12-11) : une seule voie pour agrandir, réaliste ou dessiné."""
    assert [n for n, d in workflows.DESCRIPTIONS.items() if d["etape"] == "agrandir"] == ["recavsr"]


def test_un_gabarit_sans_consigne_passe_par_composer():
    """2026-11-19 : la file de nuit refusait l'agrandissement (« paramètre inconnu : prompt »)."""
    g = workflows.composer("recavsr", "", video="p07.mp4")
    assert any("p07.mp4" in str(n) for n in g.values())


def test_le_correcteur_de_visages_garde_le_reglage_valide():
    """Correcteur PixelAI Labs validé par l'opérateur le 2026-12-11 : 512, 4 pas, débruitage 0,5, 110 / 180 px."""
    g = workflows.composer("h3_visages", "", video="p.mp4", photo="visage.png")
    assert (g["crop"]["inputs"]["canvas_width"], g["crop"]["inputs"]["canvas_height"]) == (512, 512)
    assert (g["sig"]["inputs"]["steps"], g["sig"]["inputs"]["denoise"]) == (4, 0.5)
    assert g["attn"]["inputs"]["backend"] == "bmm" and g["vid"]["inputs"]["video"] == "p.mp4"
    g = workflows.composer("h3_visages", "", video="p.mp4", photo="v.png", cadre=768, pas=8, intensite=0.4,
                           tous_les_visages=False)
    assert g["crop"]["inputs"]["canvas_height"] == 768 and g["sig"]["inputs"]["steps"] == 8
    assert (g["fade"]["inputs"]["full_fix_below_px"], g["fade"]["inputs"]["no_fix_above_px"]) == (110, 180)
    assert g["colle"]["inputs"]["transform"] == ["fade", 0]


def test_le_visage_corrige_est_recolle_quelle_que_soit_sa_taille():
    """2026-12-12 : plan agrandi en 2176×3840, visage de ~525 px au-dessus du seuil ramené à 640 px. Le recadrage montrait
    le visage corrigé, le rendu complet l'original. Par défaut, le fondu par taille ne s'interpose plus."""
    g = workflows.composer("h3_visages", "", video="p.mp4", photo="visage.png")
    assert "fade" not in g and g["colle"]["inputs"]["transform"] == ["crop", 1]
    assert _liens_resolus(g)


def test_les_singularity_cuits_sont_proposes_les_bruts_masques():
    """2026-12-12 : verdict de l'opérateur, les deux Singularity cuits rejoignent le choix de modèle ; TriPRISM suit la même règle. Les bruts ne portent
    pas les LoRA cuites (Turbo Fusion…) que les réglages à 4 pas supposent : ils restent masqués."""
    import re
    from backend.studio.reglages import _VIDEO
    def montre(f): return bool(re.search(_VIDEO, f, re.I))
    # 2026-12-19 : modèles refaits sur Singularity V3 (anime) ; la règle ne change pas, les noms oui.
    for f in ("sing3_anime_combat_int8_cuit.safetensors",):
        assert montre(f), f
    for f in ("Minimax-h3_Singularity_ref2va_v3_pruned_int8.safetensors", "Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors",
              "Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors",
              "minimax_h3_image_int8_cuit_fid_det_hair.safetensors",
              "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_h3tiny17b_int8_convrot.safetensors"):
        assert not montre(f), f
