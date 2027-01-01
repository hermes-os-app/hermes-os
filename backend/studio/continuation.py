"""Continuation sans couture (méthode Seed Hunter v3.5 de FoxFur, validée par l'opérateur le 2026-12-12).

Les N dernières images de la partie choisie du clip source ouvrent le nouveau rendu, qui les redessine puis continue.
Ici, ce qui manquait à la prolongation existante : la consigne qui dit au modèle que le début est « déjà filmé », et le
recollage en un seul fichier, source jusqu'au début du recouvrement puis nouveau rendu.

Recoller ne réencode la source qu'une fois, depuis le fichier d'origine. Pour enchaîner plusieurs continuations, repartir
des morceaux d'origine, jamais d'une vidéo déjà recollée : chaque passage la réencode en entier (FoxFur, 13:00).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any, Optional

IMAGES_PAR_SECONDE = 24

#: Tous les morceaux lus comme du BT.709 en plage TV, sans conversion. Le 2026-12-12, le clip de la Furie était étiqueté
#: BT.709 et sa suite agrandie (ReCaVSR) sans étiquette : ffmpeg convertissait la suite au recollage, l'assombrissait
#: et mangeait la moitié du calage des couleurs. H3 et ReCaVSR écrivent tous deux du BT.709.
_MEMES_COULEURS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"


def consigne_de_continuation(consigne: str, recouvrement: int) -> str:
    """Un seul plan continu ; le début est occupé par le recouvrement, la suite commence à « At 00:0X.000 »."""
    if re.search(r"\bAt 00:\d\d", consigne):
        return consigne  # l'opérateur a déjà placé son repère
    debut = recouvrement / IMAGES_PAR_SECONDE
    if "[Shot 1]" in consigne:
        # Consigne structurée de H3 (subject_definitions, summary, detailed_description) : le repère va dans le plan,
        # le reste garde sa place.
        return consigne.replace("[Shot 1]", f"[Shot 1] One single continuous shot from beginning to end, with no cut. The "
                                f"first {debut:.3f} seconds continue the previous moment exactly as it already was. "
                                f"At 00:{debut:06.3f},", 1)
    return (f"One single continuous shot from beginning to end, with no cut. The first {debut:.3f} seconds continue the "
            f"previous moment exactly as it already was. At 00:{debut:06.3f}, {consigne.strip()}")


def _sonde(source: str) -> dict[str, Any]:
    from backend.studio.relecteur import ffmpeg
    ff = ffmpeg() or "ffmpeg"
    probe = os.path.join(os.path.dirname(ff), "ffprobe") if os.path.isabs(ff) else "ffprobe"
    sortie = subprocess.run([probe, "-v", "error", "-show_entries", "stream=codec_type,width,height,nb_frames,r_frame_rate",
                             "-of", "json", source], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace").stdout
    flux = json.loads(sortie or "{}").get("streams") or []
    video = next((f for f in flux if f.get("codec_type") == "video"), {})
    return {"largeur": int(video.get("width") or 0), "hauteur": int(video.get("height") or 0),
            "images": int(video.get("nb_frames") or 0), "son": any(f.get("codec_type") == "audio" for f in flux)}


def recoller(source: str, nouveau: str, sortie: str, *, recouvrement: int, debut_s: float = 0.0,
             fin_s: float = 0.0, seulement_nouveau: bool = False, a_la_taille_de_la_suite: bool = False) -> dict[str, Any]:
    """Source [début, fin − recouvrement) puis le nouveau rendu entier, en un encodage, à la taille de la source.

    Le nouveau rendu est agrandi à la taille de la source s'il est plus petit (lanczos) : le raccord y gagne, pas le
    détail. Pour le détail, agrandir d'abord la suite (ReCaVSR) puis recoller avec `/studio/continuation/stitch`."""
    from backend.studio.relecteur import ffmpeg

    ff = ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg introuvable")
    s, n = _sonde(source), _sonde(nouveau)
    total = s["images"]
    premier = max(0, round(debut_s * IMAGES_PAR_SECONDE))
    dernier = min(total, round(fin_s * IMAGES_PAR_SECONDE)) if fin_s else total
    raccord = dernier - recouvrement  # première image de la source remplacée par le nouveau rendu
    if raccord <= premier and not seulement_nouveau:
        raise ValueError(f"la partie choisie ({dernier - premier} images) ne dépasse pas le recouvrement ({recouvrement})")
    # Par défaut à la taille du clip ; une suite de même taille n'est pas touchée. `a_la_taille_de_la_suite` ramène au
    # contraire le clip à la taille de la suite (recoller des brouillons sans agrandissement, demande du 2026-12-12).
    l, h = (n["largeur"], n["hauteur"]) if a_la_taille_de_la_suite else (s["largeur"], s["hauteur"])
    echelle = f"{_MEMES_COULEURS},scale={l}:{h}:flags=lanczos,setsar=1"
    entrees = ["-i", source, "-i", nouveau]
    filtres = []
    calage = None
    if seulement_nouveau:
        filtres.append(f"[1:v]{echelle},fps={IMAGES_PAR_SECONDE}[v]")
        filtres.append("[1:a]aresample=48000[a]" if n["son"] else
                       f"anullsrc=r=48000:cl=stereo,atrim=duration={n['images'] / IMAGES_PAR_SECONDE}[a]")
    else:
        t0, t1 = premier / IMAGES_PAR_SECONDE, raccord / IMAGES_PAR_SECONDE
        filtres.append(f"[0:v]trim=start_frame={premier}:end_frame={raccord},setpts=PTS-STARTPTS,{echelle}[v0]")  # noqa
        calage = calage_couleurs(source, dernier, nouveau, recouvrement)
        couleur = ""
        if calage:
            couleur = _filtre_calage(calage, recouvrement)
        filtres.append(f"[1:v]{echelle},setpts=PTS-STARTPTS{couleur}[v1]")
        # L'image change au raccord, le son au bout de la partie gardée : le 2026-12-12, couper le son du clip au
        # raccord (4,25 s) coupait la fin de la réplique de la Furie (voix jusqu'à 4,8 s). Le son de la suite ne
        # reprend qu'après son recouvrement, fondus de 30 ms pour éviter le clic.
        t2 = dernier / IMAGES_PAR_SECONDE
        recouvre = recouvrement / IMAGES_PAR_SECONDE
        reste = max(0.0, n["images"] / IMAGES_PAR_SECONDE - recouvre)
        filtres.append(f"[0:a]atrim={t0}:{t2},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                       f"afade=t=out:st={max(0.0, t2 - t0 - 0.03):.3f}:d=0.03[a0]" if s["son"] else
                       f"anullsrc=r=48000:cl=stereo,atrim=duration={t2 - t0}[a0]")
        filtres.append(f"[1:a]atrim={recouvre}:{recouvre + reste},asetpts=PTS-STARTPTS,aresample=48000,"
                       f"aformat=channel_layouts=stereo,afade=t=in:d=0.03[a1]" if n["son"] else
                       f"anullsrc=r=48000:cl=stereo,atrim=duration={reste}[a1]")
        filtres.append("[v0][v1]concat=n=2:v=1:a=0[v]")
        filtres.append("[a0][a1]concat=n=2:v=0:a=1[a]")
    os.makedirs(os.path.dirname(sortie) or ".", exist_ok=True)
    provisoire = f"{sortie}.part.mp4"
    r = subprocess.run([ff, "-v", "error", *entrees, "-filter_complex", ";".join(filtres), "-map", "[v]", "-map", "[a]",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(IMAGES_PAR_SECONDE),
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-y", provisoire],
                       capture_output=True, text=True, timeout=1800, encoding="utf-8", errors="replace")
    if r.returncode or not os.path.isfile(provisoire):
        raise RuntimeError(f"recollage impossible : {r.stderr[-400:]}")
    os.replace(provisoire, sortie)
    return {"chemin": sortie, "raccord_image": 0 if seulement_nouveau else raccord - premier,
            "raccord_s": 0.0 if seulement_nouveau else (raccord - premier) / IMAGES_PAR_SECONDE,
            "agrandi": (n["largeur"], n["hauteur"]) != (l, h), "taille": [l, h],
            "calage": "" if seulement_nouveau or not calage else f"luminance {calage[1][0]:+.1f}"}


def nom_de_sortie(suite: str, a_la_taille_de_la_suite: bool = False) -> str:
    """`<suite>_recolle.mp4` (ou `_recolle_suite.mp4`), numéroté s'il existe déjà : le 2026-12-12, un recollage manuel à la
    taille de la suite avait écrasé le recollé automatique en 2176×3840."""
    base = re.sub(r"(-audio)?\.mp4$", "_recolle_suite" if a_la_taille_de_la_suite else "_recolle", suite)
    chemin, i = f"{base}.mp4", 2
    while os.path.exists(chemin):
        chemin, i = f"{base}_{i}.mp4", i + 1
    return chemin


def est_recolle(chemin: str) -> bool:
    """Un fichier écrit par `nom_de_sortie`, ou sa copie déposée dans ComfyUI."""
    return re.search(r"_recolle(_suite)?(_\d+)?(_[0-9a-f]{8})?\.mp4$", os.path.basename(chemin)) is not None


def _chemin_de(valeur: str) -> Optional[str]:
    """Un clip nommé par la recette : chemin absolu, ou nom déposé dans l'entrée de ComfyUI."""
    if not valeur:
        return None
    if os.path.isabs(valeur) and os.path.isfile(valeur):
        return valeur
    from backend.studio.routes import DOSSIER_ENTREE_COMFY
    candidat = os.path.join(DOSSIER_ENTREE_COMFY or "", os.path.basename(valeur))
    return candidat if os.path.isfile(candidat) else None


def _ajouter_raison(plan: Any, texte: str) -> None:
    plan.raison = (plan.raison + " · " if plan.raison else "") + texte


def _avec_son(fichiers: list[str]) -> Optional[str]:
    sons = [f for f in fichiers if f.endswith("-audio.mp4")]
    return (sons or [f for f in fichiers if f.endswith(".mp4")] or [None])[-1]


def _recettes() -> dict[str, dict[str, Any]]:
    from backend.studio import rendus
    return rendus.par_fichier()


def _jumeaux(chemin: str) -> list[str]:
    """Un rendu H3 sort en deux fichiers, muet et `-audio` : une recette nomme l'un ou l'autre."""
    muet = re.sub(r"-audio\.mp4$", ".mp4", chemin)
    return [os.path.realpath(c) for c in {chemin, muet, re.sub(r"\.mp4$", "-audio.mp4", muet)}]


def origine(chemin: str, recettes: dict[str, dict[str, Any]]) -> str:
    """Le rush d'origine d'une copie déposée dans l'entrée de ComfyUI (`studio_<nom>_<empreinte>`, `file_de_nuit.deposer`) :
    la recette d'un brouillon nomme la copie, la chaîne doit continuer par l'original."""
    import hashlib
    m = re.match(r"studio_(.+)_([0-9a-f]{8})(\.\w+)$", os.path.basename(chemin))
    if not m:
        return chemin
    base, marque = m.group(1), m.group(2)
    for candidat in recettes:
        nom, _ = os.path.splitext(os.path.basename(candidat))
        if nom[:60] == base and os.path.isfile(candidat) and hashlib.sha1(
                f"{candidat}:{os.path.getmtime(candidat)}".encode()).hexdigest()[:8] == marque:
            return candidat
    return chemin


def chaine_de(clip: str, recettes: Optional[dict[str, dict[str, Any]]] = None, _profondeur: int = 0) -> tuple[list[str], list[int]]:
    """Les morceaux d'origine qui mènent à `clip`, et leurs recouvrements. Un clip qui est lui-même une continuation
    rend toute sa chaîne : on recolle depuis les morceaux, jamais depuis un fichier déjà recollé (FoxFur, 13:00).

    La chaîne se remonte par les recettes : le « Clip à prolonger » de chaque brouillon, et pour un clip agrandi par le
    Studio, le morceau qu'il agrandit (sa version agrandie est reprise à l'assemblage)."""
    recettes = _recettes() if recettes is None else recettes
    if _profondeur > 30:
        return [clip], []
    clip = origine(clip, recettes)
    r = next((recettes[c] for c in _jumeaux(clip) if c in recettes), None) or {}
    p = r.get("parametres") or {}
    if r.get("workflow") == "recavsr" and p.get("agrandit") and os.path.isfile(str(p["agrandit"])):
        return chaine_de(str(p["agrandit"]), recettes, _profondeur + 1)
    if est_recolle(clip):
        # Un recollé porte déjà tout depuis le début. Le garder comme morceau donnait A + (A+B) + C, et le double à chaque
        # suite (2026-12-14) : la chaîne repart du rush qu'il a ajouté. Sans ce rush, ou si sa source a été découpée, il
        # vaut pour un seul morceau.
        rush = _avec_son([f for f in r.get("fichiers") or [] if not est_recolle(f)])
        if rush and not p.get("recoller_seulement_nouveau") and not float(p.get("suite_debut_s") or 0) \
                and not float(p.get("suite_fin_s") or 0):
            morceaux, recouvrements = chaine_de(rush, recettes, _profondeur + 1)
            if all(os.path.isfile(x) for x in morceaux):
                return morceaux, recouvrements
        return [clip], []
    m = p.get("continuation_morceaux")
    if m and isinstance(m, list):
        avant, recouvrements = list(m[:-1]), list(p.get("continuation_recouvrements") or [])
        # Les recettes écrites du 12 au 16 décembre nomment des recollés : le dernier contient tout ce qui le précède.
        i = next((i for i in reversed(range(len(avant))) if est_recolle(avant[i])), None)
        if i is not None:
            debut, r_debut = chaine_de(avant[i], recettes, _profondeur + 1)
            avant, recouvrements = [*debut, *avant[i + 1:]], [*r_debut, *recouvrements[i:]]
        return [*avant, clip], recouvrements
    if r.get("workflow") == "h3_brouillon" and p.get("suite") and not float(p.get("suite_debut_s") or 0) \
            and not float(p.get("suite_fin_s") or 0):
        precedent = _chemin_de(str(p["suite"]))
        if precedent:
            precedent = origine(precedent, recettes)
            morceaux, recouvrements = chaine_de(precedent, recettes, _profondeur + 1)
            return [*morceaux, clip], [*recouvrements, int(p.get("recouvrement_images") or 22)]
    return [clip], []


def agrandi_de(morceau: str, recettes: Optional[dict[str, dict[str, Any]]] = None) -> Optional[str]:
    """La version agrandie d'un morceau, faite par le Studio pour une continuation (`agrandit` dans sa recette)."""
    recettes = _recettes() if recettes is None else recettes
    cibles = set(_jumeaux(morceau))
    for chemin, r in recettes.items():
        if r.get("workflow") == "recavsr" and os.path.realpath(str(r.get("parametres", {}).get("agrandit") or "")) in cibles \
                and os.path.isfile(chemin):
            return chemin
    return None


def _assembler(plan: Any, morceaux: list[str], recouvrements: list[int], nouveau: str, *, taille_suite: bool) -> None:
    """Recolle la chaîne d'un brouillon et la note dans sa recette, pour la continuation suivante."""
    plan.parametres["continuation_morceaux"] = morceaux
    plan.parametres["continuation_recouvrements"] = recouvrements
    if taille_suite:
        n = _sonde(nouveau)
        r = recoller_chaine(morceaux, recouvrements, nom_de_sortie(nouveau, True), taille=(n["largeur"], n["hauteur"]))
        plan.fichiers.append(r["chemin"])
        _ajouter_raison(plan, f"recollé ({len(morceaux)} morceaux) à la taille de la suite"
                        + (f", couleurs calées ({r['calage']})" if r.get("calage") else ""))
        return
    _assembler_avec(plan, morceaux, recouvrements, nouveau, {})


def recoller_si_continuation(plan: Any) -> None:
    """Après un brouillon qui prolonge un clip, ou l'agrandissement de ce brouillon : ajoute le fichier recollé aux
    fichiers du plan. Jamais bloquant : un recollage raté se lit dans la raison du plan, le rendu reste."""
    p = getattr(plan, "parametres", None) or {}
    try:
        if getattr(plan, "gabarit", "") == "recavsr" and p.get("continuation_de"):
            _apres_agrandissement(plan)
            return
        if getattr(plan, "gabarit", "") != "h3_brouillon" or not p.get("suite") or p.get("recoller") is False:
            return
        source = _chemin_de(str(p.get("suite_origine") or p["suite"]))
        nouveau = _avec_son(plan.fichiers)
        if not source or not nouveau:
            _ajouter_raison(plan, "recollage : clip source introuvable")
            return
        recouvrement = int(p.get("recouvrement_images") or 22)
        if p.get("recoller_apres_agrandissement"):
            # La chaîne est retenue ici ; l'agrandissement qui suit (plan `…_agrandi`) recolle.
            morceaux, recouvrements = chaine_de(source)
            p["continuation_morceaux"] = [*morceaux, nouveau]
            p["continuation_recouvrements"] = [*recouvrements, recouvrement]
            _ajouter_raison(plan, "recollage après l'agrandissement de la suite")
            return
        decoupe = float(p.get("suite_debut_s") or 0) or float(p.get("suite_fin_s") or 0)
        morceaux, recouvrements = chaine_de(source)
        if len(morceaux) > 1 and not decoupe and not p.get("recoller_seulement_nouveau"):
            _assembler(plan, [*morceaux, nouveau], [*recouvrements, recouvrement], nouveau,
                       taille_suite=p.get("recoller_taille") == "suite")
            return
        r = recoller(source, nouveau, nom_de_sortie(nouveau, p.get("recoller_taille") == "suite"), recouvrement=recouvrement,
                     debut_s=float(p.get("suite_debut_s") or 0), fin_s=float(p.get("suite_fin_s") or 0),
                     seulement_nouveau=bool(p.get("recoller_seulement_nouveau")),
                     a_la_taille_de_la_suite=p.get("recoller_taille") == "suite")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        _ajouter_raison(plan, f"recollage : {str(e)[:160]}")
        return
    plan.fichiers.append(r["chemin"])
    if not decoupe and not p.get("recoller_seulement_nouveau"):
        p["continuation_morceaux"] = [source, nouveau]
        p["continuation_recouvrements"] = [recouvrement]
    _ajouter_raison(plan, f"recollé, raccord à {r['raccord_s']:.2f} s (image {r['raccord_image']})"
                    + (f", couleurs calées ({r['calage']})" if r.get("calage") else "")
                    + (" ; suite étirée à la taille du clip, sans ReCaVSR" if r["agrandi"] else ""))


def _apres_agrandissement(plan: Any) -> None:
    """Le plan `…_agrandi` d'une continuation : retrouve le brouillon et sa chaîne, note ce qu'il agrandit, recolle."""
    from backend.studio import rendus
    p = plan.parametres
    brouillon = next((r for r in rendus.lire() if r.get("identifiant") == p["continuation_de"]), None)
    if not brouillon:
        _ajouter_raison(plan, "recollage : brouillon de la continuation introuvable")
        return
    piece = _avec_son(brouillon.get("fichiers") or [])
    bp = brouillon.get("parametres") or {}
    p["agrandit"] = piece
    morceaux = bp.get("continuation_morceaux")
    if not piece or not morceaux:
        _ajouter_raison(plan, "recollage : chaîne de la continuation introuvable")
        return
    # La recette de ce plan n'est écrite qu'après ce crochet : l'agrandi est passé tel quel.
    agrandi = next((f for f in plan.fichiers if f.endswith(".mp4")), None)
    entrees_agrandies = {os.path.realpath(piece): agrandi}
    _assembler_avec(plan, list(morceaux), list(bp.get("continuation_recouvrements") or []), piece, entrees_agrandies)


def _assembler_avec(plan: Any, morceaux: list[str], recouvrements: list[int], nouveau: str,
                    connus: dict[str, Optional[str]]) -> None:
    recettes = _recettes()
    cible = _sonde(morceaux[0])
    l, h = cible["largeur"], cible["hauteur"]
    entrees: list[Any] = []
    etires = 0
    for m in morceaux:
        info = _sonde(m)
        if (info["largeur"], info["hauteur"]) == (l, h):
            entrees.append(m)
            continue
        g = connus.get(os.path.realpath(m)) or agrandi_de(m, recettes)
        if g and (_sonde(g)["largeur"], _sonde(g)["hauteur"]) == (l, h):
            entrees.append((g, m))
        else:
            entrees.append(m)
            etires += 1
    r = recoller_chaine(entrees, recouvrements, nom_de_sortie(nouveau), taille=(l, h))
    plan.fichiers.append(r["chemin"])
    raccords = ", ".join(f"{x:.2f} s" for x in r["raccords_s"])
    _ajouter_raison(plan, f"recollé ({len(morceaux)} morceaux, {r['images'] / IMAGES_PAR_SECONDE:.1f} s), raccords à {raccords}"
                    + (f", couleurs calées ({r['calage']})" if r.get("calage") else "")
                    + (f" ; {etires} morceau(x) étiré(s) sans ReCaVSR" if etires else ""))


def _images_reduites(video: str, premiere: int, nombre: int, format_pixels: str = "rgb24") -> Any:
    import numpy as np
    from backend.studio.relecteur import ffmpeg
    l, h = 68, 120
    brut = subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-i", video, "-vf",
                           f"select='between(n\\,{premiere}\\,{premiere + nombre - 1})',{_MEMES_COULEURS},scale={l}:{h}",
                           "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", format_pixels, "-"],
                          capture_output=True, timeout=300).stdout
    if format_pixels == "yuv444p":  # planaire : Y, puis U, puis V
        return np.frombuffer(brut, np.uint8).reshape(-1, 3, h, l).transpose(0, 2, 3, 1).astype(np.float32)
    return np.frombuffer(brut, np.uint8).reshape(-1, h, l, 3).astype(np.float32)


def calage_couleurs(precedent: str, images_precedent: int, suivant: str, recouvrement: int) -> Optional[tuple[list[float], list[float]]]:
    """Gain et décalage par plan Y, U, V qui ramènent la suite sur le clip, mesurés sur le recouvrement : les mêmes instants
    filmés deux fois. Le 2026-12-12, la luminance tombait de 51,7 à 48,8 au raccord de la Furie. Bornés (±15 %, ±12)
    pour corriger une dérive de lumière sans repeindre un plan qui a vraiment changé."""
    import numpy as np
    # Mesuré et corrigé en YUV (Y, U, V) : un aller-retour par le RGB faisait perdre 0,9 de luminance au clip lui-même
    # et mangeait la moitié de la correction (essai du 2026-12-12).
    a = _images_reduites(precedent, images_precedent - recouvrement, recouvrement, "yuv444p")
    b = _images_reduites(suivant, 0, recouvrement, "yuv444p")
    if not len(a) or not len(b):
        return None
    gains, decalages = [], []
    for c in range(3):
        ma, sa = float(a[..., c].mean()), float(a[..., c].std())
        mb, sb = float(b[..., c].mean()), float(b[..., c].std())
        # Luminance : moyenne et contraste. Chromas : moyenne seule, leur écart-type trop faible donne des gains faux
        # (0,85 sur U le 2026-12-12, qui assombrissait la Furie au lieu de l'éclaircir).
        g = float(np.clip(sa / sb if sb > 1 else 1.0, 0.85, 1.15)) if c == 0 else 1.0
        gains.append(g)
        decalages.append(float(np.clip(ma - g * mb, -12 if c == 0 else -6, 12 if c == 0 else 6)))
    # Mesuré le 2026-12-12 sur la Furie : la suite démarre plus sombre et s'éclaircit pendant le recouvrement ; le
    # calage par la moyenne ramène le saut au raccord de 3,4 à 1,4 niveau de Y. Une correction en plus sur les
    # premières images, estompée par `eq`, assombrissait au lieu d'éclaircir : écartée.
    if all(abs(g - 1) < 0.01 for g in gains) and all(abs(d) < 1 for d in decalages):
        return None
    return gains, decalages


def _filtre_calage(calage: tuple[list[float], list[float]], recouvrement: int = 0) -> str:
    (gy, gu, gv), (dy, du, dv) = calage
    return f",lutyuv=y=val*{gy:.4f}+{dy:.2f}:u=val*{gu:.4f}+{du:.2f}:v=val*{gv:.4f}+{dv:.2f}"


def recoller_chaine(morceaux: list[Any], recouvrements: list[int], sortie: str, *,
                    taille: Optional[tuple[int, int]] = None, caler: bool = True) -> dict[str, Any]:
    """Plusieurs continuations bout à bout, depuis les morceaux d'origine, en un seul encodage (FoxFur, 13:00 : recoller
    sur une vidéo déjà recollée la réencode à chaque fois). `recouvrements[i]` : images reprises par `morceaux[i + 1]`.
    Un morceau peut être `(image, son)` : sa version agrandie avec le son du morceau d'origine.

    Image : chaque morceau s'arrête au début du recouvrement du suivant. Son : chaque morceau jusqu'à son bout, le
    suivant après son recouvrement. Taille : celle du premier morceau, ou `taille`. Couleurs : chaque suite calée sur
    le morceau qui la précède, d'après leur recouvrement."""
    from backend.studio.relecteur import ffmpeg

    ff = ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg introuvable")
    if len(morceaux) < 2 or len(recouvrements) != len(morceaux) - 1:
        raise ValueError("au moins deux morceaux, et un recouvrement entre chaque paire")
    paires = [(m, m) if isinstance(m, str) else (m[0], m[1]) for m in morceaux]
    infos = [_sonde(v) for v, _ in paires]
    sons = [_sonde(a)["son"] for _, a in paires]
    l, h = taille or (infos[0]["largeur"], infos[0]["hauteur"])
    entrees, filtres, raccords, position, calages = [], [], [], 0, []
    for i, ((video, audio), info) in enumerate(zip(paires, infos)):
        entrees += ["-i", video]
        iv = len(entrees) // 2 - 1
        ia = iv
        if audio != video:
            entrees += ["-i", audio]
            ia = len(entrees) // 2 - 1
        avant = recouvrements[i - 1] if i else 0
        apres = recouvrements[i] if i < len(recouvrements) else 0
        fin = info["images"] - apres
        if fin <= 0:
            raise ValueError(f"morceau {i + 1} : {info['images']} images, recouvrement suivant de {apres}")
        couleur = ""
        if caler and i:
            c = calage_couleurs(paires[i - 1][0], infos[i - 1]["images"], video, avant)
            if c:
                couleur = _filtre_calage(c, avant)
                calages.append(f"morceau {i + 1} : luminance {c[1][0]:+.1f}")
        filtres.append(f"[{iv}:v]trim=end_frame={fin},setpts=PTS-STARTPTS,{_MEMES_COULEURS},scale={l}:{h}:flags=lanczos,"
                       f"setsar=1,format=yuv420p{couleur}[v{i}]")
        debut_son, fin_son = avant / IMAGES_PAR_SECONDE, info["images"] / IMAGES_PAR_SECONDE
        filtres.append(f"[{ia}:a]atrim={debut_son}:{fin_son},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                       f"afade=t=in:d=0.03,afade=t=out:st={max(0.0, fin_son - debut_son - 0.03):.3f}:d=0.03[a{i}]"
                       if sons[i] else f"anullsrc=r=48000:cl=stereo,atrim=duration={fin_son - debut_son}[a{i}]")
        position += fin
        if i < len(recouvrements):
            raccords.append(position)
    n = len(paires)
    filtres.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]")
    filtres.append("".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]")
    os.makedirs(os.path.dirname(sortie) or ".", exist_ok=True)
    provisoire = f"{sortie}.part.mp4"
    r = subprocess.run([ff, "-v", "error", *entrees, "-filter_complex", ";".join(filtres), "-map", "[v]", "-map", "[a]",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(IMAGES_PAR_SECONDE),
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-y", provisoire],
                       capture_output=True, text=True, timeout=3600, encoding="utf-8", errors="replace")
    if r.returncode or not os.path.isfile(provisoire):
        raise RuntimeError(f"recollage impossible : {r.stderr[-400:]}")
    os.replace(provisoire, sortie)
    return {"chemin": sortie, "raccords_image": raccords, "raccords_s": [x / IMAGES_PAR_SECONDE for x in raccords],
            "images": position, "taille": [l, h], "calage": "; ".join(calages)}


def ajouter_agrandissements(bruts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Derrière chaque continuation dont le clip est plus grand que le brouillon, un plan ReCaVSR `…_agrandi` qui agrandit
    la suite à la taille du clip avant le recollage (2026-12-12 : la suite étirée de 544 à 2176 était plus douce que le
    clip au raccord). « Agrandir la suite avant de recoller » décoché, ou recollage à la taille de la suite : rien."""
    sortie: list[dict[str, Any]] = []
    for i, b in enumerate(bruts):
        b = dict(b or {})
        p = dict(b.get("parametres") or {})
        sortie.append(b)
        if b.get("gabarit") != "h3_brouillon" or not p.get("suite") or p.get("recoller") is False \
                or p.get("agrandir_suite") is False or p.get("recoller_taille") == "suite" or p.get("recoller_seulement_nouveau"):
            continue
        clip = _chemin_de(str(p["suite"]))
        if not clip:
            continue
        hauteur_plan = int(p.get("hauteur") or 960)
        h = _sonde(clip)["hauteur"]
        if h <= hauteur_plan * 1.05:
            continue
        b.setdefault("identifiant", f"continuation_{i}")
        p["recoller_apres_agrandissement"] = True
        b["parametres"] = p
        prefixe = str(p.get("prefixe") or "Studio-sans-projet/brouillons/continuation")
        sortie.append({"identifiant": f"{b['identifiant']}_agrandi", "gabarit": "recavsr", "consigne": "",
                       "depend_de": b["identifiant"], "projet": b.get("projet"),
                       "parametres": {"echelle": round(h / hauteur_plan * 4) / 4, "continuation_de": b["identifiant"],
                                      "prefixe": prefixe.replace("/brouillons/", "/agrandis/") + "_agrandi"}})
    return sortie
