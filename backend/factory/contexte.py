"""Préparer le contexte d'un rôle — une seule chaîne, du contrat au prompt.

Avant : quatre mécanismes qui ne se parlaient pas (budget du routeur,
assemblage par segments, relais de mission, compression de session), et un
relais qui valait `None` en production parce qu'aucun contrat n'était écrit.
Ici, pour chaque intervention d'un rôle :

1. le **registre** dit quels segments sont obligatoires et facultatifs ;
2. les données viennent de l'**état persisté** du travail (spécification,
   critères, changements mesurés, verdicts) — jamais d'un résumé ;
3. un segment obligatoire **absent** lève `ContexteObligatoireManquant`
   (l'assemblage générique ignore un texte vide : ici on le refuse avant) ;
4. `assemble_context` applique le budget : facultatifs omis en entier et
   tracés, obligatoire trop grand → `ContextBudgetError`, jamais une coupe ;
5. le **profil** vient du rôle, résolu strictement
   (`context_policy.profile_for_operational_role`) : pas de repli silencieux.

## Budget

Le prompt de la Factory n'est qu'une partie de ce que l'agent reçoit : ses
instructions système, ses schémas d'outils et l'historique de session
s'ajoutent côté runtime, et Hermes OS ne les voit pas. On réserve donc au
prompt du rôle une fraction (`FRACTION_PROMPT`) du plafond du profil. Les
tailles rendues sont des **estimations** (`estimation: true`) à 3 caractères
par jeton — ce que le français mesure (`core/router.py`) ; l'assemblage
générique compte 4, on lui passe donc un budget ramené à la même mesure. La
fenêtre réellement servie et l'admission restent au routeur et au bail.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from typing import Any

from backend.factory.roles import Role
from backend.runtime.context_engineering import (
    CHARS_PER_TOKEN_ESTIMATE, ContextBudget, ContextBudgetError, ContextSegment, assemble_context,
)

#: Caractères par jeton pour le français (mesuré, `core/router.py`).
CARACTERES_PAR_JETON = 3.0
#: Part du plafond du profil laissée au prompt du rôle.
FRACTION_PROMPT = 0.4
#: Part de la fenêtre **chargée** qu'un rôle peut remplir (socle de l'agent compris) avant sa première réponse :
#: le reste est la place de ses lectures d'outils, de son raisonnement et de sa réponse. Au-delà, une revue a
#: débordé en 7 messages (fact_5fc1b42e3c38, 2026-10-22).
PART_DE_FENETRE = 0.6
#: Un prompt plus gros se lit en dizaines de minutes de préremplissage sur une carte de 16 Go.
PROMPT_MAX_JETONS = 45_000

#: Priorité des segments facultatifs (le plus utile survit d'abord) et ordre
#: d'affichage dans le prompt.
PRIORITE = {"acceptation": 95, "skills": 92, "lecons": 87, "diff": 85, "findings": 90, "revue_precedente": 80, "validations": 70, "plan": 60,
            "diagnostic": 60, "carte_projet": 65, "rendu": 88, "images": 75, "contraintes": 50, "conventions_projet": 30, "connaissances": 20}
ORDRE = ["objectif", "demande", "workspace", "contraintes", "specification", "criteres", "plan", "carte_projet",
         "acceptation", "skills", "lecons", "validations", "changements", "diff", "echec", "diagnostic", "findings", "verdicts",
         "revue_precedente", "images", "rendu", "conventions_projet", "connaissances"]
TITRES = {"objectif": "Objectif", "demande": "Demande d'origine", "workspace": "Workspace",
          "contraintes": "Contraintes", "specification": "Spécification",
          "criteres": "Critères d'acceptation", "plan": "Plan", "validations": "Validations prévues",
          "changements": "Changements mesurés sur le disque",
          "diff": "Diff depuis le point de restauration", "echec": "Échec à diagnostiquer",
          "diagnostic": "Diagnostic", "findings": "Findings bloquants à traiter",
          "verdicts": "Verdicts des revues du cycle", "revue_precedente": "Ta revue précédente",
          "conventions_projet": "Conventions du projet",
          "carte_projet": "Carte du projet",
          "acceptation": "Tests d'acceptation",
          "skills": "Skills à appliquer (déjà chargées : ne les rouvre pas)",
          "lecons": "Leçons des travaux précédents de ce type",
          "connaissances": "Travaux comparables en mémoire",
          "images": "Images du workspace (décrites par Hermes Eyes)",
          "rendu": "Rendu réel de la page, photographié dans Chromium et décrit par Hermes Eyes"}


class ContexteObligatoireManquant(RuntimeError):
    def __init__(self, role: str, manquants: list[str]) -> None:
        super().__init__(f"{role} : contexte obligatoire absent — {', '.join(manquants)}")
        self.role, self.manquants = role, manquants


@dataclass
class ContextePrepare:
    role: str
    texte: str
    profil: str
    plafond_profil: int
    budget_estime: int
    utilise_estime: int
    inclus: list[str]
    omis: list[str]
    mesures: dict[str, Any] = field(default_factory=dict)

    def en_dict(self) -> dict[str, Any]:
        return {"role": self.role, "profil": self.profil, "plafond_profil": self.plafond_profil,
                "budget_estime": self.budget_estime, "utilise_estime": self.utilise_estime,
                "inclus": self.inclus, "omis": self.omis, "estimation": True,
                "caracteres_par_jeton": CARACTERES_PAR_JETON, **self.mesures}


def estimer(texte: str) -> int:
    return ceil(len(texte) / CARACTERES_PAR_JETON) if texte else 0


def _bloc(nom: str, contenu: Any) -> str:
    if contenu is None:
        return ""
    if isinstance(contenu, (list, tuple)):
        lignes = [f"- {x}" if not isinstance(x, dict) else "- " + _ligne(x) for x in contenu if x]
        corps = "\n".join(lignes)
    elif isinstance(contenu, dict):
        corps = "\n".join(f"- {k} : {v}" for k, v in contenu.items() if v not in (None, "", [], {}))
    else:
        corps = str(contenu).strip()
    return f"## {TITRES.get(nom, nom)}\n{corps}" if corps.strip() else ""


def _ligne(d: dict) -> str:
    return " · ".join(f"{k}={v}" for k, v in d.items() if v not in (None, "", [], {}))


def budget_du_prompt(plafond_profil: int, fenetre: int | None, socle: int) -> int:
    """Les jetons que le prompt d'un rôle peut occuper. Sans fenêtre ni socle connus : la fraction du plafond
    du profil, comme avant. Sinon la place qui reste dans la fenêtre chargée une fois le socle de l'agent
    retiré, jamais sous la fraction historique ni au-delà de `PROMPT_MAX_JETONS`."""
    historique = int(plafond_profil * FRACTION_PROMPT)
    if not fenetre or not socle:
        return historique
    return max(historique, min(int(fenetre * PART_DE_FENETRE) - socle, PROMPT_MAX_JETONS))


def preparer(role: Role, donnees: dict[str, Any], *, consigne: str,
             plafond: int | None = None, fenetre: int | None = None,
             socle: dict[str, Any] | None = None) -> ContextePrepare:
    """Assembler le contexte d'un rôle. `donnees` : segment → contenu.

    `consigne` (le contrat de sortie du rôle) est toujours en tête et compte
    comme obligatoire."""
    from backend.runtime.context_policy import profile_for_operational_role

    profil = profile_for_operational_role(role.id)
    plafond_profil = plafond or profil.context_ceiling
    jetons_socle = int((socle or {}).get("jetons") or 0)
    budget_estime = budget_du_prompt(plafond_profil, fenetre, jetons_socle)

    manquants = [s for s in role.segments_obligatoires if not _bloc(s, donnees.get(s))]
    if manquants:
        raise ContexteObligatoireManquant(role.id, manquants)

    segments = [ContextSegment("consigne", consigne, priority=1000, mandatory=True, order=-1)]
    for nom in (*role.segments_obligatoires, *role.segments_facultatifs):
        texte = _bloc(nom, donnees.get(nom))
        if not texte:
            continue
        segments.append(ContextSegment(nom, texte, priority=PRIORITE.get(nom, 100),
                                       mandatory=nom in role.segments_obligatoires,
                                       order=ORDRE.index(nom) if nom in ORDRE else 99))
    # Budget en « jetons à 4 caractères » de l'assemblage générique, ramené à
    # la mesure française : même nombre de caractères autorisés.
    budget_generique = max(1, int(budget_estime * CARACTERES_PAR_JETON / CHARS_PER_TOKEN_ESTIMATE))
    assemblage = assemble_context(segments, ContextBudget(budget_generique))  # lève si obligatoire > budget
    facultatifs_absents = [s for s in role.segments_facultatifs if not _bloc(s, donnees.get(s))]
    return ContextePrepare(
        role=role.id, texte=assemblage.text, profil=profil.name, plafond_profil=plafond_profil,
        budget_estime=budget_estime, utilise_estime=estimer(assemblage.text),
        inclus=list(assemblage.included), omis=list(assemblage.omitted),
        mesures={"facultatifs_absents": facultatifs_absents,
                 **({"fenetre": fenetre, "socle_jetons": jetons_socle,
                     "socle_mesure": bool((socle or {}).get("mesure")),
                     "part_de_fenetre": round((jetons_socle + estimer(assemblage.text)) / fenetre, 3)}
                    if fenetre and jetons_socle else {})})


__all__ = ["budget_du_prompt", "ContexteObligatoireManquant", "ContextBudgetError", "ContextePrepare", "preparer",
           "estimer"]
