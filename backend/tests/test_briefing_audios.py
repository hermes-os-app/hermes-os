"""Les audios du briefing : compressés, gardés 30 jours, jamais perdus (audit C7).

71 WAV pesaient 997 Mo le 2026-12-23, 20 Mo de plus chaque matin, sans que rien n'en retire."""
from __future__ import annotations

import math
import os
import shutil
import struct
import time
import wave

import pytest

from backend.services import briefing

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg absent")


def _wav(chemin, secondes=2.0, jours=0):
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(i / 20))) for i in range(int(24000 * secondes))))
    quand = time.time() - jours * 86400
    os.utime(chemin, (quand, quand))
    return chemin


@pytest.fixture
def dossier(tmp_path, monkeypatch):
    monkeypatch.setattr(briefing, "_dossier", lambda: tmp_path)
    return tmp_path


def test_un_wav_devient_de_l_opus_trois_fois_plus_petit(dossier):
    """Cinq fois à 32 kb/s, jusqu'au 2026-12-30 : ce débit ajoutait un bruit de fond audible sous la voix."""
    poids = _wav(dossier / "2026-12-23_05-10.wav", 4).stat().st_size
    assert briefing.ranger_les_audios() == {"compresses": 1, "retires": 0}
    [copie] = dossier.iterdir()
    assert copie.suffix == ".ogg" and copie.stat().st_size * 3 < poids


def test_un_audio_de_plus_de_trente_jours_s_en_va_les_autres_restent(dossier):
    _wav(dossier / "ancien.wav", jours=40)
    _wav(dossier / "recent.wav", jours=5)
    assert briefing.ranger_les_audios()["retires"] == 1
    assert [f.name for f in dossier.iterdir()] == ["recent.ogg"]


def test_une_copie_ratee_laisse_le_wav(dossier, monkeypatch):
    """La copie tronquée se lit à sa durée, pas au code de retour de ffmpeg."""
    _wav(dossier / "a.wav", 6)
    court = _wav(dossier.parent / "court.wav", 2)
    from backend.services import telegram

    vrai = telegram.en_ogg(court)
    monkeypatch.setattr(telegram, "en_ogg", lambda _: vrai)
    assert briefing.ranger_les_audios()["compresses"] == 0
    assert [f.name for f in dossier.iterdir()] == ["a.wav"]


def test_un_studio_illisible_ne_prive_pas_du_briefing(monkeypatch):
    from backend.studio import reveil

    monkeypatch.setattr(reveil, "resumer", lambda: 1 / 0)
    assert briefing._nuit_du_studio() == ""
