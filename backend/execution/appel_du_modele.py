"""L'appel direct d'un modèle pour une tâche : choix, budget, messages, outils, lecture de la réponse
(méthodes de `RealTaskExecutor`, sorties de `task_executor.py` le 2026-12-28).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from .reglages_executeur import (
    MARGE_ANNULATION_S,
    PartieDeLExecuteur,
    _local_backend_unavailable_errors,
    _relais_obligatoire,
    _tours_d_outils_max,
)
from .resultat_de_tache import RelaisObligatoireManquant, RuntimeUnavailableError

logger = logging.getLogger("hermes_os.execution.appel_du_modele")


class AppelDuModele(PartieDeLExecuteur):
    """Se lit avec `RealTaskExecutor`, qui en hérite et porte l'état (`__init__`)."""

    # ── helpers ──────────────────────────────────────────────────────

    async def _default_chat(self, *, messages: list[dict[str, Any]], model: str,
                            num_ctx: Optional[int] = None,
                            reasoning_effort: Optional[str] = None,
                            reasoning_budget_tokens: Optional[int] = None) -> Any:
        """Real inference through the configured local backend (Ollama or
        llama.cpp — see build_inference_client).

        Built from ``get_settings()`` the same way ``get_agent_registry()`` does,
        so this executor talks to whatever endpoint the rest of Hermes talks to
        rather than a hardcoded URL.
        """
        from backend.connectors.inference_client import build_inference_client
        from backend.core.config import get_settings

        settings = get_settings()
        client = build_inference_client(settings, timeout=self._timeout_s, default_num_ctx=num_ctx)
        try:
            return await client.chat(
                messages, model=model, reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )
        except _local_backend_unavailable_errors() as exc:
            raise RuntimeUnavailableError(f"local inference backend unavailable: {exc}") from exc
        finally:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("closing local inference client failed", exc_info=True)

    def _resolve_workspace(self, task: Any) -> Optional[tuple[str, str]]:
        """(project_id, project_root) for this task's real filesystem
        tool-calling, or None — see workspace_project_for's own
        docstring. Never raises: a broken resolver must degrade to "no
        workspace, no tools" (prior behavior), not fail the task."""
        if self._workspace_project_for is None:
            return None
        try:
            return self._workspace_project_for(task)
        except Exception:
            # Sans workspace, la tâche tourne sans outils et sans pare-feu
            # de données : une bascule bien plus grave que le silence de
            # `debug` ne le laissait paraître (HOS-241).
            logger.warning("workspace_project_for a échoué — la tâche "
                           "s'exécute sans workspace, donc sans outils",
                           exc_info=True)
            return None

    def _attente_d_appel(self, runtime_id: str, boucle_d_outils: bool) -> float:
        """Combien de temps on attend vraiment l'appel — le budget, sauf
        pour Hermes Agent.

        Le tour ACP prolonge lui-même son délai tant que le modèle produit
        (`hermes_agent_acp.SILENCE_TOLERE_S`), jusqu'à
        `PLAFOND_PROLONGATION` fois le budget, puis annule le tour chez
        l'agent. Une seconde échéance réglée sur le budget seul coupait
        avant lui : run 6 du 2026-10-07, le 27B écrivait encore à 900 s,
        l'attente a été abandonnée deux secondes avant que la prolongation
        ne se déclenche, et la reprise a arrêté llama-server sous l'agent.
        La marge laisse au tour le temps d'annuler et de rendre la main.
        """
        budget = self._budget_d_appel(runtime_id, boucle_d_outils)
        if runtime_id != "hermes-agent":
            return budget
        from backend.ral.adapters.hermes_agent_acp import PLAFOND_PROLONGATION
        from backend.ral.adapters.sessions_de_mission import DELAI_COMPRESSION_S

        # La compression d'avant-tâche se joue dans le même appel, avant que
        # le tour ne démarre son propre chronomètre. Run 8 du 2026-10-07 :
        # cinq minutes de compression comptées contre le tour, et
        # `js/main.js` écrit à 19:01:08, le tour coupé cinq secondes plus
        # tard, la tâche relancée sur un autre modèle.
        return budget * PLAFOND_PROLONGATION + DELAI_COMPRESSION_S + MARGE_ANNULATION_S

    def _budget_d_appel(self, runtime_id: str, boucle_d_outils: bool) -> float:
        """Combien de temps on accorde à ce que `chat` va vraiment faire.

        Trois choses très différentes se cachent derrière le même appel, et
        les mesurer avec le même chronomètre était le défaut (HOS-121) :

        * **une complétion simple** — un aller-retour, `_timeout_s` suffit
          et doit rester serré : au-delà, c'est que le modèle est en peine ;
        * **la boucle d'outils** (`_chat_with_tools_for`) — jusqu'à
          `mission_max_tool_rounds` inférences enchaînées, chacune suivie
          d'une lecture ou d'une écriture sur le disque ;
        * **Hermes Agent** — un processus, un toolset, sa propre boucle.

        Les deux derniers partagent le même budget parce qu'ils font la
        même chose : plusieurs tours sur du matériel local. Le retenir de
        `_timeout_s` reviendrait à demander douze inférences en trois
        minutes.
        """
        if runtime_id == "hermes-agent":
            return self._agentic_timeout_s
        if boucle_d_outils:
            return self._agentic_timeout_s
        return self._timeout_s

    def _chat_with_tools_for(
        self, workspace: tuple[str, str],
    ) -> Callable[..., Any]:
        """A chat-shaped callable (messages, model, num_ctx) -> ChatResponse
        that runs the real, bounded workspace tool-calling loop instead of
        a single plain completion — see the module docstring for why this
        is built directly on the local-backend client's chat_events(tools=...) rather
        than BaseAgent.respond_events()."""
        project_id, project_root = workspace

        async def _chat(*, messages: list[dict[str, Any]], model: str,
                        num_ctx: Optional[int] = None,
                        reasoning_effort: Optional[str] = None,
                        reasoning_budget_tokens: Optional[int] = None) -> Any:
            return await self._run_tool_loop(
                messages, model, num_ctx, project_id, project_root,
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            )

        return _chat

    async def _run_tool_loop(
        self, messages: list[dict[str, Any]], model: str, num_ctx: Optional[int],
        project_id: str, project_root: str, *,
        reasoning_effort: Optional[str] = None,
        reasoning_budget_tokens: Optional[int] = None,
    ) -> Any:
        from backend.connectors.inference_client import build_inference_client
        from backend.core.config import get_settings
        from backend.ral.capabilities import ChatResponse
        from backend.tools.verification_chat_tools import (
            execute_verification_tool, verification_tool_schemas,
        )
        from backend.tools.workspace_chat_tools import execute_workspace_tool, workspace_tool_schemas

        from backend.connectors.inference_client import resolved_backend_for

        settings = get_settings()
        client = build_inference_client(settings, timeout=self._timeout_s, default_num_ctx=num_ctx)
        # Which engine *actually* serves `model`, not the configured
        # default — `LocalInferenceClient` routes per tag, so a deployment
        # defaulting to "llamacpp" still sends an uncatalogued tag to
        # Ollama, and this metadata must say so (same principle as
        # `served_by` a few hundred lines up: the runtime recorded is the
        # one that served the request, never the one merely configured).
        provider = resolved_backend_for(settings, model)
        # Les fichiers *et* les runners (HOS-116). Une tâche qui sait écrire
        # mais pas lancer les tests ne peut jamais rapporter mieux que « j'ai
        # écrit » — jamais « j'ai écrit et ça passe ». C'est précisément la
        # différence que `MissionVerification` cherche à établir, et que la
        # boucle de reprise (HOS-099/100) exploite : une vérification qui
        # échoue déclenche une seconde tentative, encore faut-il pouvoir
        # échouer sur autre chose que l'absence d'artefact.
        #
        # Les runners restent une liste blanche nommée
        # (config/verification.yaml) : la tâche choisit `npm_test` ou
        # `pytest`, elle ne compose aucune commande.
        tools = workspace_tool_schemas() + verification_tool_schemas()
        working_messages = list(messages)
        tool_calls_made = 0
        # G-11: what the model actually called, distinct from
        # AgentCoordinator's assigned_tools recommendation (a keyword match
        # against an unrelated MCP catalogue — see _build_messages's
        # docstring). This list is the real signal MissionExecutor now
        # reports as "tools used"; order-preserving de-dup, since a tool
        # called three times is still one tool that ran, not three.
        tools_invoked: dict[str, None] = {}
        try:
            for _round in range(_tours_d_outils_max()):
                content_parts: list[str] = []
                pending_calls: list[dict[str, Any]] = []
                async for chunk in client.chat_events(
                    model, working_messages, tools=tools,
                    reasoning_effort=reasoning_effort,
                    reasoning_budget_tokens=reasoning_budget_tokens,
                ):
                    if chunk.kind == "content":
                        content_parts.append(chunk.text)
                    elif chunk.kind == "tool_calls":
                        pending_calls.extend(chunk.tool_calls or [])

                if not pending_calls:
                    return ChatResponse(
                        content="".join(content_parts),
                        metadata={"model": model, "provider": provider,
                                  "tool_calls_made": tool_calls_made,
                                  "tools_invoked": list(tools_invoked)},
                    )

                working_messages.append({
                    "role": "assistant", "content": "", "tool_calls": pending_calls,
                })
                for call in pending_calls:
                    fn = call.get("function", {})
                    name = fn.get("name", "")
                    arguments = fn.get("arguments") or {}
                    executeur = (
                        execute_verification_tool if name.startswith("verification_")
                        else execute_workspace_tool
                    )
                    try:
                        result = await executeur(
                            name, arguments, project_id=project_id, project_root=project_root,
                        )
                    except Exception as exc:
                        result = f"Tool {name!r} failed: {type(exc).__name__}: {exc}"
                    tool_calls_made += 1
                    if name:
                        tools_invoked[name] = None
                    working_messages.append({
                        "role": "tool", "content": str(result), "tool_name": name,
                    })

            # Ran out of rounds without a final answer — same forced,
            # tool-free final call as agents/base_agent.py's own loop, so
            # a model stuck re-requesting tools still returns something
            # rather than an empty completion.
            final_parts: list[str] = []
            async for chunk in client.chat_events(
                model,
                working_messages + [{
                    "role": "user",
                    "content": (
                        "Réponds maintenant avec les informations déjà trouvées "
                        "ci-dessus, du mieux que tu peux — aucun nouvel outil "
                        "n'est disponible."
                    ),
                }],
                reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
            ):
                if chunk.kind == "content":
                    final_parts.append(chunk.text)
            return ChatResponse(
                content="".join(final_parts),
                metadata={"model": model, "provider": provider,
                          "tool_calls_made": tool_calls_made,
                          "tools_invoked": list(tools_invoked)},
            )
        except _local_backend_unavailable_errors() as exc:
            raise RuntimeUnavailableError(f"local inference backend unavailable: {exc}") from exc
        finally:
            try:
                await client.aclose()
            except Exception:  # pragma: no cover - best-effort cleanup
                logger.debug("closing local inference client failed", exc_info=True)

    def _resolve_runtime(self, task: Any) -> Optional[str]:
        if self._runtime_for is not None:
            try:
                return self._runtime_for(task)
            except Exception:
                # `debug` n'apparaît nulle part au niveau par défaut : un
                # rappel qui échoue faisait retomber la tâche en local sans
                # laisser la moindre trace (HOS-241).
                logger.warning("runtime_for a échoué — le runtime demandé "
                               "est perdu, la tâche retombe sur le défaut",
                               exc_info=True)
        return None

    def _repli_local_permis(self, task: Any) -> bool:
        """Le repli cloud → local est-il permis pour cette tâche ? Oui sans
        politique injectée — le comportement d'avant le routage hybride."""
        if self._repli_local_for is None:
            return True
        try:
            return bool(self._repli_local_for(task))
        except Exception:  # noqa: BLE001 — une politique illisible ne bloque pas
            logger.warning("politique de repli illisible : repli permis", exc_info=True)
            return True

    def _resolve_local_fallback(self, task: Any) -> Optional[str]:
        if self._local_fallback_for is not None:
            try:
                return self._local_fallback_for(task)
            except Exception:
                logger.warning("local_fallback_for a échoué", exc_info=True)
        return None

    def _resolve_model(self, task: Any, assignment: Any) -> str:
        # HOS-069: on a genuine retry (task.retries > 0 — MissionExecutor
        # already re-invokes this whole method for a RETRY outcome or a
        # RuntimeUnavailableError), prefer a real alternative over asking
        # the same primary-model call to fail the same way again. Reuses
        # local_fallback_for rather than adding a second recommendation
        # path — the same real, local-only (allow_cloud=False) ranking
        # already wired for HOS-066C's cloud-to-local fallback, just
        # consulted first instead of only after a cloud failure.
        if getattr(task, "retries", 0) > 0 and self._local_fallback_for is not None:
            try:
                fallback = self._local_fallback_for(task)
                if fallback:
                    return str(fallback)
            except Exception:
                logger.warning("local_fallback_for a échoué sur la reprise — "
                               "la tentative %d repart sur le même modèle "
                               "que celle qui vient d'échouer",
                               getattr(task, "retries", 0), exc_info=True)
        if self._model_for is not None:
            try:
                chosen = self._model_for(task)
                if chosen:
                    return str(chosen)
            except Exception:
                logger.warning("model_for a échoué — la tâche tourne sur le "
                               "modèle par défaut %s et non sur celui qui "
                               "avait été choisi", self._default_model,
                               exc_info=True)
        return self._default_model

    def _resolve_num_ctx(self, task: Any) -> Optional[int]:
        if self._num_ctx_for is not None:
            try:
                return self._num_ctx_for(task)
            except Exception:
                # `num_ctx` est le piège le plus coûteux de ce dépôt : en
                # dessous de ~64k servis, les schémas d'outils sont tronqués
                # et l'agent répond qu'il n'a pas d'outils — ce qui est
                # alors littéralement vrai. Le perdre en silence, c'est
                # reproduire le défaut que `context_guard` existe pour
                # détecter, une couche plus bas.
                logger.warning("num_ctx_for a échoué — la tâche tourne sur "
                               "le contexte par défaut du modèle",
                               exc_info=True)
        return None

    def _build_messages(
        self,
        task: Any, assignment: Any, workspace: Optional[tuple[str, str]] = None,
        *,
        hermes_agent: bool = False,
        cloud: bool = False,
    ) -> list[dict[str, Any]]:
        """Build the one chat completion this execution actually is.

        ``assigned_tools``/``tool_ids`` (AgentCoordinator's keyword-matched
        recommendation, an unrelated concept to the real workspace tools
        below) remains a text hint only, per the HOS-069 finding — nothing
        parses it or invokes anything from it. ``workspace``, when given
        (this task's Mission is bound to a real, validated Project — see
        _resolve_workspace), is different: real tools genuinely exist, and
        the paragraph below says so.

        ``hermes_agent`` selects *which* toolset the prompt may name. Hermes
        Agent arrives with its own ("coding") and is launched with the
        workspace as its cwd, so naming Hermes OS's ``workspace_*`` tools
        would describe an API it does not have — a prompt that lies about
        the tools available is worse than one that stays quiet. Only the
        local-Ollama path, whose tools this executor attaches itself via
        _chat_with_tools_for(), gets the explicit ``workspace_*`` listing.
        """
        title = getattr(task, "title", "") or getattr(task, "task_id", "task")
        agent = getattr(assignment, "agent_id", "") or getattr(task, "assigned_agent", "")
        skills = list(getattr(assignment, "skill_ids", None)
                      or getattr(task, "assigned_skills", []) or [])
        tools = list(getattr(assignment, "tool_ids", None)
                     or getattr(task, "assigned_tools", []) or [])

        system = (
            "You are a Hermes OS execution agent"
            + (f" acting as '{agent}'" if agent else "")
            + ". Carry out the task and return only the requested artifact — no "
              "preamble, no commentary."
        )
        if skills:
            system += f" Relevant skills: {', '.join(skills)}."
        # Pas pour Hermes Agent : ces noms sont ceux de Hermes OS, il a les siens (m9 du 2026-11-07 : `tool_describe` sur `ohmypi.*`).
        if tools and not hermes_agent:
            system += f" Available tools: {', '.join(tools)}."
        if workspace is not None:
            _project_id, project_root = workspace
            if hermes_agent:
                # Hermes Agent brings its own tools (the "coding" toolset) and
                # is launched with this directory as its cwd. Naming Hermes
                # OS's workspace_* tools here would advertise tools it does
                # not have — the prompt must describe the ground, not invent
                # an API for the brain that already owns one.
                from backend.ral.adapters.lanceur_agent import fichiers_dans_le_conteneur

                if fichiers_dans_le_conteneur():
                    # Smoke test 2026-10-07: told the host path, the agent
                    # wrote it from inside its sandbox, got "completed", and
                    # nothing reached the disk. Its file tools see the
                    # project only at the mount point.
                    from config.hooks.terminal_isole import MONTAGE

                    system += (
                        f" Your tools (terminal and file tools alike) run in a "
                        f"sandbox where the project is mounted at {MONTAGE} — "
                        f"your working directory. Use relative paths or paths "
                        f"under {MONTAGE}/; the host path {project_root!r} does "
                        f"not exist there. Inspect before you write: do not "
                        f"guess paths."
                    )
                else:
                    system += (
                        f" Your working directory is {project_root!r} and you have "
                        f"real filesystem access to it. Inspect before you write: "
                        f"do not guess paths."
                    )
            else:
                system += (
                    f" You have real filesystem access to the workspace at "
                    f"{project_root!r} via workspace_list/workspace_exists/"
                    f"workspace_read/workspace_write — paths are relative to "
                    f"that root. Use workspace_list before reading a file whose "
                    f"exact path you don't already know; do not guess paths."
                )

        # The node title alone is usually too thin to act on (see
        # _mission_brief_for): "Create test file" names no file and no
        # content. The Mission's objective is the only place the real
        # requirement survives decomposition.
        brief = ""
        if self._mission_brief_for is not None:
            try:
                brief = (self._mission_brief_for(task) or "").strip()
            except Exception:  # pragma: no cover - a brief is never worth failing over
                logger.debug("mission brief lookup failed", exc_info=True)
        user = (f"Mission objective: {brief}\n\nYour task in that mission: {title}"
                if brief else f"Task: {title}")

        # La description du nœud est ce qui dit **quoi faire** quand le titre
        # n'est qu'une étiquette : pour un rôle de la Software Factory c'est
        # la consigne, la demande et le contexte entier. Elle manquait au
        # prompt (incident 2026-10-21 : SPEC_WRITER, privé de sa consigne et
        # de la demande, a posé une question puis écrit du code au lieu d'une
        # spécification). Omise quand elle ne dit rien de plus que le titre
        # ou l'objectif.
        details = (getattr(task, "description", "") or "").strip()
        if details and details not in (title, brief):
            user += f"\n\nTask details:\n{details}"

        # HOS-123 : ce que les missions **précédentes** ont fait ici. Placé
        # juste après l'objectif parce que c'est du même ordre — l'état du
        # projet — et avant le détail de la tâche, qui doit rester la
        # dernière chose lue.
        journal_projet = ""
        if self._journal_pour is not None:
            try:
                journal_projet = (self._journal_pour(task) or "").strip()
            except Exception:  # pragma: no cover - une mémoire ne fait jamais échouer
                logger.debug("journal de projet indisponible", exc_info=True)
        if journal_projet:
            user += "\n\n" + journal_projet

        # Knowledge (2026-10-16) : ce que la mémoire durable et les notes
        # Obsidian savent de ce sujet, borné et marqué non fiable
        # (`knowledge/compilateur.py`). Après le journal — des mesures —,
        # parce qu'un souvenir pèse moins qu'un fait mesuré.
        connaissances = ""
        if getattr(self, "_connaissances_pour", None) is not None:
            try:
                connaissances = (self._connaissances_pour(
                    task, destination="cloud" if cloud else "local") or "").strip()
            except Exception:  # pragma: no cover - une mémoire ne fait jamais échouer
                logger.debug("connaissances indisponibles", exc_info=True)
        if connaissances:
            user += "\n\n" + connaissances

        # HOS-105: what the tasks this one depends on actually produced.
        # Before this, every task started from zero — result_summary was
        # written on each node and read by nobody — so a decomposed mission
        # behaved like a set of unrelated one-shot prompts. Carried as plain
        # text on purpose: it has to survive the model being swapped between
        # two tasks, which anything held as KV cache or a provider session
        # would not.
        upstream = ""
        if self._upstream_results_for is not None:
            try:
                upstream = (self._upstream_results_for(task) or "").strip()
            except Exception:  # pragma: no cover - context is never worth failing over
                logger.debug("upstream results lookup failed", exc_info=True)
        if upstream:
            user += (
                "\n\nAlready done by the tasks yours depends on:\n" + upstream
                + "\n\nBuild on that work — do not redo it. Anything it left "
                  "on disk is there; check before assuming."
            )

        # HOS-122 : le manifeste. `upstream` ne remonte que les dépendances
        # **directes** ; deux tâches sœurs restent aveugles l'une à
        # l'autre. C'est ainsi que l'essai Projets360 a produit deux
        # fichiers de tests de même nom de base, dont l'un écrit contre une
        # API imaginée. Le manifeste est la photo complète : qui écrit
        # quoi, dans toute la mission.
        livrables = ""
        if self._livrables_pour is not None:
            try:
                livrables = (self._livrables_pour(task) or "").strip()
            except Exception:  # pragma: no cover - un manifeste ne fait jamais échouer
                logger.debug("manifeste des livrables indisponible", exc_info=True)
        if livrables:
            user += "\n\n" + livrables

        # HOS-229 : le relais. Il porte ce que les quatre closures
        # ci-dessus ne portent pas — le **contrat** et les **preuves** —
        # et il choisit ce que la phase reçoit. Ajouté à côté d'elles et
        # non à leur place : elles marchent, et les remplacer serait une
        # réécriture sans bénéfice mesuré.
        # Deux politiques, choisies par la mission et non par une exception
        # générique (2026-10-16) : un relais **facultatif** (le cas courant,
        # aucun contrat écrit) ne fait jamais échouer — comportement d'avant ;
        # un relais **obligatoire** (`metadata["relais_obligatoire"]`) qui
        # manque ou ne tient pas dans son budget fait échouer la tâche avec
        # une erreur nommée, au lieu de partir sans le contrat qu'elle exige.
        obligatoire = _relais_obligatoire(task)
        if self._relais_pour is not None or obligatoire:
            try:
                relais = self._relais_pour(task) if self._relais_pour is not None else None
                if relais is None and obligatoire:
                    raise RelaisObligatoireManquant(
                        f"tâche {getattr(task, 'task_id', '?')} : relais de contexte "
                        "obligatoire absent (aucun contrat de run)")
                if relais is not None:
                    from backend.mission.relais import Phase

                    contexte = relais.pour(Phase.EXECUTION)
                    if contexte:
                        user += "\n\n" + contexte
                        self._noter_estimation_relais(task, contexte)
            except RelaisObligatoireManquant:
                raise
            except Exception as exc:
                if obligatoire:
                    raise RelaisObligatoireManquant(
                        f"relais de contexte obligatoire non préparé : {exc}") from exc
                logger.debug("relais de contexte indisponible", exc_info=True)

        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def _read_response(response: Any) -> tuple[str, dict[str, Any]]:
        """Pull content and telemetry out of whatever the runtime returned."""
        if isinstance(response, str):
            return response, {}
        content = (getattr(response, "content", None)
                   or (response.get("content") if isinstance(response, dict) else None)
                   or "")
        meta = (getattr(response, "metadata", None)
                or (response.get("metadata") if isinstance(response, dict) else None)
                or {})
        return str(content), dict(meta) if isinstance(meta, dict) else {}
