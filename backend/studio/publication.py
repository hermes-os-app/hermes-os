"""Le paquet de publication d'un film : titre, légende, mots-clés, couverture, date (2026-12-23, audit D7).

**Rien n'est publié ici, ni ailleurs dans le Studio.** Publier est un geste de l'opérateur (montage-video §0 et §8) : le
paquet se pose à côté de l'export, et il le colle ou l'envoie lui-même. La date est un pense-bête, aucun minuteur ne la lit.

Trois fichiers portent le nom de l'export : `.txt` (prêt à coller), `_couverture.jpg`, et `.publication.json` (la fiche,
pour la rouvrir et la corriger).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
from typing import Any, Callable, Optional

from backend.studio.relecteur import ffmpeg

TITRE_MAXI = 100
LEGENDE_MAXI = 5000
MOTS_CLES_MAXI = 15
#: En dessous, un Short n'est pas monétisable (montage-video §0).
SHORT_MINI_S = 61.0
#: Les réseaux n'acceptent un Short, un TikTok ou un Reel que jusque-là.
SHORT_MAXI_S = 180.0


class PublicationInvalide(ValueError):
    pass


def _base(video: str) -> str:
    return os.path.splitext(video)[0]


def _fiche(video: str) -> str:
    return _base(video) + ".publication.json"


def mots_cles(brut: Any) -> list[str]:
    """« #Mythe, grèce antique » → ["mythe", "grèce antique"] : sans dièse ni doublon, dans l'ordre donné."""
    lot = brut if isinstance(brut, list) else re.split(r"[,\n;]|\s(?=#)", str(brut or ""))
    propres = [re.sub(r"\s+", " ", str(m)).strip().lstrip("#").strip() for m in lot]
    return list(dict.fromkeys(m for m in propres if m))[:MOTS_CLES_MAXI]


def a_coller(fiche: dict[str, Any]) -> str:
    dieses = " ".join("#" + re.sub(r"[^\w]", "", m) for m in fiche["mots_cles"] if re.sub(r"[^\w]", "", m))
    return "\n\n".join(x for x in (fiche["titre"], fiche["legende"], dieses) if x) + "\n"


def controler(video: str, fiche: dict[str, Any]) -> list[dict[str, Any]]:
    """Ce qui manque ou ce qu'un réseau refuserait. Un rappel : rien n'est bloqué, puisque rien n'est publié."""
    from backend.studio.montage import _taille
    from backend.studio.relecteur import duree_s

    duree, taille = duree_s(video), _taille(video) or (0, 0)
    debout = taille[1] > taille[0]
    points = [("titre", bool(fiche["titre"]) and len(fiche["titre"]) <= TITRE_MAXI,
               "Titre de 100 caractères au plus" if len(fiche["titre"]) > TITRE_MAXI else "Titre à écrire"),
              ("legende", bool(fiche["legende"]), "Légende à écrire"),
              ("mots_cles", bool(fiche["mots_cles"]), "Mots-clés à donner"),
              ("couverture", bool(fiche.get("couverture")) and os.path.isfile(str(fiche.get("couverture"))), "Couverture à choisir"),
              # Le Studio ne peut pas le vérifier : ni coché ni raté, un geste à faire à la mise en ligne.
              ("ia", None, "À cocher à la mise en ligne : le Studio ne peut pas le vérifier"),
              # Lu dans le texte de la licence le 2026-12-23 (articles I.5 et IV.4, voir config/licences.yaml).
              ("licence", None, "MiniMax H3 exclut l'Union européenne, vidéos produites comprises : demande une autorisation "
                                "à api@minimax.io avant de publier un film fait avec lui")]
    if debout:
        points.append(("duree", SHORT_MINI_S < duree <= SHORT_MAXI_S,
                       f"{duree:.0f} s : un Short monétisable dure plus de 61 s" if duree <= SHORT_MINI_S else
                       f"{duree:.0f} s : un Short s'arrête à 3 min"))
    titres = {"titre": "Titre", "legende": "Légende", "mots_cles": "Mots-clés", "couverture": "Couverture",
              "ia": "Étiquette « contenu généré par IA »",
              "licence": "Droit de publier", "duree": "Durée pour un Short"}
    return [{"id": i, "titre": titres[i], "ok": ok, "texte": "" if ok else t} for i, ok, t in points]


def lire(video: str) -> dict[str, Any]:
    try:
        with open(_fiche(video), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    couverture = _base(video) + "_couverture.jpg"
    fiche = {"titre": str(d.get("titre") or ""), "legende": str(d.get("legende") or ""), "mots_cles": mots_cles(d.get("mots_cles")),
             "date": str(d.get("date") or ""), "couverture": couverture if os.path.isfile(couverture) else "",
             "couverture_s": d.get("couverture_s")}
    return {**fiche, "prete": bool(d), "points": controler(video, fiche)}


def _date(brut: Any) -> str:
    texte = str(brut or "").strip()
    if not texte:
        return ""
    try:
        return dt.datetime.fromisoformat(texte).strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        raise PublicationInvalide(f"date illisible : « {texte[:40]} »") from None


def preparer(video: str, valeurs: dict[str, Any]) -> dict[str, Any]:
    """Écrit le paquet à côté de l'export et rend la fiche relue du disque, avec ce qui lui manque."""
    fiche = {"titre": str(valeurs.get("titre") or "").strip()[:300], "legende": str(valeurs.get("legende") or "").strip()[:LEGENDE_MAXI],
             "mots_cles": mots_cles(valeurs.get("mots_cles")), "date": _date(valeurs.get("date")), "couverture_s": None}
    if os.path.exists(_base(video) + ".txt") and not os.path.exists(_fiche(video)):
        # Un texte écrit à la main porte peut-être déjà ce nom : il n'est pas à nous, il ne s'écrase pas.
        raise PublicationInvalide(f"« {os.path.basename(_base(video))}.txt » existe déjà et ne vient pas du Studio : renomme-le")
    if valeurs.get("couverture_s") is not None:
        fiche["couverture_s"] = max(0.0, float(valeurs["couverture_s"]))
        cible = _base(video) + "_couverture.jpg"
        provisoire = cible + ".part.jpg"
        subprocess.run([ffmpeg() or "ffmpeg", "-v", "error", "-y", "-ss", f"{fiche['couverture_s']:.3f}", "-i", video, "-frames:v", "1",
                        "-q:v", "2", provisoire], capture_output=True, timeout=60)
        if not os.path.isfile(provisoire) or not os.path.getsize(provisoire):
            raise PublicationInvalide("la couverture n'a pas pu être tirée de cet instant")
        os.replace(provisoire, cible)
    for chemin, contenu in ((_base(video) + ".txt", a_coller(fiche)), (_fiche(video), json.dumps(fiche, ensure_ascii=False, indent=1))):
        with open(chemin + ".part", "w", encoding="utf-8") as f:
            f.write(contenu)
        os.replace(chemin + ".part", chemin)
    return lire(video)


def proposer(projet: str, langue: str = "fr", *, demander: Optional[Callable[..., str]] = None) -> dict[str, Any]:
    """Un titre, une légende et des mots-clés écrits par le réécrivain du Studio d'après l'histoire. Une proposition."""
    from backend.studio import consigne, conversation, tableau

    t = tableau.lire(projet)
    histoire = "\n".join(f"- {p.get('texte') or p.get('nom')}" for p in t["plans"] if not p.get("ecarte"))
    voix = "\n".join(str(r.get("texte") or "") for r in ((t.get("montage") or {}).get("repliques") or []) if r.get("texte"))
    if not histoire and not voix:
        raise PublicationInvalide("ce projet n'a pas encore d'histoire à raconter")
    modele, num_ctx = consigne._modele()
    brut = (demander or consigne._demander)(modele, num_ctx, [
        {"role": "system", "content":
            "You write the publishing text of a short film. Stay faithful to the story given: invent no fact, promise nothing the film "
            f"does not show. Write in {'English' if langue == 'en' else 'French'}. Answer with one JSON object only: "
            '{"titre": "at most 90 characters, no clickbait", "legende": "two to four sentences", "mots_cles": ["5 to 8 keywords"]}'},
        {"role": "user", "content": f"Film: {projet}\n\nStory, shot by shot:\n{histoire}\n\nVoice-over:\n{voix or '(none)'}\n\n"
                                     f"Write every value of the JSON in {'English' if langue == 'en' else 'French'}, whatever the language above."}], 180.0)
    d = conversation.extraire_json(brut)
    if not d or not d.get("titre"):
        raise PublicationInvalide("le modèle n'a pas rendu de titre lisible : réessaie, ou écris-le")
    return {"titre": str(d["titre"])[:TITRE_MAXI], "legende": str(d.get("legende") or "")[:LEGENDE_MAXI],
            "mots_cles": mots_cles(d.get("mots_cles")), "modele": modele}


def envoyer(video: str, *, poster: Optional[Callable[..., dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """Le paquet sur le téléphone de l'opérateur, par le bot du briefing : film, couverture, texte à coller.

    C'est un envoi à lui-même, pas une publication. Un film de plus de 50 Mo ne part pas et n'est pas recompressé sans
    son accord ; le reste du paquet part quand même, et le refus se lit.
    """
    from pathlib import Path

    if poster is None:
        from backend.services.telegram import envoyer_fichier as poster
    base = _base(video)
    if not os.path.isfile(base + ".txt"):
        raise PublicationInvalide("enregistre d'abord le paquet")
    lot = [(video, "film"), (base + "_couverture.jpg", "couverture"), (base + ".txt", "texte à coller")]
    return [{"quoi": quoi, **poster(Path(f), f"{os.path.basename(base)}, {quoi}")} for f, quoi in lot if os.path.isfile(f)]


def exports(projet: str) -> list[str]:
    """Les films montés du projet, du plus récent au plus ancien."""
    from backend.studio import tableau

    trouves = []
    for d in ("exports", "montage"):
        dossier = os.path.join(tableau._dossier(projet), d)
        if os.path.isdir(dossier):
            trouves += [os.path.join(dossier, f) for f in os.listdir(dossier) if f.lower().endswith(".mp4")]
    return sorted(trouves, key=os.path.getmtime, reverse=True)


__all__ = ["PublicationInvalide", "a_coller", "controler", "envoyer", "exports", "lire", "mots_cles", "preparer", "proposer"]
