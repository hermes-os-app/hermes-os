"""2026-09-27 : les en-têtes X-Hermes-* ajoutés au chat n'étaient pas dans
`expose_headers` — le Cockpit (autre port) ne pouvait pas les lire. Toute
en-tête émise par la route de conversation doit être exposée."""
import re
from pathlib import Path

from backend.tests.sources_decoupees import source_du_chat

RACINE = Path(__file__).resolve().parents[2]


def test_chaque_entete_du_chat_est_exposee_au_navigateur():
    emises = set(re.findall(r'"(X-Hermes-[A-Za-z-]+)"', source_du_chat()))
    main = (RACINE / "backend/main.py").read_text()
    bloc = main[main.index("expose_headers=["):main.index("]", main.index("expose_headers=["))]
    exposees = set(re.findall(r'"(X-Hermes-[A-Za-z-]+)"', bloc))
    assert emises - exposees == set()
