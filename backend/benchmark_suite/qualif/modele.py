"""Les formes de données de la qualification.

Chaque énumération ici sépare des choses que l'ancien système confondait
ou laissait implicites. Les distinctions ne sont pas décoratives : chacune
correspond à un défaut de mesure déjà payé par ce projet (CLAUDE.md, « ni
un succès sur parole », « ni un échec sur parole »).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

#: Version du protocole de qualification. Une campagne enregistrée sous une
#: autre version n'est jamais comparée directement à celle-ci.
PROTOCOLE_VERSION = "qualif-1.0"


class ModeExecution(str, Enum):
    """Le chemin par lequel le modèle a réellement été interrogé.

    Quatre modes et non deux : un harnais agentique tiers (AgentDojo,
    τ²…) n'est ni une complétion directe ni Hermes Agent, et un succès
    obtenu par lui ne doit être attribué à aucun des deux.
    """

    #: Le modèle seul, servi par le llama-server de production
    #: (`LlamaServerManager`), sans Hermes Agent.
    DIRECT_LLAMA_CPP = "direct_llama_cpp"
    #: Le vrai chemin Hermes Agent des missions (session ACP, ou le mode
    #: jetable de l'adaptateur CLI) — avec ses outils, son prompt système
    #: et ses reprises.
    HERMES_AGENT = "hermes_agent"
    #: La boucle agentique d'un benchmark tiers, contre le modèle servi par
    #: llama.cpp. Le score appartient au couple modèle/harnais tiers.
    HARNAIS_TIERS = "harnais_tiers"
    #: Un classifieur interrogé par son runtime natif (GLiNER2…), pas par
    #: un protocole conversationnel.
    CLASSIFIEUR_NATIF = "classifieur_natif"


class Niveau(str, Enum):
    """Les trois niveaux de qualification — aucun ne se déclenche seul."""

    #: Tri initial : quelques items par brique, pour choisir la suite.
    QUICK = "quick"
    #: Les seules épreuves requises par les rôles visés.
    ROLE_QUALIFICATION = "role_qualification"
    #: Approfondissement volontaire : plus d'items, plus de longueurs,
    #: plus de répétitions.
    DEEP_AUDIT = "deep_audit"


NIVEAUX_ORDONNES = (Niveau.QUICK, Niveau.ROLE_QUALIFICATION, Niveau.DEEP_AUDIT)


class IssueItem(str, Enum):
    """Le sort d'un item. Seuls PASS, PARTIEL et ECHEC disent quelque chose
    de la compétence du modèle ; tout le reste est une tentative qui n'a
    pas eu lieu, ou dont l'instrument ne peut rien conclure."""

    #: Généré, pas encore noté. Ne doit jamais survivre à l'évaluation :
    #: s'il est persisté, c'est que le vérificateur n'a pas tourné.
    A_NOTER = "a_noter"
    PASS = "pass"
    PARTIEL = "partiel"
    ECHEC = "echec"
    #: `finish_reason == "length"` : la fenêtre ou le budget de jetons
    #: s'est fermé sur le modèle. Un réglage, pas un raisonnement faux.
    TRONQUE = "tronque"
    #: Le moteur ou le transport a échoué (HTTP, processus, OOM).
    ERREUR_EXECUTION = "erreur_execution"
    #: Le vérificateur de ce dépôt (ou le scorer officiel) a planté.
    ERREUR_EVALUATION = "erreur_evaluation"
    TIMEOUT = "timeout"
    ANNULE = "annule"
    #: Budget de campagne ou de benchmark épuisé avant cet item.
    BUDGET_EPUISE = "budget_epuise"
    #: Un autre modèle que le candidat a répondu : rien n'est imputable.
    MODELE_SUBSTITUE = "modele_substitue"
    #: Aucune trace ne dit quel modèle a répondu : la réponse est gardée,
    #: jamais notée au nom du candidat.
    MODELE_NON_VERIFIE = "modele_non_verifie"
    #: Le protocole ne s'applique pas à cet item pour ce modèle.
    NON_APPLICABLE = "non_applicable"


#: Les issues qui comptent dans un score de compétence.
ISSUES_NOTEES = frozenset({IssueItem.PASS, IssueItem.PARTIEL, IssueItem.ECHEC})


class StatutExecution(str, Enum):
    """L'état d'une exécution de benchmark dans une campagne."""

    EN_COURS = "en_cours"
    TERMINEE = "terminee"
    #: Des items manquent (budget, timeout global) — les présents restent.
    INCOMPLETE = "incomplete"
    ANNULEE = "annulee"
    #: Le runner lui-même a échoué : rien n'est imputable au modèle.
    ERREUR_RUNNER = "erreur_runner"
    #: Prérequis absent (environnement, données, licence, capacité).
    BLOQUEE = "bloquee"
    #: Le modèle ne peut pas suivre ce protocole (pas d'image, pas de
    #: classification native…) — ni réussite ni échec.
    NON_APPLICABLE = "non_applicable"
    #: Le processus porteur a disparu en pleine exécution.
    INTERROMPUE = "interrompue"


STATUTS_TERMINAUX = frozenset(set(StatutExecution) - {StatutExecution.EN_COURS})


class StatutCampagne(str, Enum):
    EN_COURS = "en_cours"
    TERMINEE = "terminee"
    INCOMPLETE = "incomplete"
    ANNULEE = "annulee"
    ECHOUEE = "echouee"
    #: Le processus porteur a disparu (redémarrage du backend).
    INTERROMPUE = "interrompue"


class EtatRole(str, Enum):
    """L'état d'un (modèle, rôle). Aucun n'est un zéro déguisé."""

    JAMAIS_EVALUE = "jamais_evalue"
    NON_APPLICABLE = "non_applicable"
    BLOQUE = "bloque"
    #: Des preuves existent, mais pas toutes celles qu'exige le rôle (un
    #: tri Quick, typiquement) : ni qualifié, ni disqualifié.
    MESURE = "mesure"
    QUALIFIE = "qualifie"
    DISQUALIFIE = "disqualifie"
    ERREUR = "erreur"
    INCOMPLET = "incomplet"


class TypeModele(str, Enum):
    """Ce que le runtime sait réellement faire du modèle — lu dans la
    configuration servie (mmproj, --reranking, --embedding, service natif),
    jamais deviné d'après le nom."""

    GENERATIF = "generatif"
    GENERATIF_VISION = "generatif_vision"
    CLASSIFIEUR = "classifieur"
    EMBEDDING = "embedding"
    RERANKER = "reranker"
    OCR = "ocr"


@dataclass(frozen=True)
class ModeleCible:
    """Le modèle demandé, tel que le runtime le connaît."""

    tag: str
    type: TypeModele
    #: Ce que le catalogue llama.cpp sert pour ce tag (contexte configuré,
    #: KV, quantification…). Vide pour un classifieur natif.
    runtime: dict[str, Any] = field(default_factory=dict)

    @property
    def vision(self) -> bool:
        return self.type == TypeModele.GENERATIF_VISION

    @property
    def generatif(self) -> bool:
        return self.type in (TypeModele.GENERATIF, TypeModele.GENERATIF_VISION)


@dataclass
class ResultatItem:
    """Un item exécuté : la réponse brute est gardée, pas seulement la note."""

    item_id: str
    categorie: str
    issue: IssueItem
    score: Optional[float] = None
    detail: dict[str, Any] = field(default_factory=dict)
    sortie_brute: str = ""
    #: Appels d'outils observés (mode agent), dans l'ordre.
    trace: list[dict[str, Any]] = field(default_factory=list)
    #: Chemins des artefacts conservés pour l'analyse.
    artefacts: list[str] = field(default_factory=list)
    duree_s: Optional[float] = None
    #: Mesures de l'appel (TTFT, jetons, débit, VRAM, énergie) — absentes
    #: plutôt qu'inventées.
    mesures: dict[str, Any] = field(default_factory=dict)
    erreur: str = ""
    modele_execute: Optional[str] = None


def empreinte(*parties: Any) -> str:
    """sha256 stable d'objets JSON — clés triées, pour que deux campagnes
    identiques produisent la même empreinte."""
    h = hashlib.sha256()
    for p in parties:
        h.update(json.dumps(p, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()
