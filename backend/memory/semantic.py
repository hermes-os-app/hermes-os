"""Documentary / semantic memory — cahier des charges §11.3, §24.3.

ChromaDB's embedding-function protocol is synchronous, while the rest of
this app's Ollama client is async (backend/connectors/ollama_client.py).
Rather than bridge async into a sync callback, OllamaEmbeddingFunction
makes its own small synchronous HTTP calls — it is the one deliberate
exception to "always go through OllamaClient".
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
from chromadb import EmbeddingFunction, EphemeralClient, PersistentClient
from chromadb.api.types import Documents, Embeddings

if TYPE_CHECKING:
    from backend.memory.index_lexical import IndexLexical


class OllamaEmbeddingFunction(EmbeddingFunction[Documents]):
    """Calls Ollama's /api/embeddings synchronously — used as ChromaDB's
    embedding function, per config/models.yaml's `embedding` role
    (qwen3-embedding:0.6b as of HOS-079). Must actually subclass
    chromadb.EmbeddingFunction (not just duck-type __call__/name) to pick
    up its default embed_query() implementation, which ChromaDB's query
    path requires."""

    def __init__(
        self, base_url: str, model: str, timeout: float = 60.0, keep_alive: object = -1,
        num_ctx: int | None = None,
    ) -> None:
        """`keep_alive` is forwarded to /api/embeddings; -1 means "hold in
        VRAM indefinitely". Defaults to -1 because config/models.yaml marks
        the embedding role `always_loaded`. This path previously sent no
        keep_alive at all, so nomic-embed-text fell back to Ollama's own
        short default and was evicted between indexing runs — every later
        RAG query then paid a cold reload (§22).

        `num_ctx` must be sent explicitly (HOS-093). Sending nothing lets
        Ollama apply its process-wide OLLAMA_CONTEXT_LENGTH, which is sized
        for agentic chat, not for embedding a 512-word chunk. Measured when
        that default was raised to 65536: this 0.64 GB model was loaded with
        32768 context and occupied **5.88 GB of VRAM** — nine times its
        weights — and a single embedding call took 57 seconds, timing out
        document indexing. config/models.yaml has always said 2048; it was
        simply never forwarded."""
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout
        self._keep_alive = keep_alive
        self._num_ctx = num_ctx

    def __call__(self, input: Documents) -> Embeddings:  # noqa: A002 - chromadb's protocol name
        vectors: Embeddings = []
        with httpx.Client(base_url=self._base_url, timeout=self._timeout) as client:
            payload: dict = {
                "model": self._model,
                "keep_alive": self._keep_alive,
            }
            if self._num_ctx:
                # /api/embeddings honours options, unlike the OpenAI-compatible
                # /v1 endpoint the chat path uses — so here the context really
                # can be pinned per request.
                payload["options"] = {"num_ctx": self._num_ctx}
            for text in input:
                response = client.post(
                    "/api/embeddings",
                    json={**payload, "prompt": text},
                )
                response.raise_for_status()
                vectors.append(response.json()["embedding"])
        return vectors

    @staticmethod
    def name() -> str:  # required by chromadb's EmbeddingFunction protocol; must be static
        return "hermes_ollama_httpx"

    def get_config(self) -> dict:
        return {"base_url": self._base_url, "model": self._model, "timeout": self._timeout}

    @staticmethod
    def build_from_config(config: dict) -> "OllamaEmbeddingFunction":
        return OllamaEmbeddingFunction(
            base_url=config["base_url"], model=config["model"],
            timeout=config.get("timeout", 60.0), num_ctx=config.get("num_ctx"),
        )


#: Cosine-distance ceiling above which a passage is treated as no answer
#: rather than as a weak one. Measured against real fixtures with
#: qwen3-embedding:0.6b (HOS-097):
#:
#:     on-topic     0.683 .. 0.949   ("which port", "how is a mission verified")
#:     off-topic    1.272 .. 1.514   ("chocolate cake recipe", "weather in Tokyo")
#:
#: 1.1 sits inside that gap rather than on either edge, so neither a slightly
#: awkward phrasing nor a slightly-less-absurd off-topic query flips sides.
#: Re-measure it if the embedding model changes — the numbers belong to this
#: model, not to cosine distance in general.
#:
#: **Re-measured 2026-09-27** — the model had changed (G-46: the index is
#: now served by Qwen3-Embedding-4B, `hermes-os-embedding.service`) and
#: nobody had re-run this. Same production configuration, 7 on-topic and
#: 7 off-topic questions, FR and EN
#: (experiments/rag-seuil-qwen3-embedding-4b/):
#:
#:     on-topic     0.302 .. 0.771
#:     off-topic    1.119 .. 1.381
#:
#: 1.1 had ended up 0.019 below "prix du bitcoin demain" — one phrasing away
#: from serving nonsense with a citation. 0.95 is the middle of the new gap.
#: Also found: EchoAgent's `documents` collection carries no `hnsw:space`,
#: so Chroma uses its default, **squared L2** — not the cosine distance the
#: paragraph above names (only `skills` is cosine). The bands above were
#: measured in that same default configuration, so they hold for it; on
#: normalized vectors L2² = 2(1 − cos).
#:
#: **Re-measured 2026-09-30** — the chunker changed (§9.3 Lot B: sections,
#: titles in each chunk, ~1 100 characters instead of ~3 300) and with it
#: every distance. On the real index, 32 on-topic and 12 off-topic
#: questions (experiments/lot-b-connaissance/mesure_seuil.py):
#:
#:     on-topic     right document up to 1.348, 90 % under 1.142
#:     off-topic    from 1.172 (six technical questions absent from the
#:                  corpus: PostgreSQL, React, Rust…) to 1.563
#:
#: **There is no gap any more**: no fixed threshold separates the two, and
#: BM25 does not either (off-topic up to 7.1, on-topic targets ~5). Only
#: the reranker separates (Minerva). 0.95 kept the right document in the
#: first five 17 times out of 32 and returned nothing for 12 questions ;
#: 1.10 keeps it 24 times, returns nothing for 3, lets through 0 of the 12
#: off-topic questions, 0.07 below the nearest. 1.15 would gain two more at
#: a 0.02 margin — too thin.
#:
#: **Granite r2 (2026-11-13)** — production moved to granite-embedding-r2-311m (experiments/embedding-leger: on the real
#: index, right document in the 40 nearest for 23/32 questions against 14/32 for Qwen3-4B, which the grown vault had
#: drowned). Same measurement, both models on today's index (resultats_seuil_*-2026-11-13 / _granite-r2):
#:
#:     Qwen3-4B at 1.10    right document kept 13/32, off-topic let through 7/12
#:     Granite at 0.32     right document kept 22/32, off-topic let through 3/12
#:
#: Distances are model-specific, so the threshold follows the model the service serves (`HERMES_EMBEDDING_GGUF`, the
#: same variable as the launcher): a Granite index read with 1.10 would let everything through.
SEUILS_PAR_MODELE = {"granite-embedding-r2": 0.32, "Qwen3-Embedding-4B": 1.10}


def seuil_du_modele(gguf: str | None = None) -> float:
    nom = Path(gguf if gguf is not None else os.environ.get("HERMES_EMBEDDING_GGUF", "")).name
    # Sans variable, le lanceur sert Granite r2 : le seuil suit le même défaut.
    return next((s for prefixe, s in SEUILS_PAR_MODELE.items() if nom.startswith(prefixe)), 0.32)


MAX_RELEVANT_DISTANCE = seuil_du_modele()

PORTEE_GLOBALE = "globale"


def portee_de(project_id: str | None) -> str:
    return f"projet:{project_id}" if project_id else PORTEE_GLOBALE


def filtre_portee(project_id: str | None) -> dict:
    """Ce qu'un appelant **lié à un projet** voit : ce projet et le niveau
    global ; sans projet, le global seul — jamais tous les projets. Même
    politique que les souvenirs (`episodic.portee_de_l_agent`)."""
    if project_id:
        return {"portee": {"$in": [portee_de(project_id), PORTEE_GLOBALE]}}
    return {"portee": PORTEE_GLOBALE}


def filtre_chroma(where: dict | None) -> dict | None:
    """Plusieurs clés → `$and` : Chroma refuse un dict à plusieurs clés
    sans opérateur, l'index lexical le lit comme une conjonction. Les deux
    jambes reçoivent ainsi le même filtre."""
    if not where:
        return None
    if len(where) == 1 or any(k.startswith("$") for k in where):
        return where
    return {"$and": [{k: v} for k, v in where.items()]}


class DocumentStore:
    #: Sans miroir plein texte tant qu'on ne lui en donne pas un : le
    #: magasin reste utilisable seul (collection `skills`, tests).
    _lexical: "IndexLexical | None" = None

    def __init__(
        self,
        embedding_function: OllamaEmbeddingFunction,
        *,
        persist_directory: str | None = None,
        collection_name: str = "documents",
        metadata: dict | None = None,
        lexical: "IndexLexical | None" = None,
    ) -> None:
        self._client = (
            PersistentClient(path=persist_directory) if persist_directory else EphemeralClient()
        )
        self._collection = self._client.get_or_create_collection(
            name=collection_name, embedding_function=embedding_function, metadata=metadata
        )
        self._lexical = lexical
        if lexical is not None:
            self._poser_portee()
            self._aligner_lexical()

    def _poser_portee(self) -> None:
        """Migration idempotente (2026-10-16) : chaque morceau porte
        `portee` — `globale`, ou `projet:<id>` — pour que la recherche
        filtre par portée **dans** la requête Chroma et BM25. Sans elle,
        une recherche sans projet ramenait les documents de tous les
        projets, et le seul correctif possible était de les charger puis
        de les jeter.

        Métadonnées seulement, aucun ré-embarquement. Faite dans le
        processus qui possède Chroma, au démarrage : jamais depuis un autre
        processus pendant qu'il tourne."""
        lu = self._collection.get(include=["metadatas"])
        ids, metas = [], []
        for i, m in zip(lu.get("ids") or [], lu.get("metadatas") or []):
            m = dict(m or {})
            if "portee" in m:
                continue
            m["portee"] = portee_de(m.get("project_id"))
            ids.append(i)
            metas.append(m)
        for debut in range(0, len(ids), 500):
            self._collection.update(ids=ids[debut:debut + 500], metadatas=metas[debut:debut + 500])
        if ids and self._lexical is not None:
            # Le miroir plein texte relit ses métadonnées depuis Chroma.
            self._lexical.supprimer(ids)

    def _aligner_lexical(self) -> None:
        """Le miroir plein texte rattrapé depuis Chroma, sans ré-embarquer.

        Chroma est la vérité ; l'index lexical en est une copie. Au premier
        démarrage après le Lot B, il est vide alors que la collection porte
        déjà tout ce qu'on a indexé — le reconstruire depuis les textes
        stockés coûte une lecture, pas un appel d'embedding par morceau."""
        lu = self._collection.get(include=["documents", "metadatas"])
        ids = lu.get("ids") or []
        presents = self._lexical.ids()
        manquants = [(i, d or "", m or {}) for i, d, m in
                     zip(ids, lu.get("documents") or [], lu.get("metadatas") or [])
                     if i not in presents]
        if manquants:
            self._lexical.ajouter(manquants)
        en_trop = presents - set(ids)
        if en_trop:
            self._lexical.supprimer(en_trop)

    def add_document(self, doc_id: str, text: str, metadata: dict, *, vecteur: list[float] | None = None) -> None:
        # Chroma rejects an empty metadata dict outright ("Expected metadata
        # to be a non-empty dict"), which makes "this document has no
        # metadata" — a perfectly ordinary case — an error the caller has to
        # know about. Carry the id instead: always true, always useful.
        # `upsert`, pas `add` (2026-09-27) : Chroma ignore un `add` sur un
        # identifiant existant — ré-indexer une note modifiée laissait
        # l'ancien texte en place, sans erreur.
        self._collection.upsert(
            ids=[doc_id], documents=[text], metadatas=[metadata or {"doc_id": doc_id}],
            **({"embeddings": [vecteur]} if vecteur is not None else {}),
        )
        if self._lexical is not None:
            self._lexical.ajouter([(doc_id, text, metadata or {"doc_id": doc_id})])

    def ids_du_document(self, prefixe: str) -> list[str]:
        """Les morceaux `{prefixe}-{n}` d'un document, anciens compris."""
        motif = re.compile(rf"^{re.escape(prefixe)}-\d+$")
        return [i for i in self._collection.get(include=[]).get("ids") or [] if motif.match(i)]

    def supprimer(self, ids: list[str]) -> None:
        if not ids:
            return
        self._collection.delete(ids=list(ids))
        if self._lexical is not None:
            self._lexical.supprimer(ids)

    def remplacer_document(self, prefixe: str, morceaux: list[tuple[str, dict]]) -> int:
        """Écrire les morceaux d'un document, puis retirer ceux qu'il n'a plus.

        `upsert` seul laissait en place les morceaux au-delà du nouveau
        compte : un document ré-indexé en 3 morceaux au lieu de 5 gardait
        ses anciens `-3` et `-4`, que la recherche servait encore. Le
        découpage par structure (Lot B) change le compte de presque tous
        les documents — sans ceci, chaque ré-indexation aurait mêlé deux
        versions.

        Nouveaux d'abord, périmés ensuite : un service d'embedding qui
        tombe en cours de route laisse le document trouvable (et la
        synchronisation, qui n'a rien enregistré, le reprendra), jamais
        absent de l'index."""
        nouveaux = [f"{prefixe}-{i}" for i in range(len(morceaux))]
        anciens = self.ids_du_document(prefixe)
        connus = self._vecteurs_connus(anciens)
        for ident, (texte, meta) in zip(nouveaux, morceaux):
            self.add_document(ident, texte, meta, vecteur=connus.get(texte))
        gardes = set(nouveaux)
        self.supprimer([i for i in anciens if i not in gardes])
        return len(nouveaux)

    def _vecteurs_connus(self, ids: list[str]) -> dict[str, list[float]]:
        """Texte d'un morceau → son vecteur. Le journal du jour et ses 46 Ko repartaient en entier à l'embedding pour une ligne
        ajoutée, 40 s par morceau sur les cœurs E : c'est ce qui faisait tourner le service sans arrêt (2026-11-06)."""
        if not ids:
            return {}
        lu = self._collection.get(ids=ids, include=["documents", "embeddings"])
        vecteurs = lu.get("embeddings")
        if vecteurs is None:
            return {}
        return {t: list(v) for t, v in zip(lu.get("documents") or [], vecteurs) if t}

    def supprimer_document(self, prefixe: str) -> int:
        ids = self.ids_du_document(prefixe)
        self.supprimer(ids)
        return len(ids)

    def stats(self) -> dict:
        """Ce que `/research` peut réellement retrouver.

        2026-09-28 : « Question aux documents » affichait le compteur de
        `MemoryManager` (`DocumentMemoryStore`), un autre magasin que cette
        collection, la seule que Minerva interroge. Un document compte une
        fois, quel que soit son nombre de morceaux."""
        lu = self._collection.get(include=["metadatas"])
        documents = set()
        for id_, meta in zip(lu.get("ids") or [], lu.get("metadatas") or []):
            meta = meta or {}
            documents.add(meta.get("source_path") or meta.get("source")
                          or re.sub(r"-\d+$", "", id_))
        return {"total_documents": len(documents), "total_chunks": len(lu.get("ids") or [])}

    def search(
        self, query: str, n_results: int = 5, where: dict | None = None,
        max_distance: float | None | object = ...,
    ) -> list[dict]:
        """Nearest documents, with irrelevant ones dropped rather than ranked.

        A vector index always has a nearest neighbour, so without a floor
        this returns its best guess for *any* question and the caller cannot
        tell an answer from a shrug. Measured on this embedding model with
        cosine distance (HOS-097): on-topic questions land between 0.68 and
        0.95, off-topic ones ("chocolate cake recipe", "football scores
        1998") between 1.27 and 1.51 — a clear gap, and MAX_RELEVANT_DISTANCE
        sits in it.

        Pass ``max_distance=None`` for the raw ranking, e.g. to inspect why
        nothing passed the floor. Omitted, the floor is read at call time
        (`MAX_RELEVANT_DISTANCE`, which follows the served model): a default
        bound at import time could not follow a model change.
        """
        if max_distance is ...:
            max_distance = MAX_RELEVANT_DISTANCE
        result = self._collection.query(query_texts=[query], n_results=n_results,
                                        where=filtre_chroma(where))
        ids = result.get("ids") or [[]]
        documents = result.get("documents") or [[]]
        metadatas = result.get("metadatas") or [[]]
        distances = result.get("distances") or [[]]
        hits = [
            {"id": i, "content": d, "metadata": m or {}, "distance": dist}
            for i, d, m, dist in zip(
                ids[0], documents[0], metadatas[0], distances[0] or [None] * len(ids[0])
            )
        ]
        if max_distance is None:
            return hits
        # A hit with no distance is kept: an unscored result is not evidence
        # of irrelevance, and silently dropping it would hide an index issue.
        return [h for h in hits if h["distance"] is None or h["distance"] <= max_distance]

    def candidats(self, query: str, *, n_vecteurs: int = 20, n_lexical: int = 10,
                  where: dict | None = None) -> list[dict]:
        """Le lot que juge le reranker : les `n_vecteurs` plus proches, puis
        les `n_lexical` premiers BM25 qu'ils ne contiennent pas (Lot B, item 7).

        Une union, pas une fusion par rangs. Mesuré le 2026-09-30
        (experiments/lot-b-connaissance/, 32 questions) : la fusion RRF
        classe au même rang le premier des vecteurs et le premier BM25, et
        sur des questions paraphrasées ce dernier est souvent faux — sans
        reranker, bon document en tête 22/32 → 19/32 ; avec, un passage que
        les vecteurs mettaient 13ᵉ sortait du lot. L'union garde la liste
        des vecteurs entière et n'y ajoute que ce que les mots exacts
        trouvent : 29/32 en tête, 32/32 dans les 5, contre 27/32 et 29/32
        aux vecteurs seuls, pour le même temps de reranking (~2 s).

        Pas de seuil de distance : un passage trouvé par ses mots n'a pas
        de distance à juger, et ce seuil ne séparait déjà pas les bonnes
        réponses des mauvaises. Chaque résultat dit sa jambe — `distance`
        (None hors vecteurs) et `bm25` (None hors lexical)."""
        vecteurs = self.search(query, n_results=n_vecteurs, where=where, max_distance=None)
        if self._lexical is None or n_lexical <= 0:
            return vecteurs
        vus = {h["id"] for h in vecteurs}
        lexical = [(i, sc) for i, sc in self._lexical.chercher(query, n=n_vecteurs + n_lexical,
                                                               where=where)
                   if i not in vus][:n_lexical]
        if not lexical:
            return vecteurs
        bm25 = dict(lexical)
        lu = self._collection.get(ids=[i for i, _ in lexical],
                                  include=["documents", "metadatas"])
        par_id = {i: {"id": i, "content": d, "metadata": m or {}, "distance": None,
                      "bm25": bm25[i]}
                  for i, d, m in zip(lu.get("ids") or [], lu.get("documents") or [],
                                     lu.get("metadatas") or [])}
        return vecteurs + [par_id[i] for i, _ in lexical if i in par_id]
