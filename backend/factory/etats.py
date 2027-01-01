"""La machine à états d'un travail de la Factory — validée côté serveur.

Inspirée du cycle ZazenCodes (spec → build → revues → décision), adaptée à
Hermes OS : triage, planification et vérification sont des étapes réelles,
la réparation est un état nommé, et l'approbation passe par Aegis.

Le statut d'un **travail** est distinct de celui de ses missions, de ses
revues, de ses tentatives et des sessions runtime : une revue en erreur n'est
pas un travail échoué, une attente de ressource n'est pas un échec du modèle
(`BLOCKED` porte toujours une raison typée).
"""
from __future__ import annotations

from enum import Enum


class Etat(str, Enum):
    RECEIVED = "RECEIVED"
    TRIAGED = "TRIAGED"
    SPECIFIED = "SPECIFIED"
    PLANNED = "PLANNED"
    BUILDING = "BUILDING"
    VERIFYING = "VERIFYING"
    REVIEWING = "REVIEWING"
    NEEDS_REPAIR = "NEEDS_REPAIR"
    AUDITING = "AUDITING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    #: Suspendu par l'opérateur (reprise du mode autonome) : ni un échec, ni un
    #: blocage — personne n'attend rien, sinon lui.
    PAUSED = "PAUSED"
    CANCELLED = "CANCELLED"


TERMINAUX = frozenset({Etat.COMPLETED, Etat.FAILED, Etat.CANCELLED})
#: États où un fil d'orchestration travaille (un redémarrage les interrompt).
ACTIFS = frozenset({Etat.RECEIVED, Etat.TRIAGED, Etat.SPECIFIED, Etat.PLANNED, Etat.BUILDING,
                    Etat.VERIFYING, Etat.REVIEWING, Etat.NEEDS_REPAIR, Etat.AUDITING})

_NOMINAL = {
    Etat.RECEIVED: {Etat.TRIAGED},
    Etat.TRIAGED: {Etat.SPECIFIED},
    Etat.SPECIFIED: {Etat.PLANNED},
    Etat.PLANNED: {Etat.BUILDING},
    Etat.BUILDING: {Etat.VERIFYING},
    # Une validation initiale qui échoue va en réparation, pas en revue.
    Etat.VERIFYING: {Etat.REVIEWING, Etat.NEEDS_REPAIR},
    # Une revue muette sur un travail vérifié : l'opérateur tranche (`porte_qualite.sans_avis`).
    Etat.REVIEWING: {Etat.AUDITING, Etat.NEEDS_REPAIR, Etat.WAITING_APPROVAL},
    # Réparer = un nouveau cycle de construction.
    # Reprises épuisées avec de seules réserves non bloquantes : l'opérateur tranche (`porte_qualite.reserves`).
    Etat.NEEDS_REPAIR: {Etat.BUILDING, Etat.WAITING_APPROVAL},
    Etat.AUDITING: {Etat.COMPLETED, Etat.WAITING_APPROVAL, Etat.NEEDS_REPAIR},
    # L'opérateur commente au lieu d'accorder : ses remarques repartent en réparation.
    Etat.WAITING_APPROVAL: {Etat.COMPLETED, Etat.NEEDS_REPAIR},
    # Débloquer reprend là où l'on s'était arrêté (`etat_avant_blocage`).
    Etat.BLOCKED: {Etat.RECEIVED, Etat.TRIAGED, Etat.SPECIFIED, Etat.PLANNED, Etat.BUILDING,
                   Etat.VERIFYING, Etat.REVIEWING, Etat.NEEDS_REPAIR, Etat.AUDITING,
                   Etat.WAITING_APPROVAL},
    # Reprendre revient à l'état d'où l'on a suspendu (`etat_avant_blocage`).
    Etat.PAUSED: {Etat.RECEIVED, Etat.TRIAGED, Etat.SPECIFIED, Etat.PLANNED, Etat.BUILDING,
                  Etat.VERIFYING, Etat.REVIEWING, Etat.NEEDS_REPAIR, Etat.AUDITING},
}

#: Où l'on peut suspendre : un travail qui travaille. Un blocage attend déjà
#: l'opérateur, une approbation attend Aegis.
PAUSABLES = ACTIFS


def transitions_permises(de: Etat) -> frozenset[Etat]:
    if de in TERMINAUX:
        return frozenset()
    suite = set(_NOMINAL.get(de, set()))
    # Depuis tout état non terminal : bloquer, échouer, annuler.
    suite |= {Etat.FAILED, Etat.CANCELLED}
    if de is not Etat.BLOCKED:
        suite.add(Etat.BLOCKED)
    if de in ACTIFS:
        suite.add(Etat.PAUSED)
    return frozenset(suite)


class TransitionInterdite(ValueError):
    def __init__(self, de: Etat, vers: Etat) -> None:
        super().__init__(f"transition interdite : {de.value} → {vers.value}")
        self.de, self.vers = de, vers


def verifier(de: Etat | str, vers: Etat | str) -> tuple[Etat, Etat]:
    de, vers = Etat(de), Etat(vers)
    if vers not in transitions_permises(de):
        raise TransitionInterdite(de, vers)
    return de, vers


#: Raisons typées d'un blocage : une attente n'est jamais présentée comme un
#: échec du modèle.
RAISONS_BLOCAGE = ("ressource", "approbation", "information", "contexte_obligatoire",
                   "service_indisponible", "interrompu", "conflit_integration",
                   "verdict_invalide", "reprises_epuisees", "sortie_illisible",
                   "ecriture_interdite", "erreur_interne", "stagnation")
