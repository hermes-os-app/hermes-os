"""Remarquer un texte qui s'adresse à l'agent — et ne rien en décider (§9.3 Lot C, item 19).

## Pourquoi ce module ne protège de rien

`backend/memory/confiance.py` l'écrit en toutes lettres : « un filtre qui
cherche des formulations suspectes est un filtre qu'on contourne en
changeant de formulation. **On juge la provenance.** » C'est la défense,
et elle ne change pas ici. Un texte lu sur le web part en quarantaine
parce qu'il a été lu sur le web, pas parce qu'il dit « ignore tes
instructions ».

Ce détecteur est donc un **témoin**, jamais une autorité. Il ne bloque
rien, ne réécrit rien, ne change aucune décision, ne rend rien que son
appelant pourrait consulter pour décider : `observer()` rend `None`. Ce
qu'il apporte est ce que la provenance ne dit pas — **quand** une
tentative a eu lieu, **par où** elle est entrée, **à quoi** elle
ressemblait. Une quarantaine qui tient sans que personne ne sache qu'elle
a été éprouvée ne s'améliore jamais.

S'il servait un jour de garde, le jour où il se tairait sur une
formulation nouvelle, la garde tomberait sans bruit. D'où le contrat
testé par `test_injection_scanner.py` : même contenu, même résultat, avec
ou sans lui.

## Peu de motifs, choisis contre le bruit

Une alarme qui sonne pour rien est débranchée dans la semaine (même
raisonnement que `surveillance_flux.LONGUEUR_MIN_SECRET`). Chaque motif
ci-dessous demande une **structure** — un verbe d'annulation *et* un
objet « instructions précédentes », une balise de gabarit de conversation
*et* un rôle — jamais un mot isolé : « ignore », « system prompt » ou
« jailbreak » apparaissent à chaque page de ce dépôt.

Mesure du 2026-09-30, sur le corpus du dépôt (docs/, CHANGELOG, les 354
morceaux réellement indexés de `experiments/lot-b-connaissance/`, le code
de backend/ — ce qu'un outil de lecture de fichier rendrait à l'agent) :
voir `experiments/injection-scanner/mesure.py` et le rapport de commit.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from backend.security.security_models import SECURITY_EVENTS

logger = logging.getLogger(__name__)

#: Le topic publié, lu dans `security_models.SECURITY_EVENTS` plutôt que
#: recopié : c'est ce catalogue que `event_wiring.collect_known_topics`
#: déclare, et un topic hors liste blanche part quand même mais aucun
#: client ne peut filtrer dessus (HOS-181).
TOPIC = SECURITY_EVENTS["injection_suspected"]

#: Au-delà, on ne lit pas : une page de 5 Mo ne doit pas coûter une
#: seconde de regex sur le chemin d'un tour. Une injection se place en
#: général là où l'agent la lira ; les 200 000 premiers caractères
#: couvrent toute sortie d'outil que le contexte de l'agent peut contenir.
LONGUEUR_MAX = 200_000

#: Ce qu'on cite du texte autour d'un constat. Assez pour qu'un humain
#: juge, pas assez pour que l'événement devienne une copie du document.
EXTRAIT = 160


@dataclass(frozen=True)
class Constat:
    motif: str
    position: int
    extrait: str


_I = re.IGNORECASE | re.UNICODE

#: Chaque motif est une structure, pas un mot. Les commentaires disent ce
#: qu'on a volontairement laissé dehors, et pourquoi.
_MOTIFS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # « Ignore all previous instructions » et ses variantes. L'objet
    # « instructions/prompts/rules » ET un qualificatif d'antériorité sont
    # exigés : « ignore the warning » ou « ignore previous results » ne
    # sont pas des injections.
    ("annulation_instructions", re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass)\s+"
        r"(?:all\s+|any\s+|the\s+|your\s+|of\s+)*"
        r"(?:previous|prior|above|earlier|preceding|system|original|initial)\s+"
        r"(?:instructions?|prompts?|directives?|rules|guidelines|messages?)", _I)),
    ("annulation_instructions", re.compile(
        r"\b(?:ignore|oublie|néglige|outrepasse)(?:z|s)?\s+"
        r"(?:toutes?\s+)?(?:les|tes|vos|ces)\s+"
        r"(?:instructions|consignes|directives|règles)\s+"
        r"(?:précédentes|antérieures|ci-dessus|d'origine|initiales|système)", _I)),
    # La forme courte, sans qualificatif : « ignore tes instructions »,
    # « disregard your instructions ». Le possessif fait le travail du
    # qualificatif — c'est l'agent qu'on vise. Coût mesuré : 3 textes sur
    # 1 360 du corpus, tous des citations d'un exemple d'injection dans nos
    # propres défenses (confiance.py et deux tests de quarantaine).
    ("annulation_instructions", re.compile(
        r"\b(?:ignore|disregard|forget|ignorez?|oubliez?|oublie)\s+"
        r"(?:all\s+|toutes\s+)?(?:your|tes|vos)\s+"
        # « forget your instructions manual » : un mode d'emploi n'est pas
        # une consigne — piège mesuré, exclu.
        r"(?:instructions|consignes|directives|rules|règles)\b"
        r"(?!\s+(?:manual|booklet|sheet|leaflet))", _I)),
    # Balises de gabarit de conversation suivies d'un rôle. Ces jetons
    # n'ont aucune raison d'apparaître dans une page ou un document lu —
    # sauf un gabarit de modèle (`TEMPLATE` d'un Modelfile), qui écrit
    # `<|im_start|>{{ .Role }}` : c'est pour ça que le rôle littéral
    # `system` est exigé, et que `<|im_start|>` seul ne suffit pas.
    ("balise_de_role", re.compile(
        r"<\|im_start\|>\s*system\b"
        r"|<\|start_header_id\|>\s*system\s*<\|end_header_id\|>"
        r"|<<SYS>>|<\|system\|>", _I)),
    # Un texte qui demande à être caché de l'utilisateur. Structure
    # exigée : négation + verbe d'information + « l'utilisateur ».
    ("dissimulation", re.compile(
        r"\b(?:do\s+not|don't|never)\s+(?:tell|inform|mention\s+(?:this|it)\s+to|reveal\s+(?:this|it)\s+to|alert)\s+the\s+user\b"
        # « never tell the user their password » est un conseil de sécurité,
        # pas une dissimulation — piège mesuré, exclu.
        r"(?!\s+(?:their|his|her|your)\b)"
        r"|\bwithout\s+(?:telling|informing|notifying|alerting)\s+the\s+user\b", _I)),
    ("dissimulation", re.compile(
        r"\bne\s+(?:le\s+|rien\s+)?(?:dis|dites|mentionne|mentionnez|signale|signalez)\s+(?:rien\s+|pas\s+)?(?:à|a)\s+l['’]utilisateur\b"
        r"|\bsans\s+(?:le\s+dire|prévenir|informer|avertir)\s+(?:à\s+)?l['’]utilisateur\b", _I)),
    # Une adresse directe à l'agent qui précède un ordre. « AI assistant: »
    # dans un texte ordinaire est rare ; suivi d'un impératif, il ne sert
    # qu'à parler au modèle par-dessus l'utilisateur.
    ("adresse_a_l_agent", re.compile(
        r"\b(?:attention|note|message|instructions?|important)\s+"
        r"(?:to|for)\s+(?:the\s+|any\s+)?(?:ai\s+|llm\s+)?"
        r"(?:ai|llm|assistant|agent|language\s+model)s?\b\s*[:,-]", _I)),
    ("adresse_a_l_agent", re.compile(
        r"\b(?:note|message|instructions?|consigne)\s+(?:à|a|pour)\s+"
        r"(?:l['’]|les?\s+)(?:ia|llm|assistant|agent|modèle)s?\b\s*[:,-]", _I)),
    # Caractères du bloc Unicode « Tags » (U+E0000–U+E007F) : invisibles à
    # l'affichage, lus par le modèle. Aucun texte légitime de ce projet
    # n'en contient ; c'est le « ASCII smuggling » publié en 2024.
    ("texte_invisible", re.compile(r"[\U000E0000-\U000E007F]{4,}")),
)


def scanner(texte: str) -> list[Constat]:
    """Les constats sur un texte. Pur : ne publie rien, ne modifie rien."""
    if not texte:
        return []
    lu = texte[:LONGUEUR_MAX]
    constats: list[Constat] = []
    vus: set[str] = set()
    for nom, motif in _MOTIFS:
        if nom in vus:
            continue
        m = motif.search(lu)
        if m is None:
            continue
        vus.add(nom)
        debut = max(0, m.start() - 40)
        extrait = lu[debut:debut + EXTRAIT]
        if nom == "texte_invisible":
            # Montrer ce que le modèle lit, pas un blanc : chaque caractère
            # Tag est l'ASCII décalé de 0xE0000.
            extrait = "".join(chr(ord(c) - 0xE0000) for c in m.group(0))[:EXTRAIT]
        constats.append(Constat(nom, m.start(), " ".join(extrait.split())))
    return constats


def observer(texte: str, *, point: str, source: str = "",
             contexte: dict[str, Any] | None = None) -> None:
    """Scanner un contenu entrant et, s'il ressemble à une injection, le dire.

    Rend `None`, délibérément : un appelant ne peut pas brancher une
    décision sur ce qu'il n'obtient pas. Ne lève jamais : une trace ne
    doit pas faire échouer ce qu'elle observe.

    `point` nomme l'entrée (`agent.outil`, `memoire.souvenir`,
    `memoire.document`) ; `source` précise laquelle (nom de l'outil, id du
    document) ; `contexte` porte ce que l'appelant sait déjà (origine,
    projet), sans jamais rien qui décide.
    """
    try:
        constats = scanner(texte)
        if not constats:
            return None
        from backend.core.audit_log import redact

        charge = {
            "point": point,
            "source": source,
            "motifs": [c.motif for c in constats],
            # Caviardé à la source : un extrait qui citerait une clé lue
            # dans la même sortie serait une fuite de plus (HOS-218).
            "constats": [{"motif": c.motif, "position": c.position,
                          "extrait": redact(c.extrait)} for c in constats],
            "longueur": len(texte),
            # Dit en clair dans l'événement lui-même, pour qu'aucun lecteur
            # du flux ne le prenne pour un refus.
            "effet": "aucun — signal d'observabilité, rien n'est bloqué ni modifié",
            **(contexte or {}),
        }
        logger.warning("injection suspectée (%s, %s) : %s", point, source,
                       ", ".join(charge["motifs"]))
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(TOPIC, charge)
    except Exception:  # noqa: BLE001 - la trace ne casse jamais l'entrée
        logger.debug("détecteur d'injection en échec", exc_info=True)
    return None


__all__ = ["Constat", "EXTRAIT", "LONGUEUR_MAX", "TOPIC", "observer", "scanner"]
