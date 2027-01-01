"""Le correcteur de visages sur un plan long ou très grand : découpé en morceaux, recollé en un fichier (2026-12-13).

Le graphe `h3_visages` charge toute la vidéo d'un bloc, en flottants 32 bits, et la garde deux fois (images d'origine et
images recollées). Le 2026-12-13, le recollé de la Furie (430 images en 2176×3840) demandait ainsi ~43 Gio : la RAM de
31 Gio s'est remplie en 3 min, le GPU est resté à 0 %, et le rendu n'aurait jamais abouti. 124 images de la même taille
passaient (d1, 11 min 33).

Ici, un plan trop lourd devient plusieurs plans qui lisent chacun une plage d'images (`debut_image`, `images_max`). Deux
morceaux voisins se recouvrent de `RECOUVREMENT` images. Chaque morceau redessine le visage à sa façon : coupé net, le
visage sautait (image 99 de la Furie) ; fondu, il se dédoublait (deux paires d'yeux, 3,8 à 4,5 s). Donc chaque morceau
après le premier est **ancré** (`ancrer`) : il lit ses `RECOUVREMENT` premières images dans la sortie du morceau
précédent, déjà corrigée, et ne les redessine pas (masque de bruit à zéro), comme une continuation. Le recollage coupe à
`COUPE` images dans cette zone commune. Le dernier morceau recolle le tout, avec le son du plan d'origine.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from functools import lru_cache
from typing import Any, Optional

logger = logging.getLogger("hermes_os.studio.visages")

#: Les images d'un morceau, en flottants 32 bits : 124 images en 2176×3840 (~12 Gio) passaient, 430 (~43 Gio) non.
#: Ramené de 10 à 7 Gio le 2026-12-13 : un morceau ancré lit en plus 24 images du précédent, et à 107 images en
#: 2176×3840 systemd-oomd a tué ComfyUI (pic 22 Gio) ; le premier morceau, sans ancre, laissait déjà 0,5 Gio libre.
BUDGET_OCTETS = 7 * 2**30
#: Au-delà, le temps d'un morceau dépasse ce que la file accorde à un plan (17 min prévues pour 175 images à 512 px).
IMAGES_MAX = 175
IMAGES_MIN = 33
RECOUVREMENT = 24
#: La coupe du recollage, en images après le début du recouvrement : loin de sa fin, que le passage au latent (une
#: image latente pour plusieurs, masque élargi d'une) peut rendre au modèle.
COUPE = 8

_MEMES_COULEURS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"


def images_par_morceau(largeur: int, hauteur: int) -> int:
    par_image = max(1, largeur * hauteur * 3 * 4)
    return max(IMAGES_MIN, min(IMAGES_MAX, BUDGET_OCTETS // par_image))


def plages(total: int, par_morceau: int, recouvrement: int = RECOUVREMENT) -> list[tuple[int, int]]:
    """(début, nombre d'images) de chaque morceau ; un seul morceau si tout tient."""
    if total <= par_morceau:
        return [(0, total)]
    pas = par_morceau - recouvrement
    sortie: list[tuple[int, int]] = []
    debut = 0
    while True:
        if debut + par_morceau >= total:
            sortie.append((debut, total - debut))
            return sortie
        sortie.append((debut, par_morceau))
        debut += pas


def coupes(plages_: list[tuple[int, int]], total: int, recouvrement: int = RECOUVREMENT) -> list[tuple[int, int]]:
    """Ce que chaque morceau garde, en images de son propre fichier : de la coupe d'avant à celle d'après."""
    bornes = [0] + [d + min(COUPE, recouvrement // 2) for d, _ in plages_[1:]] + [total]
    return [(bornes[i] - d, bornes[i + 1] - d) for i, (d, _) in enumerate(plages_)]


def decouper(bruts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remplace chaque plan `h3_visages` trop lourd par ses morceaux. Une plage déjà choisie à l'écran est respectée."""
    from backend.studio.continuation import _chemin_de, _sonde

    sortie: list[dict[str, Any]] = []
    for i, b in enumerate(bruts):
        b = dict(b or {})
        p = dict(b.get("parametres") or {})
        if b.get("gabarit") != "h3_visages" or p.get("debut_image") or p.get("images_max") or p.get("visages_de"):
            sortie.append(b)
            continue
        chemin = _chemin_de(str(p.get("video") or ""))
        info = _sonde(chemin) if chemin else {}
        total = int(info.get("images") or 0)
        morceaux = plages(total, images_par_morceau(int(info.get("largeur") or 0), int(info.get("hauteur") or 0)))
        if not chemin or total <= 0 or len(morceaux) == 1:
            sortie.append(b)
            continue
        ident = str(b.get("identifiant") or f"visages_{i}")
        # Un préfixe neuf : le morceau suivant lit la sortie du précédent par son nom prévu (`…_m<k>_00001.mp4`).
        prefixe = f"{p.get('prefixe') or 'Studio-sans-projet/visages/visages'}_{time.strftime('%d%H%M%S')}"
        noms = [f"{ident}_m{k}" for k in range(1, len(morceaux) + 1)]
        for k, (debut, nombre) in enumerate(morceaux):
            q = {**p, "debut_image": debut, "images_max": nombre, "visages_de": ident, "visages_source": chemin,
                 "prefixe": f"{prefixe}_m{k + 1}"}
            if k:
                q["visages_ancre"] = morceaux[k - 1][1]  # images du morceau précédent
            if k == len(morceaux) - 1:
                q["visages_morceaux"] = noms
            sortie.append({**b, "identifiant": noms[k], "parametres": q})
    return sortie


#: Une image sur six : un visage reste rarement moins d'un quart de seconde, et la réponse tient en quelques secondes.
PAS_REPERAGE = 6


@lru_cache(maxsize=64)
def _detecter(chemin: str, _modifie: float, confiance: float, debut: int, nombre: int, pas: int) -> Optional[dict[str, Any]]:
    from backend.studio import emplacements

    python = os.environ.get("HERMES_COMFYUI_PYTHON", "").strip()
    modele = os.path.join(emplacements.modeles_comfy() or "", "ultralytics", "segm", "face_yolov8n.pt")
    if not python or not os.path.isfile(modele):
        return None
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "detection_visages.py")
    try:
        r = subprocess.run([python, "-I", script, chemin, modele, str(confiance), str(debut), str(nombre), str(pas)],
                           capture_output=True, text=True, timeout=300, encoding="utf-8", errors="replace")
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        logger.warning("repérage des visages impossible", exc_info=True)
        return None


def reperer(parametres: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Les visages de la plage à corriger, avec le détecteur et le seuil du graphe ; `None` si on n'a pas pu regarder.

    `corriges` : les images où la correction changera quelque chose, compte tenu des seuils de taille quand « quelle
    que soit sa taille » est décoché (même calcul que le nœud de fondu, sur la hauteur ramenée à 1080).
    """
    from backend.studio.continuation import _chemin_de

    chemin = _chemin_de(str(parametres.get("video") or ""))
    if not chemin:
        return None
    confiance = float(parametres.get("confiance") or 0.35)
    plage = int(parametres.get("debut_image") or 0), int(parametres.get("images_max") or 0)
    d = _detecter(chemin, os.path.getmtime(chemin), confiance, *plage, PAS_REPERAGE)
    if d and d["images"] and not d["visages"]:
        # « Aucun visage » empêche un rendu : on ne l'affirme qu'après avoir regardé chaque image.
        d = _detecter(chemin, os.path.getmtime(chemin), confiance, *plage, 1)
    if not d or not d["images"]:
        return None
    tailles = [t for _, t in d["visages"]]
    limite = float("inf")
    if parametres.get("tous_les_visages") is False:
        limite = float(parametres.get("aucune_au_dessus") or 180) * d["hauteur"] / 1080
    return {"images": d["images"], "avec_visage": len(tailles), "mini": min(tailles, default=0), "maxi": max(tailles, default=0),
            "corriges": sum(t < limite for t in tailles), "limite": limite}


def rien_a_corriger(parametres: dict[str, Any]) -> str:
    """Pourquoi ce rendu ne changerait rien, ou `""` (y compris quand on n'a pas pu regarder)."""
    v = reperer(parametres)
    if not v or v["corriges"]:
        return ""
    if not v["avec_visage"]:
        return ("aucun visage détecté dans les images à corriger : rien ne changerait. Baisse le seuil de détection "
                "si le visage est flou ou de profil.")
    return (f"tous les visages ({v['mini']} à {v['maxi']} px) dépassent {v['limite']:.0f} px, la taille au-dessus de laquelle "
            "rien n'est corrigé : coche « Corriger le visage quelle que soit sa taille » pour les redessiner.")


def sortie_prevue(prefixe: str) -> str:
    """Le fichier qu'écrira VHS pour ce préfixe neuf (sans son : le son vient de la source)."""
    from backend.studio import emplacements
    return os.path.join(emplacements.generations(), f"{prefixe}_00001.mp4")


def ancrer(graphe: dict[str, Any], images_precedent: int, recouvrement: int = RECOUVREMENT) -> dict[str, Any]:
    """Les `recouvrement` premières images viennent du morceau précédent, corrigées, et gardent leur latent tel quel.

    `vid` (la source) est déjà réglé sur la plage du morceau ; on le décale du recouvrement, on met devant les dernières
    images du précédent, et on met à zéro le masque de bruit de ces images. Le son reste celui de la source."""
    v = graphe["vid"]["inputs"]
    debut, nombre = int(v.get("skip_first_frames") or 0), int(v.get("frame_load_cap") or 0)
    prefixe = str(graphe["p_prefixe"]["inputs"]["value"])
    m = re.search(r"_m(\d+)$", prefixe)
    if not m or int(m.group(1)) < 2 or nombre <= recouvrement:
        raise ValueError(f"morceau à ancrer mal nommé ou trop court : {prefixe}, {nombre} images")
    precedent = sortie_prevue(f"{prefixe[: m.start()]}_m{int(m.group(1)) - 1}")
    if not os.path.isfile(precedent):
        # Le précédent n'avait aucun visage (`sans_visage`) : ses images sont celles de la source, rien à raccorder.
        return graphe
    graphe["vid_son"] = {"class_type": "VHS_LoadVideo", "inputs": dict(v)}
    v["skip_first_frames"], v["frame_load_cap"] = debut + recouvrement, nombre - recouvrement
    graphe["prec"] = {"class_type": "VHS_LoadVideoPath", "inputs": {
        "video": precedent, "force_rate": 0, "custom_width": 0, "custom_height": 0, "frame_load_cap": recouvrement,
        "skip_first_frames": images_precedent - recouvrement, "select_every_nth": 1, "format": "AnimateDiff"}}
    graphe["base"] = {"class_type": "ImageBatch", "inputs": {"image1": ["prec", 0], "image2": ["vid", 0]}}
    for nid, noeud in list(graphe.items()):
        if nid in ("base", "prec", "vid_son"):
            continue
        for cle, lien in noeud.get("inputs", {}).items():
            if lien == ["vid", 0]:
                noeud["inputs"][cle] = ["base", 0]
            elif lien == ["vid", 2]:
                noeud["inputs"][cle] = ["vid_son", 2]
    cadre = graphe["crop"]["inputs"]["canvas_width"]
    graphe["m_img"] = {"class_type": "MaskToImage", "inputs": {"mask": ["masque", 0]}}
    graphe["m_fin"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["m_img", 0], "batch_index": recouvrement,
                                                                   "length": nombre - recouvrement}}
    graphe["m_zero"] = {"class_type": "EmptyImage", "inputs": {"width": cadre, "height": graphe["crop"]["inputs"]["canvas_height"],
                                                                "batch_size": recouvrement, "color": 0}}
    graphe["m_cat"] = {"class_type": "ImageBatch", "inputs": {"image1": ["m_zero", 0], "image2": ["m_fin", 0]}}
    graphe["m_ancre"] = {"class_type": "ImageToMask", "inputs": {"image": ["m_cat", 0], "channel": "red"}}
    graphe["net"]["inputs"]["masks"] = ["m_ancre", 0]
    return graphe


def _sortie_du_plan(fichiers: list[str]) -> Optional[str]:
    """Le plan corrigé, pas le recadrage du visage (`_visage_`) ; avec son de préférence."""
    videos = [f for f in fichiers or [] if f.endswith(".mp4") and "_visage_" not in os.path.basename(f) and os.path.isfile(f)]
    return next((f for f in videos if f.endswith("-audio.mp4")), videos[0] if videos else None)


#: Le message du recadreur quand une plage n'a aucun visage (Furie, images 383 à 430, 2026-12-13) : rien à corriger.
SANS_VISAGE = "No face detected"


def sans_visage(plan: Any, erreur: str) -> bool:
    """Un morceau sans visage n'est pas un échec : sa plage garde ses images d'origine au recollage."""
    p = getattr(plan, "parametres", None) or {}
    if getattr(plan, "gabarit", "") != "h3_visages" or not p.get("visages_de") or SANS_VISAGE not in erreur:
        return False
    plan.parametres = {**p, "visages_sans_visage": True}  # lu par `recoller_si_morceaux` dans la recette
    return True


def recoller(source: str, morceaux: list[Optional[str]], plages_: list[tuple[int, int]], sortie: str) -> dict[str, Any]:
    """Un morceau à `None` (aucun visage) est repris tel quel dans la source."""
    from backend.studio.continuation import _sonde
    from backend.studio.relecteur import ffmpeg

    ff = ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg introuvable")
    total = plages_[-1][0] + plages_[-1][1]
    gardes = coupes(plages_, total)
    entrees: list[str] = []
    filtres: list[str] = []
    for k, (chemin, (a, z), (d, _)) in enumerate(zip(morceaux, gardes, plages_)):
        entrees += ["-i", chemin or source]
        if not chemin:
            a, z = a + d, z + d
        filtres.append(f"[{k}:v]{_MEMES_COULEURS},trim=start_frame={a}:end_frame={z},setpts=PTS-STARTPTS[v{k}]")
    n = len(morceaux)
    filtres.append("".join(f"[v{k}]" for k in range(n)) + f"concat=n={n}:v=1:a=0[v]")
    commande = [ff, "-v", "error", "-y", *entrees, "-i", source, "-filter_complex", ";".join(filtres), "-map", "[v]"]
    if _sonde(source).get("son"):
        commande += ["-map", f"{n}:a:0", "-c:a", "aac", "-b:a", "192k"]
    provisoire = sortie + ".partiel.mp4"
    commande += ["-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-r", "24", "-colorspace", "bt709",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", "-frames:v", str(total), provisoire]
    r = subprocess.run(commande, capture_output=True, text=True, timeout=3600, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-400:])
    images = int(_sonde(provisoire).get("images") or 0)
    if images < total - 1:
        os.remove(provisoire)
        raise RuntimeError(f"recollé incomplet : {images} images sur {total}")
    os.replace(provisoire, sortie)
    return {"chemin": sortie, "images": images, "raccords_image": [d + min(COUPE, RECOUVREMENT // 2) for d, _ in plages_[1:]]}


def recoller_si_morceaux(plan: Any) -> None:
    """Après le dernier morceau : recolle les morceaux en un fichier ajouté à ceux du plan. Jamais bloquant."""
    from backend.studio import rendus
    from backend.studio.continuation import _ajouter_raison

    p = getattr(plan, "parametres", None) or {}
    noms = p.get("visages_morceaux")
    if getattr(plan, "gabarit", "") != "h3_visages" or not noms:
        return
    try:
        recettes = {r.get("identifiant"): r for r in rendus.lire()}
        fichiers, plages_ = [], []
        for nom in noms:
            r = recettes.get(nom) if nom != plan.identifiant else {"fichiers": plan.fichiers, "parametres": p}
            f = _sortie_du_plan((r or {}).get("fichiers") or [])
            if not f and ((r or {}).get("parametres") or {}).get("visages_sans_visage"):
                f = None
            elif not f:
                _ajouter_raison(plan, f"recollage des visages : morceau {nom} introuvable")
                return
            q = (r or {}).get("parametres") or {}
            fichiers.append(f)
            plages_.append((int(q.get("debut_image") or 0), int(q.get("images_max") or 0)))
        rendus_ = [f for f in fichiers if f]
        if not rendus_:
            _ajouter_raison(plan, "recollage des visages : aucun morceau n'avait de visage")
            return
        base = os.path.join(os.path.dirname(rendus_[-1]), os.path.basename(str(p.get("prefixe") or "visages")))
        base = base[: -len(f"_m{len(noms)}")] if base.endswith(f"_m{len(noms)}") else base
        r = recoller(str(p["visages_source"]), fichiers, plages_, f"{base}_complet.mp4")
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as e:
        _ajouter_raison(plan, f"recollage des visages : {str(e)[:160]}")
        return
    plan.fichiers.append(r["chemin"])
    _ajouter_raison(plan, f"{len(noms)} morceaux recollés, {r['images']} images, coupes aux images "
                    + ", ".join(str(x) for x in r["raccords_image"]))
