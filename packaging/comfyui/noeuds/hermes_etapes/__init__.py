"""Sauver et relire un conditionnement ou un latent entier, images clés et tenseurs imbriqués compris (Hermes OS, 2026-11-18).

`SaveConditioning` de ComfyUI ne sait sauver que des tenseurs et des listes de tenseurs. Le conditionnement de
MiniMax H3 porte ses images clés (`minimax_keyframes`) et ses références (`minimax_refs`) en listes de
dictionnaires : il le refuse. Or c'est lui qu'il faut sauver pour rendre H3 en étapes, l'encodeur Qwen3-VL
(10,4 Go) hors de la mémoire pendant l'échantillonnage (voir `backend/studio/etapes.py`).

De même, `SaveLatent` ne sait pas écrire le latent audio-vidéo de H3, un `NestedTensor` (vidéo, son). Le
2026-11-18, un plan H3 a planté au décodage (faute d'accès mémoire du GPU) après 18 min d'échantillonnage, perdues
faute d'avoir pu sauver ce latent.

Ces nœuds écrivent la structure en JSON dans les métadonnées et chaque tenseur à part, puis la reconstruisent à
l'identique. Le conditionnement se lit depuis `models/embeddings`, comme `ConditioningLoader` ; le latent depuis
le dossier d'entrée, comme `LoadLatent`.
"""
from __future__ import annotations

import json
import os

import safetensors
import safetensors.torch
import torch

import folder_paths
from comfy.nested_tensor import NestedTensor

_TENSEUR = "__tenseur__"


def _aplatir(valeur, cle, tenseurs):
    """La structure en JSON, chaque tenseur remplacé par le nom sous lequel il est rangé."""
    if isinstance(valeur, NestedTensor):
        return {"__imbrique__": [_aplatir(t, f"{cle}.{i}", tenseurs) for i, t in enumerate(valeur.tensors)]}
    if isinstance(valeur, torch.Tensor):
        if getattr(valeur, "is_nested", False):
            raise ValueError(f"tenseur imbriqué en {cle} : non sauvable")
        tenseurs[cle] = valeur.detach().to("cpu", copy=True).contiguous()
        return {_TENSEUR: cle}
    if isinstance(valeur, dict):
        return {"__dict__": {str(k): _aplatir(v, f"{cle}.{k}", tenseurs) for k, v in valeur.items()}}
    if isinstance(valeur, (list, tuple)):
        return {"__liste__": [_aplatir(v, f"{cle}.{i}", tenseurs) for i, v in enumerate(valeur)]}
    if valeur is None or isinstance(valeur, (bool, int, float, str)):
        return valeur
    raise ValueError(f"{cle} ({type(valeur).__name__}) : non sauvable")


def _relever(valeur, tenseurs):
    if isinstance(valeur, dict):
        if _TENSEUR in valeur:
            return tenseurs[valeur[_TENSEUR]]
        if "__dict__" in valeur:
            return {k: _relever(v, tenseurs) for k, v in valeur["__dict__"].items()}
        if "__liste__" in valeur:
            return [_relever(v, tenseurs) for v in valeur["__liste__"]]
        if "__imbrique__" in valeur:
            return NestedTensor([_relever(v, tenseurs) for v in valeur["__imbrique__"]])
    return valeur


def ecrire(valeur, chemin):
    tenseurs = {}
    structure = _aplatir(valeur, "v", tenseurs)
    safetensors.torch.save_file(tenseurs, chemin, metadata={"hermes_structure": json.dumps(structure)})


def lire(chemin):
    # Lu en safetensors quelle que soit l'extension : `load_torch_file` passerait un `.latent` à `torch.load`.
    with safetensors.safe_open(chemin, framework="pt", device="cpu") as f:
        meta = f.metadata() or {}
        tenseurs = {k: f.get_tensor(k) for k in f.keys()}
    return _relever(json.loads(meta["hermes_structure"]), tenseurs)


def _chemin_de_sortie(prefixe, extension):
    dossier, nom, compteur, _, _ = folder_paths.get_save_image_path(prefixe, folder_paths.get_output_directory())
    return os.path.join(dossier, f"{nom}_{compteur:05}_{extension}")


class HermesSauverConditionnement:
    CATEGORY = "hermes"
    RETURN_TYPES = ("CONDITIONING",)
    FUNCTION = "sauver"
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"conditioning": ("CONDITIONING",),
                             "filename_prefix": ("STRING", {"default": "conditionnement/hermes"})}}

    def sauver(self, conditioning, filename_prefix):
        ecrire(conditioning, _chemin_de_sortie(filename_prefix, ".safetensors"))
        return (conditioning,)


class HermesLireConditionnement:
    CATEGORY = "hermes"
    RETURN_TYPES = ("CONDITIONING",)
    FUNCTION = "lire"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"conditioning_name": (folder_paths.get_filename_list("embeddings"),)}}

    def lire(self, conditioning_name):
        return (lire(folder_paths.get_full_path_or_raise("embeddings", conditioning_name)),)


class HermesSauverLatent:
    CATEGORY = "hermes"
    RETURN_TYPES = ("LATENT",)
    FUNCTION = "sauver"
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"samples": ("LATENT",),
                             "filename_prefix": ("STRING", {"default": "latents/hermes"})}}

    def sauver(self, samples, filename_prefix):
        ecrire(samples, _chemin_de_sortie(filename_prefix, ".latent"))
        return (samples,)


class HermesLireLatent:
    CATEGORY = "hermes"
    RETURN_TYPES = ("LATENT",)
    FUNCTION = "lire"

    @classmethod
    def INPUT_TYPES(cls):
        dossier = folder_paths.get_input_directory()
        noms = sorted(f for f in os.listdir(dossier) if f.endswith(".latent"))
        return {"required": {"latent": (noms,)}}

    def lire(self, latent):
        return (lire(folder_paths.get_annotated_filepath(latent)),)


class HermesSauverObjet:
    """N'importe quelle sortie d'un nœud de calcul, pour l'étape de décodage (2026-12-11).

    Le correcteur de visages recolle le visage redessiné avec le masque de SAM3 et le recadrage du suivi : sans ce
    nœud, le décodage les recalculait (1 min 45 de SAM3 sur 175 images, plus le suivi). L'objet (masque, transform du
    suivi, tableau) est écrit par `torch.save` : ses types ne sont pas tous des tenseurs. Le fichier vient de notre
    propre sortie et ne sert qu'au rendu en cours.
    """
    CATEGORY = "hermes"
    RETURN_TYPES = ("*",)
    FUNCTION = "sauver"
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"valeur": ("*",), "filename_prefix": ("STRING", {"default": "latents/hermes"})}}

    def sauver(self, valeur, filename_prefix):
        torch.save(valeur, _chemin_de_sortie(filename_prefix, ".objet"))
        return (valeur,)


class HermesLireObjet:
    CATEGORY = "hermes"
    RETURN_TYPES = ("*",)
    FUNCTION = "lire"

    @classmethod
    def INPUT_TYPES(cls):
        dossier = folder_paths.get_input_directory()
        return {"required": {"objet": (sorted(f for f in os.listdir(dossier) if f.endswith(".objet")),)}}

    def lire(self, objet):
        return (torch.load(folder_paths.get_annotated_filepath(objet), weights_only=False),)


def tuiles_de(largeur: int, hauteur: int, recouvrement: int = 64) -> list[tuple[int, int, int, int]]:
    """Quatre tuiles (x, y, largeur, hauteur) qui couvrent l'image et se recouvrent de 2 × `recouvrement` pixels."""
    tw, th = min(largeur, largeur // 2 + recouvrement), min(hauteur, hauteur // 2 + recouvrement)
    return [(0, 0, tw, th), (largeur - tw, 0, tw, th), (0, hauteur - th, tw, th), (largeur - tw, hauteur - th, tw, th)]


class HermesDecouperTuiles:
    """Une image en quatre tuiles recouvrantes, pour l'agrandir par morceaux (2026-12-12).

    ReCaVSR est un modèle vidéo : une image entière de 1536×2720 lui demande 19 Gio et elle est refusée ; en quatre
    tuiles, environ 48 s par tuile, et le recollage en fondu ne laisse pas de jointure (essai du 2026-12-12).
    """
    CATEGORY = "hermes"
    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("haut_gauche", "haut_droite", "bas_gauche", "bas_droite")
    FUNCTION = "decouper"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",), "recouvrement": ("INT", {"default": 64, "min": 8, "max": 512})}}

    def decouper(self, image, recouvrement):
        _, h, w, _ = image.shape
        return tuple(image[:, y:y + th, x:x + tw, :] for x, y, tw, th in tuiles_de(w, h, recouvrement))


def recoller(tuiles, largeur: int, hauteur: int, recouvrement: int = 64, fondu: int = 256):
    """Les quatre tuiles agrandies recollées : somme pondérée par des rampes linéaires sur leurs bords intérieurs."""
    import torch.nn.functional as F
    places = tuiles_de(largeur, hauteur, recouvrement)
    echelle = tuiles[0].shape[2] / places[0][2]
    W, H = round(largeur * echelle), round(hauteur * echelle)
    b, c = tuiles[0].shape[0], tuiles[0].shape[3]
    somme = torch.zeros((b, H, W, c), dtype=torch.float32)
    poids = torch.zeros((1, H, W, 1), dtype=torch.float32)
    for i, (t, (x, y, tw, th)) in enumerate(zip(tuiles, places)):
        x0, y0, x1, y1 = round(x * echelle), round(y * echelle), round((x + tw) * echelle), round((y + th) * echelle)
        x1, y1 = min(x1, W), min(y1, H)
        t = t.float()
        if t.shape[1] != y1 - y0 or t.shape[2] != x1 - x0:
            # Le modèle arrondit parfois la taille de sortie : on ramène la tuile à sa place exacte.
            t = F.interpolate(t.permute(0, 3, 1, 2), size=(y1 - y0, x1 - x0), mode="bicubic", align_corners=False)
            t = t.permute(0, 2, 3, 1).clamp(0, 1)
        gauche, haut = i % 2 == 0, i < 2
        rx = torch.ones(x1 - x0)
        ry = torch.ones(y1 - y0)
        dx = max(1, min(fondu, round((2 * places[0][2] - largeur) * echelle)))
        dy = max(1, min(fondu, round((2 * places[0][3] - hauteur) * echelle)))
        rampe_x, rampe_y = torch.linspace(0, 1, dx + 2)[1:-1], torch.linspace(0, 1, dy + 2)[1:-1]
        if gauche:
            rx[-dx:] = rampe_x.flip(0)
        else:
            rx[:dx] = rampe_x
        if haut:
            ry[-dy:] = rampe_y.flip(0)
        else:
            ry[:dy] = rampe_y
        m = (ry[:, None] * rx[None, :])[None, :, :, None]
        somme[:, y0:y1, x0:x1, :] += t * m
        poids[:, y0:y1, x0:x1, :] += m
    return (somme / poids.clamp_min(1e-6)).clamp(0, 1)


class HermesRecollerTuiles:
    CATEGORY = "hermes"
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "recoller"

    @classmethod
    def INPUT_TYPES(cls):
        t = ("IMAGE",)
        return {"required": {"source": t, "haut_gauche": t, "haut_droite": t, "bas_gauche": t, "bas_droite": t,
                             "recouvrement": ("INT", {"default": 64, "min": 8, "max": 512}),
                             "fondu": ("INT", {"default": 256, "min": 1, "max": 2048})}}

    def recoller(self, source, haut_gauche, haut_droite, bas_gauche, bas_droite, recouvrement, fondu):
        # Une vidéo d'une image peut revenir avec plusieurs : on garde la dernière, comme l'essai de référence.
        tuiles = [t[-1:] for t in (haut_gauche, haut_droite, bas_gauche, bas_droite)]
        return (recoller(tuiles, source.shape[2], source.shape[1], recouvrement, fondu),)


NODE_CLASS_MAPPINGS = {
    "HermesDecouperTuiles": HermesDecouperTuiles,
    "HermesRecollerTuiles": HermesRecollerTuiles,
    "HermesSauverObjet": HermesSauverObjet,
    "HermesLireObjet": HermesLireObjet,
    "HermesSauverLatent": HermesSauverLatent,
    "HermesLireLatent": HermesLireLatent,
    "HermesSauverConditionnement": HermesSauverConditionnement,
    "HermesLireConditionnement": HermesLireConditionnement,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "HermesDecouperTuiles": "Découper en 4 tuiles (Hermes)",
    "HermesRecollerTuiles": "Recoller 4 tuiles (Hermes)",
    "HermesSauverObjet": "Sauver une sortie (Hermes)",
    "HermesLireObjet": "Lire une sortie (Hermes)",
    "HermesSauverLatent": "Sauver le latent (Hermes)",
    "HermesLireLatent": "Lire le latent (Hermes)",
    "HermesSauverConditionnement": "Sauver le conditionnement (Hermes)",
    "HermesLireConditionnement": "Lire le conditionnement (Hermes)",
}
