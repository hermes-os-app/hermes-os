"""Ce que Jarvis a le droit de dire d'une mission : des gabarits nourris d'événements réels, et un contrôle du texte
d'Omni contre les faits (D15). Un doute rend le gabarit, jamais une phrase approximative : Omni parle bien, il n'a pas
accès aux missions, et une réponse fluide inventée est le pire défaut possible ici.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Optional
from urllib.parse import urlparse

from backend.jarvis import cartes
from backend.jarvis.reglages import recettes

_NOMBRES = {"zero": 0, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9,
            "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20,
            "trente": 30, "cent": 100}
_ACHEVE = re.compile(r"\b(termin\w*|fini\w*|achev\w*)\b")


def _plat(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def _nombres(texte: str) -> set[int]:
    plat = _plat(texte)
    trouves = {int(n) for n in re.findall(r"\d+", plat)}
    return trouves | {v for mot, v in _NOMBRES.items() if re.search(rf"\b{mot}\b", plat)}


def _noms(texte: str) -> set[str]:
    """Les noms propres, fichiers et chemins. Le premier mot d'une phrase porte sa majuscule sans rien affirmer."""
    noms = {m for m in re.findall(r"[\w./-]*[./_][\w./-]+\w", texte)}
    for phrase in re.split(r"[.!?:]\s+", texte):
        noms |= {m for m in re.findall(r"\b[A-ZÉÈ][\w-]+", phrase)[0 if not phrase[:1].isupper() else 1:]}
    return {_plat(n) for n in noms if not _plat(n).startswith("jarvis")}


def controler(texte: str, etat: dict[str, Any]) -> bool:
    """Vrai si tout ce que `texte` affirme de vérifiable figure dans l'état réel. `controleur.etat()` est la seule base."""
    if not texte.strip():
        return False
    tache = etat.get("tache") or {}
    faits = str(etat)
    plat_faits = _plat(faits)
    if not _nombres(texte) <= _nombres(faits) | _comptes(etat):
        return False
    if any(n not in plat_faits for n in _noms(texte)):
        return False
    if _ACHEVE.search(_plat(texte)) and tache.get("statut") not in ("terminee", "partielle"):
        # « étape terminée » reste vrai pendant qu'une tâche tourne, si une étape l'est.
        return any(e.get("statut") == "faite" for e in tache.get("etapes") or [])
    return True


def controler_web(texte: str, sources: str) -> bool:
    """Vrai si les nombres et les noms de `texte` figurent dans la question ou les extraits."""
    return bool(texte.strip()) and _nombres(texte) <= _nombres(sources) and all(n in _plat(sources) for n in _noms(texte))


def memes_nombres(texte: str, sources: str) -> bool:
    return _nombres(texte) <= _nombres(sources)


def domaine(url: str) -> str:
    return urlparse(url).netloc.removeprefix("www.") or url


def carte_lien(lien: dict[str, str]) -> dict[str, Any]:
    url = lien["url"]
    return cartes.carte("lien", lien.get("title") or domaine(url), [domaine(url)], [
        cartes.action("Ouvrir", "ouvrir", url=url), cartes.action("Lire ici", "lire", url=url),
        cartes.action("Sur le PC", "pc", url=url)])


def carte_sources(liens: list[dict[str, str]], *, ouverte: bool = False) -> dict[str, Any]:
    """Repliée après une recherche (D12) ; `ouverte` quand l'opérateur demande les liens."""
    return cartes.carte("sources", f"{len(liens)} sources", [domaine(x["url"]) for x in liens], [
        cartes.action(x.get("title") or domaine(x["url"]), "ouvrir", url=x["url"]) for x in liens], repliee=not ouverte)


def gabarit_web(resultats: list[dict[str, str]]) -> str:
    """Quand la reformulation ne tient pas : le premier extrait, tel quel, attribué à son site."""
    r = next((x for x in resultats if x.get("snippet")), resultats[0])
    extrait = (r.get("snippet") or r.get("title") or "")[:220].rsplit(" ", 1)[0]
    return f"D'après {domaine(r['url'])} : {extrait}."


def faits(etat: dict[str, Any]) -> str:
    """Ce qu'Omni reçoit pour répondre : l'état réel, sans les champs de plomberie."""
    tache = etat.get("tache") or {}
    etapes = "; ".join(f"{e['titre']} : {e['statut']}" for e in tache.get("etapes") or [])
    trouve = "; ".join(str(c.get("fait")) for c in (etat.get("constats") or [])[:12])
    return f"mission {tache.get('recette')}, statut {tache.get('statut')}. Étapes : {etapes}. Constats : {trouve or 'aucun'}."


def _comptes(etat: dict[str, Any]) -> set[int]:
    """Les totaux qu'une phrase honnête peut calculer sans qu'ils figurent tels quels dans les données."""
    etapes = (etat.get("tache") or {}).get("etapes") or []
    return {len(etapes), sum(e.get("statut") == "faite" for e in etapes), len(etat.get("constats") or []), 0, 1}


def _libelle(recette: str) -> str:
    return str((recettes().get(recette) or {}).get("libelle") or recette)


def _constats(n: int) -> str:
    return "aucun constat" if not n else f"{n} constat{'s' if n > 1 else ''}"


def gabarit_etat(etat: dict[str, Any]) -> str:
    tache = etat.get("tache")
    if not tache:
        return "Aucune mission en cours."
    etapes = tache["etapes"]
    faites = sum(e["statut"] == "faite" for e in etapes)
    if tache["statut"] in ("attente", "en_cours"):
        courantes = [e["titre"] for e in etapes if e["statut"] == "en_cours"]
        suite = f" En cours : {', '.join(courantes)}." if courantes else ""
        premier = next((c.get("fait") for c in etat.get("constats") or []), "")
        return (f"{_libelle(tache['recette'])} : {faites} étapes sur {len(etapes)} faites, "
                f"{_constats(len(etat.get('constats') or []))}.{suite}{f' Premier constat : {premier}.' if premier else ''}")
    return gabarit_fin(tache, len(etat.get("constats") or []))


_PUCE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.+)$", re.MULTILINE)
_GRAS = re.compile(r"\*\*(.+?)\*\*")
_VERDICTS = {"vrai", "faux", "partiel", "exact", "inexact", "confirmé", "infirmé", "vérifier"}
_REPERE = re.compile(r"^[\w./-]+\.\w+(?::[\d,-]+)?$")
LONGUEUR_LUE = 240
LONGUEUR_POINT = 110


def _dicible(texte: str) -> str:
    return re.sub(r"\s+", " ", texte.replace("`", "").replace("*", "")).strip(" .:;—-")


def point_fort(synthese: str) -> str:
    """Le premier point de la synthèse, tel quel : elle est classée par gravité, et aucun modèle ne le reformule."""
    m = _PUCE.search(synthese or "")
    if m is None:
        return ""
    ligne = m.group(1).split(" | ")[0]
    gras = _GRAS.search(ligne)
    if gras and _dicible(gras.group(1)).lower() in _VERDICTS:  # 2026-11-05 : « Le plus important : Vrai. »
        return _point_court(ligne[gras.end():]) or _point_court(_GRAS.sub("", ligne))
    morceaux = [gras.group(1)] if gras else [p for p in ligne.split(" — ") if not _REPERE.match(_dicible(p))] or [ligne]
    return _point_court(morceaux[0])


def _point_court(texte: str) -> str:
    point = _dicible(texte)
    return point if len(point) <= LONGUEUR_POINT else point[:LONGUEUR_POINT].rsplit(" ", 1)[0]


def _conclusion(tache: dict[str, Any]) -> str:
    """Ce qui se dit à la fin. Le texte ne s'affiche plus comme un chat : « le résultat est à l'écran » seul n'apprend rien."""
    synthese = (tache.get("synthese") or "").strip()
    if synthese and len(synthese) <= LONGUEUR_LUE and "\n" not in synthese:
        return synthese
    point = point_fort(synthese)
    return f"Le plus important : {point}. Le détail est à l'écran." if point else "Le résultat est à l'écran."


def gabarit_fin(tache: dict[str, Any], constats: int) -> str:
    libelle = _libelle(tache["recette"])
    statut = tache["statut"]
    if statut == "terminee":
        return f"{libelle} terminée{f' : {_constats(constats)}' if constats else ''}. {_conclusion(tache)}"
    if statut == "partielle":
        manquantes = [e["titre"] for e in tache["etapes"] if e["statut"] != "faite"]
        return f"{libelle} partielle : {_constats(constats)}. Il manque : {', '.join(manquantes)}."
    if statut == "annulee":
        return f"{libelle} annulée."
    return f"{libelle} en échec, aucun résultat fiable."


def gabarit_evenement(evenement: str, charge: dict[str, Any]) -> Optional[str]:
    """Rien pour un événement qui ne mérite pas la parole. Les fins passent par `gabarit_fin`."""
    if evenement == "jarvis.tache.demarree" and charge.get("differee"):
        return f"{_libelle(charge['recette'])} : je m'y mets."
    if evenement == "jarvis.tache.etape" and charge.get("statut_etape") == "faite":
        return f"{charge['titre']} faite : {_constats(len(charge.get('constats') or []))}."
    if evenement == "jarvis.tache.etape" and charge.get("statut_etape") == "echouee":
        return f"{charge['titre']} a échoué, je continue avec le reste."
    return None
