"""Un envoi accepté par le backend doit passer le middleware du Cockpit (2026-12-12).

`/api/v1` passe par le middleware Next (jeton), qui tronque en silence tout corps au-delà de
`middlewareClientMaxBodySize` (10 Mio par défaut) : une référence de 10,5 Mo restait « Envoi… » sans fin dans le Studio,
alors que le backend en accepte 25 (images) et 300 (médias).
"""
from __future__ import annotations

import re
from pathlib import Path

from backend.studio.routes import TELEVERSEMENT_MAX_OCTETS, TELEVERSEMENT_MEDIA_MAX_OCTETS

CONFIG = Path(__file__).resolve().parents[2] / "frontend" / "next.config.mjs"


def test_le_middleware_laisse_passer_ce_que_le_backend_accepte():
    m = re.search(r'middlewareClientMaxBodySize:\s*"(\d+)mb"', CONFIG.read_text())
    assert m, "middlewareClientMaxBodySize absent : Next coupe à 10 Mio"
    assert int(m.group(1)) * 1024 * 1024 >= max(TELEVERSEMENT_MAX_OCTETS, TELEVERSEMENT_MEDIA_MAX_OCTETS)
