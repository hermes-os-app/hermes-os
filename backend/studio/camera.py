"""Guider la caméra de H3 par un plateau Blender, depuis l'écran du Studio (2026-12-16, demande de l'opérateur).

La méthode est validée depuis le 2026-12-11 (montage-video §2 bis) : un rendu gris du lieu, un mannequin par personnage, la
caméra animée à la durée exacte du plan. H3 le reçoit en « Vidéo en référence » et en reprend le mouvement, la place et le
rythme. Il fallait jusqu'ici récrire un script par plan ; l'écran envoie maintenant une demande, et ce module la borne, la
fait rendre par Blender et vérifie ce qui en sort.

Les lieux sont des fichiers `.blend` du projet (`Projets/<projet>/plateau/`) ou des dossiers de `HERMES_STUDIO_PLATEAUX`.
Blender est lancé sans l'exécution automatique des scripts d'un fichier : un lieu récupéré ailleurs ne doit rien exécuter.
"""
from __future__ import annotations

import glob
import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any

from backend.studio import emplacements, projets

logger = logging.getLogger("hermes_os.studio.camera")

_SCRIPT = os.path.join(os.path.dirname(__file__), "blender", "scene_camera.py")
#: Un seul Blender à la fois : deux rendus de plateau se gêneraient, et le second écran attend quelques secondes.
_VERROU = threading.Lock()


def _bout(distance: float, angle: float, hauteur: float, vise: float = 1.2, pan: float = 0.0) -> dict[str, float]:
    return {"distance": distance, "angle": angle, "hauteur": hauteur, "vise": vise, "pan": pan}


#: Les mouvements proposés : d'où la caméra part et où elle arrive autour du personnage. `consigne` dit à H3, en anglais,
#: ce que la vidéo montre ; le cinquième élément de la méthode (vitesse) vient de la durée du plan.
MOUVEMENTS: dict[str, dict[str, Any]] = {
    "fixe": {"titre": "Fixe", "depart": _bout(4, 180, 1.5), "arrivee": _bout(4, 180, 1.5), "suivre": False,
             "consigne": "the camera is locked off"},
    "avant": {"titre": "Travelling avant", "depart": _bout(6, 180, 1.6), "arrivee": _bout(2.2, 180, 1.6, 1.45), "suivre": False,
              "consigne": "the camera pushes in slowly toward the character"},
    "arriere": {"titre": "Travelling arrière", "depart": _bout(2.2, 180, 1.6, 1.45), "arrivee": _bout(7, 180, 1.9), "suivre": False,
                "consigne": "the camera pulls back and reveals the place"},
    "dos": {"titre": "Suivre de dos", "depart": _bout(3.2, 10, 1.7, 1.3), "arrivee": _bout(3.2, 10, 1.7, 1.3), "suivre": True,
            "consigne": "the camera follows behind the character at shoulder height"},
    "cote": {"titre": "Suivre de côté", "depart": _bout(4, 90, 1.5), "arrivee": _bout(4, 90, 1.5), "suivre": True,
             "consigne": "the camera tracks sideways at the character's pace"},
    "orbite": {"titre": "Tourner autour", "depart": _bout(3.5, 120, 1.6), "arrivee": _bout(3.5, 240, 1.6), "suivre": True,
               "consigne": "the camera orbits around the character"},
    "grue": {"titre": "Monter en grue", "depart": _bout(3.5, 10, 1.6), "arrivee": _bout(6, 40, 6.5, 0.5), "suivre": True,
             "consigne": "the camera cranes up from behind the character to a high angle"},
    "descente": {"titre": "Descendre", "depart": _bout(6, 200, 6.5, 0.8), "arrivee": _bout(3, 180, 1.5, 1.4), "suivre": True,
                 "consigne": "the camera descends from a high angle to the character's eye level"},
    "pano": {"titre": "Balayer le lieu", "depart": _bout(3, 20, 1.6, 1.4, -35), "arrivee": _bout(3, 20, 1.6, 1.4, 35), "suivre": False,
             "consigne": "the camera pans across the place from left to right"},
}


class CameraImpossible(ValueError):
    pass


def blender() -> str:
    choisi = os.environ.get("HERMES_BLENDER", "").strip()
    trouve = choisi or shutil.which("blender") or os.path.expanduser("~/.local/bin/blender")
    return trouve if os.path.isfile(trouve) else ""


def lieux(projet: str = "") -> list[dict[str, str]]:
    """Les `.blend` utilisables, ceux du projet d'abord."""
    dossiers = []
    if projet and projet != "-":
        dossiers.append(emplacements.sous(emplacements.PROJETS, projets.nom_valide(projet), "plateau"))
    dossiers += sorted(glob.glob(emplacements.sous(emplacements.PROJETS, "*", "plateau")))
    dossiers += [x for x in os.environ.get("HERMES_STUDIO_PLATEAUX", "").split(os.pathsep) if x]
    vus, sortie = set(), []
    for dossier in dossiers:
        for f in sorted(glob.glob(os.path.join(glob.escape(dossier), "*.blend"))):
            reel = os.path.realpath(f)
            if reel not in vus:
                vus.add(reel)
                sortie.append({"nom": os.path.splitext(os.path.basename(f))[0].replace("_", " "), "chemin": f,
                               "projet": projets.projet_de(os.path.relpath(f, emplacements.generations()))})
    return sortie


def _nombre(valeur: Any, defaut: float, mini: float, maxi: float) -> float:
    try:
        x = float(valeur)
    except (TypeError, ValueError):
        x = defaut
    return min(maxi, max(mini, x if math.isfinite(x) else defaut))


def _borner(demande: dict[str, Any]) -> dict[str, Any]:
    """Une demande de l'écran, ramenée à ce que Blender sait rendre ; un lieu inconnu est refusé, jamais ouvert."""
    from backend.studio.reglages import images_h3

    lieu = str(demande.get("lieu") or "")
    if lieu and lieu not in {x["chemin"] for x in lieux(str(demande.get("projet") or ""))}:
        raise CameraImpossible(f"lieu inconnu : {os.path.basename(lieu)}")
    m = MOUVEMENTS.get(str(demande.get("mouvement") or ""), MOUVEMENTS["dos"])

    def bout(cle: str) -> dict[str, float]:
        b = {**m[cle], **(demande.get(cle) if isinstance(demande.get(cle), dict) else {})}
        return {"distance": _nombre(b["distance"], 4, 0.6, 60), "angle": _nombre(b["angle"], 0, -720, 720),
                "hauteur": _nombre(b["hauteur"], 1.6, 0.1, 60), "vise": _nombre(b["vise"], 1.2, -10, 60),
                "pan": _nombre(b["pan"], 0, -180, 180)}

    personnages = []
    for p in [x for x in demande.get("personnages") or [] if isinstance(x, dict)][:6] or [{}]:
        x, y = _nombre(p.get("x"), 0, -2000, 2000), _nombre(p.get("y"), 0, -2000, 2000)
        personnages.append({"x": x, "y": y, "vers_x": _nombre(p.get("vers_x"), x, -2000, 2000),
                            "vers_y": _nombre(p.get("vers_y"), y, -2000, 2000), "regarde": _nombre(p.get("regarde"), 90, -360, 360)})
    # H3 lit la référence réduite à mi-taille ; au-delà du brouillon, plus de pixels ne disent rien de plus du mouvement.
    largeur, hauteur = _nombre(demande.get("largeur"), 544, 64, 8192), _nombre(demande.get("hauteur"), 960, 64, 8192)
    k = min(1.0, 960 / max(largeur, hauteur))
    return {"lieu": lieu, "personnages": personnages, "depart": bout("depart"), "arrivee": bout("arrivee"),
            "suivre": bool(demande.get("suivre", m["suivre"])), "adouci": bool(demande.get("adouci", True)),
            "focale": _nombre(demande.get("focale"), 28, 12, 200),
            "images": images_h3(_nombre(demande.get("secondes"), 5, 0.5, 15)),
            "largeur": int(largeur * k) // 2 * 2, "hauteur": int(hauteur * k) // 2 * 2,
            "cote": _nombre(demande.get("cote"), 40, 4, 600),
            **({"centre_x": _nombre(demande["centre_x"], 0, -5000, 5000), "centre_y": _nombre(demande.get("centre_y"), 0, -5000, 5000)}
               if demande.get("centre_x") is not None else {})}


def _lancer(demande: dict[str, Any], dossier: str, delai: int) -> dict[str, Any]:
    binaire = blender()
    if not binaire:
        raise CameraImpossible("Blender est introuvable sur cette machine")
    fiche = os.path.join(dossier, "demande.json")
    with open(fiche, "w", encoding="utf-8") as f:
        json.dump(demande, f)
    commande = [binaire, "-b", "--disable-autoexec", *([demande["lieu"]] if demande["lieu"] else ["--factory-startup"]),
                "-P", _SCRIPT, "--", fiche]
    with _VERROU:
        try:
            fini = subprocess.run(commande, capture_output=True, text=True, timeout=delai, cwd=dossier, encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired as e:
            raise CameraImpossible(f"Blender n'a pas fini en {delai} s") from e
    # Blender sort avec 0 même quand le script a levé : seule la réponse écrite prouve qu'il est allé au bout.
    if not os.path.isfile(fiche + ".reponse"):
        lignes = [x for x in (fini.stderr + fini.stdout).splitlines() if "Error" in x]
        logger.warning("plateau Blender : %s", (fini.stderr or fini.stdout)[-1500:])
        raise CameraImpossible(f"Blender a échoué : {lignes[-1][:200] if lignes else 'sans message'}")
    with open(fiche + ".reponse", encoding="utf-8") as f:
        return json.load(f)


def _en_data(chemin: str) -> str:
    import base64

    with open(chemin, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def apercu(brute: dict[str, Any]) -> dict[str, Any]:
    """Ce que la caméra verra : début, milieu et fin ; ou le lieu vu d'en haut, pour y placer le personnage."""
    demande = _borner(brute)
    demande["mode"] = "dessus" if brute.get("vue") == "dessus" else "reperes"
    with tempfile.TemporaryDirectory(prefix="hermes_plateau_") as dossier:
        demande["sortie"] = os.path.join(dossier, "vue.png" if demande["mode"] == "dessus" else "repere")
        r = _lancer(demande, dossier, 90)
        if demande["mode"] == "dessus":
            images = [_en_data(demande["sortie"])]
        else:
            images = [_en_data(f"{demande['sortie']}_{k}.png") for k in range(3)]
    return {"vues": images, **_constats(r, demande), **{k: r[k] for k in ("centre_x", "centre_y", "cote") if k in r}}


def _constats(r: dict[str, Any], demande: dict[str, Any]) -> dict[str, Any]:
    cachees = int(r.get("images_cachees") or 0)
    trajet = r.get("trajet") or []
    avis = []
    if cachees:
        avis.append(f"le décor cache le personnage pendant {cachees / 24:.1f} s".replace(".", ","))
    p = demande["personnages"][0]
    vitesse = math.hypot(p["vers_x"] - p["x"], p["vers_y"] - p["y"]) / (demande["images"] / 24)
    if vitesse > 2.2:
        avis.append(f"il avance à {vitesse:.1f} m/s : c'est une course".replace(".", ","))
    return {"avis": avis, "images": demande["images"], "secondes": round(demande["images"] / 24, 2),
            "trajet": trajet[::max(1, len(trajet) // 40)]}


def rendre(brute: dict[str, Any]) -> dict[str, Any]:
    """Le plateau animé, rangé dans le projet. Vérifié sur le fichier : sa durée doit être celle du plan, à l'image près."""
    from backend.studio.montage import duree_s
    from backend.studio.relecteur import ffmpeg

    demande = {**_borner(brute), "mode": "film"}
    projet = str(brute.get("projet") or "")
    projet = "" if projet == "-" else projet
    cible = emplacements.sous(emplacements.dossier_rendu(projets.nom_valide(projet) if projet else "", "plateau"),
                              f"camera_{time.strftime('%d%m_%H%M%S')}.mp4")
    with tempfile.TemporaryDirectory(prefix="hermes_plateau_") as dossier:
        demande["sortie"] = os.path.join(dossier, "f_")
        r = _lancer(demande, dossier, 600)
        os.makedirs(os.path.dirname(cible), exist_ok=True)
        fini = subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", "-framerate", "24", "-i", os.path.join(dossier, "f_%04d.png"),
                               "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", cible], capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
    attendue, obtenue = demande["images"] / 24, duree_s(cible) if os.path.isfile(cible) else 0.0
    if abs(obtenue - attendue) > 0.06:
        raise CameraImpossible(f"le plateau dure {obtenue:.2f} s pour {attendue:.2f} s attendues {fini.stderr[:150]}".strip())
    m = MOUVEMENTS.get(str(brute.get("mouvement") or ""))
    return {"chemin": cible, **_constats(r, demande), "consigne": consigne(m["consigne"] if m else "")}


def consigne(mouvement: str) -> str:
    """Ce qu'il faut dire à H3 de la vidéo de référence (méthode du 2026-12-11) : reprendre le geste, pas les matières."""
    tete = f"Camera: {mouvement}. " if mouvement else ""
    return (f"{tete}<Video 1> is a grey-box previsualization: follow exactly its camera movement, framing, character position "
            "and timing; ignore its grey materials, its flat lighting and its mannequin shapes.")


__all__ = ["CameraImpossible", "MOUVEMENTS", "apercu", "blender", "consigne", "lieux", "rendre"]
