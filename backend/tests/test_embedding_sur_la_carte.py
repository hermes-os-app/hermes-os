"""Une grosse passe d'embedding passe sur la carte, sous bail (2026-11-13).

Incident : le banc `experiments/embedding-leger` a mis 3206 s pour 250 notes avec Qwen3-Embedding-4B sur le processeur
(39 jetons/s) ; sur la carte, 2934 jetons/s. Une réindexation prenait des heures et la main à Whisper.
"""
from __future__ import annotations

import httpx
import pytest

from backend.embeddings import carte as carte_mod
from backend.embeddings import client as module
from backend.embeddings.client import SEUIL_CARTE_CARACTERES, EmbeddingClient, de_fond


class CarteFactice:
    def __init__(self, url="http://127.0.0.1:8183"):
        self._url, self.ouvertures, self.fermetures = url, 0, 0

    def ouvrir(self):
        self.ouvertures += 1
        return self._url

    def fermer(self):
        self.fermetures += 1


@pytest.fixture
def requetes(monkeypatch):
    vues: list[str] = []
    pristine = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        vues.append(str(request.url))
        n = len(__import__("json").loads(request.content)["input"])
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [0.0]} for i in range(n)]})

    monkeypatch.setattr(httpx, "Client", lambda *a, **k: pristine(*a, **{**k, "transport": httpx.MockTransport(handler)}))
    return vues


def _lots(n: int) -> list[str]:
    return ["x" * 2900] * n


def test_une_passe_courte_reste_sur_le_processeur(requetes):
    carte = CarteFactice()
    with de_fond(carte):
        EmbeddingClient("http://127.0.0.1:8095").embed(_lots(3))
    assert carte.ouvertures == 0
    assert all(u.startswith("http://127.0.0.1:8095/") for u in requetes)


def test_une_passe_longue_continue_sur_la_carte_et_la_rend(requetes):
    carte = CarteFactice()
    lots = SEUIL_CARTE_CARACTERES // 2900 + 5
    with de_fond(carte):
        EmbeddingClient("http://127.0.0.1:8095").embed(_lots(lots))
    assert carte.ouvertures == 1 and carte.fermetures == 1
    assert requetes[0].startswith("http://127.0.0.1:8095/")
    assert requetes[-1].startswith("http://127.0.0.1:8183/v1/embeddings")


def test_une_recherche_ne_demande_jamais_la_carte(requetes):
    """Hors passe de fond, une phrase de recherche n'a pas à attendre le démarrage d'un serveur."""
    EmbeddingClient("http://127.0.0.1:8095").embed(_lots(SEUIL_CARTE_CARACTERES // 2900 + 5))
    assert all(u.startswith("http://127.0.0.1:8095/") for u in requetes)


def test_carte_refusee_la_passe_finit_sur_le_processeur(requetes):
    carte = CarteFactice(url=None)
    with de_fond(carte):
        EmbeddingClient("http://127.0.0.1:8095").embed(_lots(SEUIL_CARTE_CARACTERES // 2900 + 5))
    assert carte.ouvertures == 1
    assert all(u.startswith("http://127.0.0.1:8095/") for u in requetes)


def test_la_voix_reprend_la_carte_avant_d_attendre(requetes, monkeypatch):
    """La passe tient la carte ; la voix arrive : la carte est rendue avant l'attente, pas après 30 min."""
    carte = CarteFactice()
    n = SEUIL_CARTE_CARACTERES // 2900 + 1
    attendu: list[int] = []
    monkeypatch.setattr(module._voix_libre, "wait", lambda *_: attendu.append(carte.fermetures) or True)
    with de_fond(carte):
        c = EmbeddingClient("http://127.0.0.1:8095")
        c.embed(_lots(n + 1))
        module.ceder("voix", True)
        try:
            c.embed(_lots(1))
        finally:
            module.ceder("voix", False)
        assert carte.fermetures == 1
    assert attendu[-1] == 1
    assert requetes[-1].startswith("http://127.0.0.1:8095/")


def test_la_carte_sert_le_meme_modele_que_le_service(monkeypatch):
    """Deux modèles rendent des vecteurs incomparables : la carte lit le GGUF et le pooling du lanceur."""
    monkeypatch.setenv("HERMES_EMBEDDING_GGUF", "/m/qwen.gguf")
    cmd = carte_mod.commande(8184)
    assert cmd[cmd.index("-m") + 1] == "/m/qwen.gguf"
    assert cmd[cmd.index("--pooling") + 1] == "cls"
    assert "ROCm0" in cmd and cmd[cmd.index("--port") + 1] == "8184"
    from pathlib import Path

    lanceur = Path("packaging/omarchy/hermes-os-embedding").read_text()
    assert 'POOLING="${HERMES_EMBEDDING_POOLING:-cls}"' in lanceur
    assert '--pooling "$POOLING"' in lanceur
    # Un passage refusé par l'un et pas par l'autre ferait un trou dans l'index selon le chemin pris.
    assert f"-b {cmd[cmd.index('-b') + 1]} -ub {cmd[cmd.index('-ub') + 1]}" in lanceur


def test_sans_bail_aucun_serveur_ne_demarre(monkeypatch, tmp_path):
    from backend.runtime.execution_lease import BailRefuse

    fichier = tmp_path / "e.gguf"
    fichier.write_bytes(b"0")
    monkeypatch.setenv("HERMES_EMBEDDING_GGUF", str(fichier))

    class Ordo:
        def accorder(self, **_):
            raise BailRefuse("carte occupée")

    lances = []
    c = carte_mod.Carte(ordonnanceur=Ordo(), lancer=lambda *a, **k: lances.append(a))
    assert c.ouvrir() is None
    assert lances == []


def test_un_serveur_qui_meurt_au_demarrage_rend_le_bail(monkeypatch, tmp_path):
    fichier = tmp_path / "e.gguf"
    fichier.write_bytes(b"0")
    monkeypatch.setenv("HERMES_EMBEDDING_GGUF", str(fichier))
    rendus = []

    class Ordo:
        def accorder(self, **_):
            return "bail"

        def liberer(self, bail):
            rendus.append(bail)

    class Mort:
        returncode = 1

        def poll(self):
            return 1

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 1

    c = carte_mod.Carte(ordonnanceur=Ordo(), lancer=lambda *a, **k: Mort())
    assert c.ouvrir() is None
    assert rendus == ["bail"]


def test_le_seuil_de_pertinence_suit_le_modele_servi():
    """Granite rend des distances de 0,1 à 0,4 ; lu avec le 1,10 de Qwen3-4B, tout passerait, hors sujet compris."""
    from backend.memory.semantic import seuil_du_modele

    assert seuil_du_modele("/m/granite-embedding-r2-311m-Q8_0.gguf") == 0.32
    assert seuil_du_modele("/m/Qwen3-Embedding-4B-Q8_0.gguf") == 1.10
    assert seuil_du_modele("") == 0.32
