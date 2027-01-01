"""L'oreille de Jarvis : Whisper small sur CPU, avec le vocabulaire de l'utilisateur en indice.

Banc du 2026-11-05 (`experiments/jarvis-naturel/banc_asr.py`), dix phrases aux noms difficiles, fidélité aux caractères :

    Omni                        0,93   0,5 s   « cash cave », « MacLintron déserte », indice sans effet
    Whisper small + indice      0,965  0,7 s   retenu (0,977 sur 22 phrases, indice en phrase, faisceau 3)
    Whisper turbo + indice      0,975  4,9 s   trop lent sur ce CPU

Le coût d'attente se rattrape : la transcription part à la première pause (`pause_parole`), avant que l'énoncé soit clos.
Whisper dit aussi ce qu'Omni ne disait pas : sa probabilité de non-parole, qui écarte un bruit avant tout filtre de mots.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from threading import Lock
from typing import Any, Optional

from backend.jarvis import fiche
from backend.jarvis.reglages import reglages
from backend.runtime import menage_memoire

logger = logging.getLogger("hermes_os.voice")

FILS = 6
#: Banc du 2026-11-05, 22 phrases dont 12 courtes : 1 → 0,958, 3 → 0,977, 5 → 0,962, pour le même temps.
FAISCEAU = 3
_modele: Any = None
_verrou = Lock()


@dataclass(frozen=True)
class Entendu:
    texte: str
    bruit: bool = False


def modele() -> Any:
    global _modele
    with _verrou:
        if _modele is None:
            from faster_whisper import WhisperModel

            _modele = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=FILS)
        pris = _modele
    menage_memoire.toucher("whisper (Hermes)", _rendre)
    return pris


def _rendre() -> None:
    global _modele
    with _verrou:
        _modele = None


def transcrire(pcm: bytes, *, m: Optional[Any] = None, langue: str = "fr") -> Entendu:
    """Bloquant : à lancer hors de la boucle. PCM16 mono 16 kHz."""
    import numpy as np

    regles = reglages()["ecoute"]
    audio = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32) / 32768.0
    segments, _ = (m or modele()).transcribe(audio, language=langue, beam_size=FAISCEAU, initial_prompt=fiche.vocabulaire(),
                                             condition_on_previous_text=False, without_timestamps=True)
    morceaux = list(segments)
    texte = " ".join(s.text.strip() for s in morceaux).strip().lstrip("—–- ")
    bruit = bool(morceaux) and all(s.no_speech_prob > float(regles["non_parole_max"])
                                   and s.avg_logprob < float(regles["confiance_min"]) for s in morceaux)
    return Entendu(texte, bruit or not texte)
