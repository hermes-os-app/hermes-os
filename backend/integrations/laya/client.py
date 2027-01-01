"""Hermes OS side of the System-1 classifier (Laya, or GLiNER2.5-Decide
since 2026-10-02 — see `MOTEURS`): one HTTP call to the local service, a
short timeout, and `None` whenever anything is off — the classifier
accelerates the routing, it never gates it (mega-prompt §2: fallback if
the model is absent, fails to load, is unsure, or answers something
unknown). The module keeps its historical name: five call sites import it.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

#: A yes below this is ignored. Measured (backend/tests/test_task_type_resolver.py):
#: 0.9 caught a real code request (segfault, 0.95) with no false positive;
#: the strongest false alarm on small talk was 0.83 ("Quels plugins Omarchy
#: sont installés" read as needing the web).
SEUIL_OUI = 0.9

#: Question asked by the service → routing task type (config/models.yaml).
QUESTION_VERS_TACHE = {
    "code_help": "code_analysis",
    "puzzle": "reasoning",
    "web": "research",
    "compose": "writing",
}

#: « Cette demande appelle-t-elle une réponse longue, nuancée, approfondie ? »
#: (2026-09-28). Un oui envoie la conversation au modèle de qualité (27B,
#: 93,8 au Full STANDARD) au lieu d'Ornith (83,3, mais 74 tok/s contre 42) —
#: la règle de l'opérateur : Ornith pour ce qui ne pousse pas la qualité.
#: Mesuré sur 30 demandes FR/EN étiquetées : à 0,6, 9 exigeantes sur 12 et
#: aucun faux positif sur 18 simples (la plus haute : « Comment on dit merci
#: en japonais ? » à 0,53). Contrôle écrit avant la mesure, jamais utilisé
#: pour régler : 4 sur 6, aucun faux positif sur 8. Un faux positif coûte
#: un rechargement et une réponse plus lente ; un oubli rend le
#: comportement d'avant. D'où un seuil qui préfère l'oubli.
SEUIL_EXIGEANT = 0.6
TACHE_EXIGEANTE = "conversation_exigeante"

#: Well above the measured 143 ms median (Laya) and ~480 ms (GLiNER, under
#: load), well below anything a person would notice before the model
#: starts answering.
DELAI_S = 1.5

#: Le classifieur « Système 1 » a deux moteurs possibles, qui rendent les
#: mêmes clés (`code_help`, `puzzle`, `web`, `compose`, `exigeant`) mais
#: pas sur la même échelle : un seuil n'a de sens que pour le moteur qui
#: l'a mesuré. Chaque moteur a donc ses seuils livrés **et** ses clés de
#: réglage — un seuil appris sur Laya ne s'applique jamais à GLiNER.
#:
#: `decide` (GLiNER2.5-Decide, 340M, 2026-10-02) est le défaut : sur les
#: mêmes jeux étiquetés, **tel que servi** (`experiments/gliner-decide/
#: servi.py`), « exigeant » 10/12 au réglage et 6/6 au contrôle sans faux
#: positif (Laya 9/12 et 4/6) ; routage 44/45 et 31/32 sans une décision
#: fausse du filet. Seuils 0,7 : au banc, le « non » le plus haut est à
#: 0,61 (« Quel modèle es-tu ? »). Prix : ~490 ms par message contre ~150.
#: La variante multilingue, essayée parce que les demandes sont en
#: français, fait moins bien (1/12 à 0,7) : écartée.
#: Port 8099 : 8098 est celui du second modèle des bancs τ² et
#: Terminal-Bench (`benchmark_suite/reconnues/second_llm.py`) — Decide y a
#: d'abord été posé, et l'aurait empêché de démarrer.
MOTEURS = {
    "decide": {"port": "8099", "seuils": (0.7, 0.7),
               "cles": ("decide.seuil_oui", "decide.seuil_exigeant")},
    "laya": {"port": "8097", "seuils": (SEUIL_OUI, SEUIL_EXIGEANT),
             "cles": ("laya.seuil_oui", "laya.seuil_exigeant")},
}


def moteur() -> str:
    """`HERMES_CLASSIFIEUR` (`decide` ou `laya`), `decide` par défaut ; un
    nom inconnu retombe sur le défaut plutôt que de couper le routage."""
    nom = os.environ.get("HERMES_CLASSIFIEUR", "decide").strip().lower()
    return nom if nom in MOTEURS else "decide"


def url_de_base() -> str:
    nom = moteur()
    prefixe = "HERMES_LAYA" if nom == "laya" else "HERMES_DECIDE"
    host = os.environ.get(f"{prefixe}_HOST", "127.0.0.1")
    port = os.environ.get(f"{prefixe}_PORT", MOTEURS[nom]["port"])
    return f"http://{host}:{port}"


def cles() -> tuple[str, str]:
    """Les clés de réglage (seuil des quatre questions, seuil « exigeant »)
    du moteur en service."""
    return MOTEURS[moteur()]["cles"]


def seuils_livres() -> tuple[float, float]:
    return MOTEURS[moteur()]["seuils"]


def seuils() -> tuple[float, float]:
    """(seuil des quatre questions, seuil « exigeant ») en vigueur : ceux
    qu'une proposition approuvée a posés (§9.3 Lot D, item 21,
    `backend/learning/reglages.py`) **pour ce moteur**, sinon ses seuils
    mesurés. Lu à chaque appel : une proposition rétablie vaut au tour
    suivant, sans redémarrage."""
    from backend.learning import reglages

    (cle_oui, cle_exigeant), (oui, exigeant) = cles(), seuils_livres()
    return reglages.seuil(cle_oui, oui), reglages.seuil(cle_exigeant, exigeant)


def probabilites(message: str) -> Optional[dict[str, float]]:
    """Les probabilités brutes du service, ou None s'il ne répond pas."""
    try:
        reponse = httpx.post(f"{url_de_base()}/classify", json={"text": message}, timeout=DELAI_S)
        reponse.raise_for_status()
        return {q: float(p) for q, p in reponse.json()["probabilities"].items()}
    except Exception as exc:
        logger.debug("Laya indisponible, repli déterministe : %s", exc)
        return None


def decider(probas: dict[str, float], seuil_oui: float,
            seuil_exigeant: float) -> Optional[tuple[str, float]]:
    """La décision, à seuils donnés. Pure : le banc de l'item 21 la rejoue
    sur des probabilités mesurées pour chaque seuil candidat, par le même
    code que la production."""
    connues = {q: p for q, p in probas.items() if q in QUESTION_VERS_TACHE}
    if connues:
        question, probabilite = max(connues.items(), key=lambda item: item[1])
        if probabilite >= seuil_oui:
            return QUESTION_VERS_TACHE[question], probabilite
    # Le niveau de qualité ne passe qu'après : une demande de code exigeante
    # reste du code. Il ne départage que ce qui serait resté `conversation`.
    exigeant = probas.get("exigeant")
    if exigeant is not None and exigeant >= seuil_exigeant:
        return TACHE_EXIGEANTE, exigeant
    return None


def classer(message: str) -> Optional[tuple[str, float]]:
    """(task_type, probability of yes) for the strongest yes at or above
    the yes threshold, or None: service down, slow, erroring, or no
    confident yes.
    """
    probas = probabilites(message)
    if probas is None:
        return None
    return decider(probas, *seuils())


def sante() -> Optional[dict]:
    """The service's own /health, or None when it does not answer. Asleep behind its socket (Decide since
    2026-11-12, `runtime/veille.py`): ready, without waking it."""
    from urllib.parse import urlparse

    from backend.runtime import veille

    port = urlparse(url_de_base()).port
    if port and veille.a_la_demande(port):
        return {"status": "ready", "en_veille": veille.endormi(port), "moteur": moteur()}
    try:
        reponse = httpx.get(f"{url_de_base()}/health", timeout=DELAI_S)
        return reponse.json() if reponse.status_code in (200, 503) else None
    except Exception:
        return None
