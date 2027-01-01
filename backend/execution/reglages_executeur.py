"""Les plafonds, délais et choix de modèle de l'exécuteur, sans état (sortis de `task_executor.py` le 2026-12-28)."""
from __future__ import annotations

import logging
import os
from typing import Any, Callable, Optional

from backend.ral.adapters.sessions_de_mission import PLAFOND_TOURS_PERDUS

logger = logging.getLogger("hermes_os.execution.reglages_executeur")


#: Repli quand la configuration n'est pas lisible. Le vrai plafond vient de
#: `settings.mission_max_tool_rounds` (HOS-118).
#:
#: Ce module reprenait le 3 de `agents/base_agent.py`, en dur. Le garde-fou
#: est le même — un modèle qui redemande des outils sans jamais répondre ne
#: doit pas bloquer une tâche — mais l'échelle ne l'est pas : un tour de
#: conversation tient en trois échanges, une tâche qui écrit du code et le
#: vérifie n'y tient pas. Confondre les deux plafonnait le travail réel à la
#: patience d'un chat.
_MAX_TOOL_ROUNDS = 3


#: Combien une tâche attend que llama-server, tenu par un autre bail
#: vivant, lui revienne — avant de rendre la main à la reprise. Calé sur le
#: plus long tenant légitime : un passage de routine (`ticker_routines.
#: DELAI_PASSAGE_S`, 1200 s). Le briefing peut tenir 4500 s
#: (`DELAI_BRIEFING_S`, 2026-10-16) : une tâche qui tombe dessus, à 6 h,
#: rend la main au bout de 1200 s et repasse à la reprise, plutôt que
#: d'attendre trois quarts d'heure.
ATTENTE_OCCUPATION_S = 1200.0


def _tours_d_outils_max() -> int:
    """Le plafond de tours pour un nœud de mission.

    Lu à chaque boucle plutôt que figé à l'import : le réglage doit pouvoir
    changer sans redémarrer, comme le niveau d'autonomie (HOS-115).
    """
    try:
        from backend.core.config import get_settings

        return max(1, int(get_settings().mission_max_tool_rounds))
    except Exception:  # pragma: no cover - configuration illisible
        return _MAX_TOOL_ROUNDS


#: Toolsets Hermes OS makes available to Hermes Agent for mission work.
#: "coding" is Hermes Agent's own bundle (files, terminal, search, todo,
#: delegate, vision, browser — 32 tools as of v0.19.0). Hermes OS names what
#: is *available*; Hermes alone decides what to actually call. Passing
#: nothing is not a neutral default — it starts the agent with zero tools.
_HERMES_AGENT_TOOLSETS: tuple[str, ...] = ("coding",)


#: Used when the routed model cannot drive an agent loop. A single named
#: model rather than a capability query: this is the last resort *after*
#: capability resolution has already failed.
#:
#: Chosen from measured probe data (HOS-095/096), three trials each on real
#: agentic work:
#:
#:     lfm2.5-2.6b-128k   2.7B   3/3   ~25s warm    1.67 GB
#:     qwen3.5:9b-128k    9.7B   3/3   ~47s        10.18 GB
#:     devstral          23.6B   1/3   ~300s       spills 10.75 GB to CPU
#:     gemma4:12b-64k    11.9B   0/3   timeout      8.49 GB
#:
#: The smallest model wins on every axis: twice as fast as the 9B, six times
#: less VRAM, same perfect rate. It leaves ~14 GB free on a 16 GB card,
#: which is what makes an embedding model and an agent coexist without
#: eviction. LFM2.5 was post-trained with agentic reinforcement learning;
#: the models it beats are general ones asked to act like agents.
#:
#: This constant has moved three times, each time because a measurement
#: refuted the previous choice. It is a starting point for an unprobed
#: deployment, not a verdict — agentic_probe.py is what settles it.
#: Le tag portait `-128k` jusqu'a HOS-138. Ce tag n'existe plus cote Ollama
#: depuis la refonte du catalogue (HOS-104 a HOS-109) : le modele s'appelait
#: `-125k`. Le defaut etait **latent** — le mode jetable ne transmettait pas
#: le modele a l'agent, qui retombait sur celui de sa propre configuration.
#: Des que le harnais a commence a appliquer reellement le modele choisi,
#: chaque tour a rendu `HTTP 404: model 'lfm2.5-2.6b-128k' not found`.
#: `lfm2.5-2.6b-125k` a ete a son tour remplace le 2026-09-17 : le tag
#: n'etait plus installe sur cette machine (voir
#: docs/MODELES.md) et le role `swift` qu'il servait pointe
#: desormais sur `lfm2.5-8b-a1b-128k`, mesure 0 % de deport CPU a 128000
#: (son plafond architectural), 166-167 tok/s, agentique 2/3.
#: 2026-11-13 : LFM2.5-24B archivé (tri du SSD, décision de l'opérateur) ; le repli suit `swift`.
#: 2026-11-27 : gpt-oss-20b supprimé (décision de l'opérateur) ; `swift` et le repli passent à Bonzai 2.5.
_HERMES_AGENT_FALLBACK_MODEL = "bonsai2.5-27b-mtp-196k"


#: An agent loop is not a completion. The default 180s here was sized for
#: one model call; a Hermes Agent task spawns a process, loads a toolset,
#: and may run up to _MAX_TOOL_ROUNDS of inference-plus-tool-execution on
#: local hardware. Measured: a trivial single-file task already takes
#: 37-57s, so a real multi-step task routinely exceeded 180s and every
#: task in a mission failed with "runtime 'hermes-agent' timed out" —
#: producing a mission that ran for 12 minutes and completed 0/5 tasks.
_HERMES_AGENT_TIMEOUT_S = 900.0


#: Au-delà du plafond de prolongation du tour ACP : le temps qu'il annule
#: lui-même le tour chez l'agent et rende une erreur. Voir `_attente_d_appel`.
MARGE_ANNULATION_S = 60.0


def _reglage_agentique(model: str) -> Optional[dict]:
    """Le réglage de raisonnement d'une tâche de mission servie par l'agent.

    Le chat le pose depuis toujours sur le relais ; les missions ne le
    posaient pas, et la requête partait avec le seul `reasoning_effort` de
    la configuration de l'agent, sans budget. Run 7 du 2026-10-07 : le 27B
    a pensé 14 000 caractères dans un seul appel de la tâche d'analyse,
    contrastes WCAG calculés à la main ; au run 6, un appel a produit
    14 000 jetons et atteint le bout de la fenêtre de 64k. Le rôle
    `code_agentic` porte déjà ce qu'il faut à ce modèle pour ce travail
    (medium/1800, au-dessus de toute réflexion convergente mesurée) ;
    sinon, le premier rôle qui nomme le modèle.

    Et à défaut, celui de `code_agentic` : un tour de mission est un tour
    agentique, quel que soit le modèle qui le sert. Run Pong du 2026-10-07 :
    Ornith 9B (rôle `standard`, sans budget) a passé 656 s sur un appel de
    17 719 jetons pour écrire un fichier de 5 859 octets — environ 16 000
    jetons de réflexion.
    """
    from backend.core.config import load_models_config, reasoning_config_for_model
    from backend.runtime.reglages_modele import AGENT, reflexion_de_tag

    # Depuis le 2026-12-28, le modèle d'abord : le repli ci-dessous donnait à Mistral, Inkling ou Qwen4 les 1 800 jetons mesurés
    # sur un 27B supprimé depuis.
    effort, budget = reflexion_de_tag(model, AGENT)
    if effort is not None or budget is not None:
        return {"reasoning_effort": effort, "reasoning_budget_tokens": budget}
    config = load_models_config()
    role = (config.get("roles") or {}).get("code_agentic") or {}
    if role.get("model") == model and role.get("reasoning_budget_tokens") is not None:
        effort, budget = role.get("reasoning_effort"), role.get("reasoning_budget_tokens")
    else:
        effort, budget = reasoning_config_for_model(model, config)
    if effort is None and budget is None:
        # La borne seulement : « xhigh » n'existe pas pour tous les gabarits, et un niveau inconnu vaut un HTTP 500.
        budget = role.get("reasoning_budget_tokens")
    if effort is None and budget is None:
        return None
    return {"reasoning_effort": effort, "reasoning_budget_tokens": budget}


#: Le meme defaut, une seconde fois, avec un modele dix fois plus lent.
#:
#: Mesure du 2026-08-22 : une campagne confiant le code a Qwen3.8-27B
#: (8,7 tok/s) contre gpt-oss-20b (92,7) a rendu 18 taches « executees » en
#: 2 secondes cumulees — un chiffre absurde, et c'est ce qui a mis sur la
#: piste. Le journal de l'agent disait la verite :
#:
#:     API call #2: model=qwen3.8-27b-iq3s-64k ... latency=198.8s
#:     harnais : tour non abouti ... TimeoutError
#:
#: Le modele travaillait. C'est le **tour** qui expirait : plusieurs appels
#: a 200 s chacun, plus le raisonnement et les outils, ne tiennent pas dans
#: 900 s. Exactement le defaut que le commentaire ci-dessus raconte —
#: « 180 s dimensionnes pour un seul appel » — reproduit a l'echelle d'un
#: modele de 27 Md qui deborde de 20 % sur CPU.
#:
#: Le budget est donc reglable. Il n'est pas augmente par defaut : un tour
#: qui n'aboutit pas en quinze minutes sur un modele rapide est un blocage,
#: et l'allonger le rendrait invisible. C'est l'operateur qui sait quel
#: modele il impose, et donc ce qu'il doit attendre.
#:
#: La vraie correction serait un budget derive du debit mesure — les bancs
#: le portent deja (`tok_s_moyen`). Elle demande de relier le catalogue a
#: l'executeur, ce que HOS-144 fera lorsque les profils du routeur seront
#: enfin alimentes.
_VARIABLE_BUDGET = "HERMES_AGENT_TIMEOUT_S"


def budget_du_tour() -> float:
    """Le temps accorde a un tour d'agent, en secondes.

    Rend le defaut mesure pour un modele rapide, ou la valeur imposee par
    l'operateur. Une valeur illisible ou negative est ignoree : un budget
    nul ferait echouer chaque tour instantanement, ce qui ressemblerait a
    un modele incapable.
    """
    brut = os.environ.get(_VARIABLE_BUDGET, "").strip()
    if not brut:
        return _HERMES_AGENT_TIMEOUT_S
    try:
        valeur = float(brut)
    except ValueError:
        logger.warning("%s=%r illisible — budget par defaut (%.0f s)",
                       _VARIABLE_BUDGET, brut, _HERMES_AGENT_TIMEOUT_S)
        return _HERMES_AGENT_TIMEOUT_S
    if valeur <= 0:
        logger.warning("%s=%r ignore : un budget nul ferait echouer chaque "
                       "tour instantanement", _VARIABLE_BUDGET, brut)
        return _HERMES_AGENT_TIMEOUT_S
    return valeur


def _harnais_par_defaut() -> bool:
    """Le harnais est-il en service ?

    Actif sauf mention contraire : c'est le mode normal depuis HOS-138.
    `HERMES_HARNAIS=0` ramène au mode jetable, un processus par tâche.
    """
    return os.environ.get("HERMES_HARNAIS", "1").strip().lower() not in (
        "0", "false", "non", "off")


#: Ce qu'un coordinateur rend quand il n'a **rien choisi**. `_select_runtime`
#: d'`agent_coordinator.py` rend littéralement `"default"` lorsque son
#: registre de runtimes est vide — l'avertissement `registries still empty
#: after seeding: runtimes` au démarrage annonce exactement cet état.
_NON_CHOISI = {"", "default", "auto", "none", "any"}


def _runtime_demande(brut: str) -> str:
    """Le runtime réellement demandé, ou Hermes Agent à défaut.

    **Un non-choix n'est pas un choix.** Mesuré le 2026-08-21 : le registre
    des runtimes était vide, le coordinateur a donc assigné `"default"`, et
    `execute()` — qui ne reconnaissait que la chaîne exacte
    `"hermes-agent"` — est tombé sur sa propre boucle d'outils. Une nuit
    entière allait se dérouler **sans Hermes Agent**, ni en session ni en
    mode jetable.

    C'est la même famille que l'incident `HERMES_AGENT_BYPASS_DETECTED`
    (voir `backend/tests/test_hermes_agent_is_the_brain.py`), par une autre
    porte : la première fois, la boucle d'outils écrasait un agent
    correctement sélectionné ; ici, elle prend la place d'une sélection qui
    n'a jamais eu lieu. Le garde-fou existant ne la couvrait pas, parce
    qu'il fournit toujours un `runtime_id` explicite.

    Le repli est Hermes Agent et non la boucle d'outils, parce que c'est la
    règle qui prime dans ce dépôt : Hermes Agent est le cerveau, Hermes OS
    son système d'exploitation. `_chat_with_tools_for` reste réservée au
    runtime local **explicitement** demandé, qui n'a pas d'agent à lui.
    """
    nom = (brut or "").strip().lower()
    return "hermes-agent" if nom in _NON_CHOISI else brut.strip()


def modele_impose(task_type: str = "") -> str:
    """Le modele que l'operateur impose, pour ce type de tache ou pour tous.

    Deux ecritures, la seconde ajoutee en HOS-150 :

        HERMES_MISSION_MODEL=gpt-oss-20b-128k
        HERMES_MISSION_MODEL=code_generation=qwen3.8-27b-iq3s-64k,*=gpt-oss-20b-128k

    La premiere impose un modele a **tout**, y compris a la redaction d'une
    ligne de documentation. La seconde confie chaque type de tache au modele
    qui lui convient — `*` valant pour le reste.

    ## Pourquoi une table, et pas seulement un nom

    Mesure du 2026-08-22, sur une campagne complete : **54 taches, un seul
    modele**. Le routeur proposait invariablement le plus petit (54 fois sur
    54), et l'imposition d'un modele unique remplacait un uniforme par un
    autre. Aucune tache n'a jamais recu un modele choisi pour elle.

    Or les couts different d'un ordre de grandeur : gpt-oss-20b rend 9/9 au
    banc de code a 92,7 tok/s, Qwen3.8-27B rend 8/9 a 8,7 tok/s. Confier a
    ce dernier la redaction d'un fichier Markdown coute dix fois le temps
    pour rien.

    ## Toujours un contournement

    La vraie correction reste de charger les scores mesures du catalogue
    dans les profils du routeur (HOS-144), pour qu'il decide seul. Cette
    table donne a l'operateur le moyen de trancher en attendant, et elle est
    nommee comme telle.

    Le modele retenu reste soumis a la verification agentique : imposer un
    modele incapable de piloter la boucle d'outils produirait une mission
    qui rapporte un succes sans rien accomplir.
    """
    from backend.runtime import modele_unique

    brut = os.environ.get("HERMES_MISSION_MODEL", "").strip() or modele_unique.actif()
    if not brut or "=" not in brut:
        # Un nom seul : il vaut pour tout, comme avant HOS-150.
        return brut

    table: dict[str, str] = {}
    for entree in brut.split(","):
        cle, _, valeur = entree.partition("=")
        cle, valeur = cle.strip().lower(), valeur.strip()
        if cle and valeur:
            table[cle] = valeur
    # Trois cles essayees dans cet ordre, et l'ordre est le correctif.
    #
    # `runtime_ctx["task_type"]` porte la **categorie du planificateur**
    # (`implementation`), pas le type du routeur (`code_generation`). Une
    # premiere version ne cherchait que la valeur brute : une table ecrite
    # dans le vocabulaire du routeur — le plus naturel, puisque c'est celui
    # des modeles — ne correspondait alors a rien, et **toutes** les taches
    # tombaient sur le joker. Mesure du 2026-08-22 : 16 taches, zero
    # attribution specifique, la table entierement inerte.
    #
    # Les deux vocabulaires sont donc acceptes. Un operateur qui ecrit
    # `implementation=...` vise une categorie, celui qui ecrit
    # `code_generation=...` vise une famille de taches ; les deux sont
    # legitimes et personne ne devrait avoir a deviner lequel est attendu.
    from backend.model_intelligence.correspondance_types import type_du_routeur

    brut_type = (task_type or "").strip().lower()
    for cle in (brut_type, type_du_routeur(brut_type) or "", "*"):
        if cle and cle in table:
            return table[cle]
    return ""


def modele_de_secours() -> str:
    """Le modele vers lequel rétrograder quand un autre n'aboutit pas.

    C'est l'entrée `*` de la table : celui que l'opérateur a désigné pour
    « tout le reste », donc celui qu'il juge capable partout. Sans table,
    rien — et la règle ci-dessous ne s'applique pas.
    """
    return modele_impose("")


def _apres_des_tours_perdus(model: str, cle: str, sessions: Any) -> str:
    """Rétrograder vers le modèle rapide quand le modèle imposé s'enlise.

    ## L'incident

    Campagne Projet360 du 2026-08-23, §7. Qwen3.8-27B tenait le code, avec un
    budget de 3600 s par tour. Il a perdu **quatre tours consécutifs**, à la
    seconde près, sans jamais rendre la main :

        03:47:59 / 04:47:59 / 05:47:59 / 06:47:59  tour non abouti (stop='')

    Quatre heures — 59 % de la nuit — pour zéro livrable. La seule tâche que
    ce modèle a menée à terme dans la campagne avait pris **2999 s pour 423
    tokens**, soit 0,14 tok/s là où le banc de code en mesurait 8,7.

    ## Pourquoi le banc ne l'avait pas vu

    Le banc soumet des exercices courts et autosuffisants. Une tâche de
    mission arrive avec un transcript long, et le modèle déborde de 20 % sur
    CPU : le traitement du prompt domine, et une tâche coûte cinquante
    minutes au lieu de trente secondes. Le banc mesurait bien quelque chose,
    mais pas ce que la campagne demande.

    ## Ce que fait cette règle, et ce qu'elle ne fait pas

    Elle ne prolonge pas le budget — l'allonger rendrait le blocage plus
    coûteux, pas plus rare. Elle ne renonce pas non plus à la section : elle
    la confie au modèle que l'opérateur a désigné pour « tout le reste ».
    §7 aurait coûté deux heures puis serait passée, au lieu de quatre heures
    puis d'un échec.

    La substitution est bruyante. Un modèle qui se fait retirer le travail
    pour lequel on l'avait choisi est un fait de campagne, pas un détail
    d'exécution : c'est la mesure qui dira, au dépouillement, que le pari
    sur ce modèle n'a pas tenu.
    """
    if not cle:
        return model
    perdus = sessions.tours_perdus_de(cle)
    if perdus < PLAFOND_TOURS_PERDUS:
        return model
    secours = modele_de_secours()
    if not secours or secours == model:
        # Rien vers quoi rétrograder — mais rejouer à l'identique est ce qui
        # a coûté quatre heures à §7. Faute d'un autre modèle, on change
        # l'autre variable : la session.
        #
        # C'est le signal qui manquait à HOS-165. Celui-là ne suppose rien
        # d'un compteur dont on ignore la sémantique : deux tours perdus
        # d'affilée sur la même clé est un fait observé, pas une grandeur
        # interprétée.
        logger.warning("harnais : %d tours perdus d'affilée sur %s et aucun "
                       "modèle de secours — la session repart à neuf",
                       perdus, cle)
        sessions.a_repartir_a_neuf(cle)
        return model
    logger.warning("harnais : %d tours perdus d'affilée sur %s avec %s — "
                   "la suite passe à %s", perdus, cle, model, secours)
    return secours


def _local_backend_unavailable_errors() -> tuple[type[Exception], ...]:
    """Both local-backend "unreachable" exception types (Ollama and
    llama.cpp — see build_inference_client). Lazy import, matching every
    other backend.connectors import in this module: a call site that never
    talks to either client shouldn't pay for importing both."""
    from backend.connectors.llamacpp_client import LlamaCppUnavailableError
    from backend.connectors.ollama_client import OllamaUnavailableError

    return (OllamaUnavailableError, LlamaCppUnavailableError)


def _parametres_du_rappel(rappel: Callable[..., Any]) -> set[str]:
    """Les noms de paramètres d'un rappel. `*args` compte pour six
    positionnels nommés ; `**kwargs` accepte `details`."""
    import inspect

    try:
        sig = inspect.signature(rappel)
    except (TypeError, ValueError):
        return {"cause"}
    noms: set[str] = set()
    for p in sig.parameters.values():
        if p.kind is p.VAR_POSITIONAL:
            noms.update({"a1", "a2", "a3", "a4", "a5", "cause"})
        elif p.kind is p.VAR_KEYWORD:
            noms.add("details")
        else:
            noms.add(p.name)
    return noms


def _relais_obligatoire(task: Any) -> bool:
    """La mission de cette tâche exige-t-elle son relais de contexte ?"""
    try:
        from backend.mission import routes as mission_routes

        mission = mission_routes.get_mission_by_id(getattr(task, "mission_id", "") or "")
        return bool((getattr(mission, "metadata", None) or {}).get("relais_obligatoire"))
    except Exception:  # pragma: no cover - registre absent hors backend
        return False


def _portee_session(task: Any) -> str:
    """La portée de session ACP qu'une mission impose (Software Factory)."""
    from backend.ral.adapters.sessions_de_mission import portee_de_mission

    portee = portee_de_mission(getattr(task, "mission_id", "") or "")
    # Une session par tâche d'un plan (Software Factory) : une seule session pour tout le plan s'accumulait jusqu'à la
    # compaction (120 en un mois sur le constructeur 64k, dont des `no_progress`). La tâche suivante repart d'une
    # fenêtre neuve ; ce que les précédentes ont fait lui parvient par le workspace et le contexte amont de la mission.
    if portee and _session_par_tache(task):
        return f"{portee}:{getattr(task, 'task_id', '') or ''}"
    return portee


def _harnais_obligatoire(portee: str) -> bool:
    """Les sous-agents de Jarvis n'existent que sous leur politique (D9), et un rôle de la Factory que sous son contrôle : le
    2026-11-07, le tour du constructeur de m3, coupé par la surveillance, a repris seul en `--query`, le travail déjà bloqué."""
    return ":JARVIS_" in portee or portee.startswith("fact_")


def _mission_arretee(task: Any) -> bool:
    """La mission de `task` a-t-elle été mise en pause ou annulée ? Celui qui l'a arrêtée a décidé : rien ne la reprend."""
    try:
        from backend.mission import routes as mission_routes
        from backend.mission.mission_models import MissionStatus

        mission = mission_routes.get_mission_by_id(getattr(task, "mission_id", "") or "")
        return getattr(mission, "status", None) in (MissionStatus.PAUSED, MissionStatus.CANCELLED)
    except Exception:  # pragma: no cover - registre absent hors backend
        return False


def _mission_annulee(task: Any) -> bool:
    """Annulée, et pas seulement en pause : une tâche engagée dans une mission en pause va au bout, une annulée s'arrête."""
    try:
        from backend.mission import routes as mission_routes
        from backend.mission.mission_models import MissionStatus

        mission = mission_routes.get_mission_by_id(getattr(task, "mission_id", "") or "")
        return getattr(mission, "status", None) == MissionStatus.CANCELLED
    except Exception:  # pragma: no cover - registre absent hors backend
        return False


def _session_par_tache(task: Any) -> bool:
    try:
        from backend.mission import routes as mission_routes

        mission = mission_routes.get_mission_by_id(getattr(task, "mission_id", "") or "")
        return bool((getattr(mission, "metadata", None) or {}).get("session_par_tache"))
    except Exception:  # pragma: no cover - registre absent hors backend
        return False


class PartieDeLExecuteur:
    """Une partie de `RealTaskExecutor` : elle lit l'état et appelle les méthodes que `task_executor.py` et les autres parties posent.

    `test_l_executeur_reuni_ne_manque_de_rien` vérifie l'ensemble, qu'aucun fichier ne montre seul."""
