"""« Je dois rendre le dossier jeudi » : un rappel proposé, jamais posé tout seul.

La date se lit par `backend/jarvis/dates.py`, sans modèle. Une question, un récit ou une date passée ne proposent rien : mieux vaut en
manquer un qu'afficher un bouton sous chaque message.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from typing import Any, Optional

from backend.jarvis import dates
from backend.jarvis.carnet import carnet

LONGUEUR_MAX = 400
#: Ce qui engage quelqu'un à une date. Le bouton ne fait que se proposer : un mot de trop ici ne décide de rien.
_ENGAGE = re.compile(r"\b(?:dois|doit|devons|faut|faudra|rdv|rendez vous|echeance|date limite|expire|avant|rendre|payer|appeler|rappeler|"
                     r"rappelle|envoyer|passer|aller|prevu|reunion|examen|entretien|n oublie|oublier|pas oublier|deadline)\b")
_QUESTION = re.compile(r"\?|^(?:quel|quelle|quels|quelles|qui|quoi|comment|pourquoi|combien|est ce|ou|quand)\b")
_ENTETE = re.compile(r"^\s*(?:(?:au fait|bon|ok|et|salut|bonjour)[,\s]+)*(?:(?:(?:pense|penser)\s+à(?:\s+me rappeler)?|rappelle[- ]moi|n['’]oublie pas|je ne dois pas oublier|il (?:ne )?faut(?: pas)?"
                     r"(?: que je n['’]oublie)?|il faudra|je dois|on doit|j['’]ai)(?:\s+(?:que je|de|d['’]|que)(?=\s|\b))?)\s*", re.I)


def _phrases(texte: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", texte) if p.strip()]


def proposer(texte: str, maintenant: Optional[datetime] = None) -> Optional[dict[str, Any]]:
    """`{texte, echeance, quand}`, ou `None`."""
    from backend.mobile.commandes import normaliser

    maintenant = maintenant or datetime.now()
    if not texte or len(texte) > LONGUEUR_MAX:
        return None
    for phrase in _phrases(texte):
        if phrase.endswith("?"):
            continue
        plat = normaliser(phrase)
        if _QUESTION.search(plat) or not _ENGAGE.search(plat) or not dates.nomme_un_jour(plat):
            continue
        trouve = dates.quand(plat, maintenant)
        if trouve is None or not maintenant + timedelta(minutes=30) < trouve[0] < maintenant + timedelta(days=400):
            continue
        propre = _ENTETE.sub("", phrase).strip(" .!,") or phrase
        return {"texte": (propre[0].upper() + propre[1:])[:120], "echeance": trouve[0].timestamp(), "quand": dates.lisible(trouve[0], maintenant)}
    return None


def ajouter(texte: str, echeance: float) -> dict[str, Any]:
    from backend.quotidien.semaine import SaisieRefusee

    texte = texte.strip()
    if not texte:
        raise SaisieRefusee("il manque ce qu'il faut rappeler")
    if echeance <= time.time():
        raise SaisieRefusee("ce moment est déjà passé")
    return carnet().ajouter_rappel(texte[:200], echeance)
