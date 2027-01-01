"""Une tâche confiée à Hermes Agent : modèle, périmètre, relais et tour
(méthodes de `RealTaskExecutor`, sorties de `task_executor.py` le 2026-12-28).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from .objectif_et_mesure import (
    FICHIER_PERIMETRE,
    SEUIL_RAPPEL_OBJECTIF,
    _deposer_objectif,
    _estimate_tokens,
    _mesure_du_tour,
    _rappel_objectif,
    _retirer_perimetre,
)
from .reglages_executeur import (
    PartieDeLExecuteur,
    _apres_des_tours_perdus,
    _harnais_obligatoire,
    _mission_annulee,
    _mission_arretee,
    _portee_session,
    _reglage_agentique,
    modele_impose,
)
from .resultat_de_tache import ModeleIncompatibleError, RuntimeUnavailableError, TourAnnuleError
from .tours_de_mission import tour_de

logger = logging.getLogger("hermes_os.execution.tache_par_l_agent")


class TacheParHermesAgent(PartieDeLExecuteur):
    """Se lit avec `RealTaskExecutor`, qui en hérite et porte l'état (`__init__`)."""

    def _cloud_joignable(self, modele: Optional[str] = None) -> bool:
        """Vérifie le fournisseur correspondant au modèle demandé.

        Un identifiant préfixé désigne son fournisseur exact. Sans modèle
        explicitement qualifié, le routage automatique conserve son contrôle
        historique OpenRouter : il ne prétend pas que Claude est un candidat
        du moteur de recommandation automatique.
        """
        if self._cloud_par_l_agent:
            from backend.ral import cloud_par_agent

            if modele and cloud_par_agent.est_cloud(modele):
                fournisseur = modele.partition(":")[0].strip().lower()
                return cloud_par_agent.ouverture(fournisseur)[0]
            return cloud_par_agent.ouverture("openrouter")[0]
        return self._cloud_chat is not None

    def _cloud_par_l_agent_pour(
        self, task: Any, workspace: Optional[tuple[str, str]],
    ) -> Callable[..., Any]:
        """Le `chat` d'une tâche cloud : l'accord, puis Hermes Agent.

        Toute exception rejoint le repli cloud→local d'`execute` : clé
        absente, modèle non gratuit, accord refusé ou expiré, harnais
        indisponible, pare-feu. « Refusée, on repasse en local » (décision
        de l'opérateur, 2026-09-29) est ce repli-là.
        """
        project_id, project_root = workspace if workspace is not None else ("", "")
        runtime_ctx = {
            "mission_id": getattr(task, "mission_id", "") or "",
            "task_id": getattr(task, "task_id", "") or "",
            "task_type": getattr(task, "task_type", "") or "",
            "project_id": project_id,
            "portee_session": _portee_session(task),
            "workspace": project_root or self._scratch_workspace(task),
            "skills": list(getattr(task, "assigned_skills", []) or []),
            "toolsets": list(self._hermes_toolsets),
        }

        async def _chat(*, messages: list[dict[str, Any]], model: str,
                        num_ctx: Optional[int] = None,
                        racines: Optional[list[str]] = None) -> Any:
            from backend.core.agent_registry import get_agent_registry
            from backend.ral import cloud_par_agent
            from backend.security.aegis_engine import Verdict
            from backend.security.annonce_accord import AegisQuiAttend

            nuage = cloud_par_agent.analyser(
                model if cloud_par_agent.est_cloud(model) else f"openrouter:{model}")
            action = cloud_par_agent.demande_d_accord(
                nuage, ou="mission", quoi=f"la tâche {runtime_ctx['task_id'] or '?'}",
                project_id=project_id or None, task_id=runtime_ctx["task_id"] or None)
            # Pas de flux où l'annoncer : la demande attend dans la file
            # d'approbations (Gouvernance, vue d'exécution), comme une
            # écriture suspendue de l'agent.
            porte = AegisQuiAttend(get_agent_registry().get("aegis"),
                                   lambda *_: None, threading.Event())
            accord = await asyncio.to_thread(porte.evaluate, action)
            if accord.verdict is not Verdict.ALLOW:
                raise RuntimeUnavailableError(f"cloud non accordé : {accord.reason}")
            reponse = await self._par_le_harnais(
                messages, model=nuage.pour_l_agent, runtime_ctx=runtime_ctx,
                task=task, cloud=nuage, racines=racines)
            if reponse is None:
                raise RuntimeUnavailableError(
                    "le harnais Hermes Agent n'a pas servi la tâche cloud")
            return reponse

        return _chat

    def _hermes_agent_chat_for(
        self, task: Any, workspace: Optional[tuple[str, str]],
    ) -> Callable[..., Any]:
        """A chat-shaped callable that runs the task through the installed
        Hermes Agent (NousResearch/hermes-agent) instead of a bare model call.

        The per-task context is captured in this closure rather than stashed
        on ``self``: the executor is shared and MissionExecutor can run tasks
        concurrently, so instance attributes would let one task read another
        task's workspace — the same reason _chat_with_tools_for is built this
        way.
        """
        project_id, project_root = workspace if workspace is not None else ("", "")
        runtime_ctx = {
            "mission_id": getattr(task, "mission_id", "") or "",
            "task_id": getattr(task, "task_id", "") or "",
            "task_type": getattr(task, "task_type", "") or "",
            "project_id": project_id,
            "portee_session": _portee_session(task),
            "workspace": project_root or self._scratch_workspace(task),
            "skills": list(getattr(task, "assigned_skills", []) or []),
            # Without this Hermes Agent starts with "0 tools · 0 skills" and
            # can only *describe* the work — verified live: the same task that
            # merely printed "Creating the file..." with no toolset actually
            # wrote the file once "coding" was passed. The adapter only sends
            # --toolsets when Hermes OS supplies one, so supplying none meant
            # a toolless agent. Hermes still decides which of these tools to
            # use, and when; Hermes OS only says which are available.
            "toolsets": list(self._hermes_toolsets),
        }

        async def _chat(*, messages: list[dict[str, Any]], model: str,
                        num_ctx: Optional[int] = None) -> Any:
            from backend.ral.adapters.hermes_agent_cli import (
                HermesAgentCliConfig,
                HermesAgentCliRuntime,
            )

            # Même garde que `execute` : toute entrée dans l'agent — reprise,
            # changement de modèle compris — passe par elle. Idempotente sur
            # un choix déjà compatible.
            model, num_ctx, _ = self._modele_pour_l_agent(
                model, str(runtime_ctx.get("task_type") or ""), num_ctx,
                _estimate_tokens("".join(str(m.get("content", "")) for m in messages)))
            point_d_acces = await self._servir_pour_l_agent(model, num_ctx)
            harnais = await self._par_le_harnais(
                messages, model=model, runtime_ctx=runtime_ctx, task=task)
            if harnais is not None:
                return harnais
            if _mission_annulee(task):
                # Le 2026-12-30, l'agent d'une mission annulée, tué à la main, était relancé ici par le mode jetable.
                raise TourAnnuleError("mission annulée : rien à reprendre")
            if _harnais_obligatoire(runtime_ctx["portee_session"]):
                # Le mode jetable ne porte ni crochet ni liste d'outils refusés. Mesuré le 2026-11-04 : une session
                # Jarvis coupée par l'annulation repartait là, en `--query`, sans sa politique de lecture seule.
                if _mission_arretee(task):
                    # m5 du 2026-11-07 : la revue coupée à son délai était reprise par l'exécuteur de mission, sur la mission
                    # en pause ; ce tour fantôme a gardé l'unique place 20 min, et le second essai l'a attendue jusqu'à expirer.
                    raise TourAnnuleError("session de rôle perdue sur une mission arrêtée : rien à reprendre")
                raise RuntimeUnavailableError("session de rôle perdue : pas de repli sans sa politique")
            runtime = HermesAgentCliRuntime(
                HermesAgentCliConfig(model=model, timeout_seconds=self._agentic_timeout_s)
            )
            await runtime.start()
            cap = runtime.get("chat")
            if cap is None:
                raise RuntimeUnavailableError("Hermes Agent chat capability unavailable")
            return await cap.chat(messages, runtime_ctx={
                **runtime_ctx,
                **point_d_acces,
                "model": model,
                "policy": {"runtime": "hermes-agent", "num_ctx": num_ctx},
            })

        return _chat

    async def _servir_pour_l_agent(
        self, model: str, num_ctx: Optional[int],
    ) -> dict[str, str]:
        """Le point d'accès où Hermes Agent trouvera `model`, déjà servi.

        Hermes OS fournit les modèles, l'agent les appelle : sans ceci, rien
        ne démarrait llama-server sur le profil de la tâche avant que
        l'agent n'y frappe, et le mode jetable visait Ollama
        (`127.0.0.1:11434/v1`), absent d'Omarchy. Un tag servi par Ollama
        garde le défaut de l'adaptateur : `{}`.
        """
        from backend.connectors.llamacpp_client import LlamaCppClient

        if self._backend_id_for(model) != "llamacpp":
            return {}
        client = LlamaCppClient(timeout=self._timeout_s)
        try:
            base_url = await client.servir(model, num_ctx)
        finally:
            await client.aclose()
        return {"provider": "custom", "base_url": base_url}

    def _poser_perimetre(self, workspace: str, task: Any) -> bool:
        """Écrit `.hermes/perimetre.txt` pour le tour de cette tâche (lu par
        `config/hooks/garde_workspace.py`). Rend True s'il a été posé."""
        if self._perimetre_pour is None or task is None:
            return False
        try:
            autres = self._perimetre_pour(task) or {}
        except Exception:  # noqa: BLE001 - un périmètre ne fait jamais échouer
            logger.debug("périmètre de la tâche indisponible", exc_info=True)
            return False
        if not autres:
            return False
        try:
            fichier = Path(workspace) / FICHIER_PERIMETRE
            fichier.parent.mkdir(parents=True, exist_ok=True)
            fichier.write_text(
                "# Fichiers d'autres tâches de la mission (chemin\ttâche). Le garde\n"
                "# refuse de les réécrire en entier pendant ce tour ; patch reste permis.\n"
                + "".join(f"{chemin}\t{titre}\n" for chemin, titre in sorted(autres.items())),
                encoding="utf-8")
            return True
        except OSError:
            logger.debug("périmètre non écrit dans %s", workspace, exc_info=True)
            return False

    async def _par_le_harnais(
        self, messages: list[dict[str, Any]], *, model: str,
        runtime_ctx: dict[str, Any], task: Any = None,
        cloud: Any = None, racines: Optional[list[str]] = None,
    ) -> Any:
        """Le tour dans la session vivante de la mission, ou ``None``.

        ``None`` signifie « pas par ici » et l'appelant retombe sur le mode
        jetable. Chaque refus est journalisé avec sa raison : un repli
        silencieux vers un agent amnésique est indiscernable d'un succès, et
        c'est exactement ce qui a laissé des missions contourner l'agent
        sans que rien ne l'indique (HERMES_AGENT_BYPASS_DETECTED).

        Ce que le harnais apporte ici et que le mode jetable ne peut pas
        offrir : la tâche N+1 hérite du contexte de la tâche N, donc de ce
        que l'agent a déjà lu, écrit et compris du workspace.
        """
        from backend.ral.adapters.hermes_agent_cli import (
            _format_context,
            _messages_to_prompt,
        )
        from backend.ral.adapters.prerequis_harnais import verifier
        from backend.ral.adapters.sessions_de_mission import (
            cle_de_session,
            registre,
        )
        from backend.ral.capabilities import ChatResponse

        # La continuité porte sur le **projet** quand il y en a un, pas sur
        # la mission : un cahier lance ses sections comme autant de missions
        # successives sur un même dossier, et une session par section les
        # rendrait de nouveau étrangères les unes aux autres.
        cle = cle_de_session(runtime_ctx)
        workspace = str(runtime_ctx.get("workspace") or "")
        if not self._harnais_actif or not cle or not workspace:
            return None
        if cloud is not None:
            # §9.4 : une session à part, sur le seul fournisseur — la
            # session locale de la mission ne bascule jamais (voir
            # `cloud_par_agent`).
            from backend.ral import cloud_par_agent

            cle = cloud_par_agent.cle_de_session(cle)

        etat = verifier()
        if not etat.pret:
            # `warning` et non `info` : le mode normal est le harnais. Un
            # prérequis manquant — presque toujours le backend éteint, dont
            # l'agent tire ses outils par MCP — dégrade toute la mission vers
            # un agent amnésique. Un plafond atteint, lui, reste nominal.
            logger.warning("harnais écarté : %s", etat.explication())
            return None

        sessions = registre()
        ok, raison = await sessions.disponible_pour(cle)
        if not ok:
            logger.info("harnais écarté pour %s : %s", cle, raison)
            return None

        if cloud is None:
            model = _apres_des_tours_perdus(model, cle, sessions)

        if sessions.doit_repartir_a_neuf(cle):
            # Avant le tour, cette fois : c'est la session qu'on veut neuve
            # pour l'essai qui vient, pas après lui.
            await sessions.repartir_a_neuf(cle)

        from backend.runtime import relais_agent

        texte = _messages_to_prompt(messages)
        brief = ""
        if self._mission_brief_for is not None and task is not None:
            try:
                brief = (self._mission_brief_for(task) or "").strip()
            except Exception:  # noqa: BLE001 - sans brief, le texte part tel quel
                brief = ""
        empreinte = (hashlib.sha1(brief.encode("utf-8")).hexdigest()[:16]
                     if len(brief) >= SEUIL_RAPPEL_OBJECTIF else "")
        rappel = bool(empreinte) and sessions.objectif_transmis(cle, empreinte)
        if rappel and brief in texte:
            texte = texte.replace(brief, _rappel_objectif(brief))
        elif empreinte:
            _deposer_objectif(workspace, brief)

        amorce = _format_context({**runtime_ctx, "model": model})
        if cloud is not None:
            # Le pare-feu sur ce que Hermes OS transmet ; un refus lève, et
            # le repli local d'`execute` prend la tâche.
            from backend.ral import cloud_par_agent

            racines_t = tuple(racines or ()) or ((workspace,) if workspace else ())
            texte, refus = cloud_par_agent.filtrer(texte, racines=racines_t)
            amorce, refus_amorce = cloud_par_agent.filtrer(amorce, racines=racines_t)
            if refus or refus_amorce:
                raise RuntimeUnavailableError(
                    f"pare-feu de données : {refus or refus_amorce}")

        perimetre = self._poser_perimetre(workspace, task)
        avant = relais_agent.consommation(cle)
        debut_du_tour = time.monotonic()
        from backend.runtime.context_engineering import estimate_tokens

        estime_prompt = estimate_tokens(texte) + estimate_tokens(amorce)
        estime_relais = getattr(self, "_estimation_relais", {}).pop(
            str(getattr(task, "task_id", "")), 0)
        try:
            with tour_de(str(getattr(task, "mission_id", "") or ""), cle):
                if _mission_annulee(task):
                    raise TourAnnuleError(f"mission annulée avant le tour sur {cle}")
                tour = await sessions.tour(
                    cle, workspace, texte,
                    amorce=amorce,
                    modele=model, delai=self._agentic_timeout_s,
                    reglage=(_reglage_agentique(model) if cloud is None else None),
                    **({"exiger_modele": True} if cloud is not None else {}))
        except TourAnnuleError:
            raise
        except Exception as erreur:  # noqa: BLE001 - le repli reste ouvert
            logger.warning("harnais en échec sur %s : %s", cle, erreur)
            await sessions.fermer(cle)
            return None
        finally:
            if perimetre:
                _retirer_perimetre(workspace)

        if empreinte and not rappel:
            # Reçu par la session, abouti ou non : le tour suivant peut s'en
            # tenir au rappel.
            sessions.noter_objectif(cle, empreinte)
        perdus = sessions.noter(cle, tour.abouti)


        if not tour.abouti and tour.stop == "cancelled":
            raise TourAnnuleError(f"tour annulé sur {cle}")
        if not tour.abouti:
            # Un tour qui n'aboutit pas n'est pas une réponse. Le rendre
            # quand même ferait passer une session bloquée pour un modèle
            # laconique — « ni un échec sur parole », mais pas un succès sur
            # parole non plus.
            logger.warning("harnais : tour non abouti sur %s (stop=%r) "
                           "[%d d'affilée] %s",
                           cle, tour.stop, perdus,
                           tour.erreur or tour.echec_de_l_agent)
            return None

        return ChatResponse(
            content=tour.texte,
            metadata={
                "runtime": "hermes-agent-acp",
                "model": model,
                "mission_id": str(runtime_ctx.get("mission_id") or ""),
                # La clé dit sur quoi porte la continuité — un opérateur
                # qui voit `projet:...` sait que la session traverse les
                # missions, ce qu'un identifiant de mission cacherait.
                "session": cle,
                "tours_de_session": sessions.tours_de(cle),
                "stop_reason": tour.stop,
                "input_tokens": tour.jetons_entree,
                "output_tokens": tour.jetons_sortie,
                # Comptés par llama-server, appel par appel, au relais : la
                # seule mesure réelle d'un tour d'agent (`token_counts`
                # passe alors à « reported »). Absents si rien n'a été vu.
                **_mesure_du_tour(avant, relais_agent.consommation(cle)),
                # L'estimation à 4 caractères/jeton posée à côté du compte
                # du premier appel : voir `runs/jetons_estimes`. Absente si
                # llama-server n'a rien compté.
                **self._jetons_estimes(
                    estime_relais, estime_prompt,
                    relais_agent.appels_depuis(cle, debut_du_tour),
                    sessions.tours_de(cle)),
                # Le raisonnement est séparé à la source par l'agent ; les
                # confondre a déjà fait compter 316 mots là où le modèle en
                # avait écrit 7.
                "reasoning_chars": len(tour.pensee),
            },
        )

    def _noter_estimation_relais(self, task: Any, contexte: str) -> None:
        """Garder l'estimation du relais jusqu'au tour d'agent. Ne lève
        jamais : une mesure ne doit pas faire échouer un relais obligatoire."""
        try:
            from backend.runtime.context_engineering import estimate_tokens

            notes = self.__dict__.setdefault("_estimation_relais", {})
            if len(notes) > 256:  # tâches parties hors du harnais : jamais reprises
                notes.clear()
            notes[str(getattr(task, "task_id", ""))] = estimate_tokens(contexte)
        except Exception:  # noqa: BLE001
            logger.debug("estimation du relais non notée", exc_info=True)

    @staticmethod
    def _jetons_estimes(estime_relais: int, estime_prompt: int,
                        appels: list, tours_de_session: int) -> dict:
        from backend.runs import jetons_estimes

        try:
            e = jetons_estimes.echantillon(
                estime_relais=estime_relais, estime_prompt=estime_prompt,
                appels=appels, tours_de_session=tours_de_session)
        except Exception:  # noqa: BLE001 - une mesure ne fait jamais échouer un tour
            logger.debug("échantillon de jetons non établi", exc_info=True)
            return {}
        return {jetons_estimes.CLE: e} if e else {}

    def _modele_pour_l_agent(
        self, model: str, task_type: str, num_ctx: Optional[int],
        jetons_du_prompt: int = 0,
    ) -> tuple[str, Optional[int], dict[str, Any]]:
        """Le modèle que Hermes Agent recevra, et le contexte à lui servir.

        Smoke test 2026-10-07. La chaîne est : exigence de la tâche →
        candidats (le choix de `_agentic_model`, puis le repli) → premier
        compatible → contexte porté à l'exigence, borné par le catalogue.
        Aucun compatible : `ModeleIncompatibleError`, avant tout bail et
        toute inférence. Un modèle incompatible n'est **jamais** servi,
        repli compris — l'ancienne voie servait `lightonocr-2-1b` (8 192
        au plus) à un agent qui en exige 65 536, et la reprise
        recommençait à l'identique.
        """
        from backend.runtime.capacite_contexte import contexte_requis, evaluer

        requis = contexte_requis("hermes-agent", jetons_du_prompt)
        demande = (modele_impose(task_type) or model or "").strip()
        choix = self._agentic_model(model, task_type)
        candidats = list(dict.fromkeys(c for c in (choix, self._fallback_model) if c))
        verdicts = [evaluer(c, requis, num_ctx) for c in candidats]
        # Le modèle demandé (routé ou imposé) que T-29 a déjà remplacé pour
        # sa fenêtre : il n'est pas candidat, mais la raison de son
        # éviction doit rester lisible — sans elle, la bascule du smoke
        # test disait « engagé » sans dire que l'OCR imposé tenait 8 192.
        avant = ([evaluer(demande, requis, num_ctx)]
                 if demande and demande not in candidats else [])
        retenu = next((v for v in verdicts if v.compatible), None)
        if retenu is None:
            logger.warning("hermes-agent : aucun modèle ne sert %d jetons — %s",
                           requis, "; ".join(v.raison for v in avant + verdicts))
            raise ModeleIncompatibleError(requis, avant + verdicts)
        ecartes = [v for v in avant + verdicts if not v.compatible]
        if ecartes:
            logger.warning("hermes-agent : %s écarté (%s) — %s engagé",
                           ecartes[0].modele, ecartes[0].raison, retenu.modele)
        return retenu.modele, retenu.num_ctx, {
            "requis": requis,
            "disponible": retenu.disponible,
            "servi": retenu.num_ctx,
            "demande": num_ctx,
            "ecartes": [v.to_dict() for v in ecartes],
        }

    def _agentic_model(self, model: str, task_type: str = "") -> str:
        """Keep Hermes Agent off models that cannot drive its tool loop.

        HOS-085 shipped this as a hard-coded list of model names, which was
        a stopgap: it could not answer for a model nobody had thought to
        list. The question is now asked of the model's own capability
        profile (HOS-088) — Ollama's declared tool support, its parameter
        count, and a real measured run where one exists. Substitution is
        logged rather than silent: the router's pick is telemetry-backed
        reasoning, and overriding it is something an operator should see.

        Un modele impose par l'operateur (`HERMES_MISSION_MODEL`) prime
        sur le choix du routeur, mais **pas** sur la verification qui suit :
        un modele impose qui ne sait pas piloter la boucle d'outils est
        substitue comme un autre. Voir `modele_impose` pour la raison.

        ## T-29 : un repli ne defait une decision que s'il est mieux prouve

        La regle d'origine disait « substituer un repli **connu-bon** a tout
        modele non prouve ». Sa premisse etait fausse ici : mesure, le repli
        `lfm2.5-2.6b-125k` n'est pas mieux prouve que ce qu'il remplace —
        `measured_agentic_success` vaut `None` pour lui comme pour les cinq
        autres, et aucun n'est disqualifie. Aucun n'a jamais ete sonde.

        Consequence mesuree avant correction : sur cinq taches de types
        differents, le routeur choisissait trois modeles distincts sur leur
        note metier, et **0 decision sur 5** survivait. Le repli est de
        surcroit le plus faible du catalogue sur ces memes notes — 0,28 en
        code contre 1,00 pour `gpt-oss`.

        La regle devient donc : **on ne defait une decision que si le repli
        porte une preuve que le modele choisi n'a pas.**

            modele choisi   repli           decision
            prouve capable  n'importe quoi  conserve  (rien a corriger)
            prouve incapable prouve capable substitue (le cas legitime)
            prouve incapable non prouve     substitue (le choix est exclu)
            non prouve      prouve capable  substitue (la preuve l'emporte)
            non prouve      non prouve      **conserve** — c'etait G-12

        La derniere ligne est toute la correction. Echanger un inconnu
        contre un autre inconnu ne reduit aucun risque et jette le seul
        signal mesure du systeme.

        Rien ici n'affaiblit HOS-096 : un modele non sonde reste **non
        prouve**, et le demeure. Ce qui change est ce qu'on en fait quand
        l'autre option ne vaut pas mieux.
        """
        impose = modele_impose(task_type)
        if impose:
            logger.info("modele impose par l'operateur : %r "
                        "(le routeur proposait %r)", impose, model)
        name = (impose or model or "").strip()
        capable: Optional[bool] = None
        if name and self._agentic_capable_for is not None:
            try:
                capable = self._agentic_capable_for(name)
            except Exception:  # pragma: no cover - never fail a task over this
                logger.debug("agentic capability lookup failed for %r", name, exc_info=True)
        if capable:
            return name

        repli = self._fallback_model
        if name == repli:
            return name

        # T-29 : le repli doit porter une preuve que le choix n'a pas.
        preuve_du_repli: Optional[bool] = None
        if self._agentic_capable_for is not None:
            try:
                preuve_du_repli = self._agentic_capable_for(repli)
            except Exception:  # pragma: no cover - jamais faire echouer une tache
                logger.debug("verdict agentique indisponible pour le repli %r",
                             repli, exc_info=True)

        if capable is None and preuve_du_repli is not True:
            # Ni l'un ni l'autre n'est prouve : la substitution n'echangerait
            # qu'un inconnu contre un autre, en perdant la note metier qui a
            # fonde le choix. On conserve la decision, et on le dit.
            logger.info(
                "hermes-agent: %r conserve — ni lui ni le repli %r ne sont "
                "prouves (T-29) ; la decision du routeur reste appliquee",
                name, repli,
            )
            return name

        logger.info(
            "hermes-agent: substituting %r for %r — %s",
            repli, name or "<unset>",
            "the routed model is measured unable to drive an agent loop"
            if capable is False
            else "the fallback is the only one with a measured verdict",
        )
        return repli

    def _scratch_workspace(self, task: Any) -> str:
        """Where Hermes Agent runs a task that is bound to no Project.

        Never the process CWD: that is the Hermes OS source tree itself, and
        the adapter would otherwise hand Hermes Agent write access to the
        very codebase running it (HermesAgentCliConfig falls back to
        ``os.getcwd()`` when given no workspace). An empty per-mission
        scratch directory keeps an unbound mission harmless; a mission that
        needs real files is expected to bind a validated Project.
        """
        import tempfile
        from pathlib import Path

        mission_id = getattr(task, "mission_id", "") or "unbound"
        root = Path(tempfile.gettempdir()) / "hermes_os_scratch" / mission_id
        root.mkdir(parents=True, exist_ok=True)
        return str(root)
