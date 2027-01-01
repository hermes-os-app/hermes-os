"""Les réglages de la chaîne de l'opérateur, décrits pour l'écran et posés dans les workflows (2026-12-11).

## Pourquoi

Jusqu'ici la chaîne validée (image clé H3 Image, brouillon H3 en 4 pas, ReCaVSR ×4) ne vivait que dans des scripts
lancés à la main, réglés par variables d'environnement (SECONDES, ECHANT, SCHED, INT8, MEDIA_F, TAILLE, ECH…). Les
workflows du Studio, eux, chargeaient des modèles supprimés : un sur dix-neuf pouvait tourner.

## Le partage avec `workflows.py`

Le fichier JSON reste la source : il s'ouvre dans ComfyUI et porte les valeurs validées. Ce module dit, pour chaque
réglage, **où** il se pose (`cibles` : nœud et entrée), comment le montrer (libellé, genre, bornes, choix) et s'il est
essentiel. Un défaut changé dans ComfyUI change donc aussi celui de l'écran. `cibles` existe parce qu'une liste de
choix de ComfyUI refuse le lien d'une primitive `$nom`.

Trois réglages ne tiennent pas dans une case : la liste des références, la liste des LoRA et la durée en secondes
(H3 n'accepte que 17n + 5 images). `preparer` et `finir` les traduisent, et rien d'autre n'est déduit.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import asdict, dataclass
from typing import Any, Optional


class ReglageInvalide(ValueError):
    pass


@dataclass(frozen=True)
class Reglage:
    nom: str
    libelle: str
    #: texte, entier, decimal, choix, booleen, image, images, audio, video, loras
    genre: str
    #: `essentiel` est montré d'office, `avance` sous « Tous les réglages ».
    groupe: str = "avance"
    cibles: tuple[tuple[str, str], ...] = ()
    defaut: Any = None
    requis: bool = False
    aide: str = ""
    mini: Optional[float] = None
    maxi: Optional[float] = None
    pas: Optional[float] = None
    choix: tuple[str, ...] = ()
    #: Le dossier de `models` dont les fichiers sont les choix, et le motif qui trie ceux qui conviennent.
    dossier: str = ""
    motif: str = ""


ECHANTILLONNEURS = ("euler", "lcm", "er_sde", "res_multistep", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde", "dpmpp_3m_sde",
                    "dpmpp_sde", "heun", "exp_heun_2_x0", "exp_heun_2_x0_sde", "gradient_estimation", "seeds_2", "seeds_3",
                    "ddpm", "deis")
ORDONNANCEURS = ("beta", "beta57", "simple", "normal", "sgm_uniform", "karras", "exponential", "ddim_uniform",
                 "linear_quadratic", "kl_optimal", "bong_tangent")

# Les Singularity bruts (sans LoRA turbo) ne sont pas faits pour 4 pas : retirés de la liste le 2026-12-11 ; leurs
# versions cuites y entreront après le comparatif de l'opérateur.
# Singularity : les bruts restent masqués, les deux cuits sont proposés (verdict de l'opérateur, 2026-12-12 : « On conserve
# les 4 modèles car ils peuvent être utiles pour différents points »). Amendé le 2026-12-17 : TriPRISM et Singularity v1.3
# supprimés du disque à sa demande, restent le modèle actuel et Singularity v2.
_VIDEO = r"^(?!.*h3_image)(?!minimax-h3_singularity)(?!sulphur3_).*cuit|singularity.*pruned.*\.gguf$|^catalogue/h3/"
_H3_IMAGE = r"h3[_-]image"
_KREA = r"krea|ray_"
_LTX = r"ltx.?2[._]?5.*distilled.*\.gguf$|^catalogue/ltx/"
_LORAS_LTX = r"ltx"
_LORAS_KREA = r"krea"
_LORAS_H3_IMAGE = r"h3image|h3_ima"
_LORAS_H3 = r"^(?!.*h3_?image).*(h3|mmh3|bouncev)"

_GRAINE = "Même graine et mêmes réglages : même image. Change-la pour un autre essai."


def _graine(*cibles: tuple[str, str]) -> Reglage:
    return Reglage("graine", "Graine", "entier", "essentiel", cibles, mini=0, maxi=2**53 - 1, aide=_GRAINE)


def _taille(noeud: str) -> tuple[Reglage, Reglage]:
    return (Reglage("largeur", "Largeur", "entier", "essentiel", ((noeud, "width"),), mini=256, maxi=4096, pas=16),
            Reglage("hauteur", "Hauteur", "entier", "essentiel", ((noeud, "height"),), mini=256, maxi=4096, pas=16))


def _echantillonnage(noeud_sigmas: str, sampler: tuple[tuple[str, str], ...], maxi: int = 30) -> tuple[Reglage, ...]:
    return (Reglage("pas", "Pas", "entier", "avance", ((noeud_sigmas, "steps"),), mini=1, maxi=maxi),
            Reglage("echantillonneur", "Échantillonneur", "choix", "avance", sampler, choix=ECHANTILLONNEURS),
            Reglage("ordonnanceur", "Ordonnanceur", "choix", "avance", ((noeud_sigmas, "scheduler"),), choix=ORDONNANCEURS))


_DECODAGE = (
    Reglage("tuile", "Tuile de décodage", "entier", "avance", (("decode", "tile_size"),), mini=128, maxi=2048, pas=32,
            aide="Plus grande : moins de raccords, plus de VRAM. La calibration mesure la plus grande qui tient."),
    Reglage("recouvrement", "Recouvrement des tuiles", "entier", "avance", (("decode", "overlap"),), mini=0, maxi=512, pas=16),
    Reglage("qualite", "Compression (CRF)", "entier", "avance", (("sortie", "crf"),), mini=0, maxi=40,
            aide="Plus bas : fichier plus lourd, moins de perte. 12 convient avant un agrandissement."),
)

_MODELE_VIDEO = (
    Reglage("modele", "Modèle", "choix", "essentiel", (("unet", "unet_name"),), dossier="diffusion_models", motif=_VIDEO,
            aide="Singularity V3 combat cuit (anime) : euler + beta, 4 pas."),
    Reglage("loras", "LoRA ajoutées", "loras", "avance", defaut=[], dossier="loras", motif=_LORAS_H3,
            aide="Les modèles « cuit » portent déjà Turbo Fusion 4 pas, Motion Repair, Sakuga et Shunpo V2 (sauf « sans Shunpo »). Styles et curseurs KinetiX s'ajoutent ici."),
)

REGLAGES: dict[str, tuple[Reglage, ...]] = {
    "ltx_video": (
        Reglage("premiere_image", "Image de départ", "image", "essentiel", aide="L'image clé. La vidéo commence dessus. Vide : la consigne seule."),
        Reglage("secondes", "Durée (s)", "decimal", "essentiel", defaut=5.04, mini=1, maxi=20, pas=0.01,
                aide="Arrondie à la longueur que LTX accepte (8n + 1 images à 24 im/s)."),
        Reglage("voix", "Voix guide", "audio", "essentiel",
                aide="Gardée telle quelle dans la vidéo : les lèvres la suivent. Plus courte que le plan, elle finit par du silence."),
        Reglage("largeur", "Largeur", "entier", "essentiel", (("vide", "width"),), mini=256, maxi=1920, pas=32),
        Reglage("hauteur", "Hauteur", "entier", "essentiel", (("vide", "height"),), mini=256, maxi=1920, pas=32),
        _graine(("bruit", "noise_seed")),
        Reglage("derniere_image", "Dernière image", "image", "avance", aide="La vidéo finit dessus."),
        Reglage("fidelite", "Fidélité à l'image de départ", "decimal", "avance", (("depart", "strength"),), defaut=1.0, mini=0.1, maxi=1, pas=0.05,
                aide="1 : la première image est la tienne, au pixel près. 0,7 : le modèle la retouche et bouge plus librement."),
        Reglage("compression", "Grain donné à l'image de départ", "entier", "avance", (("prep_premiere", "img_compression"),), mini=0, maxi=60,
                aide="LTX a appris sur de la vidéo compressée : une image trop propre reste figée. Monte si rien ne bouge."),
        Reglage("echantillonneur", "Échantillonneur", "choix", "avance", (("echant", "sampler_name"),), choix=ECHANTILLONNEURS),
        Reglage("modele", "Modèle", "choix", "avance", (("unet", "unet_name"),), dossier="diffusion_models", motif=_LTX),
        Reglage("loras", "LoRA ajoutées", "loras", "avance", defaut=[], dossier="loras", motif=_LORAS_LTX),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"gemma.*ltx|ltx.*gemma"),
        Reglage("vae", "VAE", "choix", "avance", (("vae", "vae_name"),), dossier="vae", motif=r"ltx.*video.*vae"),
        *_DECODAGE,
    ),
    "h3_image_cle": (
        Reglage("references", "Références", "images", "essentiel", defaut=[], maxi=8,
                aide="Dans l'ordre de la consigne : la première est <Picture 1>. Trois au plus tiennent bien sur la carte."),
        *_taille("cond"), _graine(("ech", "noise_seed")),
        Reglage("pose", "Image de pose", "image", "essentiel",
                aide="Facultative. Un mannequin posé, ou un plateau, donné flouté après les références : montre l'angle, les places et la pose. Le Studio la désigne en tête et en fin de consigne : n'y décris pas une autre attitude. À plusieurs personnages, cite toi-même son image."),
        *_echantillonnage("sigmas", ()),
        Reglage("bruit_debut", "Bruit LCM au début", "decimal", "avance", (("lcm", "s_noise"),), mini=0, maxi=4, pas=0.01),
        Reglage("bruit_fin", "Bruit LCM à la fin", "decimal", "avance", (("lcm", "s_noise_end"),), mini=0, maxi=4, pas=0.01),
        Reglage("modele", "Modèle", "choix", "avance", (("unet", "unet_name"),), dossier="diffusion_models", motif=_H3_IMAGE),
        Reglage("loras", "LoRA ajoutées", "loras", "avance", dossier="loras", motif=_LORAS_H3_IMAGE,
                defaut=[{"nom": "civitai/h3image/MH3wSh4rpD3tails.safetensors", "force": 0.7}],
                aide="Sharp Details à 0,7 fait partie du réglage validé ; son mot déclencheur est ajouté tout seul."),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"minimax"),
        Reglage("vae_decodage", "VAE de décodage", "choix", "avance", (("vae_dec", "vae_name"),), dossier="vae", motif=r"h3.?image"),
    ),
    "h3_brouillon": (
        Reglage("premiere_image", "Image de départ", "image", "essentiel",
                aide="L'image clé. La vidéo commence exactement dessus."),
        Reglage("depart_en_reference", "L'image de départ est aussi <Picture 1>", "booleen", "essentiel", defaut=True,
                aide="Comme dans ta chaîne : les références suivantes deviennent alors <Picture 2>, <Picture 3>…"),
        Reglage("references", "Références", "images", "essentiel", defaut=[], maxi=9),
        Reglage("secondes", "Durée (s)", "decimal", "essentiel", defaut=5.04, mini=1, maxi=15, pas=0.01,
                aide="Arrondie à la longueur que H3 accepte (17n + 5 images à 24 im/s)."),
        Reglage("voix", "Voix guide", "audio", "essentiel",
                aide="Ancrée dans la vidéo : les lèvres la suivent. À préférer à la voix en référence, qui change le visage."),
        *_taille("cond"), _graine(("bruit", "noise_seed")),
        Reglage("suite", "Clip à prolonger", "video", "avance",
                aide="Continuation : les dernières images du plan précédent (22 par défaut) ouvrent celui-ci. "
                     "Remplace l'image de départ."),
        Reglage("recouvrement_images", "Images reprises du clip", "entier", "avance", defaut=22, mini=5, maxi=56, pas=17,
                aide="5, 22, 39 ou 56. Prolonger un clip de 22 images : 15 min 17 pour 124 images en 544×960, environ 2 min "
                     "de plus qu'un départ sur image (mesuré le 2026-12-12, encodage 3D corrigé pour RDNA2)."),
        # Continuation sans couture (Seed Hunter v3.5, validée par l'opérateur le 2026-12-12) : backend/studio/continuation.py.
        Reglage("suite_debut_s", "Prolonger : début de la partie gardée (s)", "decimal", "avance", defaut=0, mini=0, maxi=600, pas=0.04,
                aide="Coupe le début du clip à prolonger. 0 : depuis le début."),
        Reglage("suite_fin_s", "Prolonger : fin de la partie gardée (s)", "decimal", "avance", defaut=0, mini=0, maxi=600, pas=0.04,
                aide="Le recouvrement est pris juste avant cette fin. 0 : jusqu'au bout du clip."),
        Reglage("consigne_continuation", "Prolonger : consigne de continuation", "booleen", "avance", defaut=True,
                aide="Ajoute devant ta consigne : un seul plan continu, le début reprend le clip, « At 00:0X.000 » ta suite. "
                     "Inutile si ta consigne porte déjà un « At 00:… »."),
        Reglage("recoller", "Prolonger : recoller la source et la suite", "booleen", "avance", defaut=True,
                aide="Un fichier de plus, « _recolle » : le clip jusqu'au début du recouvrement, puis le nouveau rendu, à la taille "
                     "du clip, son compris (silence s'il n'en a pas). Clip agrandi : la suite est étirée à sa taille ; pour le "
                     "détail, agrandis la suite (ReCaVSR) puis recolle-la depuis ses rushes. Pour enchaîner plusieurs suites, "
                     "repars toujours des morceaux d'origine, jamais d'un fichier déjà recollé."),
        Reglage("agrandir_suite", "Prolonger : agrandir la suite avant de recoller", "booleen", "avance", defaut=True,
                aide="Clip plus grand que le brouillon (un plan agrandi) : la file ajoute un ReCaVSR de la suite à la taille du "
                     "clip, puis recolle. Environ 3 à 4 min de plus par 5 s. Décoché : la suite est étirée, plus douce au raccord."),
        Reglage("recoller_taille", "Prolonger : taille du fichier recollé", "choix", "avance", defaut="clip", choix=("clip", "suite"),
                aide="clip : à la taille du clip prolongé (même taille que la suite : rien n'est agrandi). suite : le clip est "
                     "ramené à la taille du brouillon, sans aucun agrandissement."),
        Reglage("recoller_seulement_nouveau", "Prolonger : sortie = recouvrement + nouveau seulement", "booleen", "avance", defaut=False),
        Reglage("derniere_image", "Dernière image", "image", "avance", aide="La vidéo finit dessus."),
        *_echantillonnage("sigmas", (("echant", "sampler_name"),)),
        *_MODELE_VIDEO,
        Reglage("taille_references", "Taille des références", "choix", "avance", (("cond", "ref_image_size"),), choix=("match", "max"),
                aide="max double le temps et peut saturer la carte, sans gain visible."),
        Reglage("references_ancrees", "Donner aussi les références au modèle vidéo", "booleen", "avance", defaut=False,
                aide="Non : comme dans ta chaîne, seul l'encodeur de texte les voit. Oui : le modèle les regarde aussi "
                     "pendant le rendu. Non comparé."),
        Reglage("reference_audio", "Voix en référence", "audio", "avance", aide="<Audio 1> dans la consigne : donne le timbre, peut changer le visage."),
        Reglage("reference_video", "Vidéo en référence", "video", "avance", aide="<Video 1> : un mouvement à suivre (une prévisualisation Blender, par exemple). Donne d'office les références au "
                     "modèle vidéo, sans quoi elle n'a presque aucun effet. Ramenée d'office à 12 im/s et à la moitié de la taille "
                     "du plan."),
        Reglage("caler_reference_video", "Caler la vidéo de référence sur la durée du plan", "booleen", "avance", defaut=True,
                aide="Oui : ralentie ou accélérée (au plus deux fois) pour couvrir tout le plan. Non : après sa fin, seule la "
                     "consigne guide la caméra : dis-y où elle s'arrête et à quelle distance. Sans effet en pleine taille."),
        Reglage("video_pleine_taille", "Vidéo de référence en pleine taille", "booleen", "avance", defaut=False,
                aide="Non : ramenée à 12 im/s et à mi-taille, 16 min pour 124 images en 544×960. Oui : telle quelle, "
                     "38 min 41 pour le même plan, sans meilleur suivi de la caméra (mesuré le 2026-12-12)."),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"minimax"),
        *_DECODAGE,
    ),
    # Agrandir une image (validé par l'opérateur le 2026-12-12) : Kandinsky pour le détail, ReCaVSR en tuiles pour aller vite.
    "kandinsky_image": (
        Reglage("image", "Image à agrandir", "image", "essentiel", requis=True),
        Reglage("echelle", "Agrandissement", "choix", "essentiel", (("agrandir", "scale"),), choix=("x2", "x4"),
                aide="×2 : 1536×2720 devient 3072×5440 en 6 min 52 depuis le Studio (8 min 35 au premier essai). ×4 : non mesuré."),
        Reglage("creativite", "Créativité", "entier", "essentiel", (("agrandir", "creativity"),), mini=0, maxi=10,
                aide="4 : réglage essayé. Plus haut, le modèle invente davantage de détail."),
    ),
    "recavsr_image": (
        Reglage("image", "Image à agrandir", "image", "essentiel", requis=True),
        Reglage("echelle", "Agrandissement", "decimal", "essentiel",
                tuple((f"agrandir_{i}", "scale") for i in range(4)), mini=1, maxi=4, pas=0.5,
                aide="×2 de 1536×2720 : 2 min 56 depuis le Studio (7 min au premier passage après un redémarrage de ComfyUI)."),
        Reglage("couleur", "Correction des couleurs", "choix", "avance", tuple((f"agrandir_{i}", "color_fix") for i in range(4)),
                choix=("wavelet", "adain", "none"), aide="wavelet : garde les couleurs de l'image d'origine."),
        Reglage("fondu", "Fondu des raccords (px)", "entier", "avance", (("recoller", "fondu"),), mini=16, maxi=1024, pas=16,
                aide="Largeur du fondu entre tuiles, en pixels de sortie : 256 ne laisse pas de jointure visible à ×2."),
    ),
    "recavsr": (
        Reglage("video", "Vidéo à agrandir", "video", "essentiel"),
        Reglage("echelle", "Agrandissement", "decimal", "essentiel", (("agrandir", "scale"),), mini=1, maxi=8, pas=0.25,
                aide="×4 validé : 544×960 devient 2176×3840, à réduire au montage. ×2 prend environ 85 s."),
        Reglage("couleur", "Correction des couleurs", "choix", "essentiel", (("agrandir", "color_fix"),), choix=("wavelet", "adain", "none")),
        _graine(("agrandir", "seed")),
        Reglage("modele", "Modèle", "choix", "avance", (("modele", "transformer"),),
                choix=("transformer.safetensors",)),
        Reglage("decodeur", "Décodeur", "choix", "avance", (("agrandir", "decoder"),), choix=("flashdecoder", "vae"),
                aide="vae : le décodeur Wan d'origine, plus lent."),
        Reglage("noyaux", "Noyaux de calcul", "choix", "avance", (("agrandir", "kernels"),), choix=("fast", "exact")),
        Reglage("kv_en_ram", "Cache en mémoire vive", "booleen", "avance", (("agrandir", "kv_offload"),),
                aide="Libère de la VRAM pour un plan long, plus lent."),
        Reglage("codec", "Encodage interne", "choix", "avance", (("agrandir", "encoder"),), choix=("auto", "h264")),
    ),
    # Correcteur de petits visages (méthode PixelAI Labs, validé par l'opérateur le 2026-12-11) : il redessine le visage
    # d'un plan déjà rendu, recadré par le suivi, avec la photo du personnage en référence, puis le recolle.
    "h3_visages": (
        Reglage("video", "Plan à corriger", "video", "essentiel", requis=True,
                aide="Un plan déjà rendu : seul le visage est redessiné, le reste de l'image ne bouge pas."),
        Reglage("photo", "Photo du visage", "image", "essentiel", requis=True,
                aide="Le visage du personnage, net et de face de préférence (sa planche ou un gros plan)."),
        Reglage("cadre", "Taille du recadrage", "entier", "essentiel", (("crop", "canvas_width"), ("crop", "canvas_height")),
                defaut=512, mini=512, maxi=768, pas=256,
                aide="512 : environ 5,6 s par image en 4 pas. 768 : plus de détail, environ trois fois plus long."),
        Reglage("pas", "Pas", "entier", "essentiel", (("sig", "steps"),), defaut=4, mini=2, maxi=12,
                aide="4 : le réglage retenu. 8 double le redessin pour un gain faible."),
        Reglage("intensite", "Intensité", "decimal", "essentiel", (("sig", "denoise"),), defaut=0.5, mini=0.2, maxi=0.9, pas=0.05,
                aide="Part du visage redessinée. Plus haut : plus net, mais le visage peut s'éloigner du plan."),
        # 2026-12-12 : sur un plan agrandi en 2176×3840, le visage de Furie (~525 px) dépassait le seuil ramené à cette
        # hauteur (640 px) et le rendu complet recollait l'original, alors que le recadrage montrait le visage corrigé.
        # Lancer le correcteur, c'est vouloir le visage corrigé : le fondu par taille devient un choix.
        Reglage("tous_les_visages", "Corriger le visage quelle que soit sa taille", "booleen", "essentiel", defaut=True,
                aide="Décoché : seuls les petits visages sont redessinés, les grands gardent l'original (seuils ci-dessous)."),
        Reglage("plein_sous", "Correction pleine sous (px)", "entier", "avance", (("fade", "full_fix_below_px"),), defaut=110,
                mini=20, maxi=400, aide="Hauteur de visage mesurée sur une vidéo de 1080 px de haut, ramenée à la hauteur "
                "réelle du plan (×3,6 en 3840). Plus petit : entièrement redessiné."),
        Reglage("aucune_au_dessus", "Aucune correction au-dessus de (px)", "entier", "avance", (("fade", "no_fix_above_px"),),
                defaut=180, mini=40, maxi=600, aide="Même mesure. Plus grand : laissé tel quel ; entre les deux, la "
                "correction s'estompe."),
        _graine(("bruit", "noise_seed")),
        Reglage("confiance", "Seuil de détection", "decimal", "avance", (("crop", "confidence"),), defaut=0.35, mini=0.1, maxi=0.9, pas=0.05,
                aide="Plus bas : trouve les visages flous ou de profil, au risque d'un faux visage."),
        Reglage("modele", "Modèle", "choix", "essentiel", (("unet", "unet_name"),), dossier="diffusion_models", motif=_VIDEO),
        # 2026-12-13 : le recollé de la Furie (430 images en 2176×3840) chargé d'un bloc demandait ~43 Gio de RAM ; la
        # machine en a 31, le GPU restait à 0 %. Un plan trop gros est découpé en morceaux (`visages.decouper`).
        Reglage("debut_image", "Première image traitée", "entier", "avance", (("vid", "skip_first_frames"),), mini=0,
                maxi=1_000_000, aide="0 : depuis le début. Un plan trop lourd pour la mémoire est découpé d'office."),
        Reglage("images_max", "Images traitées au plus", "entier", "avance", (("vid", "frame_load_cap"),), mini=0,
                maxi=1_000_000, aide="0 : jusqu'à la fin."),
    ),
    "krea2_image": (
        Reglage("modele", "Modèle", "choix", "essentiel", (("unet", "unet_name"),), dossier="diffusion_models", motif=_KREA,
                aide="Ray Artshoot d'abord, puis Noct V4 avec les mêmes graines."),
        Reglage("largeur", "Largeur", "entier", "essentiel", mini=256, maxi=4096, pas=16),
        Reglage("hauteur", "Hauteur", "entier", "essentiel", mini=256, maxi=4096, pas=16),
        _graine(("passe", "seed"), ("passe2", "seed")),
        *_echantillonnage("passe", (("passe", "sampler_name"),)),
        Reglage("debruitage_2", "Débruitage de la 2e passe", "decimal", "avance", (("passe2", "denoise"),), mini=0.05, maxi=1, pas=0.05),
        Reglage("eta", "Eta de la 2e passe", "decimal", "avance", (("passe2", "eta"),), mini=0, maxi=2, pas=0.05),
        Reglage("enhancer", "Force de l'Enhancer", "decimal", "avance", (("enhancer", "strength"),), mini=0, maxi=2, pas=0.05),
        Reglage("poids_negatif", "Force des poids négatifs", "decimal", "avance", (("negpip", "value_strength"),), mini=0, maxi=8, pas=0.05,
                aide="Ce qui fait lire (illustration:-1.0) dans la consigne."),
        Reglage("loras", "LoRA ajoutées", "loras", "avance", defaut=[], dossier="loras", motif=_LORAS_KREA),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"qwen3vl_4b"),
        Reglage("vae", "VAE", "choix", "avance", (("vae", "vae_name"),), dossier="vae", motif=r"krea|qwen"),
    ),
    "krea2_retouche": (
        Reglage("scene", "Image à retoucher", "image", "essentiel"),
        Reglage("planche", "Planche du personnage", "image", "essentiel", aide="« image 2 » dans la consigne. Facultative."),
        *_taille("vide"), _graine(("passe", "seed")),
        Reglage("fidelite_personnage", "Poids de la planche", "decimal", "avance", (("patch", "ref_boost"),), mini=0, maxi=20, pas=0.1),
        Reglage("fidelite_scene", "Poids de la scène", "decimal", "avance", (("patch", "ref_boost_a"),), mini=0, maxi=20, pas=0.1),
        Reglage("place_scene", "Cadre de la scène", "choix", "avance", (("patch", "ref_position_a"),),
                choix=("aligned (trained)", "beside (right of target)", "bag of features"),
                aide="aligned garde le cadre de l'image ; beside permet un autre point de vue."),
        Reglage("force_edition", "Force d'Identity Edit", "decimal", "avance", (("edit", "strength_model"),), mini=0, maxi=2, pas=0.05),
        *_echantillonnage("passe", (("passe", "sampler_name"),)),
        Reglage("modele", "Modèle", "choix", "avance", (("unet", "unet_name"),), dossier="diffusion_models", motif=_KREA),
        Reglage("loras", "LoRA ajoutées", "loras", "avance", defaut=[], dossier="loras", motif=_LORAS_KREA),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"qwen3vl_4b"),
        Reglage("vae", "VAE", "choix", "avance", (("vae", "vae_name"),), dossier="vae", motif=r"krea|qwen"),
    ),
    "krea2_passe": (
        Reglage("image", "Image à affiner", "image", "essentiel"),
        Reglage("debruitage", "Débruitage", "decimal", "essentiel", (("passe", "denoise"),), mini=0.05, maxi=1, pas=0.05,
                aide="0,30 rend la texture sans changer la composition ; 0,45 refait peau, cheveux et tissu."),
        _graine(("passe", "seed")),
        *_echantillonnage("passe", (("passe", "sampler_name"),)),
        Reglage("modele", "Modèle", "choix", "essentiel", (("unet", "unet_name"),), dossier="diffusion_models", motif=_KREA),
        Reglage("enhancer", "Force de l'Enhancer", "decimal", "avance", (("enhancer", "strength"),), mini=0, maxi=2, pas=0.05),
        Reglage("loras", "LoRA ajoutées", "loras", "avance", defaut=[], dossier="loras", motif=_LORAS_KREA),
        Reglage("encodeur", "Encodeur de texte", "choix", "avance", (("clip", "clip_name"),), dossier="text_encoders", motif=r"qwen3vl_4b"),
        Reglage("vae", "VAE", "choix", "avance", (("vae", "vae_name"),), dossier="vae", motif=r"krea|qwen"),
    ),
}

#: Les modèles à départager, en un geste : un modèle ne va pas sans ses réglages d'échantillonnage. Le premier est celui du
#: fichier (aucune valeur). Comparés sur la Furie le 2026-12-09, gardés tous deux par l'opérateur.
VARIANTES: dict[str, tuple[tuple[str, str, dict[str, Any]], ...]] = {
    "h3_brouillon": (
        # 2026-12-19 : modèles refaits de zéro sur Singularity V3 ; seul le cuit « combat » est gardé (verdict de l'opérateur
        # sur le comparatif), d'où une seule entrée.
        ("Singularity V3 combat", "Turbo, Motion Repair, Sakuga, Shunpo V2, Combat V3, Impact Flow et DaSiWa cuits.", {}),
    ),
}

#: Les tailles proposées en un geste, la première étant celle du fichier.
TAILLES: dict[str, tuple[tuple[str, int, int], ...]] = {
    "ltx_video": (("Vertical", 544, 960), ("Horizontal", 960, 544), ("Vertical fin", 704, 1280), ("Horizontal fin", 1280, 704)),
    "h3_image_cle": (("Vertical 4 Mpx", 1536, 2720), ("Horizontal 4 Mpx", 2720, 1536), ("Horizontal 8 Mpx (fiches, plans larges)", 3840, 2176),
                     ("Vertical 8 Mpx", 2176, 3840)),
    "h3_brouillon": (("Vertical", 544, 960), ("Horizontal", 960, 544), ("Vertical fin (×2,2 en temps)", 704, 1248),
                     ("Horizontal fin (×2,2 en temps)", 1248, 704)),
    # 2026-12-16 : 30 décors d'Orphée rendus en panoramique hors du Studio, qui ne le proposait pas.
    "krea2_image": (("Horizontal 2 Mpx", 1920, 1088), ("Vertical 2 Mpx", 1088, 1920), ("Carré", 1440, 1440),
                    ("Panoramique (décors)", 2560, 1088)),
    "krea2_retouche": (("Vertical", 896, 1600), ("Horizontal", 1600, 896), ("Vertical 2 Mpx", 1152, 2048), ("Horizontal 2 Mpx", 2048, 1152)),
}

#: Après quel nœud les LoRA s'insèrent dans le modèle.
_APRES = {"ltx_video": "unet", "h3_image_cle": "unet", "h3_brouillon": "attn", "krea2_image": "negpip",
          "krea2_retouche": "edit", "krea2_passe": "negpip"}

SHARP, MOT_SHARP = "MH3wSh4rpD3tails", "Sh4rpD3tails"
CADENCE = 24


def images_h3(secondes: float) -> int:
    """La longueur que H3 accepte (17n + 5) au moins égale à la durée demandée : la formule de Seed Hunter."""
    n = max(5, round(float(secondes) * CADENCE))
    return n + (5 - n % 17) % 17


def images_ltx(secondes: float) -> int:
    """La longueur que LTX accepte (8n + 1), au moins égale à la durée demandée."""
    return max(9, 8 * math.ceil((float(secondes) * CADENCE - 1) / 8 - 1e-6) + 1)


def _coercer(r: Reglage, v: Any) -> Any:
    try:
        if r.genre == "booleen":
            if not isinstance(v, bool):
                raise ValueError
            return v
        if r.genre == "entier":
            if isinstance(v, bool) or int(v) != float(v):
                raise ValueError
            v = int(v)
        elif r.genre == "decimal":
            v = float(v)
            if not math.isfinite(v):
                raise ValueError
        elif r.genre in ("texte", "choix", "image", "audio", "video"):
            if not isinstance(v, str):
                raise ValueError
            return v
        else:
            return v
    except (TypeError, ValueError, OverflowError):
        raise ReglageInvalide(f"{r.libelle} : valeur refusée ({v!r})") from None
    if (r.mini is not None and v < r.mini) or (r.maxi is not None and v > r.maxi):
        raise ReglageInvalide(f"{r.libelle} : {v} hors des bornes ({r.mini:g} à {r.maxi:g})")
    if r.genre == "entier" and r.pas and r.pas > 1 and r.nom in ("largeur", "hauteur") and v % int(r.pas):
        raise ReglageInvalide(f"{r.libelle} : {v} doit être un multiple de {int(r.pas)}")
    return v


def valider(nom: str, valeurs: dict[str, Any]) -> dict[str, Any]:
    """Les valeurs au bon type et dans leurs bornes ; un vide vaut « laisser le réglage du fichier »."""
    fiche = {r.nom: r for r in REGLAGES.get(nom, ())}
    return {k: (_coercer(fiche[k], v) if k in fiche and v not in (None, "") else v) for k, v in valeurs.items()}


def preparer(nom: str, consigne: str, valeurs: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Traduit ce qui ne tient pas dans une case. Rend la consigne, les valeurs à remplir et ce que `finir` posera."""
    if nom not in REGLAGES:
        return consigne, valeurs, {}
    v = valider(nom, valeurs)
    fiche = {r.nom: r for r in REGLAGES[nom]}
    reste: dict[str, Any] = {}

    if "loras" in fiche:
        loras = v.pop("loras", None)
        reste["loras"] = _loras(_defaut_loras(fiche["loras"]) if loras is None else loras)
    if "references" in fiche:
        refs = v.pop("references", None) or []
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            raise ReglageInvalide("Références : une liste de noms d'images est attendue")
        refs = [r for r in refs if r]
        if v.pop("depart_en_reference", True) and v.get("premiere_image") and nom == "h3_brouillon":
            refs = [v["premiere_image"], *[r for r in refs if r != v["premiere_image"]]]
        maxi = int(fiche["references"].maxi or 9)
        if len(refs) > maxi:
            raise ReglageInvalide(f"Références : {len(refs)} images, {maxi} au plus")
        v |= {f"reference_{i}": r for i, r in enumerate(refs, 1)}
    if nom == "ltx_video":
        reste["images"] = images_ltx(v.pop("secondes", None) or fiche["secondes"].defaut)
        reste["tuile"] = v.get("tuile")
    if nom == "h3_brouillon":
        if v.get("suite") and v.get("premiere_image"):
            raise ReglageInvalide("Un plan part d'une image ou prolonge un clip, pas les deux")
        reste["images"] = images_h3(v.pop("secondes", None) or fiche["secondes"].defaut)
        repris = int(v.pop("recouvrement_images", None) or fiche["recouvrement_images"].defaut)
        if repris % 17 != 5:
            raise ReglageInvalide("Images reprises du clip : 5, 22, 39 ou 56")
        reste["recouvrement"] = repris
        # 2026-12-12 (essai caméra du pair) : sans le VAE, seul l'encodeur de texte voit la vidéo de référence, et le
        # rendu sort presque identique au témoin. Avec une vidéo de référence, les références vont donc au modèle.
        reste["ancrees"] = bool(v.pop("references_ancrees", None)) or bool(v.get("reference_video"))
        reste["video_reduite"] = not v.pop("video_pleine_taille", None)
        reste["caler_video"] = v.pop("caler_reference_video", None) is not False
        reste["suite_debut"] = float(v.pop("suite_debut_s", None) or 0)
        reste["suite_fin"] = float(v.pop("suite_fin_s", None) or 0)
        if reste["suite_fin"] and reste["suite_fin"] <= reste["suite_debut"]:
            raise ReglageInvalide("Prolonger : la fin de la partie gardée doit venir après son début")
        for cle in ("recoller", "recoller_seulement_nouveau", "recoller_taille", "agrandir_suite",
                    "recoller_apres_agrandissement", "continuation_morceaux", "continuation_recouvrements"):
            v.pop(cle, None)  # lus après le rendu par continuation.recoller_si_continuation
        if v.pop("consigne_continuation", None) is not False and v.get("suite"):
            from backend.studio.continuation import consigne_de_continuation
            consigne = consigne_de_continuation(consigne, repris)
    if nom == "h3_visages":
        reste["tous_les_visages"] = v.pop("tous_les_visages", None) is not False
        reste["ancre"] = int(v.pop("visages_ancre", None) or 0)  # images du morceau précédent (visages.ancrer)
        for cle in ("visages_de", "visages_morceaux", "visages_source"):
            v.pop(cle, None)  # lus après le rendu par visages.recoller_si_morceaux
    if nom == "recavsr":
        for cle in ("continuation_de", "agrandit"):
            v.pop(cle, None)  # lus après le rendu par continuation.recoller_si_continuation
    if nom == "h3_image_cle":
        reste["echantillonneur"] = v.pop("echantillonneur", None) or "lcm"
        consigne = _consigne_image_cle(consigne, reste["loras"], len(refs) + 1 if v.get("pose") else 0)
    return consigne, v, reste


def _defaut_loras(r: Reglage) -> Any:
    """Sharp Details vient de Civitai et n'est pas livrée avec le profil 8 Go : ajoutée d'office, elle ferait refuser chaque
    image clé d'une installation neuve (vu au banc du 2026-12-23)."""
    from backend.studio import profil_leger

    return [] if profil_leger.actif() else r.defaut


def _loras(brutes: Any) -> list[tuple[str, float]]:
    if not isinstance(brutes, list):
        raise ReglageInvalide("LoRA : une liste est attendue")
    sortie = []
    for l in brutes:
        if not isinstance(l, dict) or not isinstance(l.get("nom"), str):
            raise ReglageInvalide("LoRA : chaque entrée porte un `nom` et une `force`")
        if not l["nom"]:
            continue
        try:
            force = float(l.get("force", 1.0))
        except (TypeError, ValueError):
            raise ReglageInvalide(f"LoRA {l['nom']} : force refusée") from None
        if not -5 <= force <= 5:
            raise ReglageInvalide(f"LoRA {l['nom']} : force {force:g} hors des bornes (-5 à 5)")
        if force:
            sortie.append((l["nom"], force))
    return sortie


def _consigne_image_cle(consigne: str, loras: list[tuple[str, float]], pose: int) -> str:
    """Les trois retouches de `h3cle.py` : pas de « film grain » (il faisait le grain du fond : 17 contre 5), le mot
    déclencheur de Sharp Details dans la phrase de style, et la pose désignée par son numéro (`pose`, 0 sans pose).

    La méthode d'origine branche la pose en dixième et l'appelle `<Picture 10>`. Or le nœud numérote les images **sans
    trou** : avec deux références elle est la troisième, et `<Picture 10>` ne désigne rien. Le bon numéro ne suffit pas :
    le 2026-12-11, même graine et même longue consigne, la pose a été ignorée citée une fois (à la fin, puis en tête)
    et suivie citée en tête **et** rappelée en fin.
    """
    consigne = re.sub(r",?\s*(subtle |fine |light |heavy )?film grain", "", consigne)
    if any(SHARP in n for n, _ in loras) and MOT_SHARP not in consigne:
        consigne = (consigne.replace(". ", f", {MOT_SHARP}. ", 1) if ". " in consigne
                    else f"{consigne.rstrip('. ')}, {MOT_SHARP}.")
    if pose:
        nom = f"<Picture {pose}>"
        consigne = consigne.replace("<Picture 10>", nom)
        if nom not in consigne:
            qui = "the single character in <Picture 1>" if pose > 1 else "a single character"
            consigne = (f"Generate a high quality shot of {qui} with the pose and camera angle depicted in {nom}. "
                        f"{consigne.rstrip()} The position of the arms, hands, legs, torso and head is exactly the pose of the mannequin in {nom}.")
    return consigne


#: Au-delà de deux fois plus lent ou plus rapide, ce n'est plus le même mouvement : la référence est laissée telle quelle.
CALAGE_MAX = 2.0


def duree_media(nom: str) -> float:
    """La durée d'un fichier nommé par un réglage, 0 s'il est introuvable ou illisible."""
    from backend.studio.continuation import _chemin_de
    from backend.studio.relecteur import duree_s

    chemin = _chemin_de(str(nom or ""))
    return duree_s(chemin) if chemin else 0.0


def calage_reference(duree: float, images: int) -> dict[str, Any]:
    """De quoi lire une vidéo de référence de `duree` secondes pour qu'elle couvre un plan de `images` images à 24 im/s.

    Le 2026-12-13, une prévisualisation Blender de 5,17 s guidait un plan de 7,29 s : H3 a suivi l'arc, puis a continué
    d'avancer seul jusqu'au gros plan. La lire plus vite ou moins vite donne au modèle autant d'images qu'en aurait une
    référence de la bonne durée, sans réencoder. Essai du 2026-12-16, même graine : le plan calé finit en gros plan comme
    l'autre. La durée n'était pas la cause de la dérive ; la consigne arrêtait la caméra « level with his face ». Le nombre visé est de la forme 17n + 5 : le nœud jette ce qui dépasse,
    soit jusqu'à 1,3 s de la fin du mouvement. Rend `{}` quand il n'y a rien à caler.
    """
    plan = images / 24
    if not duree or abs(duree - plan) < 0.25 or not 1 / CALAGE_MAX <= plan / duree <= CALAGE_MAX:
        return {}
    n = max(5, 5 + 17 * round((images / 2 - 5) / 17))
    # Une image de marge : le lecteur en rend parfois une de moins que prévu, et le nœud redescendrait de 17.
    return {"force_rate": round((n + 1) / duree, 3), "frame_load_cap": n}


def _chargeur(nom: str, graphe: dict[str, Any], loras: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Le chargeur qui sait lire le modèle choisi, et la LoRA Turbo si ce modèle n'est pas fait pour quatre pas.

    Un modèle reçu par le catalogue du Studio peut être un GGUF là où ce poste charge un safetensors réduit, ou l'inverse."""
    unet = graphe.get("unet")
    modele = str((unet or {}).get("inputs", {}).get("unet_name") or "")
    if not unet or not modele:
        return loras
    if modele.lower().endswith(".gguf") and unet["class_type"] != "UnetLoaderGGUF":
        from backend.studio.profil_leger import _sauter

        graphe["unet"] = {**unet, "class_type": "UnetLoaderGGUF", "inputs": {"unet_name": modele}}
        if "dtype" in graphe:
            _sauter(graphe, "dtype")  # il convertit les poids, ce qu'un GGUF refuse
    elif modele.lower().endswith(".safetensors") and unet["class_type"] == "UnetLoaderGGUF":
        graphe["unet"] = {**unet, "class_type": "UNETLoader", "inputs": {"unet_name": modele, "weight_dtype": "default"}}
    if nom == "h3_brouillon":
        from backend.studio import emplacements, magasin

        origine = magasin.recus().get(f"diffusion_models/{modele}")
        deja = any(re.search(r"turbo", n, re.I) for n, _ in loras) or graphe.get("attn", {}).get("class_type") == "LoraLoaderModelOnly"
        if origine and not origine.get("turbo") and not deja:
            turbos = _fichiers(emplacements.modeles_comfy(), "loras", r"h3.*turbo.*4.?step")
            if not turbos:
                raise ReglageInvalide("Ce modèle demande la LoRA Turbo de H3 pour se rendre en quatre pas : reçois-la dans le catalogue du Studio")
            return [(turbos[0], 1.0), *loras]
    return loras


def finir(nom: str, graphe: dict[str, Any], reste: dict[str, Any]) -> dict[str, Any]:
    """Pose dans le graphe rempli ce que `preparer` a mis de côté."""
    if nom in _APRES:
        reste["loras"] = _chargeur(nom, graphe, reste.get("loras") or [])
    if reste.get("loras"):
        _inserer_loras(graphe, _APRES[nom], reste["loras"])
    if nom == "ltx_video":
        _finir_ltx(graphe, reste["images"], tuile_choisie=bool(reste.get("tuile")))
    if nom == "h3_brouillon":
        graphe["cond"]["inputs"]["length"] = reste["images"]
        if reste["ancrees"]:
            graphe["cond"]["inputs"]["vae"] = ["vae", 0]
        if reste.get("video_reduite") and "ref_video" in graphe:
            # 2026-12-12 : la prévisualisation en 272×480 à 12 im/s suit la caméra comme en pleine taille, en 16 min au
            # lieu de 38 min 41. Le chargeur de VHS réduit à la lecture : le fichier envoyé reste intact.
            c = graphe["cond"]["inputs"]
            graphe["ref_video_images"] = {"class_type": "VHS_LoadVideo", "inputs": {
                "video": graphe.pop("ref_video")["inputs"]["file"], "force_rate": 12,
                "custom_width": _moitie(c["width"]), "custom_height": _moitie(c["height"]),
                "frame_load_cap": 0, "skip_first_frames": 0, "select_every_nth": 1, "format": "None"}}
            if reste.get("caler_video"):
                lecteur = graphe["ref_video_images"]["inputs"]
                lecteur |= calage_reference(duree_media(lecteur["video"]), reste["images"])
        if "clip_suite" in graphe:
            # 2026-12-12 : le clip est lu par VHS, ramené à la taille du plan (un plan agrandi de 2176×3840 ne s'encode
            # pas en 544×960 tel quel) et découpé à la partie gardée ; ses N dernières images ouvrent le rendu.
            c = graphe["cond"]["inputs"]
            premier = round(reste.get("suite_debut", 0) * 24)
            fin = round(reste.get("suite_fin", 0) * 24)
            graphe["clip_suite_images"] = {"class_type": "VHS_LoadVideo", "inputs": {
                "video": graphe.pop("clip_suite")["inputs"]["file"], "force_rate": 0,
                "custom_width": c["width"], "custom_height": c["height"],
                "frame_load_cap": max(0, fin - premier) if fin else 0, "skip_first_frames": premier,
                "select_every_nth": 1, "format": "None"}}
        if "clip_suite_images" in graphe:
            # `AddGuide` reprend les premières images de ce qu'on lui donne : on lui passe la fin du clip.
            graphe["clip_suite_fin"] = {"class_type": "ImageFromBatch", "inputs": {
                "image": ["clip_suite_images", 0], "batch_index": -reste["recouvrement"], "length": reste["recouvrement"]}}
            graphe["guide_suite"]["inputs"]["image"] = ["clip_suite_fin", 0]
    elif nom == "h3_image_cle" and reste["echantillonneur"] != "lcm":
        graphe["lcm"] = {"class_type": "KSamplerSelect", "inputs": {"sampler_name": reste["echantillonneur"]}}
    elif nom == "kandinsky_image":
        # Le chargeur veut un chemin absolu : le dossier du modèle sous `models` de l'installation.
        from backend.studio import emplacements
        racine = emplacements.modeles_comfy()
        if racine:
            graphe["modele"]["inputs"]["model"] = os.path.join(racine, "kandinsky", "imagesr-bf16")
    elif nom == "recavsr" and graphe["agrandir"]["inputs"]["decoder"] != "vae":
        # Le VAE Wan (1,3 Gio) ne se charge que pour le décodeur qui s'en sert.
        graphe["agrandir"]["inputs"].pop("vae", None)
        graphe.pop("vae", None)
    elif nom == "h3_visages" and reste["tous_les_visages"]:
        # Le visage est recollé en entier, sans le fondu par taille : le transformé du suivi passe directement.
        graphe["colle"]["inputs"]["transform"] = ["crop", 1]
        del graphe["fade"]
    elif nom == "krea2_image":
        p = graphe["passe2"]["inputs"]
        p["steps_to_run"] = math.ceil(p["denoise"] * p["steps"])
    if nom == "h3_visages" and reste.get("ancre"):
        from backend.studio.visages import ancrer
        ancrer(graphe, reste["ancre"])
    return graphe


def _finir_ltx(graphe: dict[str, Any], images: int, *, tuile_choisie: bool) -> None:
    """La durée, puis ce que l'image de fin et la voix changent au câblage."""
    from backend.studio.gabarits import recouvrement_spatial, tuile_spatiale

    c = graphe["vide"]["inputs"]
    c["length"] = graphe["son_vide"]["inputs"]["frames_number"] = images
    decode = graphe["decode"]["inputs"]
    # Un seul bloc dans le temps : chaque couture temporelle se voit comme un scintillement (compté à l'œil par l'opérateur, HOS-207).
    # La mémoire se regagne sur la tuile de l'image, dont la couture ne bouge pas.
    if not tuile_choisie:
        decode["tile_size"] = tuile_spatiale(c["width"], c["height"], images)
        decode["overlap"] = recouvrement_spatial(decode["tile_size"])
    decode |= {"temporal_size": 4096, "temporal_overlap": 8}
    if "guide_fin" in graphe:
        graphe["guidage"]["inputs"] |= {"positive": ["guide_fin", 0], "negative": ["guide_fin", 1]}
        graphe["av"]["inputs"]["video_latent"] = ["guide_fin", 2]
        decode["samples"] = ["rogne", 2]  # l'image de fin voyage dans des images de plus, à retirer avant le décodage
    if "voix_fixe" in graphe:
        duree = round(images / CADENCE, 3)
        graphe["voix_silence"]["inputs"]["duration"] = graphe["voix_plan"]["inputs"]["duration"] = duree
        graphe["av"]["inputs"]["audio_latent"] = ["voix_fixe", 0]
        graphe.pop("son_vide", None)


def _moitie(cote: Any) -> int:
    """La moitié d'un côté du plan, au multiple de 16 le plus proche (544 → 272, 960 → 480)."""
    return max(16, round(int(cote) / 32) * 16)


def _inserer_loras(graphe: dict[str, Any], apres: str, loras: list[tuple[str, float]]) -> None:
    consommateurs = [(n, k) for n in graphe.values() for k, v in n["inputs"].items() if v == [apres, 0]]
    precedent: list[Any] = [apres, 0]
    for i, (fichier, force) in enumerate(loras):
        graphe[f"lora_{i}"] = {"class_type": "LoraLoaderModelOnly",
                               "inputs": {"model": precedent, "lora_name": fichier, "strength_model": force}}
        precedent = [f"lora_{i}", 0]
    for noeud, entree in consommateurs:
        noeud["inputs"][entree] = precedent


def _fichiers(racine: str, dossier: str, motif: str) -> list[str]:
    """Les fichiers d'un dossier de `models` qui conviennent, nommés comme ComfyUI les nomme."""
    base = os.path.join(racine, dossier) if racine else ""
    trouves = []
    for d, _, noms in os.walk(base, followlinks=True) if base and os.path.isdir(base) else ():
        for f in noms:
            rel = os.path.relpath(os.path.join(d, f), base).replace(os.sep, "/")
            if f.lower().endswith((".safetensors", ".gguf", ".pt", ".pth")) and re.search(motif, rel, re.I):
                trouves.append(rel)
    return sorted(trouves, key=str.lower)


def presents(nom: str, graphe: dict[str, Any]) -> tuple[Reglage, ...]:
    """Les réglages dont le nœud existe dans ce graphe : le profil 8 Go en retire (`profil_leger`)."""
    return tuple(r for r in REGLAGES.get(nom, ()) if not r.cibles or any(n in graphe for n, _ in r.cibles))


def fiches(nom: str, graphe: dict[str, Any], modeles: str) -> dict[str, dict[str, Any]]:
    """Ce que l'écran dessine pour chaque réglage, défaut lu dans le fichier et choix lus sur le disque."""
    sortie: dict[str, dict[str, Any]] = {}
    for r in presents(nom, graphe):
        f = {k: v for k, v in asdict(r).items() if k not in ("nom", "cibles", "dossier", "motif") and v not in (None, "", ())}
        f["defaut"] = defaut(r, graphe)
        if r.dossier:
            f["choix"] = _fichiers(modeles, r.dossier, r.motif)
        sortie[r.nom] = f
    if nom == "h3_image_cle":
        sortie["echantillonneur"]["defaut"] = "lcm"
        sortie["echantillonneur"]["aide"] = "lcm est le réglage validé ; euler garde les gouttes et la micro-texture en gros plan."
    return sortie


def defaut(r: Reglage, graphe: dict[str, Any]) -> Any:
    if r.genre == "loras":
        return _defaut_loras(r)
    if r.cibles:
        noeud, entree = next(c for c in r.cibles if c[0] in graphe)
        return graphe[noeud]["inputs"][entree]
    if r.defaut is None:
        for n in graphe.values():
            if (n.get("_meta") or {}).get("title") == f"${r.nom}":
                return n["inputs"].get("value")
    return r.defaut


#: Ce qu'un plan enchaîné reçoit du plan dont il dépend : une image ou la vidéo elle-même.
ENCHAINEMENT = {"h3_brouillon": ("premiere_image", "image"), "ltx_video": ("premiere_image", "image"), "recavsr": ("video", "video"), "h3_visages": ("video", "video"),
                "krea2_retouche": ("scene", "image"), "krea2_passe": ("image", "image"),
                "kandinsky_image": ("image", "image"), "recavsr_image": ("image", "image")}

__all__ = ["ENCHAINEMENT", "REGLAGES", "Reglage", "ReglageInvalide", "TAILLES", "VARIANTES", "defaut", "fiches", "finir", "images_h3",
           "preparer", "presents", "valider"]
