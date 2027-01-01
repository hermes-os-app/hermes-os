"""Une erreur qui se répète se voit à l'écran (2026-12-24).

Le 22 décembre, la même alerte s'est écrite 33 481 fois dans le journal, et personne ne lit un journal. La colonne manquante
privait la mémoire d'une fonction depuis des heures ; tout paraissait normal. Ici on compte, par endroit du code, et ce qui
revient trop souvent rejoint « Ce qui t'attend ».

Compter ne coûte presque rien et n'écrit rien sur le disque. Un redémarrage repart de zéro : une panne encore là se
recompte en quelques minutes."""
from __future__ import annotations

import logging
import threading
import time
import traceback
from collections import deque
from typing import Any, Callable, Optional

#: Nombre d'occurrences dans l'heure à partir duquel on prévient. Relevé sur sept jours : le bruit ordinaire reste sous dix
#: par **semaine** et par endroit, les deux vraies pannes étaient à 90 et 1 400 par heure.
SEUIL_ERREUR, SEUIL_ALERTE = 5, 20
FENETRE_S = 3600.0
#: Une panne de la nuit doit encore se lire le matin ; celle d'avant-hier, non.
RAPPEL_S = 12 * 3600.0
ENDROITS_MAX = 500


def _endroit(record: logging.LogRecord) -> tuple[str, str]:
    """(où, quoi). Pour une exception, sa dernière ligne dans `backend/` : uvicorn journalise toutes les siennes au même
    endroit, et deux pannes sans rapport n'en feraient qu'une."""
    exc = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
    if exc is None:
        return f"{record.name}:{record.lineno}", record.getMessage()
    cadres = [c for c in traceback.extract_tb(exc.__traceback__) if "/backend/" in c.filename.replace("\\", "/")]
    # `jeton_api` enveloppe toutes les routes : c'est l'avant-dernier recours, jamais la cause.
    utiles = [c for c in cadres if not c.filename.endswith("jeton_api.py")] or cadres
    ou = f"{utiles[-1].filename.replace(chr(92), '/').rsplit('/backend/', 1)[-1]}:{utiles[-1].lineno}" if utiles else record.name
    return f"{type(exc).__name__}@{ou}", f"{type(exc).__name__} : {exc} ({ou})"


class Guetteur(logging.Handler):
    def __init__(self, horloge: Callable[[], float] = time.time) -> None:
        super().__init__(level=logging.WARNING)
        self._horloge = horloge
        self._garde = threading.Lock()
        self._vus: dict[str, dict[str, Any]] = {}

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ou, quoi = _endroit(record)
            seuil = SEUIL_ERREUR if record.levelno >= logging.ERROR else SEUIL_ALERTE
            maintenant = self._horloge()
            with self._garde:
                v = self._vus.get(ou)
                if v is None:
                    if len(self._vus) >= ENDROITS_MAX:
                        del self._vus[min(self._vus, key=lambda k: self._vus[k]["dernier"])]
                    v = self._vus[ou] = {"instants": deque(maxlen=seuil), "total": 0, "debut": maintenant, "panne": False}
                elif maintenant - v["dernier"] > FENETRE_S:  # la série précédente est finie : une nouvelle se recompte
                    v.update(total=0, debut=maintenant, panne=False)
                    v["instants"].clear()
                v["instants"].append(maintenant)
                v["total"] += 1
                v.update(dernier=maintenant, message=" ".join(quoi.split())[:240], grave=record.levelno >= logging.ERROR)
                if len(v["instants"]) == seuil and maintenant - v["instants"][0] <= FENETRE_S:
                    v["panne"] = True
        except Exception:  # noqa: BLE001 - compter les pannes n'en crée pas une
            self.handleError(record)

    def pannes(self) -> list[dict[str, Any]]:
        from backend.rapport_support import assainir

        maintenant = self._horloge()
        with self._garde:
            en_cours = [(ou, dict(v)) for ou, v in self._vus.items() if v["panne"] and maintenant - v["dernier"] <= RAPPEL_S]
        return [{"endroit": ou, "message": assainir(v["message"]), "fois": v["total"], "depuis": v["debut"],
                 "dernier": v["dernier"], "grave": v["grave"], "finie": maintenant - v["dernier"] > FENETRE_S}
                for ou, v in sorted(en_cours, key=lambda x: (not x[1]["grave"], -x[1]["total"]))]


_guetteur: Optional[Guetteur] = None


def guetter() -> Guetteur:
    """Un seul par processus. `uvicorn` ne remonte pas à la racine : ses erreurs d'application passeraient à côté."""
    global _guetteur
    if _guetteur is None:
        _guetteur = Guetteur()
    for nom in ("", "uvicorn"):
        journal = logging.getLogger(nom)
        if _guetteur not in journal.handlers:
            journal.addHandler(_guetteur)
    return _guetteur


def pannes() -> list[dict[str, Any]]:
    return _guetteur.pannes() if _guetteur else []
