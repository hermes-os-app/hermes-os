"""Le chat de l'Assistant servi par la session d'agent (HOS-141).

Jusqu'ici le harnais ne servait que les missions. Le chat, lui, appelait
`BaseAgent.respond_events` — donc Ollama en direct, avec les seuls outils
`workspace_*` que Hermes OS lui expose et aucune mémoire au-delà de
l'historique que le module de conversation reconstruit à chaque tour.

Ce que la session apporte ici, et que le chemin direct ne peut pas offrir :

* **les outils de l'agent**, pas seulement ceux que Hermes OS réimplémente —
  mesuré au démarrage d'une session, 16 outils MCP en plus de son propre
  toolset ;
* la compression de contexte quand la conversation s'allonge, au lieu de
  l'erreur terminale qui la clôt ;
* le workspace du projet lié et la mémoire de l'agent, partagés avec ses
  missions — mais plus la session elle-même depuis le 2026-10-01 : une
  session par conversation (voir `cle_de`).

## Ce qui n'a pas changé, et ne devait pas

La session, l'historique, l'intention et l'approbation restent au module de
conversation. Ce fichier ne fait que remplacer l'inférence, exactement là où
`respond_events` l'assurait — et jamais quand aucun projet n'est lié : sans
workspace, le harnais n'a rien à faire durer, et le chemin direct reste
strictement meilleur.

## Le flux, et pourquoi il est obligatoire

Une tâche de mission tolère qu'un tour rende tout d'un coup. Une
conversation non : une minute d'attente muette est indiscernable d'une
panne. Le client ACP émet donc chaque morceau au moment où il arrive, et ce
module fait le pont entre son rappel synchrone et l'itérateur asynchrone
que la route attend — par une file, jamais en accumulant.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional

logger = logging.getLogger("hermes_os.conversation.harnais")

#: Ce que la route lit d'un morceau. Même forme que les événements de
#: `respond_events` — `kind`/`text`, et `tool_calls` pour un appel d'outil
#: réel (G-43/G-44) —, pour que le corps de la réponse n'ait pas à savoir
#: d'où vient ce qu'il sérialise.
@dataclass
class Morceau:
    kind: str
    text: str
    tool_calls: Any = None


@dataclass
class Verdict:
    """Ce que la route doit savoir du tour, une fois fini.

    Nommé comme la `decision` de `respond_events` du point de vue de la
    route : mêmes champs lus (`model`, `num_ctx`), pour que le chemin de
    sortie soit commun.
    """

    model: str = ""
    num_ctx: int = 0
    abouti: bool = False
    erreur: str = ""
    jetons_entree: int = 0


#: `reponse`/`pensee` cote ACP contre `content`/`thinking` cote NDJSON. La
#: table est ici plutot qu'en ligne pour que les deux vocabulaires se lisent
#: cote a cote : ce sont deux protocoles differents, pas un renommage.
#:
#: `outil_debut`/`outil_fin` (G-43/G-44) portent le meme contrat NDJSON que
#: le chemin direct (`tool_calls`/`tool_result`, `routes.py:_body`) : un
#: appel d'outil reel, demarre puis termine par l'agent via ACP, n'avait
#: jusqu'ici aucune traduction et disparaissait donc entierement des l'agent
#: passait par le harnais — c'est-a-dire des qu'un projet etait lie, le cas
#: ou l'agent touche vraiment des fichiers.
#: `commandes` (HOS-138 bis) porte les slash commands que l'agent annonce
#: (`/help`, `/model`, `/compress`, ...) — jusqu'ici recues et jetees,
#: l'Assistant n'avait aucun moyen de savoir qu'elles existaient.
#: `approbation`/`approbation_fin` (2026-10-08) : une écriture de l'agent
#: suspendue par Aegis, puis tranchée — `annonce_accord`. `boucle` : une
#: boucle d'outils repérée par `boucles_outils` — un signal, jamais un arrêt.
_GENRES = {"reponse": "content", "pensee": "thinking",
           "outil_debut": "tool_calls", "outil_fin": "tool_result",
           "commandes": "commands",
           "approbation": "approval_required", "approbation_fin": "approval_resolved",
           "boucle": "tool_loop", "acces_dossier": "acces_dossier", "consigne": "consigne",
           "question": "question_asked", "question_fin": "question_answered"}


@dataclass
class _Pont:
    file: asyncio.Queue = field(default_factory=asyncio.Queue)

    def emettre(self, genre: str, fragment: str, outils: Any = None) -> None:
        """Appelé depuis la lecture du flux ACP, dans la même boucle.

        `outils` porte la charge structurée d'un événement `outil_debut`/
        `outil_fin` (liste de tool_calls/tool_results, même forme que le
        chemin direct) — `None` pour `reponse`/`pensee`, qui n'en ont pas.

        `put_nowait` direct, et c'est une correction : une première version
        passait par `call_soon_threadsafe` « au cas où » la lecture migrerait
        vers un thread. Elle **différait** chaque morceau d'un tour de
        boucle, si bien que la sentinelle de fin — posée, elle, directement —
        les doublait tous. Un tour rapide rendait donc une réponse vide.

        La prudence inutile a produit exactement le défaut qu'elle prétendait
        prévenir. Le lecteur ACP est une coroutine de cette boucle ; si cela
        changeait un jour, c'est la file entière qu'il faudrait revoir, pas
        cette ligne.
        """
        kind = _GENRES.get(genre)
        if kind:
            self.file.put_nowait(Morceau(kind=kind, text=fragment, tool_calls=outils))


def cle_de(project_id: str, conversation_id: str = "") -> str:
    """La session d'agent qui sert ce tour : une **par conversation**,
    projet lié ou non. Le projet donne le dossier de travail, pas la session.

    Jusqu'au 2026-10-01, une conversation liée à un projet partageait la
    session `projet:` de ses missions (HOS-141). Trois défauts, tranchés par
    l'opérateur en faveur de la séparation :

    - deux conversations du même projet mêlaient leurs historiques dans un
      seul contexte d'agent — la seconde « se souvenait » de la première ;
    - un tour de chat pendant une mission attendait le verrou de session,
      donc la fin du tour de mission, parfois plusieurs minutes, sans un mot ;
    - le chat injectait ses échanges dans le contexte de la mission.

    Ce qui se partage encore, et suffit : le workspace sur le disque et la
    mémoire de l'agent. Les missions gardent `projet:` (`cle_de_session`).

    Sans `conversation_id` — appelants qui ne connaissent qu'un projet —
    la clé de projet, comme avant.
    """
    if conversation_id:
        return f"conversation:{conversation_id}"
    return f"projet:{project_id}"


#: La session d'une conversation en mode Plan : à part, car les outils se fixent au lancement de
#: l'agent. Elle reçoit l'historique par le rattrapage, et la session normale y reçoit le plan.
SUFFIXE_PLAN = ":plan"
#: Un contrôle de sécurité : à part aussi, sans outil d'écriture ni sous-agent (`sessions_de_mission._outils_refuses`).
SUFFIXE_AUDIT = ":audit"


def espace_sans_projet() -> str:
    """Le dossier de travail d'une conversation sans projet.

    L'agent travaille toujours *dans* un dossier (`cwd` de la session ACP,
    borné par le crochet de workspace) ; sans projet, ce dossier est celui-ci,
    sous l'état de Hermes OS — jamais le dépôt, jamais `~`.
    """
    from backend.core import etat

    dossier = etat.chemin("assistant", "espace", ".garde").parent
    dossier.mkdir(parents=True, exist_ok=True)
    return str(dossier)


def disponible(project_root: str) -> tuple[bool, str]:
    """Le chat peut-il être servi par le harnais ? Et sinon, pourquoi.

    Rendu comme un couple pour que l'appelant le **journalise** : un chat
    qui bascule silencieusement entre deux moteurs aux capacités
    différentes est indébogable — la même question donnerait deux réponses
    sans que rien n'explique l'écart.

    `HERMES_CHAT_HARNAIS` (2026-09-19, défaut désactivé) est distinct de
    `HERMES_HARNAIS` ci-dessous, qui gouverne aussi les missions
    (`task_executor.py`) — le couper globalement aurait éteint la session
    d'agent des missions pour corriger un problème qui n'est que celui du
    chat. Lier un projet à l'Assistant faisait jusqu'ici basculer chaque
    tour sur la session d'agent complète — un modèle lourd (mesuré :
    `gpt-oss-20b-128k`) chargé sans le demander, et un tour qui part dans
    une vraie boucle d'outils de plusieurs minutes pour une simple
    question. L'opérateur a son propre accès délibéré aux compétences,
    outils et commandes de l'agent (l'onglet Agent) ; l'Assistant n'a plus
    à en décider à sa place au seul motif qu'un dossier est lié.
    """
    if not project_root:
        # L'appelant passe `espace_sans_projet()` quand aucun projet n'est
        # lié : un chemin vide est donc une erreur d'appel, pas un cas normal.
        return False, ("aucun dossier de travail pour la session d'agent "
                       "(ni projet lié, ni espace de conversation)")
    import os

    if os.environ.get("HERMES_CHAT_HARNAIS", "0").strip().lower() not in (
            "1", "true", "oui", "on"):
        return False, ("harnais du chat désactivé par défaut — "
                        "HERMES_CHAT_HARNAIS=1 pour le réactiver, "
                        "sinon l'onglet Agent reste l'accès direct à l'agent")

    if os.environ.get("HERMES_HARNAIS", "1").strip().lower() in (
            "0", "false", "non", "off"):
        return False, "harnais coupé par HERMES_HARNAIS"

    from backend.ral.adapters.prerequis_harnais import verifier

    etat = verifier()
    return (True, "") if etat.pret else (False, etat.explication())


async def repondre(
    message: str, *, project_id: str, project_root: str,
    modele: str = "", amorce: str = "",
    delai: float = 0.0, conversation_id: str = "",
    bail: Any = None, reglage: Optional[dict] = None,
    cle: str = "", exiger_modele: bool = False,
) -> tuple[AsyncIterator[Morceau], Verdict]:
    """Sert un tour de conversation par la session du projet.

    Rend un itérateur de morceaux **et** un verdict que l'appelant lira une
    fois l'itérateur épuisé : le verdict n'est renseigné qu'à la fin, parce
    que `stopReason` et l'usage n'arrivent qu'avec le résultat JSON-RPC —
    jamais dans les notifications qui portent le texte.
    """
    from backend.ral.adapters.sessions_de_mission import registre

    pont = _Pont()
    if delai <= 0:
        # Le defaut n'est plus une constante locale : 900 s en dur ici
        # coupait une conversation au quart quand l'operateur avait porte
        # `HERMES_AGENT_TIMEOUT_S` a 3600 pour ses missions.
        from backend.execution.task_executor import budget_du_tour

        delai = budget_du_tour()

    verdict = Verdict(model=modele)
    # `cle` : une session autre que celle de la conversation — le tour
    # cloud a la sienne (`cloud_par_agent.cle_de_session`).
    cle = cle or cle_de(project_id, conversation_id)
    fini = object()

    async def _tour() -> None:
        from backend.runtime import relais_agent

        try:
            with relais_agent.pendant_le_tour(cle, bail, reglage):
                tour = await registre().tour(
                    cle, project_root, message, amorce=amorce, modele=modele,
                    delai=delai, au_fil_de_l_eau=pont.emettre,
                    **({"exiger_modele": True} if exiger_modele else {}))
                verdict.abouti = tour.abouti
                verdict.erreur = tour.erreur or tour.echec_de_l_agent
                verdict.jetons_entree = tour.jetons_entree
                if not tour.abouti and not tour.texte.strip():
                    # Un tour sans texte ne doit pas ressembler à une réponse
                    # vide : l'utilisateur croirait le modèle laconique alors
                    # que la session a échoué.
                    pont.file.put_nowait(Morceau(
                        kind="error",
                        text=tour.erreur or f"Hermes s'est arrêté avant de répondre : repose ta question ({tour.stop or 'sans raison donnée'})."))
        except Exception as erreur:  # noqa: BLE001 - dit, jamais avalé
            logger.warning("harnais de conversation en échec", exc_info=True)
            verdict.erreur = f"{type(erreur).__name__}: {erreur}"
            pont.file.put_nowait(Morceau(kind="error", text=verdict.erreur))
        finally:
            pont.file.put_nowait(fini)

    tache = asyncio.create_task(_tour())

    async def _flux() -> AsyncIterator[Morceau]:
        try:
            while True:
                element = await pont.file.get()
                if element is fini:
                    return
                yield element
        finally:
            # Le client a pu raccrocher. Le tour, lui, continue côté agent —
            # l'interrompre ici perdrait un travail déjà engagé, et la
            # session le gardera pour le tour suivant.
            if not tache.done():
                logger.debug("flux de conversation abandonné avant la fin")

    return _flux(), verdict


def commandes_de(project_id: str, conversation_id: str = "") -> list[dict]:
    """Les slash commands de la session ouverte pour ce projet, `[]` si
    aucune ne l'est encore — interrogeable hors d'un tour, pour qu'un menu
    de commandes puisse se peupler avant le premier message (HOS-138 bis)."""
    from backend.ral.adapters.sessions_de_mission import registre

    return registre().commandes_de(cle_de(project_id, conversation_id))


def fenetre_de(modele: str) -> int:
    """La fenêtre réellement servie, pour l'indicateur de contexte.

    Lue depuis le catalogue plutôt qu'estimée : `num_ctx` y est mesuré par
    modèle, et l'endpoint `/v1` qu'emprunte l'agent ne le transporte pas —
    c'est le Modelfile qui décide, et le catalogue qui l'enregistre.
    """
    try:
        from backend.core.config import load_models_config
        from backend.runtime.llamacpp_catalog import context_ceiling

        # Un modèle llama.cpp est chargé au plafond de son tag (`resolve_profile`, 2026-10-22) : le
        # `num_ctx` d'un rôle n'est plus ce qui est servi, et l'indicateur mentirait en le lisant.
        servi = context_ceiling(modele)
        if servi:
            return int(servi)
        for spec in (load_models_config().get("roles") or {}).values():
            if spec.get("model") == modele:
                return int(spec.get("num_ctx") or 0)
        # Un profil llama.cpp qu'aucun rôle ne porte (le modèle des routines,
        # par exemple) a quand même sa fenêtre mesurée. Sans elle, `servir`
        # retombait sur le défaut du client : saluki-27b a été servi à 8192
        # le 2026-10-21 et l'agent a refusé (minimum 64k).
        from backend.runtime.llamacpp_catalog import _catalog

        entree = _catalog().get(modele) or {}
        return int(entree.get("context") or 0)
    except Exception:  # pragma: no cover - catalogue illisible
        logger.debug("fenêtre inconnue pour %r", modele, exc_info=True)
    return 0
