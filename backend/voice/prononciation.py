"""Le dictionnaire de prononciation : réécrire ce qui est **lu**, jamais ce qui est écrit.

Les règles ne s'appliquent qu'au texte envoyé à la synthèse. L'historique de
conversation, ce que l'écran affiche et ce que l'agent a produit restent
intacts : un dictionnaire qui réécrirait la source ferait mentir
l'historique.

## Pourquoi une seule passe

Chaque règle est un littéral (jamais une expression régulière fournie par
l'opérateur : un motif pathologique gèlerait la route de parole). Toutes les
règles d'une langue sont compilées en **une** alternance et le texte est
parcouru **une fois** : le remplacement d'une règle n'est jamais relu par une
autre. `Hermes → Ermès` et `Ermès → Hermes` ne bouclent donc pas, et
elles ne s'enchaînent pas non plus — c'est dit ici parce que c'est la
surprise la plus probable. Quand deux règles s'appliquent au même endroit,
la première dans l'ordre gagne.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.voice import nombres, termes

SCHEMA = 1
REGLES_MAX = 200
MOTIF_MAX = 60
REMPLACEMENT_MAX = 120
LANGUES = ("*", "fr", "en")


class RegleInvalide(ValueError):
    pass


def _fichier() -> Path:
    d = etat.resoudre_racine() / "voix"
    d.mkdir(parents=True, exist_ok=True)
    return d / "prononciation.json"


def lire() -> dict[str, Any]:
    """Les règles enregistrées. Un fichier illisible rend un dictionnaire vide
    **et le dit** (`erreur`) : il ne se passe pas pour « aucune règle »."""
    vide: dict[str, Any] = {"schema": SCHEMA, "revision": 0, "regles": []}
    try:
        brut = json.loads(_fichier().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return vide
    except (OSError, ValueError) as e:
        return {**vide, "erreur": f"dictionnaire illisible : {e}"}
    if not isinstance(brut, dict) or not isinstance(brut.get("regles"), list):
        return {**vide, "erreur": "dictionnaire de forme inattendue"}
    return brut


def valider(regles: Any) -> list[dict[str, Any]]:
    if not isinstance(regles, list):
        raise RegleInvalide("une liste de règles est attendue")
    if len(regles) > REGLES_MAX:
        raise RegleInvalide(f"trop de règles ({len(regles)} > {REGLES_MAX})")
    propres: list[dict[str, Any]] = []
    vus: set[tuple[str, str, bool]] = set()
    for i, r in enumerate(regles, 1):
        if not isinstance(r, dict):
            raise RegleInvalide(f"règle {i} : un objet est attendu")
        motif, rempl = r.get("motif"), r.get("remplacement")
        if not isinstance(motif, str) or not motif.strip():
            raise RegleInvalide(f"règle {i} : motif vide")
        if not isinstance(rempl, str):
            raise RegleInvalide(f"règle {i} : remplacement manquant")
        if len(motif) > MOTIF_MAX or len(rempl) > REMPLACEMENT_MAX:
            raise RegleInvalide(f"règle {i} : motif ≤ {MOTIF_MAX} et remplacement ≤ {REMPLACEMENT_MAX} caractères")
        langue = r.get("langue", "*")
        if langue not in LANGUES:
            raise RegleInvalide(f"règle {i} : langue inconnue ({langue})")
        mot_entier, casse = bool(r.get("mot_entier", True)), bool(r.get("sensible_casse", False))
        cle = (langue, motif if casse else motif.lower(), casse)
        if cle in vus:
            raise RegleInvalide(f"règle {i} : le motif « {motif} » existe déjà pour cette langue")
        vus.add(cle)
        propres.append({"id": str(r.get("id") or uuid.uuid4().hex[:12]), "langue": langue, "motif": motif,
                        "remplacement": rempl, "mot_entier": mot_entier, "sensible_casse": casse})
    return propres


def enregistrer(regles: Any, *, revision_attendue: int | None = None) -> dict[str, Any]:
    courant = lire()
    if revision_attendue is not None and revision_attendue != courant["revision"]:
        raise RegleInvalide(f"dictionnaire modifié ailleurs (révision {courant['revision']})")
    nouveau = {"schema": SCHEMA, "revision": courant["revision"] + 1, "regles": valider(regles)}
    ecrire_texte(_fichier(), json.dumps(nouveau, ensure_ascii=False, indent=2))
    return nouveau


def appliquer(texte: str, langue: str, regles: list[dict[str, Any]] | None = None) -> str:
    """Le texte à lire. `langue` : code court (`fr`) ; les règles `*` valent partout."""
    actives = [r for r in (lire()["regles"] if regles is None else regles)
               if r.get("langue", "*") in ("*", langue[:2].lower())]
    if not texte:
        return texte
    if not actives:
        return _lisible(texte, langue)
    par_groupe: dict[str, dict[str, Any]] = {}
    morceaux: list[str] = []
    for i, r in enumerate(actives):
        nom = f"r{i}"
        motif = re.escape(r["motif"])
        if r.get("mot_entier", True):
            motif = rf"(?<!\w){motif}(?!\w)"
        if not r.get("sensible_casse", False):
            motif = f"(?i:{motif})"
        morceaux.append(f"(?P<{nom}>{motif})")
        par_groupe[nom] = r
    rx = re.compile("|".join(morceaux))
    lu = rx.sub(lambda m: par_groupe[m.lastgroup]["remplacement"], texte)  # type: ignore[index]
    return _lisible(lu, langue)


def _lisible(texte: str, langue: str) -> str:
    """Après les règles de l'opérateur, qui gagnent donc toujours : les termes connus, puis les nombres (une règle écrite avec des chiffres doit
    encore les trouver)."""
    return nombres.normaliser(termes.appliquer(texte) if langue.lower().startswith("fr") else texte, langue)
