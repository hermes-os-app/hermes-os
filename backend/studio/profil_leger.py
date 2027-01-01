"""Le Studio sur une carte de 8 Go : la même chaîne, avec des modèles compressés.

Demandé le 2026-12-23 pour une RTX 3060 Ti (8 Go, 32 Go de RAM). La chaîne ne change pas (Krea 2, H3 Image, H3 vidéo,
ReCaVSR) : chaque étape a une version compressée publiée, chargée morceau par morceau par ComfyUI. Les graphes restent
donc ceux de `workflows/` ; ce module n'y change que les chargeurs, les tailles et ce qui est propre à RDNA2. Une seconde
série de fichiers aurait dérivé de la première à la première correction.

Ne sont pas repris : la correction des visages (SAM3 et H3 ensemble) et Kandinsky, jamais mesurés à 8 Go.
"""

from __future__ import annotations

import functools
import logging
import os
from dataclasses import dataclass
from typing import Any

_log = logging.getLogger(__name__)

COMPLET, LEGER = "complet", "leger"
#: Au-delà, les modèles de la chaîne complète tiennent avec le déchargement de ComfyUI (mesuré à 16 Go).
SEUIL = 11 * 1024**3

VIDEO = "Minimax-h3-Singularity-ref2va-v2-Pruned-Q4_K_M.gguf"
IMAGE_CLE = "MiniMax-H3-Image-Pruned-Q4_K_M.gguf"
KREA = "krea2_turbo-Q4_K_S.gguf"
ENCODEUR_H3 = "qwen3vl_32b_minimax_h3-Q4_K_M.gguf"
ENCODEUR_KREA = "qwen3vl_4b_int8_convrot.safetensors"
TURBO = "minimax_h3_ref2v_lightx2v_turbo_4step_v0.1_resized_avg_rank_20_bf16.safetensors"
AGRANDIR = "transformer_int8_convrot.safetensors"


@dataclass(frozen=True)
class Modele:
    fichier: str
    dossier: str
    depot: str
    chemin: str
    licence: tuple[str, str]
    octets: int
    sha256: str


#: MiniMax H3, vidéo comme image, n'est pas autorisé dans l'Union européenne sans accord écrit : l'installeur le demande à part.
H3 = ("MiniMax H3", "https://huggingface.co/MiniMaxAI/MiniMax-H3/raw/main/LICENSE")
LICENCE_KREA = ("Krea 2", "https://huggingface.co/krea/Krea-2-Turbo/blob/main/LICENSE.pdf")
APACHE = ("Apache-2.0", "https://huggingface.co/kopper/ReCaVSR/blob/main/LICENSE")

#: Tout ce que la chaîne légère charge, d'où cela vient, taille et empreinte relevées le 2026-12-23. Lu aussi par l'installeur.
MODELES: tuple[Modele, ...] = (
    Modele(KREA, "diffusion_models", "vantagewithai/Krea-2-Turbo-GGUF", KREA, LICENCE_KREA,
           7486289184, "313e322b6fadb44f331b2d0667b4f8f5b1a84e6d153779bdee179accf49d3315"),
    Modele(ENCODEUR_KREA, "text_encoders", "Comfy-Org/Krea-2", f"text_encoders/{ENCODEUR_KREA}", LICENCE_KREA,
           4858559240, "32de113cbf8282b02cbff0794b637b9d6676da09314a1db5a30bcea9bf4ee01c"),
    Modele("qwen_image_vae.safetensors", "vae", "Comfy-Org/Krea-2", "vae/qwen_image_vae.safetensors", LICENCE_KREA,
           253806246, "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f"),
    Modele("krea2_identity_edit_v2_r128.safetensors", "loras", "conradlocke/krea2-identity-edit", "krea2_identity_edit_v2_r128.safetensors", LICENCE_KREA,
           914188768, "2082515f1eb66532f5efb5343eb15048a29e3abe9f356e35e784cc60d00b45f7"),
    Modele(IMAGE_CLE, "diffusion_models", "Abiray/MiniMax-H3-Image-GGUF", IMAGE_CLE, H3,
           11573106304, "e545379320e533f9d60e2d831a9489d94889158e88cd681ea7940da47882015f"),
    Modele("minimax_h3_image_vae_fp16.safetensors", "vae", "Comfy-Org/MiniMax-H3-Image", "vae/minimax_h3_image_vae_fp16.safetensors", H3,
           1168505312, "d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af"),
    Modele(ENCODEUR_H3, "text_encoders", "Abiray/MiniMax-H3-GGUF", f"text_encoders/{ENCODEUR_H3}", H3,
           14576977960, "ccfaa8d786cafce211cb4cd3ab69b64a5240f124eb237d62c0178e58d3ba5121"),
    Modele(VIDEO, "diffusion_models", "Abiray/Minimax-h3-Singularity-V2-Pruned-GGUF", VIDEO, H3,
           11564180576, "3ea569aef98a077efd2491c5b44b505d171d91646db4f9c386188faedc8dcccd"),
    Modele(TURBO, "loras", "Kijai/MiniMax-H3_comfy", f"loras/{TURBO}", H3,
           306731560, "9ea3bd3a6aac22994153e294cf1ecab0a8766fc0f8d056ace645a01d1a6a4daf"),
    Modele("minimax_h3_video_vae_fp16.safetensors", "vae", "Abiray/MiniMax-H3-GGUF", "vae/minimax_h3_video_vae_fp16.safetensors", H3,
           5207808557, "88539d729fd7e9f9de765498428cd8e9152b8420317ec0e7542a362fffb7e0e1"),
    Modele("minimax_h3_audio_vae_fp32.safetensors", "vae", "Abiray/MiniMax-H3-GGUF", "vae/minimax_h3_audio_vae_fp32.safetensors", H3,
           605254869, "83043bf3afccf4cab4d7e114f6e04607e9687bef16930a2f6088d721a893d3c4"),
    Modele(AGRANDIR, "recavsr", "PedroMarinhoDev/ReCaVSR-ComfyUI", f"recavsr/{AGRANDIR}", APACHE,
           6266935048, "70f77ac653a29dcab8cb8d5f5300acf27d9a3a45e9baf273fa4526fa43f66c9d"),
    Modele("flashdecoder.safetensors", "recavsr", "kopper/ReCaVSR", "flashdecoder.safetensors", APACHE,
           228723776, "f4feb3e7b0b65f98e15bb709a1ba28dfaada7c06bf7fc0ce4cdbcb58803034e8"),
    Modele("prompt.safetensors", "recavsr", "kopper/ReCaVSR", "prompt.safetensors", APACHE,
           4194392, "325ee3b5ec7d8bd43bc7ab186be5272dec0877c04e7c01a46fd0893260c9c6a5"),
)

#: L'autre moteur de vidéo, pour qui n'a pas le droit d'employer H3 (l'opérateur, 2026-12-31). Sa licence couvre l'Union européenne ;
#: elle est gratuite sous 10 millions de dollars de revenus par an, demande d'annoncer une vidéo créée par IA et interdit d'en ôter
#: les marques d'origine. Tailles et empreintes relevées le 2026-12-31 ; le dépôt de l'éditeur demande un compte, ceux-ci non.
LTX = ("LTX 2.x Community", "https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x")
MODELES_LTX: tuple[Modele, ...] = (
    Modele("ltx-2.5-22b-distilled-Q4_K_M.gguf", "diffusion_models", "unsloth/LTX-2.5-GGUF", "distilled/ltx-2.5-22b-distilled-Q4_K_M.gguf", LTX,
           13584703872, "ba40d53770314e69e88361661e55c6cc3b12a363646ba2ea53c8bcd459b66747"),
    Modele("gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", "text_encoders", "comfyicu/LTX-2.5",
           "text_encoders/gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors", LTX,
           15372971786, "09a89e084de1a149c3de60cfe9dfd3e5161967eb09eea39e806fcdeffdd568de"),
    Modele("ltx-2.5-video-vae-bf16.safetensors", "vae", "comfyicu/LTX-2.5", "vae/ltx-2.5-video-vae-bf16.safetensors", LTX,
           1472223346, "847e14ca7f3355debca0cea4eaa24ac0fbcdf0061da054ac89ca638a869ddba3"),
    Modele("ltx-2.5-audio-vae-bf16.safetensors", "vae", "unsloth/LTX-2.5-GGUF", "vae/ltx-2.5-audio-vae-bf16.safetensors", LTX,
           364866540, "c52733d37f6a7fb7949c3dc0fb468c6cb2169e4d836983a73babb9f0d54837a5"),
)

#: Les workflows qui restent proposés.
WORKFLOWS = ("h3_brouillon", "ltx_video", "h3_image_cle", "krea2_image", "krea2_passe", "krea2_retouche", "recavsr", "recavsr_image")

TAILLES: dict[str, tuple[tuple[str, int, int], ...]] = {
    "ltx_video": (("Vertical", 480, 832), ("Horizontal", 832, 480), ("Vertical fin", 544, 960), ("Horizontal fin", 960, 544)),
    "h3_image_cle": (("Vertical 2 Mpx", 1088, 1920), ("Horizontal 2 Mpx", 1920, 1088), ("Vertical 1 Mpx (rapide)", 768, 1344),
                     ("Horizontal 1 Mpx (rapide)", 1344, 768)),
    "h3_brouillon": (("Vertical", 480, 864), ("Horizontal", 864, 480), ("Vertical fin", 544, 960), ("Horizontal fin", 960, 544)),
    "krea2_image": (("Horizontal 1 Mpx", 1344, 768), ("Vertical 1 Mpx", 768, 1344), ("Horizontal 2 Mpx", 1920, 1088),
                    ("Vertical 2 Mpx", 1088, 1920)),
    "krea2_retouche": (("Vertical", 768, 1344), ("Horizontal", 1344, 768)),
}


@functools.lru_cache(maxsize=1)
def _detecte() -> str:
    from backend.runtime.resources import materiel

    carte = materiel.detecter().carte_de_service
    return LEGER if carte and carte.vram_totale and carte.vram_totale < SEUIL else COMPLET


def actif() -> bool:
    """`HERMES_STUDIO_PROFIL` tranche (`complet`, `leger`) ; sans lui, la mémoire de la carte."""
    voulu = os.environ.get("HERMES_STUDIO_PROFIL", "").strip().lower()
    if voulu in (COMPLET, LEGER):
        return voulu == LEGER
    try:
        return _detecte() == LEGER
    except Exception:  # une détection en panne ne doit pas fermer le Studio
        _log.warning("carte illisible : le Studio garde ses modèles complets", exc_info=True)
        return False


def _sauter(graphe: dict[str, Any], nid: str) -> None:
    """Retire un nœud posé sur le chemin du modèle ; ses suivants lisent celui d'avant."""
    noeud = graphe.pop(nid, None)
    if noeud is None:
        return
    avant = noeud["inputs"]["model"]
    for autre in graphe.values():
        for k, v in autre["inputs"].items():
            if isinstance(v, list) and v and v[0] == nid:
                autre["inputs"][k] = list(avant)


def adapter(nom: str, graphe: dict[str, Any]) -> dict[str, Any]:
    """Le graphe du workflow `nom`, prêt pour 8 Go. Modifie et rend `graphe`."""
    def poser(nid: str, classe: str, **entrees: Any) -> None:
        graphe[nid] = {**graphe[nid], "class_type": classe, "inputs": entrees}

    if nom in ("h3_brouillon", "h3_image_cle"):
        poser("unet", "UnetLoaderGGUF", unet_name=VIDEO if nom == "h3_brouillon" else IMAGE_CLE)
        graphe["clip"]["inputs"]["clip_name"] = ENCODEUR_H3
        _sauter(graphe, "dtype")
    if nom == "h3_brouillon":
        # Le modèle de l'opérateur porte Turbo cuit ; celui-ci est nu. `attn` reste le nœud après lequel les LoRA
        # choisies à l'écran s'insèrent.
        poser("attn", "LoraLoaderModelOnly", model=graphe["attn"]["inputs"]["model"], lora_name=TURBO, strength_model=1.0)
        graphe["cond"]["inputs"].update(width=480, height=864)
        graphe["decode"]["inputs"].update(tile_size=256, overlap=64, temporal_size=32, temporal_overlap=8)
    elif nom == "ltx_video":
        graphe["vide"]["inputs"].update(width=480, height=832)
    elif nom == "h3_image_cle":
        _sauter(graphe, "attn")
        graphe["cond"]["inputs"].update(width=1088, height=1920)
    elif nom.startswith("krea2_"):
        poser("unet", "UnetLoaderGGUF", unet_name=KREA)
        _sauter(graphe, "attn")
        # Son dépôt d'origine a disparu de GitHub (relevé le 2026-12-23) : rien d'où l'installer.
        _sauter(graphe, "enhancer")
        graphe["clip"]["inputs"]["clip_name"] = ENCODEUR_KREA
        graphe["vae"]["inputs"]["vae_name"] = "qwen_image_vae.safetensors"
        if nom == "krea2_image":
            graphe["p_largeur"]["inputs"]["value"], graphe["p_hauteur"]["inputs"]["value"] = 1344, 768
        elif nom == "krea2_retouche":
            graphe["vide"]["inputs"].update(width=768, height=1344)
    elif nom in ("recavsr", "recavsr_image"):
        graphe["modele"]["inputs"]["transformer"] = AGRANDIR
        # `wan2.2_vae` n'est pas dans les fichiers de ce profil : « Agrandir la vidéo » restait absent. Il est facultatif pour ce
        # nœud, comme le montre l'agrandissement d'une image, qui s'en passe.
        if graphe.pop("vae", None) is not None:
            graphe["agrandir"]["inputs"].pop("vae", None)
        for noeud in graphe.values():
            if noeud["class_type"] == "ReCaVSRUpscale":
                # ×2 : ~2,6 Mo d'activations par carré de 32 px, soit 5 Go en 1088×1920 et 18 Go en 2176×3840.
                noeud["inputs"].update(scale=2.0, kv_offload=True)
    return graphe
