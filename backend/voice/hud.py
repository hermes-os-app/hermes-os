"""L'état vocal publié pour le bureau (Voice 2.0 × Omakoe, 2026-09-27).

## Pourquoi un fichier, et pourquoi Hermes ne sait rien d'Omakoe

Omakoe est le HUD Quickshell de la dictée sur Omarchy : une carte 8 bits,
une onde pendant qu'on parle, une barre qui balaie pendant la
transcription. Il lisait voxtype seul — `$XDG_RUNTIME_DIR/voxtype/state`
et le flux de `voxtype-audio-bridge`. Écrire dans le fichier de voxtype
aurait été usurper un démon qui tourne (`systemctl --user is-active
voxtype` : active) et qui le réécrit à chaque transition.

Hermes publie donc **son propre** état, dans son propre dossier
d'exécution, au même vocabulaire (`idle`, `recording`, `transcribing`) :

    $XDG_RUNTIME_DIR/hermes-os/voice-hud.json
    {"source": "hermes-os", "state": "recording", "peak": 0.21,
     "rms": 0.04, "vad": 1, "ts_ms": 1790000000000}

Un seul objet, réécrit à chaque trame (~16 Hz, borné à 20). N'importe quel
lecteur peut s'en servir ; Omakoe le lit par son pont (branche `hermes-os`,
patch dans `omarchy/omakoe/`). Rien ici n'importe ni ne lance Omakoe.

## Rien de simulé

`peak` et `rms` sont calculés sur les trames PCM que le serveur reçoit —
exactement ce que Whisper transcrira ; `vad` est la décision de Silero sur
la même trame. `ts_ms` permet au lecteur d'ignorer un état figé : si le
serveur meurt en pleine écoute, le fichier dit encore `recording`, et
seule sa date dit la vérité.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

logger = logging.getLogger("hermes_os.voice")

ETATS = ("idle", "recording", "transcribing")

#: ~16 trames par seconde arrivent ; au-delà de 20 écritures par seconde,
#: le HUD (qui échantillonne à 20 Hz) ne verrait rien de plus.
INTERVALLE_MIN_S = 0.05


def chemin_du_flux() -> Path | None:
    """`None` hors d'une session graphique Linux : pas de dossier
    d'exécution, pas de bureau à informer."""
    if os.environ.get("HERMES_VOICE_HUD", "1") == "0":
        return None
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        return None
    return Path(base) / "hermes-os" / "voice-hud.json"


class FluxHud:
    """L'état d'une écoute, publié pour le bureau.

    Une écriture qui échoue est journalisée une fois et abandonnée : le HUD
    est un confort, jamais une raison de couper la voix."""

    def __init__(self, chemin: Path | None = None) -> None:
        self._chemin = chemin if chemin is not None else chemin_du_flux()
        self._derniere = 0.0
        self._dernier_etat = ""
        self._en_panne = False

    def publier(self, etat: str, *, peak: float = 0.0, rms: float = 0.0,
                vad: bool = False) -> None:
        if self._chemin is None or self._en_panne:
            return
        maintenant = time.monotonic()
        # Un changement d'état part toujours ; un simple niveau attend son
        # tour.
        if etat == self._dernier_etat and maintenant - self._derniere < INTERVALLE_MIN_S:
            return
        self._derniere = maintenant
        self._dernier_etat = etat
        ligne = json.dumps({
            "source": "hermes-os",
            "state": etat if etat in ETATS else "idle",
            "peak": round(min(max(peak, 0.0), 1.0), 4),
            "rms": round(min(max(rms, 0.0), 1.0), 4),
            "vad": 1 if vad else 0,
            "ts_ms": int(time.time() * 1000),
        })
        try:
            self._chemin.parent.mkdir(parents=True, exist_ok=True)
            # Réécrit en place, comme voxtype le fait de son fichier d'état :
            # c'est ce que la surveillance de Quickshell (`FileView`,
            # `watchChanges`) suit.
            self._chemin.write_text(ligne + "\n", encoding="utf-8")
        except OSError:
            self._en_panne = True
            logger.warning("état vocal non publié pour le HUD (%s)", self._chemin, exc_info=True)

    def fermer(self) -> None:
        """Hors du mode vocal, le HUD disparaît : on le dit tout de suite
        plutôt que d'attendre qu'il juge l'état périmé."""
        self._dernier_etat = ""
        self.publier("idle")
