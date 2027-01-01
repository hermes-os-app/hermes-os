"""Le personnage du plan est-il celui de sa planche ? (proposition 42, 2026-12-26)

Un casque qui change, une épée qui passe à gauche : ces fautes ne se voient qu'à côté de la planche, et personne ne la rouvre
pour chaque plan. Le modèle qui voit reçoit les planches du plan et trois de ses images, et rend une liste d'écarts.

**Il signale, il ne juge pas** : aucun verdict n'est écrit ici, aucun rendu n'est refusé. Il ne part que sur un geste : la
relecture automatique après chaque rendu a été retirée le 2026-12-06, elle se trompait et prenait la carte au rendu suivant.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import threading
import time
from typing import Any, Callable, Optional

from backend.studio import emplacements, relecteur, tableau

NOM = "fidelite.json"
PLANCHES_MAXI = 3
COTE_MAXI = 1024
SUJETS = ("visage", "costume", "accessoire")
DELAI_S = 240.0
_VERROU = threading.Lock()

_ROLE = """You compare shots of a film with the reference sheets of its characters.
The first images are the reference sheets, in the order given. The last images are frames of ONE shot, in time order.
Report only differences you can actually see in what makes a character recognisable: face (age, features, hair, beard),
costume (garments, colours, armour), accessories (missing, added, changed, wrong hand).
Never report pose, expression, framing, lighting, blur, or something hidden or out of frame: a hidden detail is not a difference.
A character on a sheet who does not appear in the frames is not a difference either.
Answer with one JSON object only, texts in French, short:
{"ecarts": [{"image": 1, "personnage": "name of the sheet", "sujet": "visage|costume|accessoire", "attendu": "on the sheet", "vu": "in the frame"}]}
"image" is the frame number (1, 2, 3). Empty list if everything matches."""


class ComparaisonImpossible(ValueError):
    pass


def _registre() -> str:
    return os.path.join(emplacements.travail("controle"), NOM)


def _tous() -> dict[str, Any]:
    try:
        with open(_registre(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def lire(video: str) -> dict[str, Any]:
    """La dernière comparaison de ce fichier. Un fichier réécrit depuis n'a plus de comparaison."""
    r = _tous().get(os.path.realpath(video)) or {}
    try:
        valable = bool(r) and r.get("mtime") == os.path.getmtime(video)
    except OSError:
        valable = False
    return {"fait": True, **{k: r[k] for k in ("ecarts", "planches", "quand", "modele") if k in r}} if valable else {"fait": False}


def planches(projet: str, video: str) -> list[dict[str, str]]:
    """Les planches citées par la chaîne qui a produit ce plan ; sans citation, les personnages que son texte nomme."""
    t = tableau.lire(projet)
    blocs = {b["id"]: b for b in t["blocs"]}
    reel = os.path.realpath(video)
    b = next((b for b in t["blocs"] if any(os.path.realpath(f) == reel for f in b.get("fichiers") or [])), None)
    if b is None:
        raise ComparaisonImpossible("ce plan n'est pas dans le film de ce projet")
    fiches = [e for e in t["bibliotheque"] if e.get("genre") in ("personnage", "accessoire") and e.get("choisi")]
    cites: list[str] = []
    texte = next((f"{p.get('nom', '')} {p.get('texte', '')}" for p in t["plans"] if p["id"] == b["plan"]), "")
    vus: set[str] = set()
    while b is not None and b["id"] not in vus:
        vus.add(b["id"])
        f = b.get("fiche") or {}
        cites += [os.path.basename(str(r)) for r in (f.get("parametres") or {}).get("references") or [] if r]
        texte += f" {f.get('consigne') or ''}"
        b = blocs.get(b.get("source") or "")
    retenues = [e for e in fiches if any(tableau._cle_de_nom(c) == tableau._cle_de_nom(os.path.basename(e["choisi"])) for c in cites)]
    if not retenues:
        bas = texte.casefold()
        retenues = [e for e in fiches if len(str(e.get("nom") or "")) > 2 and str(e["nom"]).casefold() in bas]
    if not retenues:
        raise ComparaisonImpossible("aucune planche de personnage n'est liée à ce plan : cite-la en référence, ou nomme le personnage dans la consigne")
    return [{"nom": str(e.get("nom") or "Personnage"), "chemin": e["choisi"]} for e in retenues[:PLANCHES_MAXI]]


def _reduite(chemin: str) -> str:
    from PIL import Image

    with Image.open(chemin) as im:
        im = im.convert("RGB")
        im.thumbnail((COTE_MAXI, COTE_MAXI))
        tampon = io.BytesIO()
        im.save(tampon, "JPEG", quality=90)
    return base64.b64encode(tampon.getvalue()).decode()


def _ecarts(brut: str, images: int) -> list[dict[str, Any]]:
    from backend.studio.conversation import extraire_json

    d = extraire_json(brut)
    if not isinstance(d, dict) or not isinstance(d.get("ecarts"), list):
        # Une réponse illisible n'est pas « rien à signaler ».
        raise ComparaisonImpossible("le modèle n'a pas rendu de comparaison lisible : réessaie")
    bons = []
    for e in d["ecarts"]:
        if not isinstance(e, dict) or e.get("sujet") not in SUJETS or not str(e.get("vu") or "").strip():
            continue
        n = e.get("image")
        bons.append({"image": n if isinstance(n, int) and 1 <= n <= images else 0, "sujet": e["sujet"],
                     **{k: str(e.get(k) or "").strip()[:200] for k in ("personnage", "attendu", "vu")}})
    return bons[:12]


def comparer(projet: str, video: str, *, demander: Optional[Callable[..., str]] = None,
             extraire: Callable[[str, int], list[str]] = relecteur.extraire) -> dict[str, Any]:
    from backend.studio import consigne

    refs = planches(projet, video)
    cadres = extraire(video, 3)
    if not cadres:
        raise ComparaisonImpossible("aucune image n'a pu être tirée de ce plan")
    try:
        images = [_reduite(r["chemin"]) for r in refs] + [_reduite(c) for c in cadres]
    except OSError as e:
        raise ComparaisonImpossible(f"image illisible : {e}") from e
    finally:
        for d in {os.path.dirname(c) for c in cadres if c != video}:
            if os.path.basename(d).startswith("hermes_relecture_"):
                shutil.rmtree(d, ignore_errors=True)
    modele, num_ctx = consigne._modele()
    noms = "\n".join(f"Sheet {i}: {r['nom']}" for i, r in enumerate(refs, 1))
    brut = (demander or consigne._demander)(modele, num_ctx, [
        {"role": "system", "content": _ROLE},
        {"role": "user", "content": f"{noms}\nThen {len(cadres)} frame(s) of the shot.", "images": images}], DELAI_S)
    r = {"ecarts": _ecarts(brut, len(cadres)), "planches": [p["nom"] for p in refs], "quand": time.time(), "modele": modele,
         "mtime": os.path.getmtime(video)}
    with _VERROU:
        tous = {k: v for k, v in _tous().items() if os.path.exists(k)}
        tous[os.path.realpath(video)] = r
        provisoire = _registre() + ".part"
        os.makedirs(os.path.dirname(provisoire), exist_ok=True)
        with open(provisoire, "w", encoding="utf-8") as f:
            json.dump(tous, f, ensure_ascii=False, indent=1)
        os.replace(provisoire, _registre())
    return lire(video)


__all__ = ["ComparaisonImpossible", "comparer", "lire", "planches"]
