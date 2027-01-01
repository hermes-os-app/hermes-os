"""Le son de Jarvis en Opus entre le téléphone et le PC.

Mesuré le 2026-12-27 : une conversation coûtait 3,3 Mo par minute en PCM brut, 200 Mo de l'heure en 4G. En Opus, la voix montante passe de
256 à 24 kbit/s, la descendante de 384 à 32. PyAV est déjà là pour Whisper. Un message binaire du WebSocket porte un paquet.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("hermes_os.voice")

ENTREE_HZ, SORTIE_HZ = 16000, 24000
DEBIT_SORTIE = 32000
TRAME_SORTIE_MS = 60


class Decodeur:
    """Ce que dit l'opérateur : paquets Opus vers PCM 16 bits, 16 kHz, mono."""

    def __init__(self) -> None:
        import av

        self._av = av
        self._c = av.CodecContext.create("libopus", "r")
        self._c.sample_rate, self._c.layout = 48000, "mono"
        self._r = av.AudioResampler(format="s16", layout="mono", rate=ENTREE_HZ)

    def pcm(self, paquet: bytes) -> bytes:
        """Vide sur un paquet abîmé : une trame de 40 ms perdue ne ferme pas la conversation."""
        try:
            return b"".join(g.to_ndarray().tobytes() for f in self._c.decode(self._av.Packet(paquet)) for g in self._r.resample(f))
        except self._av.FFmpegError as exc:
            logger.info("paquet de son illisible : %s", exc)
            return b""


class Encodeur:
    """La voix de Jarvis : PCM 16 bits, 24 kHz, mono vers paquets Opus. Le reste d'une trame attend la suite, ou `vider`."""

    def __init__(self) -> None:
        import av

        self._av = av
        self._c = av.CodecContext.create("libopus", "w")
        self._c.sample_rate, self._c.layout, self._c.format, self._c.bit_rate = SORTIE_HZ, "mono", "s16", DEBIT_SORTIE
        self._c.options = {"application": "voip", "frame_duration": str(TRAME_SORTIE_MS)}
        self._c.open()
        self._octets = self._c.frame_size * 2
        self._reste = b""

    def paquets(self, pcm: bytes) -> list[bytes]:
        import numpy as np

        tout, sortie = self._reste + pcm, []
        for i in range(0, len(tout) - self._octets + 1, self._octets):
            f = self._av.AudioFrame.from_ndarray(np.frombuffer(tout[i:i + self._octets], dtype="<i2").reshape(1, -1), format="s16", layout="mono")
            f.sample_rate = SORTIE_HZ
            sortie += [bytes(p) for p in self._c.encode(f)]
        self._reste = tout[len(tout) - len(tout) % self._octets:]
        return sortie

    def vider(self) -> list[bytes]:
        """La fin d'une phrase, complétée de silence : sans elle, la dernière syllabe attendrait la phrase suivante."""
        return self.paquets(bytes(self._octets - len(self._reste))) if self._reste else []
