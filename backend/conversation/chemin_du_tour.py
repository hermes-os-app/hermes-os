"""Quel chemin prend un tour : l'agent ou le modèle en direct, avec quelle fenêtre et sous quel bail
(sorti de `routes.py` le 2026-12-28).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any, Callable

from backend.model_intelligence.model_intelligence_models import ModelProfile as _ModelProfile

logger = logging.getLogger("hermes_os.conversation.chemin_du_tour")


def _modele_force(forced_role: str) -> tuple[dict, int]:
    """(catalogue entry, served window) for a forced role *or* bare tag —
    the Model Picker sends either (a tag with no role is still a real,
    installed model)."""
    from backend.core.config import load_models_config

    config = load_models_config()
    role = (config.get("roles") or {}).get(forced_role)
    tag = role["model"] if role else forced_role
    entry = (config.get("llamacpp") or {}).get(tag) or {}
    fenetre = int((role or {}).get("num_ctx") or entry.get("context_max") or 0)
    return entry, fenetre


def _valider_reasoning_budget(forced_role: str | None, budget: int | None) -> str | None:
    """Rend un message d'erreur, ou `None` si la requête est admissible.

    Sans `forced_role`, un budget n'a pas de modèle auquel se rattacher —
    l'auto-routage peut changer de modèle d'une requête à l'autre. Avec un
    modèle forcé, un budget n'a de sens que s'il raisonne : sa propriété
    `thinking_control` (config/models.yaml, vérifiée contre le gabarit du
    GGUF). Jusqu'au 2026-09-26 seuls les rôles déclarant un budget par
    défaut l'acceptaient — Ornith et LFM2.5 raisonnent, mais le refusaient.
    La borne réelle est la fenêtre servie, jamais un plafond inventé.
    """
    if budget is None or not forced_role:
        return None
    entry, fenetre = _modele_force(forced_role)
    if (entry.get("thinking_control") or "none") == "none":
        return f"model {forced_role!r} has no reasoning channel to budget"
    if budget < 0:
        return "reasoning_budget_tokens must not be negative"
    if fenetre and budget > fenetre:
        return (f"reasoning_budget_tokens {budget} exceeds {forced_role!r}'s "
                f"context window ({fenetre})")
    return None


def _valider_reasoning_effort(forced_role: str | None, effort: str | None) -> str | None:
    """Un niveau que le gabarit du modèle n'accepte pas se termine en HTTP
    500 côté llama-server (Qwen3.8-27B IQ3 : "Unexpected reasoning effort
    high") — refusé ici, avec la liste réelle, avant d'y arriver."""
    if not effort or not forced_role:
        return None
    entry, _ = _modele_force(forced_role)
    niveaux = entry.get("reasoning_efforts")
    if not niveaux:
        return f"model {forced_role!r} has no adjustable reasoning effort"
    if effort not in niveaux:
        return f"reasoning_effort {effort!r} not accepted by {forced_role!r}: {niveaux}"
    return None


def _raison_fr(raison: str) -> str:
    """Les raisons de `ModelRouter` sont un contrat interne en anglais
    (figé par test_router*.py) ; l'opérateur les lit en français."""
    import re as _re

    if " | " in raison:
        # Une raison composée (`_harnais_ou_direct`) : chaque morceau se
        # traduit seul, sinon le premier motif reconnu avalait la suite.
        return " | ".join(_raison_fr(morceau) for morceau in raison.split(" | "))
    m = _re.match(r"fits available VRAM \((.*) GB\)", raison)
    if m:
        return f"tient dans la VRAM disponible ({m.group(1)} Gio)"
    m = _re.match(r"no candidate fits available VRAM \((.*) GB\)", raison)
    if m:
        return f"aucun candidat ne tient dans la VRAM disponible ({m.group(1)} Gio) : repli sur le plus petit"
    m = _re.match(r"(.*); request needs ~(\d+) tokens, (smaller windows skipped|larger than every)", raison)
    if m:
        suite = ("fenêtres trop petites écartées" if m.group(3).startswith("smaller")
                 else "plus grande que toutes les fenêtres : la plus grande est gardée")
        return f"{_raison_fr(m.group(1))} — requête d'environ {m.group(2)} jetons, {suite}"
    return {
        "model already loaded in VRAM, reused without quality downgrade":
            "déjà chargé en VRAM, réutilisé sans perte de qualité",
        "default priority; no VRAM constraint": "premier de la table de routage",
    }.get(raison, raison)


def _expliquer_le_routage(nom_agent: str, decision: Any, resolution: Any,
                          forced_role: str | None, charges_avant: list[str],
                          model_messages: list[dict]) -> str:
    """« Pourquoi ce modèle ? » (2026-09-27) : la décision et ses candidats
    écartés sont enregistrés dans l'explicabilité (HOS-064), qui n'en
    recevait aucune — le client relit l'explication par son identifiant.
    Commune aux deux moteurs depuis le 2026-10-01 : le harnais n'en
    enregistrait aucune."""
    try:
        from backend.core.agent_registry import get_agent_registry
        from backend.explainability.routes import handle_explain

        if forced_role is None:
            from backend.core.router import contexte_requis

            agent = get_agent_registry().get(nom_agent)
            candidats = agent.candidats_de_routage(resolution.task_type, decision.role, charges_avant,
                                                   contexte_requis(model_messages))
            alternatives = [
                {"name": f"{c['role']} · {c['model']}", "reason": c["raison"],
                 "score": 1.0 if c["retenu"] else 0.0,
                 "pros": (["déjà chargé"] if c["charge"] else []) + (["tient en VRAM"] if c["tient"] else []),
                 "cons": [] if c["charge"] else [f"rechargement ~{c['bascule_s']:.0f} s"] if c["bascule_s"] else []}
                for c in candidats if not c["retenu"]
            ]
        else:
            alternatives = []
        explication = handle_explain(
            "model_selection", f"{decision.role} · {decision.model}",
            f"{_raison_fr(decision.reason)} — tâche « {decision.task_type} » détectée par {resolution.source} : {resolution.explanation}",
            float(resolution.confidence or 1.0), alternatives,
            affected=[decision.model],
        )
        return str(explication["decision_id"])
    except Exception:
        logger.debug("explication de routage non enregistrée", exc_info=True)
        return ""


#: Hermes Agent a besoin d'au moins ~64k servis : en dessous, ses schémas
#: d'outils sont tronqués et il répond qu'il n'a pas d'outils (CLAUDE.md,
#: `context_guard.py`). Le routeur doit donc écarter toute fenêtre plus
#: petite, quel que soit le type de tâche.
# Le plancher du verdict agentique et de `capacite_contexte`, pas une
# seconde constante : deux 65 536 écrits à la main finissent par diverger.
FENETRE_MIN_HARNAIS = _ModelProfile.AGENTIC_MIN_CONTEXT


#: Ce que l'agent ajoute à la requête avant le message : SOUL.md, schémas
#: d'outils, mémoire. Mesuré le 2026-09-30 : 14 764 jetons de prompt par le
#: harnais contre 4 660 en direct pour la même invite (≈ 10 100 de plus).
SURCOUT_HARNAIS = 10_100


#: Ce que l'agent fait lire avant son premier mot : consignes, outils, sommaires. Compté par le serveur le 2026-12-27.
LU_AVANT_LE_PREMIER_MOT = 22_000


#: Au-delà, le choix automatique prend un modèle qui lit plus vite.
SILENCE_MAX_S = 60


async def _eviter_un_silence(agent: Any, decision: Any, lus: int, requis: int, reflexion: bool | None, budget: int | None) -> Any:
    """En automatique, un modèle qui lirait plus d'une minute avant son premier mot laisse sa place au modèle standard.

    2026-12-27, « cherche sur internet qui a gagné… » : la recherche allait à Inkling, choisi pour sa rédaction, qui lit 156 jetons/s.
    Deux minutes et demie sans un mot, puis « 17 fois 23 » restait chez lui, en 47 s au lieu de 10. Ce qu'on choisit soi-même dans le
    sélecteur n'est jamais remplacé, et une vitesse non mesurée non plus."""
    import dataclasses

    from backend.core.config import load_models_config

    fiches = load_models_config().get("llamacpp") or {}

    def silence(modele: str) -> float:
        lecture = ((fiches.get(modele) or {}).get("vitesse") or {}).get("lecture")
        return (LU_AVANT_LE_PREMIER_MOT + lus) / lecture if lecture else 0.0

    attente = silence(decision.model)
    if attente <= SILENCE_MAX_S:
        return decision
    try:
        autre = await agent.routing_decision("standard", forced_role="standard", forced_thinking=reflexion,
                                             forced_reasoning_budget_tokens=budget)
    except Exception:  # noqa: BLE001 - le premier choix répond, plus lentement
        logger.warning("pas de modèle plus rapide que %s", decision.model, exc_info=True)
        return decision
    if autre.model == decision.model or autre.num_ctx < requis or silence(autre.model) >= attente:
        return decision
    return dataclasses.replace(autre, task_type=decision.task_type, reason=(
        f"{decision.model} lirait pendant {round(attente)} s avant de répondre ; {autre.model} commence bien plus tôt. "
        "Choisis-le dans le sélecteur pour préférer sa rédaction."))


async def _decision_du_harnais(nom_agent: str, resolution: Any, forced_role: str | None,
                               model_messages: list[dict], *,
                               forced_thinking: bool | None = None,
                               forced_reasoning_effort: str | None = None,
                               forced_reasoning_budget_tokens: int | None = None,
                               ) -> tuple[Any, list[str]]:
    """La décision de `ModelRouter` pour un tour servi par Hermes Agent.

    Jusqu'au 2026-10-01, le harnais ignorait le routage : toujours le rôle
    `standard` (ou `HERMES_MISSION_MODEL`), quel que soit le type de tâche
    détecté — le type n'était que *dit* dans les en-têtes. Le motif écrit
    (« changer de modèle par tour reconstruirait l'agent ») ne tenait plus :
    `session/set_model` garde l'historique (`choisir_modele`). Même décideur
    que le chemin direct, donc ; seule l'exigence de fenêtre diffère.

    Les réglages de raisonnement suivent la même règle que le chemin direct
    (`BaseAgent.routing_decision`) : l'effort avec un modèle choisi, la
    réflexion et sa limite de jetons aussi en automatique. La décision les
    porte ; le relais d'inférence (`relais_agent`) les applique aux requêtes
    de l'agent.
    """
    from backend.core.agent_registry import get_agent_registry
    from backend.core.router import contexte_requis
    from backend.execution.reglages_executeur import modele_impose

    agent = get_agent_registry().get(nom_agent)
    if forced_role is not None:
        return await agent.routing_decision(
            resolution.task_type, forced_role=forced_role, forced_thinking=forced_thinking,
            forced_reasoning_effort=forced_reasoning_effort,
            forced_reasoning_budget_tokens=forced_reasoning_budget_tokens), []
    charges: list[str] = []
    try:
        charges = await agent.modeles_charges()
    except Exception:
        logger.debug("modèles chargés illisibles pour l'explication", exc_info=True)
    requis = max(contexte_requis(model_messages) + SURCOUT_HARNAIS, FENETRE_MIN_HARNAIS)
    decision = await agent.routing_decision(
        resolution.task_type, required_ctx=requis, forced_thinking=forced_thinking,
        forced_reasoning_budget_tokens=forced_reasoning_budget_tokens)
    decision = await _eviter_un_silence(agent, decision, contexte_requis(model_messages), requis, forced_thinking, forced_reasoning_budget_tokens)
    impose = modele_impose("general")
    if impose and impose != decision.model:
        import dataclasses

        source = ("modèle imposé par HERMES_MISSION_MODEL" if os.environ.get("HERMES_MISSION_MODEL", "").strip()
                  else "réglage « un seul modèle »")

        decision = dataclasses.replace(
            decision, model=impose,
            reason=f"{source} (le routeur proposait {decision.model})")
    return decision, charges


#: Les rôles qui ne conversent pas : ils transcrivent, classent ou
#: vectorisent. Un modèle qui ne porte **que** ceux-là n'a rien à répondre à
#: un tour de chat — l'Assistant n'envoie que du texte.
ROLES_SPECIALISES = {"ocr": "transcrit une image", "reranker": "classe des passages",
                     "embedding": "produit des vecteurs",
                     # Essai du 2026-12-24 : « 17 fois 23 » lui a fait écrire « 17 plus 17 plus 17… » jusqu'à la limite.
                     "perception": "repère et compte ce que montre une image"}


def _specialite_seule(choix: str) -> str:
    """La spécialité de `choix` (rôle ou tag) s'il ne fait que ça, sinon `""`.

    Smoke test 2026-10-07 : `lightonocr-2-1b` choisi dans l'Assistant,
    servi sans image, « répondait » en transcrivant le prompt système. Un tag
    porté aussi par un rôle conversationnel n'est pas concerné.
    """
    try:
        from backend.core.config import load_models_config

        roles = load_models_config().get("roles") or {}
    except Exception:  # pragma: no cover - catalogue illisible : on ne décide rien
        return ""
    portes = ([choix] if choix in roles
              else [nom for nom, spec in roles.items() if spec.get("model") == choix])
    if portes and all(r in ROLES_SPECIALISES for r in portes):
        return ", ".join(ROLES_SPECIALISES[r] for r in portes)
    return ""


class _HorsHarnais(Exception):
    """Le modèle retenu ne peut pas servir le harnais : le tour part en
    direct. Une exception plutôt qu'un drapeau, pour sortir du `try` du
    harnais sans dupliquer sa gestion d'erreur."""


def _harnais_ou_direct(decision: Any, model_messages: list[dict]) -> tuple[Any, str]:
    """Le harnais peut-il servir ce modèle ? Sinon, pourquoi.

    Smoke test du 2026-10-07. Un modèle spécialisé — OCR (8 192), reranker
    (4 096) — ne peut pas porter la fenêtre de Hermes Agent, et n'en a pas
    besoin : il n'appelle aucun outil. Choisi dans l'Assistant, ou seul
    candidat d'un type de tâche, il partait quand même au harnais, et
    l'agent refusait le tour. Un tel modèle se sert **en direct**, par le
    chemin de Hermes Prime : même routeur, même rôle, sans l'agent. Ce
    n'est pas un contournement de l'agent sur une mission — c'est le chat,
    où le chemin direct est un choix prévu (`_interrupteur_du_chat`).

    Rend la décision (fenêtre portée à l'exigence de l'agent, bornée par le
    catalogue, quand le harnais la garde) et `""`, ou la décision et la
    raison de servir en direct. Une capacité inconnue (tag Ollama) garde le
    harnais : on ne refuse pas sur une donnée absente.
    """
    import dataclasses

    from backend.core.router import contexte_requis
    from backend.runtime.capacite_contexte import evaluer

    requis = max(contexte_requis(model_messages) + SURCOUT_HARNAIS, FENETRE_MIN_HARNAIS)
    verdict = evaluer(decision.model, requis, int(decision.num_ctx or 0) or None)
    if not verdict.compatible:
        return decision, (f"{verdict.code} — {verdict.raison} ; servi en direct "
                          "par Hermes Prime, hors du harnais Hermes Agent")
    if verdict.num_ctx and verdict.num_ctx != decision.num_ctx:
        # `resume_fond` route `lfm2.5-2.6b-125k` à 32 768 : servi tel quel,
        # l'agent refusait un modèle dont le catalogue tient 128 000.
        decision = dataclasses.replace(decision, num_ctx=verdict.num_ctx)
    return decision, ""


async def _consentir_au_cloud(cloud: Any, issue: dict[str, Any], *,
                              project_id: str = "") -> AsyncIterator[str]:
    """L'accord de l'opérateur pour **ce** tour cloud, demandé dans le flux.

    Aegis, catégorie `envoi_cloud`, à validation obligatoire : chaque envoi
    attend l'opérateur, quel que soit le niveau d'autonomie — « accord
    explicite à chaque fois, même gratuit » (profil, 2026-09-30). La porte
    qui attend
    (`AegisQuiAttend`) dépose la demande, l'annonce au Chat — la carte
    d'accord existante — et attend la décision dans un fil ; ce générateur
    relaie ses annonces et pose `issue["accorde"]` / `issue["raison"]`.

    Si le Chat raccroche pendant l'attente, `annule` libère le fil : un
    accord donné plus tard ne vaudra que pour cette demande-là, déjà
    abandonnée (`demande_d_accord` la rend unique).
    """
    import threading

    from backend.core.agent_registry import get_agent_registry
    from backend.ral import cloud_par_agent
    from backend.security.aegis_engine import Verdict
    from backend.security.annonce_accord import AegisQuiAttend

    file: asyncio.Queue = asyncio.Queue()
    boucle = asyncio.get_running_loop()
    annule = threading.Event()

    def _annoncer(kind: str, charge: dict) -> None:
        boucle.call_soon_threadsafe(file.put_nowait, (kind, charge))

    action = cloud_par_agent.demande_d_accord(
        cloud, ou="conversation", quoi="ce tour de conversation",
        project_id=project_id or None)
    porte = AegisQuiAttend(get_agent_registry().get("aegis"), _annoncer, annule)
    yield json.dumps({"kind": "etape", "text": f"accord demandé pour {cloud.service.nom} "
                                               f"({cloud.modele})"}, ensure_ascii=False) + "\n"
    evaluation = asyncio.ensure_future(asyncio.to_thread(porte.evaluate, action))
    try:
        while True:
            lecture = asyncio.ensure_future(file.get())
            faits, _ = await asyncio.wait({evaluation, lecture},
                                          return_when=asyncio.FIRST_COMPLETED)
            if lecture not in faits:
                lecture.cancel()
                break
            kind, charge = lecture.result()
            yield json.dumps({"kind": kind, "approval": charge}, ensure_ascii=False) + "\n"
        while not file.empty():
            kind, charge = file.get_nowait()
            yield json.dumps({"kind": kind, "approval": charge}, ensure_ascii=False) + "\n"
        decision = evaluation.result()
    finally:
        annule.set()
    issue["accorde"] = decision.verdict is Verdict.ALLOW
    issue["raison"] = "" if issue["accorde"] else decision.reason


def _reglage_du_chat(decision: Any, modele: str) -> dict | None:
    """Le réglage de raisonnement d'un tour de chat servi par l'agent.

    Celui de la décision ; et quand elle ne porte ni effort ni budget, celui
    d'un tour agentique (`_reglage_agentique`), comme les missions depuis le
    2026-10-07. Le rôle `standard` du chat — Ornith 9B, servi par l'agent —
    n'en a aucun : c'est exactement la configuration qui a pensé 73 941
    jetons dans une seule réponse au run Pong. Le relais remplace le réglage
    de l'agent par celui-ci : `None` partout, c'était donc *aucune* borne.
    Un raisonnement coupé (`think=False`) n'a pas besoin de budget.
    """
    from backend.runtime import relais_agent as _relais
    from backend.runtime.reglages_modele import DIRECT, reflexion_de_tag

    reglage = _relais.reglage_de(decision) or {}
    # La décision porte la réflexion d'une question seule ; servi par l'agent, le tour enchaîne des dizaines d'appels.
    du_role = (reglage.get("reasoning_effort"), reglage.get("reasoning_budget_tokens")) == reflexion_de_tag(modele, DIRECT)
    if (reglage.get("think") is not False
            and (du_role or (reglage.get("reasoning_effort") is None and reglage.get("reasoning_budget_tokens") is None))):
        from backend.execution.reglages_executeur import _reglage_agentique

        reglage = {**reglage, **(_reglage_agentique(modele) or {})}
    return reglage or None


def _interrupteur_du_chat(payload: dict, par_harnais: bool, pourquoi: str) -> tuple[bool, str]:
    """L'interrupteur de l'Assistant (décision de l'opérateur, 2026-09-30 :
    harnais par défaut, chemin direct à la demande).

    Il ne peut que *retirer* le harnais : le demander là où il n'est pas
    prêt ne l'ouvrirait pas, et la raison du refus reste celle de
    `harnais.disponible`.
    """
    if par_harnais and payload.get("harnais") is False:
        return False, "chemin direct choisi dans le Dialogue"
    return par_harnais, pourquoi


def _rendre_si_accorde(ordo: Any) -> Callable[["asyncio.Future"], None]:
    """Rappel posé sur un accord dont le tour a été annulé pendant l'attente :
    le bail, s'il arrive, n'a plus de propriétaire — on le rend aussitôt."""
    def _rappel(demande: "asyncio.Future") -> None:
        if not demande.cancelled() and demande.exception() is None:
            ordo.liberer(demande.result())
    return _rappel


async def _servir_sous_bail(bail: Any, modele: str, fenetre: int = 0) -> None:
    """Met `modele` en service sous `bail` — `relais_agent.servir_sous_bail`,
    partagé avec le relais d'inférence de l'agent."""
    from backend.runtime.relais_agent import servir_sous_bail

    await servir_sous_bail(bail, modele, fenetre)


def _role_et_tier_pour_modele(modele: str, forced_role: str | None = None) -> tuple[str, str]:
    """Retrouve le rôle et le palier du catalogue pour un tag de modèle.

    Le harnais ne porte qu'un nom de modèle brut (`harnais.repondre` prend
    `modele: str`, jamais un `RoutingDecision`) — sans cette relecture, la
    réponse du chat par le harnais ne portait aucun `X-Hermes-Role` ni
    `X-Hermes-Tier`, et l'indicateur de modèle de l'Assistant restait vide
    dès qu'un projet était lié à la session, c'est-à-dire dans le cas
    normal. Best-effort : rend des chaînes vides si le tag ne correspond à
    aucun rôle connu (ex. un modèle imposé hors catalogue via
    `HERMES_MISSION_MODEL`) plutôt que d'inventer une valeur.

    `forced_role`, quand fourni et qu'il nomme réellement un rôle du
    catalogue, gagne sur la relecture par modèle. Depuis la campagne du
    2026-09-17 (docs/MODELES.md), plusieurs rôles partagent le même
    tag (`orchestrator`/`code`/`code_agentic`/`reasoning`/`security` sur
    `gpt-oss-20b-128k`) : sans cette priorité, un choix manuel de
    `reasoning` faisait remonter `orchestrator` dans `X-Hermes-Role` — le
    premier rôle du dictionnaire à porter ce tag, pas celui réellement
    demandé. `forced_role` peut aussi être un tag Ollama littéral hors
    catalogue (voir `_modele_du_chat`) : dans ce cas il ne correspond à
    aucune clé de `roles` et la relecture par modèle reste le seul recours.
    """
    try:
        from backend.core.config import load_models_config

        roles = load_models_config().get("roles") or {}
        if forced_role and forced_role in roles:
            return forced_role, str(roles[forced_role].get("tier") or "")
        for nom_role, spec in roles.items():
            if spec.get("model") == modele:
                return nom_role, str(spec.get("tier") or "")
    except Exception:  # pragma: no cover - catalogue illisible
        logger.debug("rôle/palier introuvables pour %r", modele, exc_info=True)
    return "", ""


def _modele_du_chat(forced_role: str | None = None) -> str:
    """Le modele du chat, choix manuel puis table de l'operateur compris.

    Ordre de priorite, du plus specifique au plus general :

    1. `forced_role` — le ModelPicker de l'Assistant (HOS-075). Un choix
       fait a la volee, pour ce tour precis, doit gagner sur tout reglage
       permanent : sinon un operateur qui selectionne `reasoning` verrait
       sa conversation rester sur le role par defaut sans explication. Un
       nom hors catalogue (le picker propose aussi les modeles Ollama non
       benchmarkes) est traite comme un tag de modele litteral par
       `ModelRouter.decision_for_role` plutot que refuse — c'est Ollama,
       pas ce module, qui dira honnetement si le tag n'existe pas.
    2. `HERMES_MISSION_MODEL` (HOS-153) — le chat lisait auparavant
       uniquement le role `standard` du catalogue et ignorait ce reglage.
       Un operateur qui imposait un modele voyait donc ses missions
       changer de cerveau et sa conversation garder l'ancien, sans que
       rien ne l'explique — deux comportements pour un meme reglage.
    3. Le role `standard` du catalogue, a defaut des deux precedents.

    Le type demande pour (2) est `general` : une conversation n'est ni de la
    generation de code ni une relecture, et la table doit pouvoir la traiter
    a part si l'operateur le veut. A defaut d'entree, `*` prend le relais.
    """
    if forced_role:
        from backend.core.router import ModelRouter

        return ModelRouter().decision_for_role(forced_role, "general").model

    from backend.execution.reglages_executeur import modele_impose

    return modele_impose("general") or _modele_du_role_standard()


def _budget_du_tour() -> float:
    """Le meme budget que les missions, pas une constante a part.

    Le harnais du chat portait 900 s en dur. Un operateur qui portait
    `HERMES_AGENT_TIMEOUT_S` a 3600 pour un modele lent voyait ses missions
    lui laisser le temps et sa conversation le couper au quart.
    """
    from backend.execution.task_executor import budget_du_tour

    return budget_du_tour()


def _modele_du_role_standard() -> str:
    """Le modèle que le harnais doit servir pour une conversation.

    Le rôle `standard` est décrit par le catalogue comme « conversation
    générale, écriture, extraction » — c'est littéralement ce cas d'usage.

    **Repli seulement depuis le 2026-10-01.** Le chat par le harnais passe
    désormais par `ModelRouter` à chaque tour (`_decision_du_harnais`) :
    l'argument d'ici — « basculer reconstruirait l'agent » — ne tenait plus,
    `session/set_model` gardant l'historique. Ce rôle ne sert qu'aux
    appelants qui ne fournissent pas de décision.
    """
    try:
        from backend.core.config import load_models_config

        return str((load_models_config().get("roles") or {})
                   .get("standard", {}).get("model") or "")
    except Exception:  # pragma: no cover - catalogue illisible
        logger.debug("rôle standard illisible", exc_info=True)
        return ""
