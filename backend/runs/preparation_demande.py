"""Préparer une demande pour Mission ou Objectif (2026-10-16).

## Pourquoi

Une demande tapée d'un trait (« fais-moi un site pour le club ») part telle
quelle au planificateur. Il en tire des tâches, mais rien ne lui dit ce qui
prouvera la réussite, ce qui est interdit, ni — pour un objectif autonome —
quand s'arrêter. Ces manques se paient plus tard : une mission « réussie »
dont personne ne sait dire si elle a fait ce qui était demandé.

## Ce que fait ce module

Il **range** la demande dans le gabarit du mode choisi, sans rien inventer
sur le fond :

* chaque ligne de l'opérateur est conservée, mot pour mot, et rangée dans
  la section qu'elle désigne (contrainte, critère, étape, contexte) ;
* les sections propres au mode (validation d'une mission ; périmètre,
  erreurs, arrêt d'un objectif) reçoivent des consignes **courtes et fixes**,
  les mêmes pour toutes les demandes — ce sont des règles du système, pas
  des suppositions sur le travail ;
* ce qui manque est **signalé** (`manques`) au lieu d'être deviné : sans
  critère de réussite, le gabarit le dit, il n'en fabrique pas.

Déterministe et sans modèle : la carte est souvent tenue par une campagne
ou une mission, et une reformulation par un modèle pourrait déplacer le
sens d'une demande sans que l'opérateur le voie. Le résultat est une
**proposition** : l'interface la montre, l'opérateur l'applique ou non.

La première ligne reste l'objectif en une phrase : c'est elle qui devient
le titre d'une mission et que l'interpréteur d'un objectif lit d'abord.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

MODES = ("mission", "objectif")
MAX_ENTREE = 20_000

_PUCE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|[a-z][.)])\s+", re.I)
_TITRE = re.compile(r"^\s*(?:#+\s*)?([A-Za-zÀ-ÿ' ]{3,40})\s*:?\s*$")
#: « Objectif : migrer la base » — un intitulé suivi de son contenu.
_TITRE_EN_LIGNE = re.compile(r"^\s*(?:#+\s*)?([A-Za-zÀ-ÿ' ]{3,40}?)\s*:\s+(\S.*)$")
_CONTRAINTE = re.compile(
    r"\b(ne (?:pas|jamais|rien)|n'\w+ pas|jamais|interdit|uniquement|seulement|"
    r"pas de\b|aucune?\b|ne doit pas|éviter|garder|conserver|respecter)", re.I)
#: « sans » contraint (« sans dépendance externe ») sauf dans un critère
#: (« s'affiche sans erreur »).
_SANS = re.compile(r"\bsans\b", re.I)
_CRITERE = re.compile(
    r"\b(doit|doivent|critère|réussi|réussite|valid|vérifi|tests? (?:passe|vert)|"
    r"fonctionne|affiche|retourne|renvoie|accept)", re.I)

#: Les intitulés reconnus quand l'opérateur a déjà structuré sa demande.
_SECTIONS = {
    "contexte": "contexte", "étapes": "etapes", "etapes": "etapes", "plan": "etapes",
    "contraintes": "contraintes", "critères de réussite": "criteres", "criteres de reussite": "criteres",
    "critères": "criteres", "criteres": "criteres", "validation": "validation",
    "validations": "validation", "objectif": "objectif",
    # Les intitulés du gabarit d'un objectif : repréparer un texte déjà
    # préparé ne doit rien dupliquer.
    "périmètre d'autonomie": "perimetre", "perimetre d'autonomie": "perimetre",
    "stratégie": "strategie", "strategie": "strategie", "gestion des erreurs": "erreurs",
    "conditions d'arrêt": "arret", "conditions d'arret": "arret",
    "vérification du résultat": "criteres", "verification du resultat": "criteres",
}

VALIDATION_MISSION = (
    "Vérifier chaque livrable sur le disque du projet, jamais d'après le récit d'exécution.",
    "Lancer les tests du projet s'il en a ; un test rouge est un échec, pas un détail.",
)
PERIMETRE_OBJECTIF = (
    "Agir uniquement dans le projet de travail ; toute action hors de ce périmètre, "
    "suppression ou envoi externe passe par une approbation.",
)
STRATEGIE_OBJECTIF = (
    "Lire l'existant avant de modifier ; découper en étapes courtes, chacune vérifiable.",
)
ERREURS_OBJECTIF = (
    "Sur un échec : établir la cause sur les faits (sortie, disque), corriger, réessayer "
    "au plus deux fois, puis s'arrêter en expliquant.",
)
ARRET_OBJECTIF = (
    "S'arrêter quand tous les critères de réussite sont vérifiés, quand le budget est "
    "atteint, ou sur un blocage — et dire lequel.",
)


@dataclass
class Preparation:
    mode: str
    texte: str
    sections: dict[str, list[str]] = field(default_factory=dict)
    manques: list[str] = field(default_factory=list)
    deja_structuree: bool = False

    def en_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "texte": self.texte, "sections": self.sections,
                "manques": self.manques, "deja_structuree": self.deja_structuree}


class DemandeInvalide(ValueError):
    pass


def _nettoyer(ligne: str) -> str:
    return _PUCE.sub("", ligne).strip()


def _phrases(texte: str) -> list[str]:
    """Un paragraphe d'un trait, coupé en phrases ; les lignes restent des lignes."""
    sortie: list[str] = []
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if not ligne:
            continue
        if _PUCE.match(ligne):
            sortie.append(ligne)
            continue
        sortie.extend(p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý])", ligne) if p.strip())
    return sortie


def _ranger(lignes: list[str]) -> tuple[dict[str, list[str]], bool]:
    """Chaque ligne dans une section : par intitulé explicite d'abord, par
    son contenu sinon. Rend aussi « la demande était déjà structurée »."""
    sections: dict[str, list[str]] = {k: [] for k in
                                      ("objectif", "contexte", "etapes", "contraintes", "criteres",
                                       "validation", "perimetre", "strategie", "erreurs", "arret")}
    courante: Optional[str] = None
    intitules = 0
    for brute in lignes:
        m = _TITRE.match(brute)
        cle = _SECTIONS.get(m.group(1).strip().lower()) if m else None
        if cle:
            courante, intitules = cle, intitules + 1
            continue
        m = _TITRE_EN_LIGNE.match(brute)
        cle = _SECTIONS.get(m.group(1).strip().lower()) if m else None
        if cle:
            courante, intitules = cle, intitules + 1
            sections[cle].append(_nettoyer(m.group(2)))
            continue
        ligne = _nettoyer(brute)
        if not ligne:
            continue
        if courante:
            sections[courante].append(ligne)
        elif not sections["objectif"]:
            sections["objectif"].append(ligne)
        elif re.match(r"^\s*\d+[.)]\s+", brute):
            sections["etapes"].append(ligne)
        elif _CONTRAINTE.search(ligne) or (_SANS.search(ligne) and not _CRITERE.search(ligne)):
            sections["contraintes"].append(ligne)
        elif _CRITERE.search(ligne):
            sections["criteres"].append(ligne)
        else:
            sections["contexte"].append(ligne)
    return sections, intitules >= 2


def _sans_doublon(*groupes: Any) -> list[str]:
    vus: list[str] = []
    for g in groupes:
        for l in g:
            if l not in vus:
                vus.append(l)
    return vus


def _bloc(titre: str, lignes: list[str] | tuple[str, ...], *, numerote: bool = False) -> str:
    if not lignes:
        return ""
    corps = "\n".join(f"{i}. {l}" if numerote else f"- {l}" for i, l in enumerate(lignes, 1))
    return f"{titre} :\n{corps}"


def preparer(mode: str, texte: str, *, projet: Optional[dict[str, str]] = None) -> Preparation:
    """La demande rangée dans le gabarit du mode. Lève `DemandeInvalide`."""
    if mode not in MODES:
        raise DemandeInvalide(f"mode inconnu {mode!r} : 'mission' ou 'objectif'")
    texte = (texte or "").strip()
    if not texte:
        raise DemandeInvalide("la demande est vide")
    if len(texte) > MAX_ENTREE:
        raise DemandeInvalide(f"demande trop longue ({len(texte)} caractères, {MAX_ENTREE} au plus)")
    sections, deja = _ranger(_phrases(texte))
    if not sections["objectif"]:
        # Une demande faite uniquement de sections : la première ligne utile
        # devient l'objectif, sans être retirée de sa section.
        premiere = next((l for k in ("etapes", "criteres", "contexte", "contraintes")
                         for l in sections[k]), "")
        sections["objectif"] = [premiere] if premiere else []
    objectif = " ".join(sections["objectif"])
    contexte = [l for l in sections["contexte"] if not l.startswith("Projet de travail :")]
    if projet and projet.get("nom"):
        contexte.insert(0, f"Projet de travail : {projet['nom']}"
                        + (f" ({projet['chemin']})" if projet.get("chemin") else ""))

    manques: list[str] = []
    if not sections["criteres"]:
        manques.append("Aucun critère de réussite : dis ce qui prouvera que c'est réussi "
                       "(un fichier, un test, un comportement visible).")
    if not projet:
        manques.append("Aucun projet de travail : sans dossier, rien ne se vérifie sur le disque.")
    if mode == "mission" and not sections["etapes"]:
        manques.append("Pas d'étapes données : le planificateur décomposera lui-même.")
    if len(objectif.split()) < 5:
        manques.append("Objectif très court : précise ce qui doit exister à la fin.")

    blocs = [objectif, _bloc("Contexte", contexte)]
    if mode == "mission":
        blocs += [_bloc("Étapes", sections["etapes"], numerote=True),
                  _bloc("Contraintes", sections["contraintes"]),
                  _bloc("Critères de réussite", sections["criteres"]),
                  _bloc("Validation", _sans_doublon(sections["validation"], VALIDATION_MISSION))]
    else:
        # Une ligne déjà là (repréparation) n'est pas répétée ; les consignes
        # fixes d'un gabarit de mission ne deviennent pas des critères.
        fixes = set(VALIDATION_MISSION) | set(PERIMETRE_OBJECTIF) | set(STRATEGIE_OBJECTIF) \
            | set(ERREURS_OBJECTIF) | set(ARRET_OBJECTIF)
        blocs += [_bloc("Périmètre d'autonomie", _sans_doublon(PERIMETRE_OBJECTIF, sections["perimetre"],
                                                              sections["contraintes"])),
                  _bloc("Stratégie", _sans_doublon(STRATEGIE_OBJECTIF, sections["strategie"],
                                                   sections["etapes"])),
                  _bloc("Gestion des erreurs", _sans_doublon(ERREURS_OBJECTIF, sections["erreurs"])),
                  _bloc("Conditions d'arrêt", _sans_doublon(ARRET_OBJECTIF, sections["arret"])),
                  _bloc("Vérification du résultat",
                        [l for l in _sans_doublon(sections["criteres"], sections["validation"])
                         if l not in fixes])]
    rendu = "\n\n".join(b for b in blocs if b)
    return Preparation(mode=mode, texte=rendu, sections=sections, manques=manques,
                       deja_structuree=deja)


__all__ = ["DemandeInvalide", "MODES", "Preparation", "preparer"]
