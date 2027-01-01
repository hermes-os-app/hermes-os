"""« La capitale du Japon est Tokyo. Autre ?</think>Tokyo. » : la première réponse d'un Hermes OS neuf, sur Ubuntu (2027-01-01)."""
import asyncio

import pytest

from backend.connectors.balise_de_pensee import SansBalise
from backend.connectors.llamacpp_client import LlamaCppClient
from backend.connectors.ollama_client import StreamChunk


def _dire(texte: str, taille: int) -> str:
    f = SansBalise()
    return "".join(f.passer(texte[i:i + taille]) for i in range(0, len(texte), taille)) + f.finir()


@pytest.mark.parametrize("taille", [1, 3, 7, 1000])
@pytest.mark.parametrize("brut, lu", [
    ("La capitale du Japon est Tokyo. Autre ?</think>Tokyo.", "La capitale du Japon est Tokyo. Autre ?"),
    ("Bonjour !</think>\n\nBonjour !", "Bonjour !"),
    ("</think>\nTokyo.", "Tokyo."),
    ("Je réfléchis.</think>C'est Tokyo.", "Je réfléchis.\n\nC'est Tokyo."),  # du neuf après la balise : jamais perdu
    ("Écris <think>…</think> autour de la réflexion.", "Écris <think>…</think> autour de la réflexion."),
    ("Si a < b et b </ c, rien ne change <", "Si a < b et b </ c, rien ne change <"),
    ("", ""),
])
def test_la_balise_seule_ne_s_affiche_pas_et_rien_ne_se_perd(brut, lu, taille):
    assert _dire(brut, taille) == lu


def test_le_client_du_chat_passe_par_la(monkeypatch):
    client = LlamaCppClient.__new__(LlamaCppClient)

    async def brut(model, messages, **_):
        for m in ("Tok", "yo.</thi", "nk>Tokyo."):
            yield StreamChunk("content", m)
        yield StreamChunk("usage", "", data={"completion_tokens": 3})

    class Bail:
        async def __aenter__(self): ...
        async def __aexit__(self, *_): ...

    monkeypatch.setattr(client, "_chat_events", brut, raising=False)
    monkeypatch.setattr(client, "_sous_bail", lambda *_: Bail(), raising=False)

    async def lire():
        return [(c.kind, c.text) async for c in client.chat_events("m", [])]

    recu = asyncio.run(lire())
    assert "".join(t for k, t in recu if k == "content") == "Tokyo." and recu[-1][0] == "usage"
