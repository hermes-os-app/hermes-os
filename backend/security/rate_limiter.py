"""Limitation de débit par clé — agent, outil, fournisseur (§9.3 Lot C, item 16).

## Ce qui bornait le débit avant, mesuré dans le code

- **Serveur MCP** (`backend/mcp_server/server.py`, monté sur `/mcp`,
  appelé par Hermes Agent) : rien. Aucune borne par session, par outil
  ni globale. Un agent pris dans une boucle — ou un client quelconque
  muni du jeton — pouvait appeler `analyze_image`, `research_query` ou
  `write_document`, qui lancent chacun une inférence locale, aussi vite
  que le serveur répond.
- **OpenRouter** : seulement du **réactif**. Le 429 est traduit en
  `QUOTA` (`openrouter_client._raise_for_status`), le courtier écarte
  alors le fournisseur 60 s (`ral/courtier.py`), et `CloudModelCatalog.
  has_budget` protège le quota **journalier** via `/key`. Rien ne
  retenait la vingt-et-unième requête d'une minute : on la laissait
  partir, se faire refuser, et c'est ce refus qui servait de mesure. Un
  429 n'est pas gratuit — la requête a quitté la machine, pare-feu passé
  ou non, et OpenRouter la compte.

## Pourquoi une fenêtre glissante et pas un seau à jetons

Le plafond d'OpenRouter est « 20 requêtes par minute ». Un seau de
capacité 20 rechargé à 20/min laisse passer 20 requêtes d'un coup puis
20 de plus dans la minute qui suit la vidange : jusqu'à 40 dans une même
fenêtre de 60 s, soit précisément le 429 qu'on voulait éviter. La
fenêtre glissante répond à la question exacte — « au plus N dans toute
fenêtre de W secondes » — pour un coût de N horodatages par clé, négligeable
aux plafonds en jeu ici (≤ quelques centaines).

## Refuser, jamais attendre

Le limiteur ne met personne en file. Attendre dans le serveur MCP
bloquerait l'agent sans lui dire pourquoi, et son propre délai
d'expiration (300 s dans `~/.hermes/config.yaml`) finirait par parler à
notre place ; attendre avant OpenRouter retarderait un repli local qui
peut répondre tout de suite. Un refus lisible, avec le délai après
lequel réessayer, laisse la décision à l'agent — c'est lui le cerveau.

## Sûreté

Un seul verrou `threading.Lock`, jamais tenu à travers un `await` : la
section critique est une poignée d'opérations sur des `deque`. Il est
donc sûr depuis des threads (outils synchrones que FastMCP exécute dans
un pool) comme depuis la boucle asyncio, sans bloquer celle-ci.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

#: Catalogue d'événements, à côté de son producteur (patron HOS-181) :
#: `collect_known_topics()` l'assemble dans la liste blanche du hub.
RATE_LIMITER_EVENTS: dict[str, str] = {
    "limite": "security.rate_limited",
}


@dataclass(frozen=True)
class Regle:
    """« Au plus `limite` passages de `cle` par fenêtre. »

    `limite <= 0` désactive la règle : c'est l'échappatoire de
    l'opérateur, explicite, plutôt qu'un plafond astronomique qui se
    lirait comme une vraie borne.
    """

    cle: str
    limite: int


@dataclass(frozen=True)
class Decision:
    autorise: bool
    #: La règle qui a refusé ; None si autorisé.
    regle: Regle | None = None
    fenetre_s: float = 0.0
    #: Dans combien de secondes la plus ancienne place se libère.
    reessayer_dans_s: float = 0.0
    #: Vrai pour le premier refus d'une série sur cette clé. Sert à ne
    #: tracer qu'une entrée d'audit par emballement, et non une par appel
    #: refusé — une boucle folle produirait sinon autant de lignes d'audit
    #: qu'elle produisait d'appels, ce qu'on cherchait justement à borner.
    premier_refus: bool = False
    #: Refus consécutifs sur la clé, celui-ci compris.
    refus_consecutifs: int = 0


class LimiteurDeDebit:
    """Fenêtres glissantes par clé, partagées par toutes les règles.

    `essayer` examine **toutes** les règles d'un appel sous le même
    verrou et n'enregistre le passage que si aucune ne refuse : un appel
    refusé par sa règle d'outil ne consomme pas une place de sa session.
    Sans cette atomicité, un outil saturé finirait par épuiser la session
    entière à coups de refus.
    """

    def __init__(self, fenetre_s: float = 60.0, *,
                 horloge: Callable[[], float] = time.monotonic) -> None:
        if fenetre_s <= 0:
            raise ValueError("fenetre_s doit être positive")
        self.fenetre_s = float(fenetre_s)
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._passages: dict[str, deque[float]] = {}
        self._refus: dict[str, int] = {}
        self._dernier_menage = horloge()

    def essayer(self, *regles: Regle) -> Decision:
        actives = [r for r in regles if r.limite > 0]
        with self._verrou:
            maintenant = self._horloge()
            self._menage(maintenant)
            limite_basse = maintenant - self.fenetre_s
            for regle in actives:
                file = self._passages.get(regle.cle)
                if file is None:
                    continue
                while file and file[0] <= limite_basse:
                    file.popleft()
                if len(file) >= regle.limite:
                    refus = self._refus.get(regle.cle, 0) + 1
                    self._refus[regle.cle] = refus
                    return Decision(
                        autorise=False, regle=regle, fenetre_s=self.fenetre_s,
                        reessayer_dans_s=max(0.0, file[0] + self.fenetre_s - maintenant),
                        premier_refus=refus == 1, refus_consecutifs=refus)
            for regle in actives:
                self._passages.setdefault(regle.cle, deque()).append(maintenant)
                self._refus.pop(regle.cle, None)
            return Decision(autorise=True, fenetre_s=self.fenetre_s)

    def _menage(self, maintenant: float) -> None:
        """Oublier les clés inactives depuis une fenêtre.

        Les clés MCP portent l'identifiant de session : chaque processus
        d'agent en ouvre une neuve. Sans ménage, le dictionnaire croîtrait
        d'une entrée par session pour toute la vie du backend. Une fois
        par fenêtre au plus, pour un coût linéaire amorti.
        """
        if maintenant - self._dernier_menage < self.fenetre_s:
            return
        self._dernier_menage = maintenant
        limite_basse = maintenant - self.fenetre_s
        for cle in [c for c, f in self._passages.items() if not f or f[-1] <= limite_basse]:
            del self._passages[cle]
            self._refus.pop(cle, None)

    def nombre_de_cles(self) -> int:
        with self._verrou:
            return len(self._passages)


def message_de_refus(decision: Decision, *, quoi: str) -> str:
    """Le texte que lit l'agent (ou le journal). Il dit la règle, le
    plafond et quand réessayer : un refus muet ressemblerait à une panne
    de l'outil, et l'agent la contournerait au lieu de ralentir."""
    regle = decision.regle
    assert regle is not None
    return (f"limite de débit atteinte ({quoi}) : {regle.limite} appels par "
            f"{decision.fenetre_s:.0f} s pour « {regle.cle} ». Appel refusé "
            f"sans être exécuté ; réessayer dans "
            f"{max(1, round(decision.reessayer_dans_s))} s.")


def signaler_refus(decision: Decision, *, surface: str, agent: str,
                   outil: str | None = None, session: str | None = None) -> None:
    """Événement et entrée d'audit, au **premier** refus d'une série.

    Les suivants ne vont qu'au journal en DEBUG : une boucle qui insiste
    produirait sinon une entrée d'audit par appel refusé, c'est-à-dire
    exactement le débit qu'on vient de borner, déplacé vers le disque.
    Ne lève jamais : la trace d'un refus ne doit pas transformer ce refus
    en erreur d'un autre type.
    """
    import logging

    log = logging.getLogger("hermes_os.security.rate_limiter")
    regle = decision.regle
    if regle is None:
        return
    if not decision.premier_refus:
        log.debug("débit : refus n°%d sur %s", decision.refus_consecutifs, regle.cle)
        return
    log.warning("débit : %s refusé sur %s (%d par %.0f s)",
                surface, regle.cle, regle.limite, decision.fenetre_s)
    charge = {
        "surface": surface, "agent": agent, "outil": outil, "session": session,
        "cle": regle.cle, "limite": regle.limite, "fenetre_s": decision.fenetre_s,
        "reessayer_dans_s": round(decision.reessayer_dans_s, 1),
    }
    try:
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(RATE_LIMITER_EVENTS["limite"], charge)
    except Exception:  # pragma: no cover - la trace ne casse pas le refus
        log.warning("refus de débit non publié", exc_info=True)
    try:
        from backend.core import audit_log

        with audit_log.open_session() as s:
            audit_log.record(s, audit_log.AuditEntry(
                agent=agent, session_id=session, result="rate_limited",
                request=f"{surface}:{outil or '-'}",
                error=message_de_refus(decision, quoi=surface),
                steps_executed=[f"rate_limit:{regle.cle}"],
            ))
    except Exception:  # pragma: no cover
        log.warning("refus de débit non audité", exc_info=True)


# ── Le limiteur OpenRouter, commun au processus ──────────────────────
#
# Le quota gratuit d'OpenRouter est **par clé d'API**, partagé entre tous
# les modèles `:free` (voir `OpenRouterQuotaExhaustedError`). Or le
# processus détient plusieurs `OpenRouterClient` : celui de
# `AgentRegistry`, celui de `TaskDecomposer`, et un neuf à chaque appel de
# l'adaptateur RAL. Un limiteur par instance laisserait chacun dépenser
# ses vingt requêtes — il doit donc être unique pour le processus.

_limiteur_openrouter: LimiteurDeDebit | None = None
_verrou_singleton = threading.Lock()


def limiteur_openrouter() -> LimiteurDeDebit:
    global _limiteur_openrouter
    with _verrou_singleton:
        if _limiteur_openrouter is None:
            _limiteur_openrouter = LimiteurDeDebit(60.0)
        return _limiteur_openrouter


def reinitialiser_pour_les_tests() -> None:
    """Un limiteur neuf. Sans ceci, la suite, qui construit des clients
    OpenRouter avec la même clé de test en quelques secondes, finirait
    par se faire refuser ses propres requêtes simulées selon l'ordre
    d'exécution des tests."""
    global _limiteur_openrouter
    with _verrou_singleton:
        _limiteur_openrouter = None
