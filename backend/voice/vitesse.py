"""Changer la vitesse d'une voix sans changer sa hauteur.

Pocket TTS n'a pas de réglage de vitesse : le curseur « Débit » n'agissait que sur Supertonic, retiré le 2026-12-28. Le son
fini est donc étiré ici, par recouvrement (WSOLA) : on recolle des morceaux de 40 ms, chacun décalé de quelques
millisecondes pour tomber en phase avec le précédent. Écrit avec numpy : ffmpeg manque sur certaines installations.
"""
from __future__ import annotations

import io
import wave

import numpy as np

MORCEAU_S, CHERCHE_S = 0.040, 0.010


def etirer(pcm: np.ndarray, frequence: int, debit: float) -> np.ndarray:
    """`debit` 0,9 = plus lent, 1,2 = plus vite."""
    moitie = int(MORCEAU_S * frequence) // 2
    marge = int(CHERCHE_S * frequence)
    if abs(debit - 1.0) < 0.01 or len(pcm) < 4 * moitie + 2 * marge:
        return pcm
    source = np.pad(pcm.astype(np.float32), (marge, 3 * moitie + 2 * marge))
    fenetre = np.hanning(2 * moitie + 1)[:-1].astype(np.float32)
    longueur = round(len(pcm) / debit)
    sortie = np.zeros(longueur + 3 * moitie, dtype=np.float32)
    suite = source[marge:marge + 2 * moitie]
    for k in range(longueur // moitie + 1):
        centre = marge + min(round(k * moitie * debit), len(pcm))
        if k:
            zone = source[centre - marge:centre + marge + 2 * moitie]
            energie = np.convolve(zone * zone, np.ones(2 * moitie, dtype=np.float32), "valid")
            debut = centre - marge + int(np.argmax(np.correlate(zone, suite, "valid") / np.sqrt(np.maximum(energie, 1.0))))
        else:
            debut = centre
        sortie[k * moitie:(k + 2) * moitie] += source[debut:debut + 2 * moitie] * fenetre
        suite = source[debut + moitie:debut + 3 * moitie]
        if len(suite) < 2 * moitie:
            break
    sortie[:moitie] += source[marge:marge + moitie] * (1 - fenetre[:moitie])  # le premier demi-morceau n'a pas de voisin
    return np.clip(sortie[:longueur], -32768, 32767).astype(np.int16)


def appliquer(wav: bytes, debit: float) -> bytes:
    if abs(debit - 1.0) < 0.01:
        return wav
    with wave.open(io.BytesIO(wav)) as w:
        params, pcm = w.getparams(), np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    tampon = io.BytesIO()
    with wave.open(tampon, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(params.framerate)
        w.writeframes(etirer(pcm, params.framerate, debit).astype("<i2").tobytes())
    return tampon.getvalue()
