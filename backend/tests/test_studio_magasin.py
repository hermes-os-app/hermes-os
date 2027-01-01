"""Le catalogue du Studio ne laisse entrer que ce que ses étapes savent charger, et ne prend jamais un accord pour acquis."""
import hashlib
import json
import re
import struct
import time

import pytest

from backend.studio import magasin as m, reglages
from backend.studio.comfyui import chemins_de_l_hote


def _fichier(noms: list[str]) -> bytes:
    tete = json.dumps({n: {"dtype": "F16", "shape": [2, 2], "data_offsets": [0, 8]} for n in noms}).encode()
    return struct.pack("<Q", len(tete)) + tete + b"\0" * 8


H3_LORA = ["diffusion_model.blocks.25.mlp.fc1.lora_A.weight", "diffusion_model.blocks.25.mlp.fc1.lora_B.weight"]
KREA_LORA = ["diffusion_model.blocks.0.attn.wq.lora_A.weight", "diffusion_model.blocks.0.attn.wq.lora_B.weight"]


@pytest.mark.parametrize("noms, attendu", [
    (KREA_LORA, ("krea2", m.LORA)),
    (["blocks.0.attn.wq.weight", "blocks.0.attn.gate.weight"], ("krea2", m.MODELE)),
    (H3_LORA, ("h3", m.LORA)),  # MMH3-RealismSlider : refusée à tort, elle ne touche pas à l'attention
    (["diffusion_model.blocks.16.attn.out_proj.alpha", "diffusion_model.blocks.16.attn.out_proj.lora_down.weight"], ("h3", m.LORA)),
    (["blocks.0.attn.qkv_proj.weight", "audio_patch_proj.weight"], ("h3", m.MODELE)),
    (["blocks.0.attn.qkv_proj.weight", "video_patch_proj.weight"], ("h3_image", m.MODELE)),
    (["transformer_blocks.0.attn1.to_k.weight", "audio_embeddings_connector.weight"], ("ltx", m.MODELE)),
    (["diffusion_model.transformer_blocks.0.attn2.to_k.lora_A.weight"], ("ltx", m.LORA)),
    (["double_blocks.0.img_attn.qkv.weight"], (None, m.MODELE)),
])
def test_un_fichier_se_reconnait_a_ses_couches(noms, attendu):
    assert m.reconnaitre(noms) == attendu


def test_un_modele_entier_qui_porte_quelques_lora_reste_un_modele():
    """MiniMax-H3-INT4 était pris pour une LoRA : la présence d'une couche « lora » ne suffit pas."""
    noms = [f"blocks.{i}.attn.qkv_proj.weight" for i in range(8)] + ["blocks.0.attn.qkv_proj.lora_up", "audio_patch_proj.weight"]
    assert m.reconnaitre(noms) == ("h3", m.MODELE)


@pytest.mark.parametrize("noms, mot", [
    (["blocks.0.attn.qkv_proj.q_weight", "blocks.0.attn.qkv_proj.smooth_scale"], "SVDQuant"),
    (["transformer_blocks.0.attn.to_q.lora_A.weight"], "Diffusers"),
    (["context_embedder._weight_qdata"], "Diffusers"),
])
def test_un_format_que_comfyui_ne_lit_pas_est_refuse_avec_sa_raison(noms, mot):
    with pytest.raises(m.MagasinRefuse, match=mot):
        m.reconnaitre(noms)


def test_un_fichier_d_une_autre_famille_est_refuse_avant_de_descendre():
    with pytest.raises(m.MagasinRefuse, match="fait pour Krea 2, pas pour LTX 2.5"):
        m.verifier("x", "ltx", m.LORA, lambda *_: _fichier(KREA_LORA))
    with pytest.raises(m.MagasinRefuse, match="pas un modèle entier"):
        m.verifier("x", "krea2", m.MODELE, lambda *_: _fichier(KREA_LORA))
    # Une LoRA de H3 ne dit pas toujours si elle vise l'image ou la vidéo : la personne le sait.
    m.verifier("x", "h3_image", m.LORA, lambda *_: _fichier(H3_LORA))


def test_un_en_tete_coupe_est_relu_plus_loin():
    entier, lus = _fichier(KREA_LORA), []

    def lire(_url, octets):
        lus.append(octets)
        return entier[:20] if len(lus) == 1 else entier
    m.verifier("x", "krea2", m.LORA, lire)
    assert lus == [1 << 20, 1 << 25]


def test_les_versions_que_le_graphe_ne_conduit_pas_ne_sont_pas_proposees():
    def lire(_url, _p):
        return {"siblings": [{"rfilename": n, "size": 12 * m.GIO, "lfs": {"sha256": "a"}} for n in (
            "distilled/ltx-2.5-22b-distilled-Q4_K_M.gguf", "dev/ltx-2.5-22b-dev-Q4_K_M.gguf", "ltx-2.5-dev-distilled-merge.safetensors", "ltx-nvfp4.safetensors", "vae/v.safetensors", "1.safetensors")]}
    assert {f["nom"] for f in m.fichiers("ltx", m.MODELE, "hub", "a/b", lire)} == {"distilled/ltx-2.5-22b-distilled-Q4_K_M.gguf", "ltx-2.5-dev-distilled-merge.safetensors"}

    def h3(_url, _p):
        return {"siblings": [{"rfilename": n, "size": 12 * m.GIO} for n in ("h3-ref2va-Q4.gguf", "h3-fl2va-Q4.gguf", "minimax-h3-image-Q4.gguf")]}
    assert [f["nom"] for f in m.fichiers("h3", m.MODELE, "hub", "a/b", h3)] == ["h3-ref2va-Q4.gguf"]


def test_une_page_inventee_ne_part_pas_sur_le_reseau():
    def jamais(*_):
        raise AssertionError("aucune requête")
    for source, id_ in (("hub", "../../etc"), ("civitai", "12/../x")):
        with pytest.raises(m.MagasinRefuse):
            m.fichiers("krea2", m.LORA, source, id_, jamais)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    modeles, bas = tmp_path / "models", tmp_path / "bas"
    modeles.mkdir()
    bas.mkdir()
    corps = _fichier(KREA_LORA) + b"p" * 200_000
    page = {"nom": "encre.safetensors", "octets": len(corps), "sha256": hashlib.sha256(corps).hexdigest(), "url": "https://exemple.test/e", "version": ""}
    monkeypatch.setattr(m.emplacements, "modeles_comfy", lambda: str(modeles))
    monkeypatch.setattr(m, "_registre", lambda: tmp_path / "catalogue.json")
    monkeypatch.setattr(m, "fichiers", lambda *a, **k: [page])
    monkeypatch.setattr(m, "RESERVE_DISQUE", 0)
    monkeypatch.setenv("XDG_DOWNLOAD_DIR", str(bas))
    m._en_cours.clear()
    yield modeles, bas, corps, page
    m._en_cours.clear()


def _attendre():
    for _ in range(200):
        if all(s["etat"] != "cours" for s in m._en_cours.values()):
            return next(iter(m._en_cours.values()))
        time.sleep(0.02)
    raise AssertionError("la réception ne finit pas")


REL = "loras/catalogue/krea2/encre.safetensors"
DEMANDE = ("krea2", m.LORA, "civitai", "12", "encre.safetensors")


def test_rien_n_arrive_sans_l_accord_de_licence(studio):
    for geste in (m.recevoir, m.ranger):
        with pytest.raises(m.MagasinRefuse, match="licence de Krea 2"):
            geste(*DEMANDE, False)
    with pytest.raises(m.MagasinRefuse, match="licence de LTX 2.5"):
        m.completer("ltx", False)


def test_ranger_reprend_le_fichier_que_la_personne_a_telecharge(studio):
    modeles, bas, corps, _ = studio
    with pytest.raises(m.MagasinRefuse, match="télécharge-le depuis sa page"):
        m.ranger(*DEMANDE, True)
    (bas / "encre (1).safetensors").write_bytes(corps)
    m.ranger(*DEMANDE, True)
    assert _attendre()["etat"] == "fini"
    assert (modeles / REL).read_bytes() == corps and not list(bas.iterdir())
    assert m.recus()[REL]["famille"] == "krea2"


def test_ranger_refuse_un_fichier_change_et_ne_l_efface_pas(studio):
    modeles, bas, corps, _ = studio
    (bas / "encre.safetensors").write_bytes(corps[:-1] + b"X")
    m.ranger(*DEMANDE, True)
    fin = _attendre()
    assert fin["etat"] == "echec" and "pas celui que sa page annonce" in fin["erreur"]
    assert not (modeles / REL).exists() and (bas / "encre.safetensors").is_file() and m.recus() == {}


def test_ranger_refuse_un_telechargement_en_cours(studio):
    _, bas, corps, _ = studio
    (bas / "encre.safetensors").write_bytes(corps[:100_000])
    with pytest.raises(m.MagasinRefuse, match="pas terminé"):
        m.ranger(*DEMANDE, True)


def test_retirer_ne_touche_que_ce_que_le_catalogue_a_recu(studio):
    modeles, bas, corps, _ = studio
    autre = modeles / "loras" / "mienne.safetensors"
    autre.parent.mkdir()
    autre.write_bytes(b"a")
    for rel in ("loras/mienne.safetensors", "../../etc/passwd"):
        with pytest.raises(m.MagasinRefuse):
            m.retirer(rel)
    (bas / "encre.safetensors").write_bytes(corps)
    m.ranger(*DEMANDE, True)
    _attendre()
    m.retirer(REL)
    assert autre.is_file() and not (modeles / REL).exists() and m.recus() == {}


@pytest.mark.parametrize("workflow, famille", [("krea2_image", "krea2"), ("ltx_video", "ltx"), ("h3_brouillon", "h3"), ("h3_image_cle", "h3_image")])
def test_un_fichier_recu_se_propose_a_son_etape_et_a_elle_seule(workflow, famille):
    """Reçu puis introuvable dans la liste des modèles : l'étape trie sur le nom, et un nom de la communauté ne dit pas toujours sa famille."""
    regles = {r.nom: re.compile(r.motif, re.I) for r in reglages.REGLAGES[workflow] if r.nom in ("modele", "loras")}
    for cle in ("modele", "loras"):
        for f in m.FAMILLES:
            assert bool(regles[cle].search(f"catalogue/{f}/un-nom.safetensors")) is (f == famille), (cle, f)


def test_un_sous_dossier_s_ecrit_comme_comfyui_le_liste_sous_windows():
    g = {"1": {"class_type": "U", "inputs": {"unet_name": "catalogue/ltx/a.gguf", "text": "a/b", "model": ["2", 0]}}}
    assert chemins_de_l_hote(g, "\\")["1"]["inputs"] == {"unet_name": "catalogue\\ltx\\a.gguf", "text": "a/b", "model": ["2", 0]}
    assert chemins_de_l_hote(g, "/") is g


def test_le_contenu_pour_adultes_ne_sort_que_si_on_le_cherche():
    """2026-12-31 : une LoRA « NSFW » sortait dans les premières lignes du catalogue, sans aucune recherche."""
    depots = [{"id": "a/Krea-2-NSFW-V5"}, {"id": "b/film-look", "tags": ["not-for-all-audiences"]}, {"id": "c/sussex-landscape"}, {"id": "d/watercolor"}]
    noms = lambda texte: {x["nom"] for x in m.chercher("krea2", "lora", texte, lire=lambda *_: depots)}  # noqa: E731
    assert noms("") == {"sussex-landscape", "watercolor"} == noms("style")
    assert "Krea-2-NSFW-V5" in noms("nsfw")
