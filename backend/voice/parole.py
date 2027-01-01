"""La voix de Jarvis mobile : le modèle rédige, Pocket TTS prononce.

2026-11-04 : la voix d'Omni restait la même quelle que soit la consigne (175-189 Hz « homme », 175-181 Hz « femme ») et lisait le
français avec un accent anglais. Un moteur de parole à part tient une vraie voix française sur CPU, sans toucher à la carte : Supertonic d'abord, puis
Pocket TTS, préféré à l'écoute le 2026-12-28, avec la voix que l'opérateur a choisie pour le chat.

Il ne sait pas synthétiser en flux : la réponse passe donc phrase par phrase, et le téléphone entend la première dès qu'elle
est écrite, sans attendre la fin.
"""
from __future__ import annotations

import io
import re
import wave
from functools import lru_cache
from typing import Any

import numpy as np

from backend.voice import prononciation
from backend.voice.locale import construire_synthese, voix_de_secours

FREQUENCE = 24000
PAUSE_S = 0.12
#: Au-delà, une virgule suffit à lancer la voix : attendre le point retarderait le premier son. À 25 jetons par seconde, 90
#: caractères, c'est plus d'une seconde de silence.
LONGUEUR_VIRGULE = 45
_FIN_DE_PHRASE = re.compile(r"[.!?…:;]+(?:\s+|$)")

_moteurs: dict[tuple[str, float], Any] = {}


def _reechantillonner(pcm: np.ndarray, source: int) -> np.ndarray:
    if source == FREQUENCE:
        return pcm
    spectre = np.fft.rfft(pcm)
    longueur = round(len(pcm) * FREQUENCE / source)
    # Couper le spectre, c'est aussi retirer ce que 24 kHz ne peut pas porter : pas de repliement, sans dépendance de plus.
    return np.fft.irfft(spectre[: longueur // 2 + 1], longueur) * longueur / len(pcm)


def identifiant(voix: str) -> str:
    """`chat` = la voix choisie pour le chat. Une voix pas prête laisse la place à une autre : Jarvis ne reste pas muet."""
    from backend.voice.preferences import lire

    du_chat = lire().voix_serveur
    for candidate in (du_chat if voix == "chat" else voix, du_chat):
        if construire_synthese(candidate).is_available():
            return candidate
    secours = voix_de_secours()
    return secours.get_name() if secours else du_chat


def synthetiser(texte: str, voix: str) -> bytes:
    from backend.voice.preferences import lire

    return _synthetiser(texte, identifiant(voix), lire().debit)


def reveiller() -> None:
    """Charger la voix à l'ouverture : les phrases de service, gardées en mémoire, ne la réveillent plus."""
    from backend.voice import pocket_tts

    pocket_tts.reveiller()


@lru_cache(maxsize=64)
def _synthetiser(texte: str, voix: str, debit: float = 1.0) -> bytes:
    """PCM16 mono 24 kHz, la pause de fin de phrase comprise. Bloquant : à lancer hors de la boucle.

    La mémoire sert les phrases de service : « Je cherche sur internet. » doit partir tout de suite, même carte chargée."""
    # Le réglage de vitesse de la page Voix vaut aussi pour Jarvis.
    moteur = _moteurs.setdefault((voix, debit), construire_synthese(voix, debit))
    with wave.open(io.BytesIO(moteur.synthesize(prononciation.appliquer(texte, "fr"))), "rb") as w:
        source = w.getframerate()
        pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
    sortie = np.clip(_reechantillonner(pcm, source), -32768, 32767).astype("<i2")
    return sortie.tobytes() + bytes(2 * int(PAUSE_S * FREQUENCE))


def pour_la_voix(phrase: str) -> str:
    """Le modèle écrit parfois du markdown malgré la consigne : « étoile étoile » ne se dit pas."""
    return re.sub(r"\s+", " ", re.sub(r"[*_`#]+|^\s*[-•]\s+", "", phrase)).strip()


class Phraseur:
    """Le flux de texte d'Omni, rendu par phrases entières. « 3.5 » ne coupe pas : il faut un blanc après le point."""

    def __init__(self) -> None:
        self._tampon = ""

    def pousser(self, delta: str) -> list[str]:
        self._tampon += delta
        phrases: list[str] = []
        while True:
            fin = next((m for m in _FIN_DE_PHRASE.finditer(self._tampon) if m.end() < len(self._tampon)), None)
            if fin is None and len(self._tampon) >= LONGUEUR_VIRGULE and ", " in self._tampon:
                coupe = self._tampon.rindex(", ") + 2
            elif fin is not None:
                coupe = fin.end()
            else:
                return phrases
            phrases.append(self._tampon[:coupe].strip())
            self._tampon = self._tampon[coupe:]

    def vider(self) -> str:
        reste, self._tampon = self._tampon.strip(), ""
        return reste
