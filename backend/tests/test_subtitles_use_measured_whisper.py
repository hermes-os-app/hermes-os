"""Les sous-titres du montage utilisent le Whisper mesuré, la voix non.

Incident nommé : jusqu'au 2026-09-28, sous-titres et voix interactive
partageaient `small` sans que rien ne l'ait décidé pour les sous-titres.
La campagne `experiments/asr-candidats/` a tranché séparément : turbo pour
un sous-titre (précision, hors interactif), small pour un tour de parole
(latence). Ce test empêche qu'un refactoring les refonde en un seul
réglage.
"""
import inspect

from backend.studio import montage
from backend.voice import locale


def test_subtitles_default_to_turbo():
    defaut = inspect.signature(montage.transcrire_en_segments).parameters["modele"].default
    assert defaut == montage.MODELE_SOUS_TITRES == "large-v3-turbo"


def test_interactive_voice_keeps_the_fast_model():
    assert locale.MODELE_WHISPER == "small"
