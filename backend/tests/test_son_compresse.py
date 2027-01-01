"""Le son de Jarvis en Opus : 3,3 Mo par minute en PCM brut, mesurés le 2026-12-27."""
from __future__ import annotations

import numpy as np

from backend.voice.son_compresse import Decodeur, Encodeur


def _ton(hz: int, secondes: float) -> bytes:
    t = np.arange(int(hz * secondes)) / hz
    return (np.sin(2 * np.pi * 220 * t) * 9000).astype("<i2").tobytes()


def _frequence(pcm: bytes, hz: int) -> float:
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    return float(np.argmax(np.abs(np.fft.rfft(x))) * hz / len(x))


def test_la_voix_perd_neuf_dixiemes_de_son_poids_sans_changer_de_hauteur():
    son = _ton(24000, 3.0)
    e, d = Encodeur(), Decodeur()
    paquets = e.paquets(son) + e.vider()
    assert sum(map(len, paquets)) < len(son) / 10
    rendu = b"".join(d.pcm(p) for p in paquets)
    assert abs(len(rendu) / 32000 - 3.0) < 0.1
    assert abs(_frequence(rendu, 16000) - 220) < 3


def test_la_fin_d_une_phrase_part_sans_attendre_la_suivante():
    e = Encodeur()
    assert e.paquets(_ton(24000, 0.02)) == []
    assert len(e.vider()) == 1 and e.vider() == []


def test_un_paquet_abime_ne_ferme_pas_la_conversation():
    e, d = Encodeur(), Decodeur()
    bons = e.paquets(_ton(24000, 0.3))
    assert d.pcm(b"\xff" * 7) is not None
    assert len(b"".join(d.pcm(p) for p in bons)) > 0
