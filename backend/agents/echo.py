"""Echo — memory & skills agent (cahier des charges §9.1, §11, §20).

Always-on. Like Aegis, Echo does not subclass BaseAgent: its contract is
remember()/list_memories()/forget()/index_document()/recall() plus the
skill-library methods below, not chat completions. It wraps the SQLite
long-term store (episodic.py), the ChromaDB documentary store
(semantic.py), and the SQLite skill library (skill_library.py) — self-evolution's
skill_extractor/pipeline (backend/self_evolution/) persist through Echo
rather than skill_library directly, the same "Echo owns the memory
tables, other modules go through it" split remember()/list_memories()
already establish.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import ClassVar

from backend.connectors.ollama_client import OllamaClientProtocol
from backend.core.config import get_settings
from backend.core.router import ModelRouter
from backend.embeddings.client import LlamaCppEmbeddingFunction
from backend.memory import episodic, project_memory, skill_library
from backend.memory.db import init_db, make_engine, make_session_factory
from backend.memory.episodic import MemoryEntry
from backend.memory.decoupage import decouper
from backend.memory.index_lexical import IndexLexical
from backend.memory.semantic import DocumentStore
from backend.memory.synchro import EtatSynchro
from backend.memory.skill_library import Skill

logger = logging.getLogger("hermes_os.agents.echo")


class EchoAgent:
    name: ClassVar[str] = "echo"

    def __init__(
        self,
        ollama_client: OllamaClientProtocol,
        router: ModelRouter,
        models_config: dict,
    ) -> None:
        self._ollama = ollama_client
        self._router = router
        self._models_config = models_config

        settings = get_settings()

        engine = make_engine(settings.sqlite_path)
        init_db(engine)
        self._session_factory = make_session_factory(engine)

        # CPU-resident, its own port, not Ollama (G-46, 2026-09-27): this
        # call used to go to Ollama's /api/embeddings, absent on this
        # llama.cpp-primary deployment — every index_document()/recall()
        # failed with a 500 (httpx.ConnectError, never silent). See
        # backend/embeddings/client.py's docstring for the measurement
        # behind the CPU-resident choice.
        embedding_fn = LlamaCppEmbeddingFunction(
            f"http://{settings.embedding_service_host}:{settings.embedding_service_port}"
        )
        # À côté de Chroma, pas dedans : Chroma possède son répertoire. Un
        # seul fichier pour le miroir plein texte (item 7) et l'état des
        # synchronisations (item 9) — les deux décrivent l'index documentaire.
        connaissance = Path(settings.chroma_path).parent / "connaissance.db"
        self._documents = DocumentStore(embedding_fn, persist_directory=settings.chroma_path,
                                        lexical=IndexLexical(connaissance))
        self.synchro = EtatSynchro(connaissance)
        # Cosine distance, not Chroma's default (L2): its [0, ~2] range,
        # normalized by vector direction rather than magnitude, is what
        # makes a fixed "near-duplicate" threshold meaningful across
        # different embedding models — see search_skills()'s docstring.
        self._skill_index = DocumentStore(
            embedding_fn,
            persist_directory=settings.chroma_path,
            collection_name="skills",
            metadata={"hnsw:space": "cosine"},
        )

    # ── Long-term memory (SQLite) ──────────────────────────────────
    def remember(
        self,
        *,
        type_: str,
        content: str,
        tags: list[str] | None = None,
        confidence: float = 1.0,
        project_id: str | None = None,
        origine: "object | None" = None,
        source: str = "",
    ) -> MemoryEntry:
        """Ecrire un souvenir durable, avec une provenance posee par Hermes.

        `origine` est un `confiance.Origine`, **jamais un champ libre de
        l'appelant distant** : le chemin MCP passe `Origine.AGENT`, et
        l'agent n'a aucun moyen de demander autre chose. Un ecrivain qui
        pourrait se declarer `HUMAIN` sortirait de quarantaine tout seul,
        ce qui viderait la protection de son sens (HOS-249).

        Sans `origine` — un appelant interne qui ne s'est pas prononce —
        l'entree reste sans provenance, donc `INCONNUE`, donc en
        quarantaine. C'est le sens de lecture qui protege.

        `confidence` reste ce qu'elle a toujours ete : une metadonnee
        libre. Elle n'accorde aucune confiance, et le filtre ne la lit
        pas.
        """
        from backend.memory.confiance import Provenance

        # `depuis()` **est** la regle : « une origine non humaine est mise
        # en quarantaine quoi qu'il arrive — l'appelant ne peut pas
        # demander la confiance, il ne peut que declarer d'ou ca vient ».
        # Construire une `Provenance` a la main contournerait exactement
        # ce que cette fabrique protege.
        # `source` précise d'où, jamais jusqu'où on le croit : la confiance
        # reste décidée par `origine` seule.
        provenance = None if origine is None else Provenance.depuis(origine, source)
        # Item 19 (§9.3 Lot C) : un témoin, pas un filtre. Il ne rend rien,
        # si bien que ni le contenu, ni la provenance, ni la décision
        # d'écrire ne peuvent dépendre de ce qu'il voit — la quarantaine
        # ci-dessus reste la seule défense, décidée par l'origine seule.
        from backend.security.injection_scanner import observer

        observer(content, point="memoire.souvenir", source=type_, contexte={
            "origine": str(getattr(origine, "value", origine) or "inconnue"),
            "projet": project_id})
        with self._session_factory() as session:
            return episodic.add_memory(
                session,
                type_=type_,
                content=content,
                tags=tags,
                confidence=confidence,
                project_id=project_id,
                provenance=provenance,
            )

    def list_memories(
        self, *, type_: str | None = None, project_id: str | None = None
    ) -> list[MemoryEntry]:
        with self._session_factory() as session:
            return episodic.list_memories(session, type_=type_, project_id=project_id)

    def search_memories_pour_agent(
        self, query: str, *, n_results: int = 5, project_id: str | None = None
    ) -> list[dict]:
        """La meme recherche, vue par un **agent** (HOS-249).

        Deux choses de plus que `search_memories` : la portee — `None` rend
        le niveau permanent seul, jamais tous les projets — et le filtre de
        quarantaine, `confiance.filtrer`, celui-la meme que le Context
        Relay.

        Une methode separee plutot qu'un drapeau : la console, les rapports
        et l'API ont le droit de tout voir, et leur retirer ce droit pour
        proteger l'agent aurait casse un tableau de bord sans rien
        proteger. **Ce sont deux droits differents, pas deux
        implementations du meme.**
        """
        with self._session_factory() as session:
            entries = episodic.search_pour_agent(
                session, query, limit=n_results, project_id=project_id,
            )
            return [
                {
                    "id": e.id,
                    "type": e.type,
                    "content": e.content,
                    "tags": e.tags,
                    "confidence": e.confidence,
                    "project_id": e.project_id,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                    "source": "memory",
                    **_provenance_breve(e),
                }
                for e in entries
            ]

    def permanent_memory(self) -> list[dict]:
        """Entries attached to no project — the §12 permanent level."""
        with self._session_factory() as session:
            return project_memory.permanent_memory(session)

    def project_brief(self, project_id: str) -> project_memory.ProjectBrief:
        """A project's memory grouped by §12 type — architecture, roadmap,
        decisions, documentation — rather than one flat list. Meant to be
        loaded once before working on a project."""
        with self._session_factory() as session:
            return project_memory.project_brief(session, project_id)

    def promouvoir(
        self,
        memory_id: str,
        *,
        par: str,
        project_id: str | None = None,
    ):
        """Sortir une memoire de quarantaine (HOS-250) dans son scope.

        La mutation passe par `project_memory`, qui impose un scope exact :
        un projet ne peut pas promouvoir une memoire portant le meme
        identifiant opaque dans un autre projet. `project_id=None` signifie
        ici le niveau permanent uniquement, jamais "tous les projets".

        **Pas d'outil MCP correspondant, delibere.** Une promotion
        atteignable par l'agent serait une auto-promotion, et le modele
        de confiance repose entierement sur le fait qu'elle ne l'est pas.
        """
        with self._session_factory() as session:
            return project_memory.promote_memory_for_scope(
                session,
                memory_id,
                project_id=project_id,
                par=par,
            )

    def forget(self, memory_id: str, *, project_id: str | None = None) -> bool:
        """Forget one memory without crossing its project/permanent scope.

        La suppression simple, celle de l'outil MCP de l'agent. L'oubli
        demandé par l'opérateur, versions et trace comprises, est
        `oublier` : un agent qui efface une entrée n'a pas à emporter
        l'historique que l'opérateur a construit."""
        with self._session_factory() as session:
            return project_memory.delete_memory_for_scope(
                session,
                memory_id,
                project_id=project_id,
            )

    def oublier(self, memory_id: str, *, project_id: str | None = None,
                par: str = "inconnu") -> dict:
        """« Oublie ceci » (politique mémoire §12) : la mémoire **et** ses
        versions précédentes, une trace minimale, une vérification.

        Supprimer la seule ligne vivante laissait ses anciennes valeurs en
        `historique` : l'information demandée à l'oubli restait lisible.
        La trace d'audit ne garde **aucun contenu** — ni texte, ni tags —
        seulement de quoi prouver qu'une suppression a eu lieu : un journal
        qui recopierait ce qu'on vient d'oublier annulerait l'oubli.
        La réussite se constate par relecture, pas par l'absence d'erreur.
        """
        from backend.core import audit_log

        with self._session_factory() as session:
            entree = project_memory.get_memory_for_scope(
                session, memory_id, project_id=project_id)
            if entree is None:
                return {"supprimees": [], "verifie": False, "trace": None}
            cibles = [entree, *episodic.versions_precedentes(session, entree.id)]
            ids = [c.id for c in cibles]
            resume = [{"id": c.id, "type": c.type, "etat": c.etat or "actif",
                       "empreinte": c.content_hash[:12]} for c in cibles]
            for c in cibles:
                session.delete(c)
            session.commit()
            restantes = [i for i in ids if session.get(episodic.MemoryEntry, i) is not None]
        trace = None
        try:
            with audit_log.open_session() as audit:
                trace = audit_log.record(audit, audit_log.AuditEntry(
                    agent=par or "inconnu", request="memoire.oubli",
                    project_id=project_id, steps_executed=[str(r) for r in resume],
                    result="success" if not restantes else "error",
                    error=None if not restantes else f"toujours présentes : {restantes}",
                )).id
        except Exception:  # noqa: BLE001 - l'oubli a eu lieu ; la trace manquante est dite
            logger.warning("trace d'oubli non écrite pour %s", memory_id, exc_info=True)
        return {"supprimees": [i for i in ids if i not in restantes],
                "verifie": not restantes, "trace": trace}

    def modifier(self, memory_id: str, *, project_id: str | None = None,
                 content: str | None = None, type_: str | None = None,
                 tags: list[str] | None = None, apercu: bool = False,
                 origine: "object | None" = None) -> dict:
        """Politique §11 : l'ancienne valeur, la nouvelle, puis l'écriture.

        `apercu=True` rend les deux sans rien écrire — c'est ce que
        l'Assistant ou le Memory Center affichent avant de confirmer.
        """
        from backend.memory.confiance import Provenance

        with self._session_factory() as session:
            entree = project_memory.get_memory_for_scope(
                session, memory_id, project_id=project_id)
            if entree is None:
                raise KeyError(memory_id)
            avant = _vue(entree)
            if apercu:
                apres = {**avant,
                         "content": entree.content if content is None else content,
                         "type": type_ or entree.type,
                         "tags": tags if tags is not None else avant["tags"]}
                return {"ancienne": avant, "nouvelle": apres, "ecrit": False}
            provenance = None if origine is None else Provenance.depuis(origine, "modification")
            ancienne, nouvelle = episodic.modifier(
                session, entree, content=content, type_=type_, tags=tags,
                provenance=provenance)
            return {"ancienne": _vue(ancienne), "nouvelle": _vue(nouvelle), "ecrit": True}

    def changer_etat(self, memory_id: str, etat: str, *, project_id: str | None = None):
        with self._session_factory() as session:
            entree = project_memory.get_memory_for_scope(
                session, memory_id, project_id=project_id)
            if entree is None:
                raise KeyError(memory_id)
            return episodic.changer_etat(session, entree, etat)

    def verifier(self, memory_id: str, *, par: str, project_id: str | None = None):
        """Un humain confirme qu'une mémoire est toujours vraie (politique §5).

        Réservé aux mémoires hors quarantaine : confirmer une mémoire non
        promue reviendrait à la promouvoir sans le dire — la promotion a sa
        propre route, qui nomme son acteur.
        """
        from datetime import UTC, datetime

        from backend.memory.confiance import provenance_de

        if not par or not par.strip():
            raise ValueError("une vérification doit nommer qui l'a faite")
        with self._session_factory() as session:
            entree = project_memory.get_memory_for_scope(
                session, memory_id, project_id=project_id)
            if entree is None:
                raise KeyError(memory_id)
            if provenance_de(entree).en_quarantaine:
                raise PermissionError("mémoire en quarantaine : la promouvoir d'abord")
            entree.verifie_le = datetime.now(UTC)
            session.commit()
            session.refresh(entree)
            return entree

    # ── Documentary memory (ChromaDB) ──────────────────────────────
    def index_document(
        self, doc_id_prefix: str, text: str, metadata: dict, *, project_id: str | None = None
    ) -> int:
        """Découpé selon sa structure (Lot B, item 8), et les morceaux d'une
        version précédente retirés : ré-indexer un document le remplace,
        n'y ajoute pas."""
        from backend.memory.semantic import portee_de

        # Le projet peut venir des métadonnées (frontmatter `projet` d'une
        # note Obsidian) ; la portée en découle toujours, jamais l'inverse.
        project_id = project_id or (metadata or {}).get("project_id") or None
        full_metadata = {**metadata, "portee": portee_de(project_id),
                         **({"project_id": project_id} if project_id else {})}
        full_metadata.setdefault("origine", "document")
        # Item 19 (§9.3 Lot C) : le document entier, une fois, avant le
        # découpage — le point par où passe tout ce qui s'indexe (envoi
        # de l'opérateur, fichier lu par l'agent, import Obsidian). Un
        # témoin seulement : le texte découpé est exactement celui reçu.
        from backend.security.injection_scanner import observer

        observer(text, point="memoire.document", source=doc_id_prefix, contexte={
            "projet": project_id,
            "chemin": str(metadata.get("source_path") or metadata.get("path") or "")})
        morceaux = decouper(text, format=metadata.get("format") or "markdown")
        return self._documents.remplacer_document(doc_id_prefix, [
            (m.contenu, {**full_metadata, "chunk": m.index,
                         **({"section": m.section} if m.section else {})})
            for m in morceaux
        ])

    def supprimer_document(self, doc_id_prefix: str) -> int:
        return self._documents.supprimer_document(doc_id_prefix)

    def documents_sous(self, dossier: str) -> set[str]:
        lexical = self._documents._lexical
        return lexical.documents_sous(dossier) if lexical is not None else set()

    def documents_stats(self) -> dict:
        return self._documents.stats()

    def recall(self, query: str, n_results: int = 5, *, project_id: str | None = None,
               tous_projets: bool = False, where: dict | None = None) -> list[dict]:
        """Documents visibles depuis `project_id` : ce projet et le global.

        Sans projet, le **global seul** depuis le 2026-10-16 : avant,
        `project_id=None` ne filtrait rien et une conversation sans projet
        recevait les documents de tous les projets. `tous_projets` est le
        droit de la console de l'opérateur, jamais celui d'un agent."""
        from backend.memory.semantic import filtre_portee

        filtre = {} if tous_projets else filtre_portee(project_id)
        filtre.update(where or {})
        return self._documents.search(query, n_results=n_results, where=filtre or None)

    def recall_lexical(self, query: str, n_results: int = 10, *, project_id: str | None = None,
                       tous_projets: bool = False, where: dict | None = None) -> list[dict]:
        """La jambe BM25 seule (mode « mots » de la recherche), filtrée par
        portée dans la requête SQL comme la jambe vectorielle."""
        from backend.memory.semantic import filtre_portee

        filtre = {} if tous_projets else filtre_portee(project_id)
        filtre.update(where or {})
        lexical = self._documents._lexical
        if lexical is None:
            return []
        trouves = lexical.chercher(query, n=n_results, where=filtre or None)
        if not trouves:
            return []
        lu = self._documents._collection.get(ids=[i for i, _ in trouves],
                                             include=["documents", "metadatas"])
        par_id = {i: (d, m or {}) for i, d, m in zip(lu.get("ids") or [], lu.get("documents") or [],
                                                     lu.get("metadatas") or [])}
        return [{"id": i, "content": par_id[i][0], "metadata": par_id[i][1], "distance": None,
                 "bm25": sc} for i, sc in trouves if i in par_id]

    def recall_candidats(self, query: str, n_results: int = 20, n_lexical: int = 10, *,
                         project_id: str | None = None, tous_projets: bool = True,
                         where: dict | None = None) -> list[dict]:
        """Le classement brut, sans le seuil de distance — pour un appelant
        qui juge lui-même la pertinence (Minerva, par le reranker). Mesuré
        le 2026-09-28 : le seuil écartait 5 bonnes réponses sur 16.

        Plus, depuis le Lot B, les `n_lexical` premiers passages BM25 que
        les vecteurs n'ont pas vus (`DocumentStore.candidats`)."""
        from backend.memory.semantic import filtre_portee

        filtre = {} if tous_projets else filtre_portee(project_id)
        filtre.update(where or {})
        return self._documents.candidats(query, n_vecteurs=n_results, n_lexical=n_lexical,
                                         where=filtre or None)

    def search_memories(
        self, query: str, n_results: int = 5, *, project_id: str | None = None
    ) -> list[dict]:
        """Find entries written by :meth:`remember` (HOS-086).

        ``recall`` searches indexed *documents*; this searches the episodic
        rows ``remember`` writes. They were conflated behind one MCP tool
        name, which is why a remembered fact was never retrievable. Kept as
        a separate method rather than folded into ``recall`` so existing
        document-retrieval callers keep their exact semantics.
        """
        from backend.memory import episodic

        with self._session_factory() as session:
            entries = episodic.search_memories(
                session, query, limit=n_results, project_id=project_id,
            )
            return [
                {
                    "id": e.id,
                    "type": e.type,
                    "content": e.content,
                    "tags": e.tags,
                    "confidence": e.confidence,
                    "project_id": e.project_id,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                    "source": "memory",
                    **_provenance_breve(e),
                }
                for e in entries
            ]

    # ── Skill library (SQLite) — self-evolution, §20 ──────────────────────────
    def remember_skill(
        self,
        *,
        name: str,
        description: str = "",
        procedure: str = "",
        confidence: float,
        tags: list[str] | None = None,
        project_id: str | None = None,
        source_task_id: str | None = None,
    ) -> Skill:
        with self._session_factory() as session:
            return skill_library.create_skill(
                session,
                name=name,
                description=description,
                procedure=procedure,
                confidence=confidence,
                tags=tags,
                project_id=project_id,
                source_task_id=source_task_id,
            )

    def get_skill(self, skill_id: str) -> Skill | None:
        with self._session_factory() as session:
            return skill_library.get_skill(session, skill_id)

    def list_skills(self, *, project_id: str | None = None, tag: str | None = None) -> list[Skill]:
        with self._session_factory() as session:
            return skill_library.list_skills(session, project_id=project_id, tag=tag)

    def use_skill(self, skill_id: str, *, success: bool) -> Skill | None:
        with self._session_factory() as session:
            return skill_library.record_use(session, skill_id, success=success)

    def forget_skill(self, skill_id: str) -> bool:
        with self._session_factory() as session:
            return skill_library.delete_skill(session, skill_id)

    def decay_skills(self) -> int:
        """No-op (returns 0) unless .env's EBBINGHAUS_DECAY_ENABLED is
        set — meant to be called periodically, not per-request (see
        skill_library.apply_decay's docstring)."""
        if not get_settings().ebbinghaus_decay_enabled:
            return 0
        with self._session_factory() as session:
            return skill_library.apply_decay(session)

    def find_skill_by_name(self, name: str, *, project_id: str | None = None) -> Skill | None:
        """SQLite-only, case-insensitive exact match — the deterministic,
        no-embedding-model-needed half of skill dedup (see
        self_evolution/pipeline.py). Unlike index_skill()/search_skills()
        below, this needs no live Ollama server, so it's safe to call
        unconditionally."""
        with self._session_factory() as session:
            return skill_library.get_skill_by_name(session, name, project_id=project_id)

    # ── Skill semantic index (ChromaDB) — needs a live Ollama server for
    # embeddings, same caveat as index_document()/recall() above. Not
    # called automatically by remember_skill() or the self-evolution pipeline —
    # opt in explicitly once you have real embeddings to index against.
    def index_skill(self, skill: Skill) -> None:
        text = "\n".join(filter(None, [skill.name, skill.description, skill.procedure]))
        metadata = {"project_id": skill.project_id} if skill.project_id else {"indexed": True}
        self._skill_index.add_document(skill.id, text, metadata)

    def search_skills(
        self, query: str, n_results: int = 5, *, project_id: str | None = None
    ) -> list[tuple[Skill, float]]:
        """Semantic search over indexed skills (see index_skill()) —
        returns (Skill, cosine_distance) pairs, most relevant first,
        hydrated from SQLite by id (a result whose skill has since been
        deleted from SQLite but lingers in the index is silently
        dropped). Distances are cosine (see __init__): 0.0 is identical,
        larger is less similar."""
        where = {"project_id": project_id} if project_id else None
        results = self._skill_index.search(query, n_results=n_results, where=where)
        with self._session_factory() as session:
            hydrated = [
                (skill_library.get_skill(session, r["id"]), r["distance"]) for r in results
            ]
        return [(skill, distance) for skill, distance in hydrated if skill is not None]


def _vue(entree) -> dict:
    """Ce qu'on montre d'une version, avant ou après une modification."""
    return {
        "id": entree.id, "type": entree.type, "content": entree.content,
        "tags": [t for t in (entree.tags or "").split(",") if t],
        "etat": entree.etat or "actif", "remplace_par": entree.remplace_par,
        "project_id": entree.project_id,
    }


def _provenance_breve(entree) -> dict:
    """Ce qu'un résultat de recherche doit porter jusqu'au contexte de
    l'agent : d'où vient le souvenir, et s'il est en quarantaine."""
    from backend.memory.confiance import provenance_de

    p = provenance_de(entree)
    return {"origine": p.origine.value, "quarantaine": p.en_quarantaine}
