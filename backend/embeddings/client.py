"""Client du service d'embedding CPU résident (G-46, 2026-09-27).

Corrige le circuit réel de la mémoire documentaire (`EchoAgent` →
`DocumentStore` → fonction d'embedding ChromaDB), qui appelait jusqu'ici
`OllamaEmbeddingFunction` vers Ollama — absent de cette machine
(`local_inference_backend: llamacpp`, aucun binaire, rien sur :11434).
Chaque indexation ou recherche mémoire y échouait avec une 500
(`httpx.ConnectError: Connection refused`), pas silencieusement : c'était
le symétrique de l'`EmbeddingIndex` à vecteurs de hachage
(`backend/memory/embedding_index.py`) que G-46 avait documenté — un faux
succès à côté d'un faux échec, les deux défauts que CLAUDE.md nomme.

`hermes-os-embedding.service` sert le GGUF de `HERMES_EMBEDDING_GGUF` (Granite r2 depuis le 2026-11-13, Qwen3-Embedding-4B avant) en CPU
(`--embedding --pooling last -ngl 0 -dev none`), toujours démarré, sur son
propre port — délibérément hors de la rotation à un seul modèle de
`LlamaServerManager` (port 8090) : une recherche mémoire ne doit ni
attendre un swap de plusieurs secondes ni évincer le modèle d'une mission
en cours. Mesuré (experiments/specialises-cpu-vs-gpu/RAPPORT.md) : ~0,1 à
0,4 s par requête, 0 Gio de VRAM.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from chromadb import EmbeddingFunction
from chromadb.api.types import Documents, Embeddings

logger = logging.getLogger(__name__)


class EmbeddingServiceError(RuntimeError):
    """Le service d'embedding n'a pas répondu — jamais avalé en silence :
    un appelant qui reçoit ceci sait que la recherche mémoire a échoué,
    plutôt que de continuer sur un vecteur inventé."""


# Plafond de caractères par requête. Le délai de `EmbeddingClient` borne
# une requête, pas un document : un document de 53 Ko envoyé d'un bloc
# demandait plusieurs minutes de CPU et tombait au bout de 30 s, signalé
# « injoignable » — et l'import Obsidian, qui s'arrête au premier service
# tombé, ne dépassait jamais cette note. Mesuré le 2026-10-16 pendant une
# campagne (charge 13) : 7,1 s pour 1 000 caractères, 42,9 s pour 8 × 1 000,
# 28,7 s pour 4 000. Un lot ne dépasse donc jamais un morceau plein
# (`decoupage.MAX_CARACTERES`) ; un texte plus long part seul.
LOT_CARACTERES = 3000
# Et le délai suit le lot : un seul morceau plein dépassait encore 30 s à
# la même charge (« timed out in upsert » sur une note de 20 Ko). Le délai
# de base reste celui d'une requête courte — une recherche qui ne répond
# pas en 30 s signale toujours un service tombé —, plus 15 s par millier de
# caractères, deux fois les 7,1 s mesurées sous charge.
DELAI_PAR_MILLE_CAR = 15.0


def _lots(textes: list[str], plafond: int) -> list[list[str]]:
    lots: list[list[str]] = []
    courant: list[str] = []
    taille = 0
    for texte in textes:
        if courant and taille + len(texte) > plafond:
            lots.append(courant)
            courant, taille = [], 0
        courant.append(texte)
        taille += len(texte)
    if courant:
        lots.append(courant)
    return lots


#: Un lot de 1 100 jetons occupe 12 fils pendant 20 s, et l'export Knowledge en réécrit assez pour tourner sans arrêt : Whisper
#: passait de 0,4 à 1,8 s (mesuré le 2026-11-05). L'indexation de fond cède donc la main à une session vocale, entre deux lots.
#: Borné : un téléphone resté ouvert ne doit pas figer l'index pour la journée.
ATTENTE_VOIX_MAX_S = 1800.0
_voix_libre = threading.Event()
_voix_libre.set()
_appel = threading.local()
_prioritaires: set[str] = set()
_prioritaires_verrou = threading.Lock()


#: Au-delà, une passe de fond demande la carte (`carte.py`). Granite r2 sur les cœurs E : ~800 jetons/s, soit ~2 min de
#: processeur pour 300 000 caractères ; la carte démarre en quelques secondes et rend la réindexation complète (4160
#: passages) en 1 min au lieu d'une heure. En dessous, la passe reste sur le processeur, sans toucher à la carte.
SEUIL_CARTE_CARACTERES = 300_000


@contextmanager
def de_fond(carte: Any = None) -> Iterator[None]:
    """Les embeddings de ce fil peuvent attendre : ils n'ont personne en face. Une passe devenue longue continue sur
    la carte quand un bail l'accorde, et la rend en sortant."""
    _appel.de_fond = True
    _appel.caracteres = 0
    _appel.carte = carte
    _appel.carte_url = None
    _appel.carte_essayee = False
    try:
        yield
    finally:
        _appel.de_fond = False
        ouverte, _appel.carte = getattr(_appel, "carte", None), None
        _appel.carte_url = None
        if ouverte is not None and _appel.carte_essayee:
            ouverte.fermer()


def _rendre_la_carte_si_cedee() -> None:
    """La voix (ou un autre prioritaire) reprend la main : la carte lui revient avant l'attente, pas après ; la passe
    finit sur le processeur."""
    if getattr(_appel, "carte_url", None) and indexation_cedee():
        _appel.carte.fermer()
        _appel.carte_url = None


def _url_de_la_passe(taille: int) -> str | None:
    if not getattr(_appel, "de_fond", False):
        return None
    _appel.caracteres = getattr(_appel, "caracteres", 0) + taille
    if not _appel.carte_essayee and _appel.caracteres >= SEUIL_CARTE_CARACTERES and not indexation_cedee():
        _appel.carte_essayee = True
        if _appel.carte is None:
            from backend.embeddings.carte import Carte

            _appel.carte = Carte()
        _appel.carte_url = _appel.carte.ouvrir()
    return _appel.carte_url


def ceder(cause: str, actif: bool) -> None:
    """Tant qu'une `cause` est active, l'indexation de fond s'arrête entre deux lots."""
    with _prioritaires_verrou:
        (_prioritaires.add if actif else _prioritaires.discard)(cause)
        _voix_libre.clear() if _prioritaires else _voix_libre.set()


def ceder_a_la_voix(actif: bool) -> None:
    ceder("voix", actif)


def voix_ouverte() -> bool:
    with _prioritaires_verrou:
        return "voix" in _prioritaires


def indexation_cedee() -> bool:
    return not _voix_libre.is_set()


class EmbeddingClient:
    """Un appel HTTP synchrone vers `hermes-os-embedding.service`
    (`/v1/embeddings`, compatible OpenAI — le même endpoint que mesuré en
    banc). Synchrone comme `OllamaEmbeddingFunction` : ChromaDB attend une
    fonction d'embedding synchrone, pas d'y faire entrer l'async."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def disponible(self) -> bool:
        # Endormi derrière sa socket : disponible, et la sonde ne doit pas le réveiller (`runtime/veille.py`).
        from urllib.parse import urlparse

        from backend.runtime import veille

        port = urlparse(self._base_url).port
        if port and veille.a_la_demande(port):
            return True
        try:
            with httpx.Client(base_url=self._base_url, timeout=2.0) as client:
                return client.get("/health").status_code == 200
        except httpx.HTTPError:
            return False

    def embed(self, textes: list[str]) -> list[list[float]]:
        if not textes:
            return []
        vecteurs: list[list[float]] = []
        try:
            with httpx.Client(base_url=self._base_url, timeout=self._timeout) as client:
                for lot in _lots(textes, LOT_CARACTERES):
                    if getattr(_appel, "de_fond", False):
                        _rendre_la_carte_si_cedee()
                        _voix_libre.wait(ATTENTE_VOIX_MAX_S)
                    taille = sum(len(t) for t in lot)
                    delai = self._timeout + DELAI_PAR_MILLE_CAR * taille / 1000
                    carte = _url_de_la_passe(taille)
                    cible = f"{carte}/v1/embeddings" if carte else "/v1/embeddings"
                    reponse = client.post(cible, json={"input": lot}, timeout=delai)
                    reponse.raise_for_status()
                    donnees = reponse.json()["data"]
                    # /v1/embeddings ne garantit pas l'ordre d'arrivée,
                    # seulement l'index d'origine — vérifié lors du banc
                    # CPU (2026-09-27).
                    vecteurs.extend(d["embedding"] for d in sorted(donnees, key=lambda d: d["index"]))
        except httpx.HTTPError as exc:
            raise EmbeddingServiceError(
                f"hermes-os-embedding ({self._base_url}) injoignable : {exc}"
            ) from exc
        return vecteurs


class LlamaCppEmbeddingFunction(EmbeddingFunction[Documents]):
    """Fonction d'embedding ChromaDB adossée à `EmbeddingClient`, même
    rôle que `backend.memory.semantic.OllamaEmbeddingFunction` mais vers
    le service CPU résident plutôt que vers Ollama."""

    def __init__(self, base_url: str, timeout: float = 30.0) -> None:
        self._client = EmbeddingClient(base_url, timeout=timeout)

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002 - protocole chromadb
        return self._client.embed(list(input))

    @staticmethod
    def name() -> str:  # requis par le protocole chromadb (méthode statique)
        return "hermes_llamacpp_embedding"

    def get_config(self) -> dict:
        return {"base_url": self._client._base_url, "timeout": self._client._timeout}  # noqa: SLF001

    @staticmethod
    def build_from_config(config: dict) -> "LlamaCppEmbeddingFunction":
        return LlamaCppEmbeddingFunction(base_url=config["base_url"], timeout=config.get("timeout", 30.0))
