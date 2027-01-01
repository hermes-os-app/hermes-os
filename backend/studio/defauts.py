"""Ce qui se mesure sans modèle sur un rendu fini : toute l'image, toute la durée (2026-12-23, audit D3).

L'opérateur relisait chaque plan à l'œil et l'agent ne regardait que le défaut qu'il venait de corriger (« cherche les
nouveaux défauts sur toute l'image et toute la durée »). Ici, chaque image du plan passe par les mêmes mesures : lumière,
couleur, images figées ou répétées, scintillement, netteté, bandes noires, son. Le résultat est une liste d'instants à
regarder, chacun avec sa seconde et sa vignette.

**Un avertissement, jamais un verdict.** Un éclair voulu ressemble à un saut de lumière, et un anime tenu sur deux images
à des doublons : le texte le dit, l'opérateur tranche. Ce que ces mesures ne voient pas (visage qui change, main de trop,
regard faux, lèvres en retard) est dit aussi (`NON_MESURE`) : une liste vide ne veut pas dire un plan bon.

ffmpeg et numpy, sur le processeur, en priorité basse : la carte reste au rendu suivant.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import threading
from typing import Any, Iterator, Optional

import numpy as np

from backend.studio import emplacements
from backend.studio.relecteur import duree_s, ffmpeg, ffprobe

logger = logging.getLogger("hermes_os.studio.defauts")

#: À changer quand une mesure change : les comptes rendus gardés se refont.
VERSION = 1
LARGEUR, HAUTEUR = 480, 270
#: Au-delà, c'est un film, pas un plan : dix minutes à 24 images par seconde prennent déjà plus d'une minute.
DUREE_MAXI_S = 600.0

NON_MESURE = ("visage qui change d'une image à l'autre", "mains, membres et objets en trop", "regards et jeu",
              "lèvres synchrones avec la voix")

#: Écart de lumière (0 à 255) entre deux images d'un même plan sous lequel l'œil ne voit rien.
SAUT_LUMIERE, SAUT_COULEUR = 6.0, 4.0
#: Entre deux plans, le spectateur accepte davantage.
RACCORD_LUMIERE, RACCORD_COULEUR = 14.0, 8.0
#: Une coupe : le dessin (l'image sans sa lumière moyenne) change d'un coup, bien plus que d'habitude dans ce passage.
COUPE_ECART, COUPE_RAPPORT, COUPE_RESSEMBLANCE = 6.0, 3.0, 0.93
FIGE = 0.05
#: Lumière moyenne sous laquelle l'image est un noir (le noir vidéo vaut 16).
NOIR = 20.0
# Partir d'au moins 25 niveaux par zone et revenir en moins d'une seconde ; au-delà, c'est un plan de coupe.
ALLER_RETOUR = 25.0
ALLER_RETOUR_S = 1.0
FIGE_IMAGES = 6
#: Une alerte de même genre au-delà de ce nombre ne se lit plus : les plus nettes restent, les autres se comptent.
MEME_GENRE_PLAN, MEME_GENRE_FILM = 3, 8

_VERROU = threading.Lock()


class AnalyseImpossible(RuntimeError):
    pass


def _s(t: float) -> str:
    return f"{t:.1f} s".replace(".", ",")


def _flux(video: str) -> dict[str, dict[str, Any]]:
    r = subprocess.run([ffprobe(), "-v", "error", "-show_entries",
                        "stream=codec_type,width,height,avg_frame_rate,start_time,duration", "-of", "json", video],
                       capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    sortie: dict[str, dict[str, Any]] = {}
    for f in json.loads(r.stdout or "{}").get("streams") or []:
        sortie.setdefault(str(f.get("codec_type")), f)
    return sortie


def _cadence(f: dict[str, Any]) -> float:
    a, _, b = str(f.get("avg_frame_rate") or "24/1").partition("/")
    try:
        return float(a) / float(b or 1) or 24.0
    except (ValueError, ZeroDivisionError):
        return 24.0


def _images(video: str) -> Iterator[np.ndarray]:
    """Chaque image du plan, en Y, U et V, lue au fil de l'eau : un film entier ne tient pas en mémoire."""
    taille = LARGEUR * HAUTEUR * 3
    p = subprocess.Popen([*(["nice", "-n", "19"] if os.name == "posix" else []), ffmpeg() or "ffmpeg", "-v", "error", "-i", video,
                          "-map", "0:v:0", "-fps_mode", "passthrough", "-vf", f"scale={LARGEUR}:{HAUTEUR}:flags=area,format=yuv444p",
                          "-f", "rawvideo", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        while len(b := p.stdout.read(taille)) == taille:
            yield np.frombuffer(b, np.uint8).reshape(3, HAUTEUR, LARGEUR)
    finally:
        p.stdout.close()
        p.kill()
        p.wait(timeout=30)


def _mesurer(video: str) -> dict[str, np.ndarray]:
    """Les séries, une valeur par image : tout ce que les règles lisent ensuite."""
    couleurs, ecarts, dessins, ressemblances, nettetes, zones = [], [], [], [], [], []
    lignes, colonnes = np.zeros((2, HAUTEUR)), np.zeros((2, LARGEUR))
    avant: Optional[tuple[np.ndarray, np.ndarray]] = None
    for im in _images(video):
        y = im[0].astype(np.float32)
        petit = y.reshape(HAUTEUR // 10, 10, LARGEUR // 10, 10).mean(axis=(1, 3))
        couleurs.append([float(y.mean()), float(im[1].mean()), float(im[2].mean())])
        lap = 4 * y[1:-1, 1:-1] - y[:-2, 1:-1] - y[2:, 1:-1] - y[1:-1, :-2] - y[1:-1, 2:]
        # Rapportée au contraste : une image qui s'assombrit perd du contraste sans perdre son détail (Promethee_10B, après
        # l'éclair, sortait « flou »).
        nettetes.append(float(lap.var() / (y.var() + 25)))
        zones.append(petit[:27, :48].reshape(3, 9, 4, 12).mean(axis=(1, 3)).ravel())
        lignes = np.maximum(lignes, [y.mean(axis=1), y.max(axis=1)])
        colonnes = np.maximum(colonnes, [y.mean(axis=0), y.max(axis=0)])
        if avant is None:
            ecarts.append(np.nan)
            dessins.append(0.0)
            ressemblances.append(1.0)
        else:
            difference = y - avant[0]
            ecarts.append(float(np.abs(difference).mean()))
            dessins.append(float(np.abs(difference - difference.mean()).mean()))
            a, b = petit - petit.mean(), avant[1] - avant[1].mean()
            norme = float(np.sqrt((a * a).sum() * (b * b).sum()))
            ressemblances.append(float((a * b).sum() / norme) if norme > 1 else 1.0)
        avant = (y, petit)
    return {"couleurs": np.array(couleurs), "ecarts": np.array(ecarts),
            "dessins": np.array(dessins), "ressemblances": np.array(ressemblances),
            "nettetes": np.array(nettetes), "zones": np.array(zones), "lignes": lignes, "colonnes": colonnes}


# ── Les règles : chacune rend des défauts {id, titre, texte, debut_s, fin_s} ─────


def _defaut(id_: str, titre: str, texte: str, debut: Optional[float] = None, fin: Optional[float] = None) -> dict[str, Any]:
    return {"id": id_, "titre": titre, "texte": texte, "debut_s": None if debut is None else round(debut, 2),
            "fin_s": None if fin is None else round(fin, 2)}


def _plages(masque: np.ndarray, mini: int) -> list[tuple[int, int]]:
    """Les suites de `True` d'au moins `mini` images : (première, dernière + 1)."""
    bords = np.flatnonzero(np.diff(np.concatenate([[0], masque.astype(np.int8), [0]])))
    return [(int(a), int(b)) for a, b in zip(bords[::2], bords[1::2]) if b - a >= mini]


def _coupes(m: dict[str, np.ndarray]) -> list[int]:
    """Les changements de plan. Le seuil suit le passage : dans un combat, chaque image diffère déjà beaucoup."""
    d, sortie = m["dessins"], []
    for i in np.flatnonzero((d > COUPE_ECART) & (m["ressemblances"] < COUPE_RESSEMBLANCE)):
        voisines = np.delete(d[max(1, i - 6):i + 7], min(i - 1, 6))
        if len(voisines) and d[i] > COUPE_RAPPORT * max(1.0, float(np.median(voisines))) and (not sortie or i - sortie[-1] > 3):
            sortie.append(int(i))
    return sortie


def _sauts(m: dict[str, np.ndarray], ips: float, coupes: list[int]) -> list[dict[str, Any]]:
    """Une marche de lumière ou de couleur entre deux images qui montrent la même chose : le raccord d'une suite, souvent."""
    c, n, sortie = m["couleurs"], len(m["couleurs"]), []
    pres = {i + k for i in coupes for k in range(-2, 4)}
    for i in range(3, n - 3):
        # Une action vive change l'image autant que la lumière : seul un dessin resté presque le même permet de parler de saut.
        if i in pres or m["ressemblances"][i] < 0.9:
            continue
        # Trois images de chaque côté : un éclair d'une image monte et redescend, il ne laisse pas de marche.
        marche = np.median(c[i:i + 3], axis=0) - np.median(c[i - 3:i], axis=0)
        # La marche doit tenir à cette image-là : un fondu ou un soleil qui se lève monte peu à peu.
        franche = np.abs(c[i] - c[i - 1]) >= 0.6 * np.abs(marche)
        lumiere, couleur = abs(marche[0]), float(np.hypot(marche[1], marche[2]))
        if lumiere >= SAUT_LUMIERE and franche[0]:
            sortie.append({**_defaut("saut_lumiere", "Saut de lumière",
                                     f"L'image s'{'éclaircit' if marche[0] > 0 else 'assombrit'} d'un coup ({lumiere:.0f} niveaux sur "
                                     "255) sans changer de sujet : raccord, ou éclair voulu.", i / ips, i / ips), "force": lumiere / SAUT_LUMIERE})
        elif couleur >= SAUT_COULEUR and (franche[1] or franche[2]):
            sortie.append({**_defaut("saut_couleur", "Saut de couleur", f"La teinte change d'un coup ({couleur:.0f} niveaux) "
                                     "sans changer de sujet.", i / ips, i / ips), "force": couleur / SAUT_COULEUR})
    return _regrouper(sortie, 0.25)


def _allers_retours(m: dict[str, np.ndarray], ips: float) -> list[dict[str, Any]]:
    """L'image part d'un coup puis revient à ce qu'elle était : éclair, ou images étrangères au plan.

    Un éclair qui brûle l'image efface son dessin : il passait pour deux changements de plan, donc pour rien
    (essai d'écran du 2026-12-23). Une image isolée, elle, disparaît des médianes de `_sauts`.
    """
    z, sortie, i = m["zones"], [], 2
    loin = lambda a, b: float(np.abs(z[a] - z[b]).mean())  # noqa: E731
    while i < len(z) - 1:
        depart = loin(i, i - 1)
        # L'image doit être posée avant de partir : dans une action vive, tout s'éloigne et se rapproche sans cesse.
        if depart >= ALLER_RETOUR and loin(i - 1, i - 2) <= 0.2 * depart:
            retour = next((j for j in range(i + 1, min(len(z), i + 1 + int(ips * ALLER_RETOUR_S)))
                           if loin(j, i - 1) <= 0.25 * depart and loin(j, j - 1) >= 0.6 * depart), None)
            if retour:
                duree = f"{retour - i} image{'s' if retour - i > 1 else ''}" if retour - i < 6 else _s((retour - i) / ips)
                sortie.append({**_defaut("aller_retour", "Image qui part et revient",
                                         f"Pendant {duree}, l'image change d'un coup puis redevient la même : éclair voulu, ou images "
                                         "étrangères au plan.", i / ips, (retour - 1) / ips), "force": depart / ALLER_RETOUR})
                i = retour
        i += 1
    return sortie


def _regrouper(defauts: list[dict[str, Any]], ecart_s: float) -> list[dict[str, Any]]:
    """Deux alertes voisines du même genre n'en font qu'une : une seule vignette suffit à la regarder."""
    sortie: list[dict[str, Any]] = []
    for d in defauts:
        if sortie and sortie[-1]["id"] == d["id"] and d["debut_s"] - sortie[-1]["fin_s"] <= ecart_s:
            plus_net = max(sortie[-1], d, key=lambda x: x.get("force", 1.0))
            sortie[-1] = {**plus_net, "debut_s": sortie[-1]["debut_s"], "fin_s": d["fin_s"]}
        else:
            sortie.append(d)
    return sortie


def _figees(m: dict[str, np.ndarray], ips: float) -> list[dict[str, Any]]:
    e = np.nan_to_num(m["ecarts"], nan=1e3)
    # Un noir de début ou de fin de film est figé par nature.
    pareille = (e < FIGE) & (m["couleurs"][:, 0] > NOIR)
    if len(e) < FIGE_IMAGES * 2:
        return []
    if pareille[1:].mean() > 0.9:
        return [_defaut("figee", "Image fixe", "Rien ne bouge du début à la fin.", 0.0, len(e) / ips)]
    sortie = []
    longues = _plages(pareille, FIGE_IMAGES)
    for a, b in longues:
        sortie.append(_defaut("figee", "Image figée", f"L'image s'arrête {_s((b - a) / ips)}, puis repart." if b < len(e) else
                              f"L'image reste figée les {_s((b - a) / ips)} de la fin.", a / ips, b / ips))
    isolees = pareille.copy()
    for a, b in longues:
        isolees[a:b] = False
    part = float(isolees[1:].mean())
    if part >= 0.15:
        premiere = int(np.flatnonzero(isolees)[0])
        sortie.append(_defaut("doublons", "Images en double", f"{part * 100:.0f} % des images répètent la précédente : le mouvement saccade, "
                              "sauf si l'anime est voulu « sur deux images ».", premiere / ips, premiere / ips))
    return sortie


def _scintillement(m: dict[str, np.ndarray], ips: float) -> list[dict[str, Any]]:
    """La lumière d'une zone qui monte et descend d'une image à l'autre, plus d'une demi-seconde.

    Cherché seulement là où l'image est calme : un bras qui passe devant une zone la fait clignoter autant qu'un défaut
    (premiers essais du 2026-12-23 : une alerte sur presque chaque plan de combat).
    """
    d = np.diff(m["zones"], axis=0)
    fenetre = int(round(ips / 2))
    if len(d) < fenetre + 2:
        return []
    calme = (m["ressemblances"][1:] > 0.985) & (m["dessins"][1:] < 4)
    calme = calme[1:] & calme[:-1]
    alterne = (d[1:] * d[:-1] < 0) & (np.minimum(np.abs(d[1:]), np.abs(d[:-1])) > 1.5) & calme[:, None]
    compte = np.apply_along_axis(lambda s: np.convolve(s, np.ones(fenetre), mode="same"), 0, alterne.astype(np.float32))
    touche = (compte >= 0.65 * fenetre)
    sortie = []
    for a, b in _plages(touche.any(axis=1), max(2, fenetre // 4)):
        zones = int(touche[a:b].any(axis=0).sum())
        ou = "toute l'image" if zones >= 9 else "une partie de l'image"
        sortie.append(_defaut("scintillement", "Scintillement", f"La lumière clignote d'une image à l'autre sur {ou}.",
                              max(0, a - fenetre // 2) / ips, min(len(d), b + fenetre // 2) / ips))
    return _regrouper(sortie, 0.5)


def _nettete(m: dict[str, np.ndarray], ips: float, coupes: list[int]) -> list[dict[str, Any]]:
    """Le détail comparé à celui des trois secondes voisines du même plan : un travelling change le détail, peu à peu."""
    n, sortie = m["nettetes"], []
    bornes = [0, *coupes, len(n)]
    for a, b in zip(bornes, bornes[1:]):
        lot = n[a:b]
        if len(lot) < ips:
            continue
        large = int(ips * 1.5)
        voisin = np.array([np.median(lot[max(0, i - large):i + large + 1]) for i in range(len(lot))])
        for x, y in _plages((lot < 0.45 * voisin) & (m["couleurs"][a:b, 0] > NOIR + 8), max(4, int(ips / 4))):
            fin = b == len(n) and y == len(lot)
            sortie.append(_defaut("flou", "Perte de netteté", ("La fin du plan se dégrade" if fin else "L'image devient floue")
                                  + f" pendant {_s((y - x) / ips)} : mouvement rapide, ou détail perdu.", (a + x) / ips, (a + y) / ips))
        bout = max(4, int(ips * 0.4))
        if b == len(n) and len(lot) > 3 * bout and float(np.median(lot[-bout:])) > 2 * float(np.median(lot[-3 * bout:-bout])):
            sortie.append(_defaut("fin_bruitee", "Fin du plan bruitée", "Du grain ou un quadrillage apparaît sur la fin : coupe-la au montage.",
                                  (len(n) - bout) / ips, len(n) / ips))
    return sortie


def _bandes(m: dict[str, np.ndarray]) -> list[dict[str, Any]]:
    sortie = []
    for cotes, series, axe in ((("haut", "bas"), m["lignes"], "hauteur"), (("gauche", "droite"), m["colonnes"], "largeur")):
        noire = (series[0] < 20) & (series[1] < 48)
        n = len(noire)
        if noire.all():
            return [_defaut("bandes", "Image noire", "L'image est noire du début à la fin.", 0.0, 0.0)]
        debut = int(np.argmin(noire))
        fin = int(np.argmin(noire[::-1]))
        # Des deux côtés à la fois : un ciel de nuit est noir en haut, pas en haut et en bas.
        if min(debut, fin) >= 0.015 * n:
            sortie.append(_defaut("bandes", "Bandes noires", f"En {cotes[0]} et en {cotes[1]}, {100 * (debut + fin) / n:.0f} % de la {axe} : "
                                  "le plan n'est pas au format du film.", 0.0, 0.0))
    return sortie


def _jumelle_sonore(video: str) -> bool:
    base, ext = os.path.splitext(video)
    return not base.endswith("-audio") and os.path.isfile(f"{base}-audio{ext}")


def _son(video: str, flux: dict[str, dict[str, Any]], duree: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from backend.studio.propositions import _ECH, _brut

    if "audio" not in flux:
        if _jumelle_sonore(video):
            return [], {"son": "dans la version « -audio »"}
        return [_defaut("son_absent", "Pas de son", "Ce fichier n'a pas de piste sonore.")], {"son": "absent"}
    b = _brut(["-i", video, "-vn", "-ac", "1", "-ar", str(_ECH), "-f", "s16le", "-"])
    x = np.frombuffer(b[:len(b) // 2 * 2], np.int16).astype(np.float32) / 32768
    if len(x) < _ECH // 10:
        return [_defaut("son_absent", "Pas de son", "La piste sonore est vide.")], {"son": "vide"}
    pas = _ECH // 5
    trames = x[:len(x) // pas * pas].reshape(-1, pas) if len(x) >= pas else x[None, :]
    db = 20 * np.log10(np.sqrt((trames ** 2).mean(axis=1)) + 1e-7)
    fort = float(np.percentile(db, 95))
    mesures = {"son": f"{fort:.0f} dB aux moments forts"}
    if fort < -55:
        return [_defaut("son_absent", "Son muet", "La piste existe, mais on n'y entend rien.")], mesures
    sortie = []
    if fort < -34:
        sortie.append(_defaut("son_faible", "Son très faible", f"{fort:.0f} dB aux moments les plus forts : à remonter au montage."))
    sature = np.abs(x) >= 0.985
    if sature.mean() > 2e-4:
        i = int(np.argmax(np.convolve(sature.astype(np.float32), np.ones(pas), mode="same")))
        sortie.append(_defaut("son_fort", "Son trop fort", "Le son sature : il craquera au montage.", i / _ECH, i / _ECH))
    elif fort > -8:
        i = int(np.argmax(db)) * pas / _ECH
        sortie.append(_defaut("son_fort", "Son très fort", f"{fort:.0f} dB aux moments forts : il couvrira la voix.", i, i))
    try:
        depart = float(flux["audio"].get("start_time") or 0) - float(flux["video"].get("start_time") or 0)
    except ValueError:
        depart = 0.0
    if abs(depart) >= 0.08:
        sortie.append(_defaut("son_decale", "Son décalé", f"Le son part {_s(abs(depart))} {'après' if depart > 0 else 'avant'} l'image.", 0.0, 0.0))
    reste = duree - (len(x) / _ECH + depart)
    if abs(reste) >= 0.25:
        fin = max(0.0, duree - max(0.0, reste))
        sortie.append(_defaut("son_decale", "Son et image de durées différentes",
                              f"Le son s'arrête {_s(abs(reste))} {'avant' if reste > 0 else 'après'} l'image.", fin, duree))
    return sortie, mesures


def _bord(video: str, *, fin: bool) -> Optional[np.ndarray]:
    """La lumière et la teinte moyennes de la première ou de la dernière image."""
    from backend.studio.propositions import _brut

    b = _brut([*(["-sseof", "-0.3"] if fin else []), "-i", video, "-map", "0:v:0", "-vf", "scale=32:18:flags=area,format=yuv444p",
               *([] if fin else ["-frames:v", "1"]), "-f", "rawvideo", "-"])
    n = len(b) // (32 * 18 * 3)
    if not n:
        return None
    return np.frombuffer(b[:n * 32 * 18 * 3], np.uint8).reshape(n, 3, -1)[-1 if fin else 0].astype(np.float32).mean(axis=1)


def raccord(avant: str, apres: str, nom: str, *, suivant: bool = False) -> Optional[dict[str, Any]]:
    """L'écart entre la dernière image d'un plan et la première du suivant."""
    a, b = _bord(avant, fin=True), _bord(apres, fin=False)
    if a is None or b is None:
        return None
    lumiere, couleur = float(abs(b[0] - a[0])), float(np.hypot(b[1] - a[1], b[2] - a[2]))
    if lumiere < RACCORD_LUMIERE and couleur < RACCORD_COULEUR:
        return None
    quoi = f"{lumiere:.0f} niveaux de lumière" if lumiere >= RACCORD_LUMIERE else f"{couleur:.0f} niveaux de teinte"
    return _defaut("raccord", "Raccord à regarder", f"{quoi} d'écart avec le plan {'suivant' if suivant else 'précédent'}, « {nom} » : "
                   "normal si le lieu change.", duree_s(avant) if suivant else 0.0, duree_s(avant) if suivant else 0.0)


# ── Le compte rendu ──────────────────────────────────────────────────────


def _garder_les_nets(defauts: list[dict[str, Any]], par_genre: int) -> tuple[list[dict[str, Any]], int]:
    """Les plus marqués de chaque genre, dans l'ordre du plan, et combien sont tus."""
    gardes: list[dict[str, Any]] = []
    for genre in dict.fromkeys(d["id"] for d in defauts):
        lot = sorted((d for d in defauts if d["id"] == genre),
                     key=lambda d: d.get("force", (d["fin_s"] or 0) - (d["debut_s"] or 0)), reverse=True)
        gardes += lot[:par_genre]
    gardes.sort(key=lambda d: d["debut_s"] if d["debut_s"] is not None else -1)
    return [{k: v for k, v in d.items() if k != "force"} for d in gardes], len(defauts) - len(gardes)


def _dossier() -> str:
    return emplacements.travail("defauts")


def _marque(video: str) -> str:
    return hashlib.sha1(f"{os.path.realpath(video)}:{os.path.getmtime(video)}:{VERSION}".encode()).hexdigest()[:16]


def _vignettes(video: str, marque: str, defauts: list[dict[str, Any]], duree: float) -> None:
    for d in defauts:
        if d["debut_s"] is None:
            continue
        milieu = (d["debut_s"] + (d["fin_s"] if d["fin_s"] is not None else d["debut_s"])) / 2
        t = min(max(0.0, milieu), max(0.0, duree - 0.06))
        cible = os.path.join(_dossier(), f"{marque}_{int(t * 1000)}.jpg")
        if not os.path.isfile(cible):
            subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", "-vf",
                            "scale=360:360:force_original_aspect_ratio=decrease", "-q:v", "4", cible], capture_output=True, timeout=60)
        if os.path.isfile(cible):
            d["vignette"] = cible


def montrer(video: str, defauts: list[dict[str, Any]], duree: float) -> list[dict[str, Any]]:
    """Les mêmes, avec leur vignette : le raccord dépend du plan voisin, il se mesure donc hors du compte rendu gardé."""
    if defauts:
        os.makedirs(_dossier(), exist_ok=True)
        _vignettes(video, _marque(video), defauts, duree)
    return defauts


def garde(video: str) -> Optional[dict[str, Any]]:
    """Le compte rendu déjà fait pour ce fichier, dans cet état ; `None` s'il reste à faire."""
    try:
        with open(os.path.join(_dossier(), _marque(video) + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def analyser(video: str) -> dict[str, Any]:
    """Regarde tout le plan et rend les instants à revoir. Le compte rendu est gardé tant que le fichier ne change pas."""
    if not os.path.isfile(video):
        raise AnalyseImpossible("vidéo introuvable")
    deja = garde(video)
    if deja:
        return deja
    flux = _flux(video)
    if "video" not in flux:
        raise AnalyseImpossible("ce fichier n'a pas d'image")
    duree = duree_s(video)
    if duree > DUREE_MAXI_S:
        raise AnalyseImpossible(f"trop long ({duree / 60:.0f} min) : le contrôle regarde un plan ou un film de 10 min au plus")
    with _VERROU:  # un plan à la fois : deux analyses de front prendraient deux fois la mémoire et le processeur
        deja = garde(video)
        if deja:
            return deja
        m = _mesurer(video)
        n = len(m["couleurs"])
        if n < 2:
            raise AnalyseImpossible("vidéo illisible")
        ips = _cadence(flux["video"])
        coupes = _coupes(m)
        sons, mesures = _son(video, flux, duree)
        retours = _allers_retours(m, ips)
        # Les deux marches d'un éclair ne sont pas deux défauts de plus.
        sauts = [d for d in _sauts(m, ips, coupes) if not any(r["debut_s"] - 0.1 <= d["debut_s"] <= r["fin_s"] + 0.1 for r in retours)]
        tous = [*retours, *sauts, *_figees(m, ips), *_scintillement(m, ips), *_nettete(m, ips, coupes), *_bandes(m), *sons]
        defauts, trop = _garder_les_nets(tous, MEME_GENRE_FILM if duree > 20 else MEME_GENRE_PLAN)
        marque = _marque(video)
        os.makedirs(_dossier(), exist_ok=True)
        _vignettes(video, marque, defauts, duree)
        rendu = {"defauts": defauts, "de_plus": trop, "images": n, "duree_s": round(duree, 2),
                 "coupes_s": [round(i / ips, 2) for i in coupes][:200], "mesures": mesures, "non_mesure": list(NON_MESURE)}
        provisoire = os.path.join(_dossier(), f"{marque}.{os.getpid()}.part")
        with open(provisoire, "w", encoding="utf-8") as f:
            json.dump(rendu, f, ensure_ascii=False, indent=1)
        os.replace(provisoire, os.path.join(_dossier(), marque + ".json"))
        return rendu


# ── À la fin d'un rendu ──────────────────────────────────────────────────


def apres_rendu(plan: Any) -> Optional[threading.Thread]:
    """Le rendu fini prépare sa vignette et son contrôle, dans un fil à part : la file n'attend pas.

    N'échoue jamais et ne touche pas à la carte. Le plan suivant peut donc partir pendant ce temps.
    """
    fichiers = [f for f in getattr(plan, "fichiers", None) or [] if isinstance(f, str) and os.path.isfile(f)]
    p = getattr(plan, "parametres", None) or {}
    if not fichiers or (p.get("visages_de") and not p.get("visages_morceaux")):  # un morceau n'est pas un rendu
        return None

    def travailler() -> None:
        from backend.studio import vignettes

        vignettes.preparer(fichiers)
        videos = [f for f in fichiers if f.lower().endswith((".mp4", ".webm", ".mov"))]
        if videos:
            try:
                analyser(videos[-1])  # la dernière : la version avec le son quand il y en a deux
            except Exception:  # noqa: BLE001 - jamais au prix de la file
                logger.warning("contrôle non fait : %s", videos[-1], exc_info=True)

    fil = threading.Thread(target=travailler, name=f"controle-{getattr(plan, 'identifiant', '')}", daemon=True)
    fil.start()
    return fil


__all__ = ["AnalyseImpossible", "NON_MESURE", "analyser", "apres_rendu", "garde", "raccord"]
