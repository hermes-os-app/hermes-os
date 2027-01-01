r"""Repérer qu'un tour de l'agent tourne en rond — et le dire, rien de plus
(§9.3 Lot E, item 27).

## L'incident que ce module rend visible

Une boucle d'outils ne se voit pas dans le rapport de mission. L'agent
relit le même fichier, relance la même commande qui échoue de la même
façon, ou alterne deux appels sans progresser ; le tour finit par
`end_turn` (ou par le délai), la tâche est comptée, et rien dans le
compteur `5/5` ne dit qu'une partie du budget de jetons et de temps est
partie dans une ritournelle. Les appels passaient sur le flux ACP
(`tool_call`/`tool_call_update`, traduits depuis G-43) et personne ne
regardait leur **suite**.

## Ce que ce module ne fait pas — et pourquoi c'est la règle

Il n'interrompt rien, n'annule rien, ne répond rien à l'agent. Hermes
Agent est le cerveau (`CLAUDE.md`, « la règle qui prime sur tout ») : une
répétition peut être légitime — attendre un processus, relire un fichier
qu'on vient d'écrire — et seul l'agent sait laquelle est une impasse. Un
garde-fou qui coupe sur un motif répété serait une seconde boucle de
décision sur le chemin de la mission, exactement ce que
`test_hermes_agent_is_the_brain.py` interdit. OpenJarvis
(`agents/loop_guard.py`) bloque l'appel fautif ; on reprend le repérage,
pas le blocage.

Le module est pur : il reçoit les mises à jour ACP brutes et rend des
`Alerte`. Publier est l'affaire de l'appelant (l'adaptateur ACP).

## Les trois motifs, et d'où viennent leurs seuils

L'identité d'un appel est sa **signature** : le titre ACP *et* ce que la
notification de départ porte des arguments (`rawInput`, `content`,
`locations`). Le titre seul ne suffit pas : `build_tool_title`
(hermes-agent, `acp_adapter/tools.py`) le tronque à 80 caractères
d'aperçu, si bien que deux `patch` successifs sur le même fichier — le
cas le plus banal d'un travail réel — porteraient le même titre. Le
`content` de départ, lui, porte le diff ou les arguments.

Calibré sur l'historique réel le 2026-10-01
(`experiments/boucles-outils/calibrer.py`, lecture seule de
`~/.hermes/state.db`, sortie dans `resultat-2026-10-01.txt`) : 45 tours,
164 appels, 35 échecs — **0 alerte** aux seuils retenus, 7 aux seuils
abaissés (répétition 3, cycles 2, échecs 2), toutes des réessais uniques
après un refus ou une erreur de syntaxe, aucune ritournelle. Corpus
mince : les seuils restent à revoir quand une vraie boucle aura été vue.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Le même appel, à l'identique, N fois **d'affilée**.
#:
#: Quatre, pas trois : relire un fichier juste écrit, puis le relire après
#: une vérification, fait déjà deux répétitions honnêtes, et un sondage de
#: processus (`process` en `poll`) en fait volontiers trois. Sur
#: l'historique réel (45 tours, 164 appels), un seul tour atteint trois
#: appels identiques consécutifs — trois `memory` d'affilée, un réessai
#: après une action inconnue, pas une ritournelle — et aucun n'atteint
#: quatre.
SEUIL_REPETITION = 4

#: Deux appels qui alternent (A, B, A, B…) : nombre de cycles **complets**.
#:
#: Trois cycles, soit six appels : « lire, corriger, lire, corriger » est
#: un travail itératif normal sur deux cycles. Au troisième sans que rien
#: ne change dans les arguments — la signature inclut le diff —, l'agent
#: réécrit la même chose.
SEUIL_CYCLES = 3

#: Le même outil qui échoue avec la même erreur, N fois dans le tour (pas
#: forcément d'affilée).
#:
#: Trois : l'historique réel montre des **paires** d'échecs identiques —
#: `write_file` refusé deux fois par le client ACP, `tool_call` mal formé
#: puis corrigé — qui sont un réessai puis un changement d'approche, pas
#: une boucle. La troisième fois, l'agent n'a pas lu l'erreur.
SEUIL_ECHECS = 3

#: Ce que l'alerte montre des arguments. Court, parce qu'elle part vers un
#: navigateur ; masqué par l'appelant (`redact`), parce qu'un aperçu de
#: commande peut porter un secret.
APERCU_MAX = 160

#: Longueur de résultat comparée pour dire deux erreurs « identiques ».
#: Le début suffit — c'est là que vit le message — et les chiffres sont
#: neutralisés : un horodatage ou un PID dans l'erreur ne fait pas deux
#: erreurs différentes.
ERREUR_COMPAREE = 200

REPETITION = "repetition"
ALTERNANCE = "alternance"
ECHECS_IDENTIQUES = "echecs_identiques"


@dataclass(frozen=True)
class Alerte:
    """Une boucle repérée. Un constat, pas une décision."""

    motif: str
    #: Le ou les noms d'outils en cause, dans l'ordre du motif.
    outils: tuple[str, ...]
    #: Répétitions (motif `repetition`), cycles (`alternance`) ou échecs
    #: (`echecs_identiques`) comptés au moment du constat.
    nombre: int
    apercu: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"motif": self.motif, "outils": list(self.outils),
                "nombre": self.nombre, "apercu": self.apercu}


def _nom(titre: str) -> str:
    """`nom: aperçu` → `nom`. Sert à l'affichage, pas à l'identité."""
    return str(titre or "").split(":", 1)[0].strip() or "tool"


def _signature(maj: dict) -> str:
    """Ce qui fait qu'un appel est « le même » qu'un autre."""
    try:
        return json.dumps(
            [maj.get("title") or maj.get("kind") or "",
             maj.get("rawInput"), maj.get("content"), maj.get("locations")],
            sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(maj.get("title") or "")


def _texte_resultat(maj: dict) -> str:
    morceaux: list[str] = []
    for bloc in (maj.get("content") or []):
        if isinstance(bloc, dict) and bloc.get("type") == "content":
            interieur = bloc.get("content") or {}
            if isinstance(interieur, dict) and interieur.get("text"):
                morceaux.append(str(interieur["text"]))
    if not morceaux and maj.get("rawOutput") is not None:
        morceaux.append(str(maj.get("rawOutput")))
    return "\n".join(morceaux)


def _erreur_normalisee(texte: str) -> str:
    return re.sub(r"\d+", "#", texte.strip()[:ERREUR_COMPAREE])


@dataclass
class _Appel:
    nom: str
    signature: str
    apercu: str


@dataclass
class VigieBoucles:
    """La suite des appels d'**un** tour, et les boucles qu'elle contient.

    Un tour, pas une session : une mission enchaîne des tâches sur la même
    session, et relire le même fichier à chaque tâche est le travail
    normal — pas une boucle. L'appelant en crée une par tour.

    Chaque constat n'est rendu qu'une fois par tour (par motif et par
    signature) : une boucle de quarante appels doit faire une alerte, pas
    trente-sept.
    """

    seuil_repetition: int = SEUIL_REPETITION
    seuil_cycles: int = SEUIL_CYCLES
    seuil_echecs: int = SEUIL_ECHECS
    _suite: list[_Appel] = field(default_factory=list)
    _en_cours: dict[str, _Appel] = field(default_factory=dict)
    _echecs: dict[tuple[str, str], int] = field(default_factory=dict)
    _deja_dit: set[tuple[str, str]] = field(default_factory=set)

    def observer(self, maj: dict) -> list[Alerte]:
        """Une mise à jour ACP (`params.update`) ; les alertes nouvelles.

        Ne lève jamais sur une entrée mal formée : rend `[]`. Ce qui est
        observé ne doit pas pouvoir casser l'observation, ni le tour.
        """
        try:
            genre = maj.get("sessionUpdate")
            if genre == "tool_call":
                return self._depart(maj)
            if genre == "tool_call_update" and maj.get("status") == "failed":
                return self._echec(maj)
        except Exception:  # noqa: BLE001 - une vigie ne casse rien
            return []
        return []

    def _depart(self, maj: dict) -> list[Alerte]:
        titre = str(maj.get("title") or maj.get("kind") or "tool")
        appel = _Appel(nom=_nom(titre), signature=_signature(maj),
                       apercu=titre[:APERCU_MAX])
        identifiant = str(maj.get("toolCallId") or "")
        if identifiant:
            self._en_cours[identifiant] = appel
        self._suite.append(appel)
        alertes: list[Alerte] = []
        alerte = self._repetition()
        if alerte is not None:
            alertes.append(alerte)
        else:
            # Une répétition est aussi, trivialement, « périodique » de
            # période 2 : ne pas la dire deux fois sous deux noms.
            alerte = self._alternance()
            if alerte is not None:
                alertes.append(alerte)
        return alertes

    def _une_fois(self, motif: str, cle: str) -> bool:
        if (motif, cle) in self._deja_dit:
            return False
        self._deja_dit.add((motif, cle))
        return True

    def _repetition(self) -> Optional[Alerte]:
        dernier = self._suite[-1]
        n = 0
        for appel in reversed(self._suite):
            if appel.signature != dernier.signature:
                break
            n += 1
        if n < self.seuil_repetition or not self._une_fois(REPETITION, dernier.signature):
            return None
        return Alerte(REPETITION, (dernier.nom,), n, dernier.apercu)

    def _alternance(self) -> Optional[Alerte]:
        suite = self._suite
        if len(suite) < 2 * self.seuil_cycles:
            return None
        a, b = suite[-2].signature, suite[-1].signature
        if a == b:
            return None
        appels = 0
        for i in range(len(suite) - 1, -1, -1):
            attendu = b if (len(suite) - 1 - i) % 2 == 0 else a
            if suite[i].signature != attendu:
                break
            appels += 1
        cycles = appels // 2
        cle = "\x00".join(sorted((a, b)))
        if cycles < self.seuil_cycles or not self._une_fois(ALTERNANCE, cle):
            return None
        return Alerte(ALTERNANCE, (suite[-2].nom, suite[-1].nom), cycles,
                      f"{suite[-2].apercu} ⇄ {suite[-1].apercu}"[:APERCU_MAX])

    def _echec(self, maj: dict) -> list[Alerte]:
        identifiant = str(maj.get("toolCallId") or "")
        appel = self._en_cours.get(identifiant)
        nom = appel.nom if appel else _nom(str(maj.get("title") or maj.get("kind") or ""))
        erreur = _erreur_normalisee(_texte_resultat(maj))
        cle = (nom, erreur)
        self._echecs[cle] = self._echecs.get(cle, 0) + 1
        n = self._echecs[cle]
        if n < self.seuil_echecs or not self._une_fois(ECHECS_IDENTIQUES, f"{nom}\x00{erreur}"):
            return []
        return [Alerte(ECHECS_IDENTIQUES, (nom,), n,
                       (erreur or "(échec sans message)")[:APERCU_MAX])]


#: Le sujet publié. Préfixe `agent.` : c'est le comportement de l'agent
#: qui est observé, pas une décision de sécurité.
TOPIC = "agent.tool_loop.detected"
BOUCLES_EVENTS = {"detectee": TOPIC}

#: Les dernières alertes, pour le Cerveau. Une boucle d'outils dure le
#: temps d'un tour ; un flux d'événements qu'on ne regardait pas à ce
#: moment-là l'aurait perdue.
_journal: deque = deque(maxlen=50)
_verrou = threading.Lock()


def signaler(alerte: Alerte, *, session: str = "") -> None:
    """Publier une alerte et la garder au journal. Ne lève jamais : la
    trace ne casse pas le tour qu'elle observe."""
    try:
        from backend.core.audit_log import redact

        charge = {**alerte.as_dict(), "apercu": redact(alerte.apercu),
                  "session": session, "a": time.time(),
                  # Dit dans l'événement même, pour qu'aucun lecteur du flux
                  # ne le prenne pour une interruption.
                  "effet": "aucun — signal d'observabilité, le tour continue"}
        with _verrou:
            _journal.appendleft(charge)
        logger.warning("boucle d'outils repérée (%s, %s) : %s × %d",
                       session, alerte.motif, "/".join(alerte.outils), alerte.nombre)
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(TOPIC, charge)
    except Exception:  # noqa: BLE001
        logger.debug("signalement de boucle en échec", exc_info=True)


def journal() -> list[dict[str, Any]]:
    with _verrou:
        return list(_journal)


def reset_pour_tests() -> None:
    with _verrou:
        _journal.clear()


__all__ = ["ALTERNANCE", "Alerte", "ECHECS_IDENTIQUES", "REPETITION",
           "SEUIL_CYCLES", "SEUIL_ECHECS", "SEUIL_REPETITION", "BOUCLES_EVENTS", "TOPIC", "VigieBoucles",
           "journal", "signaler"]
