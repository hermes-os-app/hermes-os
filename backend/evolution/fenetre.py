"""Les métriques d'évolution tirées des missions réellement terminées.

Une mission terminée renseignait `agent_success_rate=1.0` en cas de
réussite et `0.5` en cas d'échec — un demi-succès que personne n'avait
mesuré. Une seule mission n'est pas un taux : ce module garde une fenêtre
glissante des dernières issues réelles et ne publie un taux qu'à partir de
`MIN_ECHANTILLONS` missions. En dessous, le champ reste `None` — non mesuré.
"""
from __future__ import annotations

import threading
from collections import deque
from typing import Optional

from .evolution_models import SystemMetrics

TAILLE = 20
MIN_ECHANTILLONS = 5


class FenetreDeMissions:
    def __init__(self, taille: int = TAILLE) -> None:
        self._issues: deque[tuple[bool, Optional[float]]] = deque(maxlen=taille)
        self._lock = threading.Lock()

    def ajouter(self, succes: bool, duree_s: Optional[float]) -> SystemMetrics:
        with self._lock:
            self._issues.append((bool(succes), duree_s if duree_s and duree_s > 0 else None))
            issues = list(self._issues)
        durees = [d for _, d in issues if d is not None]
        taux = (sum(1 for s, _ in issues if s) / len(issues)
                if len(issues) >= MIN_ECHANTILLONS else None)
        moyenne = sum(durees) / len(durees) if durees else None
        return SystemMetrics(
            agent_success_rate=taux,
            agent_avg_duration_ms=moyenne * 1000.0 if moyenne is not None else None,
            mission_avg_duration_s=moyenne,
        )


#: Une fenêtre par processus, partagée par /missions et /autonomous : ce
#: sont les mêmes agents, sur le même moteur d'exécution.
FENETRE = FenetreDeMissions()
