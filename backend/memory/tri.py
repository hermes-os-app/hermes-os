"""Trier la quarantaine par groupe, sans jamais décider à la place de l'opérateur.

Le 2026-12-23, 45 souvenirs attendaient depuis dix semaines : l'écran les
présentait un par un, et plus de la moitié ne décrivaient qu'un instant de
conversation (« L'utilisateur reprend. », « L'utilisateur mentionne 'option 2'. »).
Personne ne lit 45 cartes pour en garder huit.

Le classement est **mécanique** — des formes de phrase, aucune inférence — et ne
produit qu'une proposition motivée. Écarter reste un geste de l'opérateur,
réversible (`etat` obsolète → actif). Promouvoir n'existe pas en lot : une
promotion est nommée, une par une, c'est ce que protège la quarantaine
(`memory/confiance.py`)."""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from backend.memory.extraction_faits import _mots, est_passager

#: Une consigne donnée pour un travail précis : vraie le jour même, trompeuse après.
_CONSIGNE = re.compile(
    r"^l'utilisateur (?:me |nous )?(?:veut|souhaite|impose|précise|demande|exige|voudrait|"
    r"mentionne|indique|a (?:créé|ajouté|exécuté|modifié|installé|corrigé|supprimé))\b")

#: Part de mots pleins communs à partir de laquelle deux souvenirs disent la même chose.
SEUIL_DOUBLON = 0.7

GROUPES: dict[str, tuple[str, str, bool]] = {
    # clé: (titre, raison, proposer d'écarter)
    "doublon": ("Déjà dit ailleurs", "Un autre souvenir porte les mêmes mots.", True),
    "passager": ("Instants de conversation",
                 "La phrase décrit un moment de l'échange, pas un fait qui dure.", True),
    "consigne": ("Consignes d'un travail passé",
                 "Donnée pour une tâche précise : à écarter si la tâche est finie.", True),
    "durable": ("À lire", "Peut rester vrai : garde ce qui l'est encore.", False),
}


@dataclass(frozen=True)
class Tri:
    groupe: str
    #: Le souvenir dont celui-ci répète le contenu, pour que la raison se vérifie à l'écran.
    double_de: str | None = None


def _proches(a: set[str], b: set[str]) -> bool:
    return bool(a and b) and len(a & b) / len(a | b) >= SEUIL_DOUBLON


def classer(contenu: str, connus: Iterable[tuple[str, str]] = ()) -> Tri:
    """Le groupe d'un souvenir. `connus` : `(id, contenu)` des souvenirs déjà retenus."""
    mots = set(_mots(contenu))
    for ident, autre in connus:
        if _proches(mots, set(_mots(autre))):
            return Tri("doublon", double_de=ident)
    if est_passager(contenu):
        return Tri("passager")
    if _CONSIGNE.match(contenu.casefold().replace("’", "'")):
        return Tri("consigne")
    return Tri("durable")


def grouper(entrees: list[dict]) -> list[dict]:
    """Les souvenirs en quarantaine et en vigueur, rangés par groupe dans l'ordre de `GROUPES`.

    Un doublon se cherche d'abord parmi les souvenirs validés, puis parmi ceux déjà
    vus : le premier (le plus ancien) reste à lire, les suivants le répètent."""
    vivantes = [e for e in entrees if e.get("etat", "actif") == "actif"]
    connus = [(e["id"], e["content"]) for e in vivantes if not e.get("en_quarantaine")]
    rangees: dict[str, list[dict]] = {cle: [] for cle in GROUPES}
    attente = [e for e in vivantes if e.get("en_quarantaine")]
    for e in sorted(attente, key=lambda e: str(e.get("created_at") or "")):
        tri = classer(e["content"], connus)
        rangees[tri.groupe].append({"id": e["id"], "content": e["content"],
                                    "created_at": e.get("created_at"),
                                    "project_id": e.get("project_id"),
                                    "double_de": tri.double_de})
        connus.append((e["id"], e["content"]))
    return [{"groupe": cle, "titre": titre, "raison": raison, "ecarter": ecarter,
             "souvenirs": rangees[cle]}
            for cle, (titre, raison, ecarter) in GROUPES.items() if rangees[cle]]
