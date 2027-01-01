"""Conversation Manager for Hermes OS (HOS-064).

Manages conversation sessions, message handling, and integration
with Hermes OS core systems (memory, missions, agents).
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from .conversation_models import (
    ConversationContext,
    ConversationResponse,
    ConversationSession,
    ConversationStatus,
    IntentResult,
    IntentType,
    Message,
    MessageRole,
)
from .context_builder import ContextBuilder
from .ephemere import PREFIXE as PREFIXE_EPHEMERE, est_ephemere
from .intent_analyzer import IntentAnalyzer
from .response_generator import ResponseGenerator

logger = logging.getLogger("hermes_os.conversation.manager")


def _title_of(session: ConversationSession) -> str:
    """The session's display title, using the same rule the store persists.

    Imported lazily so this module keeps working — degraded but working —
    if the persistence layer cannot be loaded at all.
    """
    try:
        from backend.conversation.conversation_store import derive_title

        return derive_title(session.messages)
    except Exception:  # pragma: no cover
        return ""


#: Ce que l'historique rend des métadonnées d'une réponse : rien d'autre
#: (une session d'agent interne, par exemple, n'a rien à faire à l'écran).
_CHAMPS_PROVENANCE = ("model", "role", "runtime", "task_type", "task_type_source",
                      "intent", "outils", "accords", "fichiers", "livraison", "plan", "sans_outil", "echec_tu", "references", "souvenirs", "consignes", "questions", "debut_final", "cartes")


def _provenance(metadata: dict[str, Any]) -> dict[str, Any]:
    return {k: metadata[k] for k in _CHAMPS_PROVENANCE if metadata.get(k) not in (None, "", [])}


class ConversationManager:
    """Central manager for Hermes OS conversational interactions.

    Sessions live in ``_sessions`` for the life of the process and in
    SQLite for good (HOS-101). The dict is now a *cache* in front of the
    store rather than the only copy: an unknown session id is looked up on
    disk before being treated as new, and eviction (see
    ``_cleanup_old_sessions``) drops a transcript from memory without
    destroying it.
    """

    def __init__(self, store: Any = None) -> None:
        self._sessions: dict[str, ConversationSession] = {}
        #: Constructed on first use, not here: merely instantiating a
        #: manager — which several tests and every import-time singleton do —
        #: must not open a database or fix a path that a fixture is about
        #: to monkeypatch.
        self._store = store
        self._store_ready = store is not None
        self._lock = threading.RLock()
        self._intent_analyzer = IntentAnalyzer()
        self._context_builder = ContextBuilder()
        self._response_generator = ResponseGenerator()
        self._callbacks: dict[str, list[Callable]] = {
            "message": [],
            "intent": [],
            "approval": [],
        }
        self._memory_manager: Any = None
        self._mission_planner: Any = None
        self._max_sessions = 100

    # ── Persistence (HOS-101) ───────────────────────────────────────

    def _store_or_none(self) -> Any:
        """The durable store, or None if it cannot be opened.

        A conversation that cannot be saved is still a conversation the
        user is having: losing the database must degrade this manager back
        to its previous in-memory behaviour, never fail a reply. The
        failure is logged once — ``_store_ready`` stops it from being
        retried (and re-logged) on every keystroke of a broken install.
        """
        if not self._store_ready:
            self._store_ready = True
            try:
                from backend.conversation.conversation_store import (
                    SqliteConversationStore,
                )

                self._store = SqliteConversationStore()
            except Exception:
                logger.warning(
                    "Conversation persistence unavailable — transcripts will "
                    "not survive a restart.", exc_info=True)
                self._store = None
        return self._store

    def _persist(self, session: ConversationSession) -> None:
        """Write a session through to disk. Never raises.

        Called after every mutation. ``sync`` derives what to write from
        the database, so calling it more often than necessary is cheap and
        calling it once too few only defers the write to the next turn.
        """
        if est_ephemere(session.session_id):
            return
        if not session.messages and not session.context.active_project_id:
            # Ouvrir Dialogue créait une ligne : 438 conversations vides sur 467 le 2026-12-23, qui noyaient les 29 vraies.
            # Elle s'écrit au premier message ; d'ici là, un redémarrage ne perd rien que quelqu'un ait écrit.
            return
        store = self._store_or_none()
        if store is None:
            return
        try:
            store.sync(session)
        except Exception:  # pragma: no cover - persistence never breaks a reply
            logger.debug("conversation persist failed", exc_info=True)

    def _cached_or_loaded(self, session_id: str) -> ConversationSession | None:
        """A live session, rehydrating it from disk if it is not in memory.

        This is what makes a transcript survive both a restart and an
        eviction. Callers must hold ``self._lock`` (it is re-entrant).
        """
        session = self._sessions.get(session_id)
        if session is not None or not session_id:
            return session
        store = self._store_or_none()
        if store is None:
            return None
        try:
            restored = store.load(session_id)
        except Exception:  # pragma: no cover
            logger.debug("conversation load failed", exc_info=True)
            return None
        if restored is not None:
            self._sessions[session_id] = restored
        return restored

    # ── Public API ──

    def set_memory_manager(self, mm: Any) -> None:
        self._memory_manager = mm
        self._context_builder.set_memory_manager(mm)

    def set_mission_planner(self, mp: Any) -> None:
        self._mission_planner = mp

    def create_session(self, user_id: str = "anonymous", *, ephemere: bool = False) -> ConversationSession:
        with self._lock:
            self._cleanup_old_sessions()
            session_id = f"{PREFIXE_EPHEMERE if ephemere else 'conv_'}{uuid.uuid4().hex[:12]}"
            context = self._context_builder.build_initial_context(user_id)
            session = ConversationSession(
                session_id=session_id,
                user_id=user_id,
                context=context,
            )
            self._sessions[session_id] = session
            self._persist(session)
            return session

    def brancher(self, session_id: str, garder: int, *, depuis: int = 0, tete: tuple = (), queue: tuple = ()) -> ConversationSession | None:
        """Une copie des messages `depuis` à `garder`, sous un nouvel identifiant. Aucune
        session d'agent ne la connaît encore : le rattrapage lui rendra cet historique. `tete` et `queue` : un résumé à la place
        de ce qui n'est pas repris, posé avant la première écriture (la base n'ajoute qu'à la fin)."""
        with self._lock:
            source = self._cached_or_loaded(session_id)
            if source is None:
                return None
            if not 0 <= garder <= len(source.messages):
                raise ValueError(f"garder hors de la conversation : {garder}")
            branche = self.create_session(source.user_id, ephemere=est_ephemere(session_id))
            branche.context.active_project_id = source.context.active_project_id
            # Une branche de branche reste sous la conversation d'origine : la liste n'a qu'un niveau.
            branche.metadata["branche_de"] = source.metadata.get("branche_de") or source.session_id
            branche.messages = [*tete, *copy.deepcopy(source.messages[depuis:garder]), *queue]
            self._persist(branche)
        from backend.conversation.conversation_store import derive_title

        if branche.messages:
            self.annoter_session(branche.session_id, titre=f"{'Résumé' if tete or queue else 'Détaché' if depuis else 'Branche'} · {derive_title(source.messages if tete or queue else branche.messages)}")
        return branche

    def get_session(self, session_id: str) -> ConversationSession | None:
        with self._lock:
            return self._cached_or_loaded(session_id)

    def set_project(self, session_id: str, project_id: str | None) -> ConversationSession | None:
        """Bind (or unbind, with project_id=None) this session to a Project
        (= authorized workspace). ContextBuilder.update_context() is a
        no-op placeholder (see context_builder.py) — this is the real,
        direct mutation it never provided. Filesystem tools only ever
        appear in _conversation_tools() once this has been called with a
        real project_id (see conversation/routes.py)."""
        with self._lock:
            session = self._cached_or_loaded(session_id)
            if session is None:
                return None
            session.context.active_project_id = project_id or ""
            session.updated_at = datetime.now(timezone.utc).isoformat()
            self._persist(session)
            return session

    # ── Streaming (HOS-074) ─────────────────────────────────────────

    #: How many prior messages travel with a new one. The chat used to send
    #: none at all (see ``build_model_messages``), so this is the first
    #: bound that has ever applied; generous enough for a real conversation,
    #: finite so a long session cannot silently overflow the context window.
    MAX_HISTORY_MESSAGES = 20

    def begin_stream(self, session_id: str, content: str, *, reessayer: bool = False) -> tuple[
            str, list[dict[str, str]], IntentResult]:
        """Record the user's message and return what the model needs.

        Split deliberately from :meth:`finish_stream`: the inference itself
        happens *between* the two, outside this manager's lock. Holding it
        across a 30–120 s generation (what ``handle_message`` does) blocks
        every other session operation app-wide for the whole duration — the
        same defect HOS-069 fixed in ``ExecutionController``.

        Returns ``(session_id, model_messages, intent)``. ``session_id`` is
        returned because an unknown one opens a fresh session, exactly as
        ``handle_message`` does.
        """
        with self._lock:
            session = self._cached_or_loaded(session_id)
            if not session:
                session = self.create_session()
                session_id = session.session_id

            # Un tour en échec ne laisse pas de réponse : la question est déjà là, et la reposer telle quelle l'écrivait
            # deux fois dans la conversation (21/12/2026, deux échecs de `qwen4-35b-a3b-compact-1m`).
            derniere = session.messages[-1] if session.messages else None
            if not (reessayer and derniere is not None and derniere.role is MessageRole.USER):
                session.messages.append(Message(role=MessageRole.USER, content=content))
            else:
                content = derniere.content
            session.status = ConversationStatus.PROCESSING
            session.updated_at = datetime.now(timezone.utc).isoformat()

            intent = self._intent_analyzer.analyze(content)
            session.context = self._context_builder.build_context(content, session.context)
            model_messages = self.build_model_messages(session)
            # Written before the inference, not after it: a generation that
            # crashes, times out or is killed mid-stream must not take the
            # user's question down with it.
            self._persist(session)

        return session_id, model_messages, intent

    def resume_a_faire(self, session_id: str, pas: int = 1) -> bool:
        """Un résumé serait-il produit ? Synchrone et sans appel modèle.

        Séparé de `rafraichir_resume` (2026-09-28) pour que l'appelant
        décide *avant* de planifier : sans cela, chaque tour se déclarait
        « résumé en cours » le temps que la tâche découvre qu'elle n'avait
        rien à faire, et l'interface l'affichait.
        """
        from backend.conversation.context_summary import decouper

        session = self.get_session(session_id)
        if session is None:
            return False
        anciens, _ = decouper(session.messages,
                              tours_gardes=self.MAX_HISTORY_MESSAGES)
        if not anciens:
            return False
        # Déjà couvert : recalculer à chaque message coûterait un appel
        # modèle par tour pour un résumé quasi identique.
        deja = session.context.history_summary_upto
        if deja >= len(anciens):
            return False
        # `pas` (2026-09-28) : sans lui, chaque nouveau tour relançait le
        # résumé de tout l'historique — deux minutes de CPU par message sur
        # le service de fond. Le premier résumé, lui, n'attend pas.
        precedent = getattr(session.context, "history_summary", "") or ""
        return not (precedent and len(anciens) - deja < pas)

    async def rafraichir_resume(self, session_id: str, *, chat, model: str,
                                pas: int = 1) -> bool:
        """Produire le résumé des tours anciens, s'il en manque un (§12).

        Asynchrone et séparée de `begin_stream` : c'est un appel modèle, et
        le faire sous le verrou du gestionnaire bloquerait toutes les
        sessions pendant sa durée — le défaut que `begin_stream` a
        justement été découpé pour éviter.

        Rend `True` quand un résumé a été produit. `False` couvre deux cas
        que l'appelant n'a pas à distinguer : il n'y avait rien à résumer,
        ou le modèle n'a pas répondu. Dans le second,
        `build_model_messages` annonce le trou au lieu de le taire.
        """
        from backend.conversation.context_summary import decouper, resumer

        if not self.resume_a_faire(session_id, pas):
            return False
        session = self.get_session(session_id)
        anciens, _ = decouper(session.messages,
                              tours_gardes=self.MAX_HISTORY_MESSAGES)
        deja = session.context.history_summary_upto
        precedent = getattr(session.context, "history_summary", "") or ""

        # Incrémental : le résumé déjà fait plus les seuls messages qu'il ne
        # couvre pas. Renvoyer tout l'historique à chaque fois finissait par
        # dépasser la fenêtre du modèle qui résume.
        a_resumer = list(anciens)
        if precedent and 0 < deja <= len(anciens):
            a_resumer = [Message(role=MessageRole.SYSTEM,
                                 content=f"Résumé des messages précédents : {precedent}"),
                         *anciens[deja:]]
        resume = await resumer(a_resumer, chat=chat, model=model)
        if not resume:
            return False
        with self._lock:
            session.context.history_summary = resume
            session.context.history_summary_upto = len(anciens)
            self._persist(session)
        return True

    def noter_faits_extraits(self, session_id: str, jusqua: int) -> None:
        """Les messages jusqu'à `jusqua` ont été lus par l'extraction de
        faits (Lot B, item 10) ; jamais en arrière."""
        with self._lock:
            session = self.get_session(session_id)
            if session is None or jusqua <= session.context.facts_extracted_upto:
                return
            session.context.facts_extracted_upto = jusqua
            self._persist(session)

    def build_model_messages(self, session: ConversationSession) -> list[dict[str, str]]:
        """The conversation as the model should see it.

        HOS-074: ``ResponseGenerator._ask_model`` only ever sent
        ``[system, user]`` — the prior turns were stored in the session and
        never transmitted, so the model answered every message as if it were
        the first one ("et le deuxième ?" had nothing to refer back to).
        Roles are mapped to what an OpenAI/Ollama-shaped API expects:
        Hermes's own ``hermes``/``agent`` roles are both ``assistant``.
        """
        # §12 : résumer les tours anciens plutôt que les couper (HOS-120).
        #
        # Cette ligne était `session.messages[-MAX_HISTORY_MESSAGES:]`. Au
        # vingt-et-unième message, le premier — souvent celui qui pose le
        # sujet, la contrainte ou le fichier concerné — cessait d'exister
        # pour le modèle, sans que rien ne le signale.
        #
        # Le résumé lui-même est calculé ailleurs, en asynchrone, et déposé
        # sur la session : cette méthode reste synchrone et sans effet de
        # bord. Quand il manque, on annonce le trou au lieu de le taire.
        from backend.conversation.context_summary import (
            bloc_systeme, bloc_troncature, decouper,
        )

        anciens, history = decouper(session.messages,
                                    tours_gardes=self.MAX_HISTORY_MESSAGES)
        messages = [{"role": "system", "content": self._system_prompt(session)}]
        if anciens:
            resume = getattr(session.context, "history_summary", "") or ""
            # `upto` absent (session antérieure au compteur) : le résumé
            # était réputé couvrir tout l'ancien, comme avant.
            couverts = min(int(getattr(session.context, "history_summary_upto", 0) or 0)
                           or len(anciens), len(anciens))
            if resume and couverts:
                messages.append(bloc_systeme(resume, couverts))
                # Sortis de la fenêtre mais pas encore résumés (le résumé
                # se refait par paquets, 2026-09-28) : transmis tels quels
                # plutôt que perdus entre deux résumés.
                history = list(anciens[couverts:]) + list(history)
            else:
                messages.append(bloc_troncature(len(anciens)))
        for message in history:
            if message.role == MessageRole.USER:
                role = "user"
            elif message.role == MessageRole.SYSTEM:
                role = "system"
            else:
                role = "assistant"
            if message.content.strip():
                messages.append({"role": role, "content": message.content})
        return messages

    def _system_prompt(self, session: ConversationSession) -> str:
        """Hermes's own real state, so answers are situated rather than generic."""
        from backend.conversation.questions import CONSIGNE_DIRECTE

        ctx = session.context
        parts = [
            "Tu es Hermes, l'assistant de développement de Hermes OS. "
            "Réponds directement, précisément, dans la langue de l'utilisateur. "
            "Utilise du Markdown (titres, listes, blocs de code annotés du "
            "langage) quand cela aide à la lecture. Pas de préambule inutile."
            + (" L'ordinateur tourne sous Windows : ne propose ni commande Linux, ni `cron`, ni `systemd`." if os.name == "nt" else ""),
            CONSIGNE_DIRECTE,
        ]
        if ctx.active_agents:
            parts.append(f"Agents actifs : {', '.join(ctx.active_agents)}.")
        if ctx.active_mission_id:
            parts.append(f"Mission en cours : {ctx.active_mission_id}.")
        if ctx.current_model:
            parts.append(f"Modèle courant : {ctx.current_model}.")
        workspace_block = self._workspace_context_block(ctx.active_project_id)
        if workspace_block:
            parts.append(workspace_block)
        # Consignes et documents de l'espace projet (lot 6), bornés ; le
        # rapport de ce qui est parti est dans l'inspection du tour.
        from backend.projects.contexte import contexte_projet

        texte_projet, _rapport = contexte_projet(ctx.active_project_id)
        if texte_projet:
            parts.append("\n" + texte_projet)
        return " ".join(parts)

    def _workspace_context_block(self, project_id: str) -> str:
        """Real, bounded workspace context for the model — Phase 11's
        progressive discovery: name/root/permissions and a short top-level
        directory listing, never the full tree (that's what workspace_list
        is for, called on demand). Never raises: a workspace binding must
        degrade to "no workspace context" rather than break the turn."""
        if not project_id:
            return ""
        try:
            from backend.projects.store import get_project_store
            project = get_project_store().get(project_id)
        except Exception:
            return ""
        if project is None or not project.root_path:
            return ""

        lines = [
            "",
            "--- Espace de travail actif ---",
            f"Nom : {project.name}",
            f"Racine : {project.root_path}",
        ]
        if project.validation_status == "valid":
            perms = ["lecture"]
            if project.validated_writable:
                perms.append("écriture")
            lines.append(f"Permissions : {', '.join(perms)}.")
            try:
                from pathlib import Path
                entries = sorted(p.name for p in Path(project.root_path).iterdir())[:20]
                if entries:
                    lines.append(f"Contenu racine ({len(entries)} élément(s), liste tronquée) : "
                                 + ", ".join(entries))
            except OSError:
                pass
            lines.append(
                "Outils disponibles : workspace_list, workspace_exists, workspace_read, "
                "workspace_write. Utilise workspace_list avant de lire un fichier dont tu "
                "ne connais pas le chemin exact plutôt que de deviner."
            )
        else:
            lines.append(
                "Ce workspace n'est pas encore validé — les outils de fichier ne sont "
                "pas disponibles tant qu'il n'a pas été validé (voir Workspace/Projet)."
            )
        return "\n".join(lines)

    def finish_stream(self, session_id: str, content: str,
                      metadata: dict[str, Any] | None = None) -> int | None:
        """Persist the assistant's completed answer into the session.

        Called once the stream is exhausted — including when it was cut
        short by the user, in which case the partial text is what actually
        happened and is stored as such (an interrupted answer the model
        never sees again would silently corrupt the next turn's history).
        Never raises: losing a transcript line must not surface as a failed
        response the user already received.

        Returns the stored message's position in the session (``None`` when
        nothing was stored) — the handle the operator's thumbs up/down
        refers to (§9.3 Lot D, item 20): the client's own message ids are
        random and die with the page.
        """
        position: int | None = None
        try:
            with self._lock:
                session = self._cached_or_loaded(session_id)
                if session is None:
                    return
                if content.strip():
                    session.messages.append(Message(
                        role=MessageRole.HERMES,
                        content=content,
                        metadata=metadata or {},
                    ))
                    position = len(session.messages) - 1
                session.status = ConversationStatus.ACTIVE
                session.updated_at = datetime.now(timezone.utc).isoformat()
                self._persist(session)
        except Exception:  # pragma: no cover - bookkeeping must never break a reply
            return None
        return position

    def handle_message(self, session_id: str, content: str) -> ConversationResponse:
        with self._lock:
            session = self._cached_or_loaded(session_id)
            if not session:
                session = self.create_session()
                session_id = session.session_id

            # Add user message
            user_msg = Message(role=MessageRole.USER, content=content)
            session.messages.append(user_msg)
            session.status = ConversationStatus.PROCESSING
            session.updated_at = datetime.now(timezone.utc).isoformat()

            # Analyze intent
            intent = self._intent_analyzer.analyze(content)

            # Build context
            ctx = self._context_builder.build_context(content, session.context)

            # Update session context
            session.context = ctx

            # Generate response
            response = self._response_generator.generate(intent, ctx, content)
            response.session_id = session_id

            # Handle intent
            self._handle_intent(session, intent, ctx)

            # Add Hermes response
            hermes_msg = response.message
            session.messages.append(hermes_msg)

            # Update status
            if response.requires_approval:
                session.status = ConversationStatus.AWAITING_APPROVAL
            else:
                session.status = ConversationStatus.ACTIVE

            session.updated_at = datetime.now(timezone.utc).isoformat()
            self._persist(session)

            # Trigger callbacks
            for cb in self._callbacks.get("message", []):
                try:
                    cb(session_id, content, response)
                except Exception:
                    pass

            return response

    def approve_action(self, session_id: str) -> ConversationResponse:
        with self._lock:
            session = self._cached_or_loaded(session_id)
            if not session:
                raise ValueError(f"Session {session_id} not found")

            session.status = ConversationStatus.PROCESSING
            intent = IntentResult(intent=IntentType.APPROVAL, confidence=0.95)
            ctx = session.context
            response = self._response_generator.generate(intent, ctx, "approved")
            response.session_id = session_id

            hermes_msg = response.message
            session.messages.append(hermes_msg)
            session.status = ConversationStatus.ACTIVE
            session.updated_at = datetime.now(timezone.utc).isoformat()
            self._persist(session)

            for cb in self._callbacks.get("approval", []):
                try:
                    cb(session_id, True)
                except Exception:
                    pass

            return response

    def cancel_action(self, session_id: str) -> ConversationResponse:
        with self._lock:
            session = self._cached_or_loaded(session_id)
            if not session:
                raise ValueError(f"Session {session_id} not found")

            session.status = ConversationStatus.CANCELLED
            intent = IntentResult(intent=IntentType.CANCEL, confidence=0.95)
            ctx = session.context
            response = self._response_generator.generate(intent, ctx, "cancelled")
            response.session_id = session_id

            hermes_msg = response.message
            session.messages.append(hermes_msg)
            session.updated_at = datetime.now(timezone.utc).isoformat()
            self._persist(session)

            return response

    def list_sessions(self, limit: int = 20, **filtres: Any) -> list[dict[str, Any]]:
        """Recent conversations, newest first.

        Answered from the store, which holds every conversation ever had —
        including the ones evicted from memory and the ones from before the
        last restart. Falls back to the in-memory cache only when there is
        no store, which is the same list this used to return.
        """
        store = self._store_or_none()
        if store is not None:
            try:
                return store.list_recent(limit=limit, **filtres)
            except Exception:  # pragma: no cover
                logger.debug("conversation listing failed", exc_info=True)

        with self._lock:
            sessions = sorted(
                (s for s in self._sessions.values()
                 if s.messages or filtres.get("vides")),
                key=lambda s: s.updated_at,
                reverse=True,
            )
            return [
                {
                    "session_id": s.session_id,
                    "user_id": s.user_id,
                    "status": s.status.value,
                    "title": _title_of(s),
                    "message_count": len(s.messages),
                    "created_at": s.created_at,
                    "updated_at": s.updated_at,
                }
                for s in sessions[:limit]
            ]

    def get_history(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        session = self.get_session(session_id)
        if not session:
            return []
        debut = max(0, len(session.messages) - limit)
        return [
            {
                "role": m.role.value,
                "content": m.content,
                "timestamp": m.timestamp,
                "agent_id": m.agent_id,
                "mission_id": m.mission_id,
                # La position dans la session, pas dans cette page : c'est
                # elle que l'avis de l'opérateur désigne (§9.3 Lot D, item 20).
                "index": debut + i,
                # La provenance d'une réponse (2026-10-08) : modèle, moteur,
                # outils appelés, accords Aegis du tour. Enregistrée par
                # `finish_stream` depuis toujours, jamais relue — une
                # conversation rouverte perdait tout ce qui l'expliquait.
                **({"provenance": _provenance(m.metadata)} if m.metadata else {}),
            }
            for i, m in enumerate(session.messages[debut:])
        ]

    def annoter_session(self, session_id: str, **champs: Any) -> Optional[dict[str, Any]]:
        """Titre choisi, archive, épingle — rangés hors de la session en
        mémoire, que `sync` réécrit à chaque tour (voir `ConversationRow`)."""
        store = self._store_or_none()
        if store is None:
            return None
        if self.get_session(session_id) is not None:
            # La ligne doit exister avant d'être annotée.
            with self._lock:
                self._persist(self._cached_or_loaded(session_id))
        return store.annoter(session_id, **champs)

    def delete_session(self, session_id: str) -> bool:
        """Forget a conversation, in memory and on disk.

        Persistence without a way out is a liability, not a feature: a user
        who can never delete a transcript is a user who learns not to say
        anything in it.
        """
        with self._lock:
            existed = self._sessions.pop(session_id, None) is not None
        if est_ephemere(session_id):
            return existed
        store = self._store_or_none()
        if store is not None:
            try:
                existed = store.delete(session_id) or existed
            except Exception:  # pragma: no cover
                logger.debug("conversation delete failed", exc_info=True)
        return existed

    def on(self, event: str, callback: Callable) -> None:
        if event in self._callbacks:
            self._callbacks[event].append(callback)

    # ── Private ──

    def _handle_intent(self, session: ConversationSession, intent: IntentResult,
                       ctx: ConversationContext) -> None:
        for cb in self._callbacks.get("intent", []):
            try:
                cb(session.session_id, intent)
            except Exception:
                pass

    def _cleanup_old_sessions(self) -> None:
        """Evict the least recently used sessions from the in-memory cache.

        Before HOS-101 this was destruction: the dict was the only copy, so
        the 101st conversation permanently deleted the first. Now that every
        session is on disk, dropping one here only means the next access
        pays a rehydration — which is what a cache is supposed to do.
        """
        if len(self._sessions) < self._max_sessions:
            return
        # Une éphémère n'est sur aucun disque : l'évincer ici la perdrait en pleine conversation.
        oldest = sorted(
            (s for s in self._sessions.values() if not est_ephemere(s.session_id)),
            key=lambda s: s.updated_at,
        )
        to_remove = len(self._sessions) - self._max_sessions + 10
        for s in oldest[:to_remove]:
            self._sessions.pop(s.session_id, None)
