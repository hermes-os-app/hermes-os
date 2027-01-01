"""Ce que la chaîne a donné, Short par Short (proposition 44, 2026-12-26).

Les chiffres viennent du fichier que l'opérateur exporte de YouTube Studio ou de TikTok : aucun compte à relier, aucune clé,
rien qui sorte de la machine. Un fichier plus récent remplace les chiffres des mêmes vidéos et laisse les autres.
Les colonnes changent de nom selon la langue et l'année : elles se reconnaissent à leurs mots, et ce qui manque reste vide.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import threading
import time
import unicodedata
import zipfile
from statistics import median
from typing import Any, Optional

from backend.studio import emplacements

NOM = "resultats-chaine.json"
OCTETS_MAXI = 8 * 1024 * 1024
#: En dessous, une médiane compare une vidéo à elle-même.
MINI_POUR_COMPARER = 4
_VERROU = threading.Lock()

#: Dans l'ordre : la première colonne qui contient tous les mots d'un groupe l'emporte.
_COLONNES: dict[str, tuple[tuple[str, ...], ...]] = {
    "titre": (("titre",), ("title",), ("legende",), ("caption",)),
    "retention": (("pourcentage", "moyen"), ("average", "percentage"), ("retention",)),
    "vus_pas_passes": (("viewed", "swiped"), ("visionn", "balay"), ("regard", "ignor"), ("continu", "regard"), ("stayed", "watch")),
    "vues": (("vues",), ("views",)),
    "abonnes": (("abonnes",), ("subscribers",)),
    "publie": (("heure", "publication"), ("date", "publication"), ("publish", "time"), ("post", "time"), ("publish", "date")),
    "duree_s": (("duree",), ("duration",)),
    "id": (("contenu",), ("content",), ("video", "id")),
}


class ResultatsIllisibles(ValueError):
    pass


def _plat(s: Any) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9%]+", " ", t).strip()


def _nombre(brut: Any) -> Optional[float]:
    t = re.sub(r"[\s\u00a0\u202f%]", "", str(brut or ""))
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", t):
        t = t.replace(",", "")
    try:
        return float(t.replace(",", "."))
    except ValueError:
        return None


def _secondes(brut: Any) -> Optional[float]:
    t = str(brut or "").strip()
    if re.fullmatch(r"\d+(:\d{1,2}){1,2}", t):
        s = 0
        for x in t.split(":"):
            s = s * 60 + int(x)
        return float(s)
    return _nombre(t)


def _reperer(entetes: list[str]) -> dict[str, int]:
    plats, pris, trouve = [_plat(e) for e in entetes], set(), {}
    for nom, groupes in _COLONNES.items():
        for mots in groupes:
            i = next((i for i, e in enumerate(plats) if i not in pris and all(m in e for m in mots)), None)
            # « Durée de visionnage (heures) » n'est pas la durée du film, ni « vues par abonné » les vues.
            if i is not None and nom == "duree_s":
                i = next((i for i, e in enumerate(plats) if i not in pris and all(m in e for m in mots)
                          and not any(x in e for x in ("visionn", "moyen", "average", "watch", "view"))), None)
            if i is not None and nom == "vues":
                exact = next((j for j, e in enumerate(plats) if j not in pris and e in ("vues", "views", "video views", "total views")), None)
                i = exact if exact is not None else i
            if i is not None:
                trouve[nom] = i
                pris.add(i)
                break
    return trouve


def _texte(contenu: bytes) -> str:
    """Le tableau. L'export de YouTube est une archive : le plus gros fichier qui porte des titres et des vues."""
    if len(contenu) > OCTETS_MAXI:
        raise ResultatsIllisibles("fichier trop gros pour un export de chaîne")
    if contenu[:2] != b"PK":
        return _decoder(contenu)
    try:
        with zipfile.ZipFile(io.BytesIO(contenu)) as z:
            candidats = [i for i in z.infolist() if i.filename.lower().endswith(".csv") and i.file_size <= OCTETS_MAXI][:10]
            for i in candidats:
                t = _decoder(z.read(i))
                if {"titre", "vues"} <= set(_reperer(next(iter(_lignes(t)), []))):
                    return t
    except (zipfile.BadZipFile, RuntimeError, OSError) as e:
        raise ResultatsIllisibles(f"archive illisible : {e}") from e
    raise ResultatsIllisibles("aucun tableau de vidéos dans cette archive")


def _decoder(b: bytes) -> str:
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp1252", "replace")


def _lignes(texte: str) -> list[list[str]]:
    tete = texte.split("\n", 1)[0]
    separateur = max(",;\t", key=tete.count)
    return [r for r in csv.reader(io.StringIO(texte), delimiter=separateur) if any(c.strip() for c in r)]


def analyser(contenu: bytes, source: str) -> list[dict[str, Any]]:
    lignes = _lignes(_texte(contenu))
    if len(lignes) < 2:
        raise ResultatsIllisibles("le fichier ne contient aucune vidéo")
    ou = _reperer(lignes[0])
    if not {"titre", "vues"} <= set(ou):
        raise ResultatsIllisibles("je n'y trouve pas de colonnes « titre » et « vues » : exporte le tableau du contenu")
    videos = []
    for r in lignes[1:]:
        def case(nom: str) -> str:
            i = ou.get(nom)
            return r[i].strip() if i is not None and i < len(r) else ""  # noqa: B023 - lu dans le même tour
        titre = case("titre")
        vues = _nombre(case("vues"))
        if not titre or vues is None:  # la ligne « Total » n'a pas de titre
            continue
        videos.append({"cle": f"{source}:{case('id') or _plat(titre)}", "source": source, "titre": titre[:200], "vues": int(vues),
                       "retention": _nombre(case("retention")), "vus_pas_passes": _nombre(case("vus_pas_passes")),
                       "abonnes": _nombre(case("abonnes")), "duree_s": _secondes(case("duree_s")), "publie": case("publie")[:40]})
    if not videos:
        raise ResultatsIllisibles("aucune ligne de ce fichier ne porte un titre et des vues")
    return videos


def _chemin() -> str:
    return os.path.join(emplacements.travail("controle"), NOM)


def _gardes() -> dict[str, Any]:
    try:
        with open(_chemin(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def importer(contenu: bytes, source: str = "youtube") -> dict[str, Any]:
    if source not in ("youtube", "tiktok"):
        raise ResultatsIllisibles("source inconnue")
    neuves = analyser(contenu, source)
    with _VERROU:
        videos = {**(_gardes().get("videos") or {}), **{v["cle"]: v for v in neuves}}
        os.makedirs(os.path.dirname(_chemin()), exist_ok=True)
        with open(_chemin() + ".part", "w", encoding="utf-8") as f:
            json.dump({"le": time.time(), "videos": videos}, f, ensure_ascii=False, indent=1)
        os.replace(_chemin() + ".part", _chemin())
    return {"lues": len(neuves), **lire()}


def _projets_par_titre() -> dict[str, dict[str, str]]:
    """Le titre écrit dans le paquet de publication relie une vidéo en ligne à son projet, et à son accroche."""
    from backend.studio import projets, publication, tableau

    par_titre: dict[str, dict[str, str]] = {}
    for p in projets.lister():
        nom = p["nom"]
        try:
            films = publication.exports(nom)
            plans = [x for x in tableau.lire(nom)["plans"] if not x.get("ecarte")] if films else []
        except (OSError, ValueError):
            continue
        for f in films:
            # Le paquet se lit seul : `publication.lire` mesurerait chaque film par ffprobe.
            try:
                with open(publication._fiche(f), encoding="utf-8") as h:
                    titre = _plat((json.load(h) or {}).get("titre"))
            except (OSError, ValueError, AttributeError):
                continue
            if titre:
                par_titre[titre] = {"projet": nom, "accroche": str((plans[0].get("texte") if plans else "") or "")[:300]}
    return par_titre


def lire() -> dict[str, Any]:
    g = _gardes()
    try:
        liens = _projets_par_titre()
    except OSError:
        liens = {}
    videos = [{**v, **liens.get(_plat(v["titre"]), {"projet": "", "accroche": ""})} for v in (g.get("videos") or {}).values()]
    videos.sort(key=lambda v: -v["vues"])
    reperes: dict[str, Any] = {}
    for source in {v["source"] for v in videos}:
        siennes = [v for v in videos if v["source"] == source]
        if len(siennes) < MINI_POUR_COMPARER:
            continue
        reperes[source] = {"vues": median(v["vues"] for v in siennes)}
        tenues = [v["retention"] for v in siennes if v["retention"] is not None]
        if len(tenues) >= MINI_POUR_COMPARER:
            reperes[source]["retention"] = round(median(tenues), 1)
    return {"le": g.get("le"), "videos": videos, "reperes": reperes, "mini": MINI_POUR_COMPARER}


__all__ = ["ResultatsIllisibles", "analyser", "importer", "lire"]
