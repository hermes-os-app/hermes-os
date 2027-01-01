"""Le rappel du jour (refonte Mémoire, étape 5) : un seul souvenir par jour, annoncé une fois.

`rappel.candidats` dit ce qui mérite qu'on y revienne ; ce module décide *quand* le dire. Un rappel par
jour, jamais le même souvenir deux fois en `PAUSE_JOURS` jours, rien pendant le silence de Jarvis. La
livraison réutilise le chemin existant des annonces : l'événement `jarvis.rappel.echu` (genre `annonce`),
que la voix de Jarvis et la notification du téléphone lisent déjà chacune de leur côté ; Telegram est le
repli hors de la maison, en texte, seulement s'il est configuré.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

from backend.core.ecriture_atomique import ecrire_texte
from backend.memory import rappel

logger = logging.getLogger(__name__)

PAUSE_JOURS = 7
_PHRASE = {
    "lie_a_l_actuel": "Ça rejoint ce que tu fais : ",
    "decision_sans_suite": "Une décision sans suite : ",
    "a_reverifier": "À revérifier, c'est toujours vrai ? ",
    "dormante": "Ça dort depuis un moment : ",
}


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("memoire", "rappels.json")


def _lire(chemin: Path) -> dict:
    try:
        return json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"jour": None, "rappeles": {}}


def choisir(session, maintenant: datetime, *, chemin: Path | None = None,
            projet: str | None = None, contexte: str = "") -> str | None:
    """Le texte à annoncer maintenant, ou `None`. Consigne le choix : deux appels le même jour ne rendent rien."""
    chemin = chemin or _fichier()
    etat = _lire(chemin)
    jour = maintenant.strftime("%Y-%m-%d")
    if etat.get("jour") == jour:
        return None
    limite = (maintenant - timedelta(days=PAUSE_JOURS)).strftime("%Y-%m-%d")
    recents = {i for i, j in etat.get("rappeles", {}).items() if j >= limite}
    choix = next((c for c in rappel.candidats(session, maintenant=maintenant, projet=projet, contexte=contexte)
                  if c["id"] not in recents), None)
    etat["jour"] = jour  # même sans candidat : on ne re-calcule pas toute la journée
    if choix:
        etat.setdefault("rappeles", {})[choix["id"]] = jour
    try:
        ecrire_texte(chemin, json.dumps(etat))
    except OSError:
        logger.warning("état du rappel du jour non écrit", exc_info=True)
    if not choix:
        return None
    texte = " ".join(choix["content"].split())
    return _PHRASE[choix["motif"]] + (texte if len(texte) <= 160 else texte[:157] + "…")
