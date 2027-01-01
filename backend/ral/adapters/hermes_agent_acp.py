"""Hermes Agent tenu ouvert, au lieu d'être relancé à chaque tâche (HOS-137).

`hermes_agent_cli.py` lance `cli.py` en sous-processus **jeté après chaque
tâche**. Aucun état ne survit — et l'agent implémente pourtant, dans ses
134 modules :

* `context_compressor.py` / `conversation_compression.py` — compression
  automatique de la fenêtre pour les conversations longues ;
* `background_review.py` — fork l'agent après chaque tour pour évaluer ce
  qui vient d'être fait ;
* `curator.py` — maintenance des skills en tâche de fond ;
* `memory_manager.py` — orchestration des fournisseurs de mémoire ;
* `verification_stop.py` — garde de fin de tour sur les éditions de code.

Aucune des quatre premières ne peut s'appliquer à un processus qui meurt
après un tour : il n'y a ni conversation longue à compresser, ni tour
précédent à relire, ni session où le curator puisse tourner. Elles ne sont
pas absentes, elles sont **inatteignables**.

## Ce que ce module change

Une session ACP tenue ouverte, sur laquelle on envoie des tours successifs.
Mesuré le 2026-08-21, huit tours dans une même session : deux témoins
ancrés, l'un au **premier** tour et l'autre au **milieu**, tous deux
restitués au huitième. Interrogé sur son propre état, l'agent déclare
16 messages et **29 176 / 131 072 jetons (22,3 %)**.

Les deux témoins comptent, pas un seul : llama.cpp, en décalage de
contexte, conserve le début et évince le milieu. Un témoin de début aurait
donc pu survivre à une perte de mémoire réelle.

## Deux pièges, tous deux mesurés

**Le texte de la réponse n'est pas dans le résultat JSON-RPC.** Celui-ci ne
porte que `stopReason` et `usage`. Le texte arrive par des notifications
`session/update` de type `agent_message_chunk`, le raisonnement par
`agent_thought_chunk` — mesuré : 256 morceaux de pensée pour 7 de réponse
sur une question triviale. Une première sonde qui ignorait les
notifications a conclu « la session ne tient pas » alors qu'elle tenait.

**L'interpréteur est celui de l'AGENT, jamais `sys.executable`.** La lib
`acp` vit dans son venv, et les deux environnements sont séparés à dessein
depuis HOS-103 : c'est ce qui empêche un `hermes update` de changer l'arbre
de dépendances de Hermes OS.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import contextlib
import os
import re
import subprocess
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from backend.core.venvs import python_de_l_agent
from backend.security import surveillance_flux
from backend.security.sous_processus import (
    GROUPE_PROPRE, environnement_minimal, terminer_groupe_async)
from typing import Any, Optional

logger = logging.getLogger("hermes_os.ral.acp")

#: Les variantes de `session/update` que `morceau` sait traduire. Toute autre était rendue en `"", "", None`, donc
#: perdue sans trace : une mise à jour de l'agent qui ajoute une variante (plan, usage…) passait inaperçue.
_VARIANTES_CONNUES = frozenset({
    "agent_message_chunk", "agent_thought_chunk", "available_commands_update", "tool_call", "tool_call_update",
    # Connue et laissée de côté : la jauge de contexte du chat se lit dans la conversation (`compaction.py`), pas ici.
    "usage_update",
})
_variantes_inconnues: dict[str, int] = {}


def _noter_variante_inconnue(genre: str) -> None:
    """Compte la variante, et ne la journalise qu'à sa première apparition (un tour en émet des centaines)."""
    premiere = genre not in _variantes_inconnues
    _variantes_inconnues[genre] = _variantes_inconnues.get(genre, 0) + 1
    if premiere:
        logger.warning("session/update inconnue de Hermes OS : %r (ignorée ; voir variantes_inconnues())", genre)


def variantes_inconnues() -> dict[str, int]:
    """Les variantes `session/update` reçues et ignorées depuis le démarrage, avec leur nombre."""
    return dict(_variantes_inconnues)

#: Combien de lignes du journal de l'agent on garde sous la main. Assez pour
#: qu'un blocage soit explicable — le diagnostic du 21 août tenait dans les
#: quatre dernières —, assez peu pour ne pas retenir une session entière.
LIGNES_DE_JOURNAL = 200

#: Un tour d'agent sur du travail réel : plusieurs inférences, des appels
#: d'outils, parfois une compression. Même ordre de grandeur que
#: `_HERMES_AGENT_TIMEOUT_S`, pour la même raison mesurée.
DELAI_TOUR_S = 900.0
DELAI_ETABLISSEMENT_S = 120.0
#: Passé le délai d'un tour, une génération qui produit encore n'est pas
#: coupée : elle l'est seulement après ce silence (aucun octet de
#: llama-server, aucune ligne de l'agent)…
SILENCE_TOLERE_S = 180.0
#: …et au plus tard à ce multiple du délai. Mesuré le 2026-10-07 : le 27B
#: rédigeait `index.html` à 17 jetons/s sur un prompt de 50 k jetons, 12 000
#: jetons produits en 15 min ; coupé net à 900 s, alors qu'il avançait.
PLAFOND_PROLONGATION = 3.0


#: Le lanceur vit à côté de ce module et s'exécute avec l'interpréteur de
#: **l'agent**, pas celui de Hermes OS.
LANCEUR = Path(__file__).with_name("lanceur_agent.py")


#: Hermes Agent 0.22 se relance de lui-même dans l'interpréteur « géré » dès
#: que `sys.executable` n'en est pas un (`hermes_cli.venv_sync.prepare_launch`).
#: Lancé par le vieux `venv/bin/python` (3.11), l'agent faisait `execv` vers
#: `-c "runpy.run_path('…/acp_adapter')"` : le lanceur et ses gardes sautaient,
#: puis `ImportError: attempted relative import` — « initialize : flux fermé
#: par l'agent (code 1) », donc ni chat ni Factory (constaté le 2026-10-28).
#: On interroge donc l'agent sur son interpréteur et son `site-packages`.
_SONDE_INTERPRETEUR = (
    "import sys, json; sys.path.insert(0, sys.argv[1]); from pathlib import Path; "
    "from pm.environments import selected_venv, site_packages; "
    "from hermes_cli._launchers import resolve_store_python; r = Path(sys.argv[1]); "
    "py = resolve_store_python(r); "
    "print(json.dumps({'python': str(py) if py else '', "
    "'site_packages': str(site_packages(selected_venv(r)))}))"
)
_INTERPRETEURS: dict[str, tuple[Path, str]] = {}


def interpreteur_de_l_agent(racine: Path, repli: Path) -> tuple[Path, str]:
    """(interpréteur, site-packages) sous lesquels l'agent se lance sans se relancer.

    Un agent qui ne sait pas répondre (version antérieure à 0.22, sonde en
    échec) garde l'ancien venv : le repli est annoncé, pas silencieux.
    """
    cle = str(racine)
    if cle in _INTERPRETEURS:
        return _INTERPRETEURS[cle]
    try:
        sortie = subprocess.run(
            [str(repli), "-c", _SONDE_INTERPRETEUR, str(racine)],
            capture_output=True, text=True, timeout=60, check=True,
            # Même dossier de données que le lancement : sinon, sous Windows, la réponse vaut pour un autre agent.
            env=environnement_minimal(), encoding="utf-8", errors="replace",
        ).stdout.strip().splitlines()[-1]
        donnees = json.loads(sortie)
        python = Path(donnees["python"]) if donnees["python"] else None
        if python is not None and python.is_file() and Path(donnees["site_packages"]).is_dir():
            _INTERPRETEURS[cle] = (python, donnees["site_packages"])
            return _INTERPRETEURS[cle]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as exc:
        logger.warning("interpréteur géré de l'agent illisible (%s) : repli sur %s", exc, repli)
    # Pas de mémoire du repli : un agent mis à jour entre-temps doit être relu.
    return repli, ""


#: `/c/Users/x`, `/cygdrive/c/...`, `/mnt/c/...` — un lecteur Windows dans
#: la graphie POSIX. Une seule lettre, sans quoi `/etc/passwd` deviendrait
#: un lecteur `E:` et un chemin système passerait pour un disque.
_LECTEUR_POSIX = re.compile(r"^/(?:(?:cygdrive|mnt)/)?([a-zA-Z])(/.*)?$")


def _depuis_msys(chemin: str) -> str:
    """Traduit un chemin Git Bash en chemin Windows, sinon rend l'entrée.

    L'agent fait passer ses outils fichier par Git Bash sous Windows et
    produit donc naturellement `/c/Users/...`. Sans cette traduction, la
    frontière du workspace résolvait ce chemin contre la racine du lecteur
    et obtenait un `C:` suivi d'un segment `c` parasite — hors du
    workspace, donc refusé.

    Mesure du 2026-08-21 : trois refus consécutifs sur une écriture
    parfaitement légitime, dans le workspace confié. L'agent a fini par
    contourner, mais un faux refus coûte autant qu'une fuite — à ceci près
    qu'il se voit.

    La traduction ne relâche rien : `is_relative_to` s'applique ensuite au
    chemin traduit, donc la forme POSIX d'un dossier système reste refusée
    exactement comme sa forme Windows.
    """
    correspondance = _LECTEUR_POSIX.match(chemin or "")
    if not correspondance:
        return chemin
    lecteur = correspondance.group(1).upper()
    reste = (correspondance.group(2) or "").replace("/", chr(92))
    return f"{lecteur}:{reste or chr(92)}"


def _racine_agent() -> Path:
    base = os.environ.get("HERMES_HOME")
    if base:
        return Path(base) / "hermes-agent"
    return Path.home() / ".hermes" / "hermes-agent"


#: Formulations d'échec de Hermes Agent (`agent/turn_failure_copy.py`),
#: stables d'une version à l'autre parce qu'elles sont montrées à
#: l'utilisateur. Cherchées en tête de texte seulement : une vraie réponse
#: qui citerait l'une d'elles plus loin reste une réponse.
_SIGNATURES_D_ECHEC = (
    "Hermes couldn't shrink",
    "has grown too long for",
    "has grown too large to send",
    "automatic shrinking is turned off",
    "Hermes hit repeated errors",
    "Hermes hit an internal error",
    "Hermes was shutting down",
    "The model's reply was cut off before it finished",
    "spent all of its output budget thinking",
    "I ran out of steps for this turn",
    "Your message is saved. Send `continue`",
    "Your request was not processed.",
    "This turn did not complete.",
)


@dataclass
class Tour:
    """Ce qu'un tour a produit, séparé comme l'agent le sépare."""

    texte: str = ""
    pensee: str = ""
    stop: str = ""
    #: **Cumulatif sur la session**, pas l'occupation de la fenêtre — c'est
    #: la somme des jetons d'entrée de chaque appel au fournisseur. Lu comme
    #: une occupation, il affichait 133 687 là où l'agent déclarait 29 176 :
    #: quatorzième défaut de mesure de ce projet, même famille que les
    #: treize précédents. Pour l'occupation réelle, la commande `/context`
    #: de l'agent est la source.
    jetons_entree: int = 0
    jetons_sortie: int = 0
    erreur: str = ""

    @property
    def echec_de_l_agent(self) -> str:
        """Le texte est-il le message d'échec de l'agent, pas une réponse ?

        L'adaptateur ACP de Hermes Agent termine **tout** tour par
        `end_turn`, échec compris : le `failure_reason` qu'il calcule ne
        traverse pas ACP, seul son texte d'excuse arrive. Mesuré le
        2026-09-30 : « This conversation has grown too long for
        lfm2.5-8b-a1b-128k to read… » rangé comme résultat de la tâche
        « Validation finale », mission comptée 6/6.
        """
        tete = self.texte.strip()[:400]
        return next((s for s in _SIGNATURES_D_ECHEC if s in tete), "")

    @property
    def abouti(self) -> bool:
        """`end_turn`, du texte, et ce texte n'est pas un échec de l'agent.

        Ni l'un ni l'autre seul ne suffit : un tour interrompu peut porter
        du texte partiel, et un tour vide peut s'annoncer terminé.
        """
        return (self.stop == "end_turn" and bool(self.texte.strip())
                and not self.echec_de_l_agent)


async def _consigner_sequence(session: "SessionAgent", turn_id: str,
                              collecte: list, tour: "Tour") -> None:
    """La suite d'outils du tour, gardée pour la découverte de Skills
    (§9.3 item 22).

    Ici parce que c'est le seul point que missions et conversation
    traversent toutes deux, et qu'avant cet item la suite y passait sans
    que rien ne la retienne. Observation seule : le tour est déjà fini,
    rien n'est rendu à l'agent, et une écriture qui échoue ne change pas
    le tour qu'elle décrit.
    """
    try:
        from backend.runs.correlation import run_courant
        from backend.skills import decouverte

        appels = decouverte.appels_du_tour(collecte)
        await asyncio.to_thread(
            decouverte.consigner, session_acp=session.session_id or "",
            turn_id=turn_id or "", run_id=run_courant(),
            workspace=session.cwd or "", appels=appels, abouti=tour.abouti)
    except Exception:  # noqa: BLE001 - une mesure ne casse pas un tour
        logger.warning("séquence d'outils non consignée", exc_info=True)


def _publier_appel_outil(session: "SessionAgent", genre: str, outils: list,
                         maj: dict) -> None:
    """Un appel d'outil **réel** de Hermes Agent, rattaché au run qui le porte.

    Hermes OS ne choisit pas les outils de l'agent et n'en rejoue aucun :
    il regarde passer ce que l'agent annonce lui-même par ACP
    (`tool_call`, puis `tool_call_update` terminal) et le rend visible à
    la vue d'exécution. C'est la seule source qui distingue un outil
    *appelé* d'un outil *prévu* — `tools_invoked` reste vide sur ce chemin
    depuis G-11, et c'est honnête : il ne voit pas l'intérieur de l'agent.

    Observation seule, et jamais au prix du tour : rien n'est rendu à
    l'agent, et une publication qui échoue est avalée.
    """
    try:
        from backend.core.audit_log import redact
        from backend.core.event_hub import get_event_hub
        from backend.runs.correlation import run_courant

        identifiant = str(maj.get("toolCallId") or "")
        for appel in outils:
            fonction = appel.get("function") or {}
            nom = str(appel.get("name") or fonction.get("name") or "outil")
            arguments = appel.get("arguments") if "arguments" in appel else fonction.get("arguments")
            charge = {
                "name": nom,
                "tool_call_id": identifiant or str(appel.get("id") or ""),
                "kind": str(maj.get("kind") or ""),
                "arguments": redact(arguments or {}),
                "session_acp": session.session_id or "",
                "run_id": run_courant(),
                "source": "hermes-agent/acp",
            }
            if genre == "outil_fin":
                charge["status"] = str(maj.get("status") or "completed")
                charge["result"] = redact(str(appel.get("result") or ""))[:2000]
            get_event_hub().publish(
                "agent.tool.started" if genre == "outil_debut" else "agent.tool.completed",
                charge)
    except Exception:  # noqa: BLE001 - une observation ne casse pas un tour
        logger.debug("appel d'outil non publié", exc_info=True)


def _arguments_outil(maj: dict) -> dict:
    """Les arguments d'un appel d'outil, sans jamais en inventer.

    `rawInput` est la source directe quand l'agent la fournit
    (`build_tool_start`, `hermes-agent/acp_adapter/tools.py`, ne la remplit
    que pour un outil inconnu de son catalogue d'affichage). À défaut, le
    seul autre champ structuré est `locations` — les chemins que l'appel
    touche, ce qui reste la donnée la plus utile à montrer pour un outil
    poli (lecture/écriture de fichier).
    """
    brut = maj.get("rawInput")
    if isinstance(brut, dict):
        return brut
    chemins = [bloc.get("path") for bloc in (maj.get("locations") or [])
               if isinstance(bloc, dict) and bloc.get("path")]
    return {"path": chemins[0]} if chemins else {}


def _resultat_outil(maj: dict) -> str:
    """Le résultat d'un outil terminé, en texte, à partir de ce que la
    complétion porte réellement — jamais une reconstruction.

    `content` est le rendu que l'agent a choisi (texte, diff, terminal) ;
    `rawOutput` ne l'accompagne que pour un outil sans rendu dédié
    (`build_tool_complete`). Une chaîne vide quand ni l'un ni l'autre ne
    porte rien est un résultat honnête, pas une absence de mesure.
    """
    morceaux: list[str] = []
    for bloc in (maj.get("content") or []):
        if not isinstance(bloc, dict):
            continue
        genre_bloc = bloc.get("type")
        if genre_bloc == "content":
            interieur = bloc.get("content") or {}
            if isinstance(interieur, dict) and interieur.get("text"):
                morceaux.append(str(interieur["text"]))
        elif genre_bloc == "diff":
            morceaux.append(f"{bloc.get('path', '')} modifié")
        elif genre_bloc == "terminal":
            morceaux.append(f"terminal {bloc.get('terminalId', '')}")
    if morceaux:
        return "\n".join(morceaux)
    brut = maj.get("rawOutput")
    return str(brut) if brut is not None else ""


def _commandes_depuis(maj: dict) -> list[dict]:
    """Les commandes d'une notification `available_commands_update`.

    Le champ arrive en camelCase sur le fil (meme convention que
    `sessionUpdate`/`toolCallId` deja geres ici) ; `acp_adapter/commands.py`
    (agent) construit chaque entree comme
    `AvailableCommand(name=..., description=..., input=UnstructuredCommandInput(hint=...))`
    — `hint` n'existe que si `input` est present, jamais fabrique ici.
    """
    brutes = maj.get("availableCommands")
    if brutes is None:
        brutes = maj.get("available_commands")
    resultat = []
    for c in (brutes or []):
        if not isinstance(c, dict):
            continue
        entree = {"name": c.get("name", ""), "description": c.get("description", "")}
        indice = c.get("input")
        if isinstance(indice, dict) and indice.get("hint"):
            entree["hint"] = indice["hint"]
        resultat.append(entree)
    return resultat


def _surveiller(session: "SessionAgent", texte: str) -> None:
    """Faire passer un morceau de sortie devant la surveillance (HOS-218).

    Ne lève pas et ne coupe pas : le module l'a toujours dit — il
    rapporte, la décision appartient à l'appelant. Ici l'appelant est une
    session longue, et couper le processus au milieu d'un tour laisserait
    une mission dans un état que personne ne sait lire.

    Ce qu'on fait est donc : journaliser en `error`, publier, et **marquer
    la session**. `_echanger` refuse ensuite d'en tirer un résultat — une
    fuite constatée ne doit pas continuer d'alimenter le Ledger et le
    relais de contexte.
    """
    garde = getattr(session, "garde", None)
    if garde is None:
        return
    alerte = garde.bloc(texte)
    if alerte is None:
        return
    session.fuite = alerte
    logger.error("fuite détectée dans la sortie de l'agent : %s — %s",
                 alerte.motif.value, alerte.detail)


#: Les sessions ACP dont l'agent vit encore, par identifiant. C'est l'étiquette
#: `hermes-task-id` des conteneurs du terminal isolé : ce qui n'y figure plus
#: n'a plus de propriétaire (`runtime/terminaux_docker.py`, 2026-10-21 : deux
#: conteneurs de 12 h et 30 h, 8 Go de RAM promis chacun).
_SESSIONS_VIVANTES: dict[str, Any] = {}

#: Nos numéros de requête sont des entiers : ce préfixe ne peut pas se confondre avec celui d'un tour.
_ORIENTATION = "consigne-"
#: Ce que l'agent répond à `/steer` (`acp_adapter/commands.py`, `_cmd_steer`), envoyé comme du texte de réponse.
_ACCUSES_DE_CONSIGNE = ("⏩ Steer queued for the active turn", "No active turn — queued for the next turn")


def _profil_pour_role(toolsets: tuple[str, ...], *, sans_memoire: bool = False) -> str:
    """Le dossier du profil gouverné d'un rôle ; « » si le profil ne peut pas être écrit (la session garde le profil partagé)."""
    try:
        from backend.ral.adapters.lanceur_agent import profil_pour_role

        return profil_pour_role(toolsets, sans_memoire=sans_memoire)
    except Exception:  # noqa: BLE001 — jamais une raison de ne pas ouvrir la session
        logger.warning("profil de rôle non écrit (%s) : profil partagé", ",".join(toolsets), exc_info=True)
        return ""


def _variables_terminal_local(cwd: str) -> dict[str, str]:
    """`{HERMES_OS_TERMINAL_MODE: local_aegis}` si le projet qui couvre `cwd` a été
    marqué de confiance par l'opérateur, sinon rien. Le moindre doute (projet non
    autorisé, base illisible) laisse le terminal isolé."""
    try:
        from backend.projects.store import get_project_store

        if get_project_store().mode_terminal_du_dossier(cwd) == "local_aegis":
            logger.warning("session ACP dans %s : terminal LOCAL sous Aegis (projet de confiance)", cwd)
            return {"HERMES_OS_TERMINAL_MODE": "local_aegis"}
    except Exception:  # noqa: BLE001
        logger.warning("mode de terminal du projet illisible pour %s : isolé", cwd, exc_info=True)
    return {}


def session_vivante(session_id: str) -> Any:
    """La session ACP de cet identifiant, si ce processus la tient."""
    return _SESSIONS_VIVANTES.get(session_id)


def sessions_vivantes() -> set[str]:
    """Identifiants des sessions dont le processus agent tourne encore."""
    return {sid for sid, session in list(_SESSIONS_VIVANTES.items())
            if getattr(getattr(session, "proc", None), "returncode", 1) is None}


@dataclass
class SessionAgent:
    """Une session ACP vivante. Un processus, plusieurs tours."""

    session_id: str = ""
    cwd: str = ""
    proc: Any = None
    compteur: int = 0
    #: Terminal et fichiers de l'agent sur la machine (projet de confiance) :
    #: ses chemins y sont ceux de l'hôte, pas `/workspace`.
    terminal_local: bool = False
    #: Les volumes de lecture montés à l'ouverture (`dossiers_lecture`).
    dossiers_lecture: tuple[str, ...] = ()
    #: Les commandes suspendues dans le tour en cours, avec leur demande : ce
    #: qu'il faut pour qu'un refus vaille jusqu'à la fin du tour (`refusee_dans_ce_tour`).
    portes_du_tour: dict[str, str] = field(default_factory=dict)
    #: Les commandes que `/security/gate` vient de laisser passer : l'agent repose ensuite sa propre question sur les
    #: plus risquées, la réponse est déjà connue (`acp_bridge`).
    commandes_accordees: set[str] = field(default_factory=set)
    #: Les consignes parties en plein tour (`orienter`), jusqu'à ce que l'agent dise les avoir reçues.
    consignes: list[str] = field(default_factory=list)
    #: La clé du registre (`conversation:<id>`, `projet:<id>`…) : le mode d'accord de la conversation s'y lit.
    cle: str = ""
    verrou: Any = field(default=None)
    #: Les dernières lignes de la sortie d'erreur de l'agent. Jeter ce flux
    #: dans `DEVNULL` a rendu invisible, une séance entière durant, un
    #: blocage que ses quatre dernières lignes expliquaient.
    journal: Any = field(default_factory=lambda: deque(maxlen=LIGNES_DE_JOURNAL))
    #: La surveillance de flux de cette session (HOS-218, branchée en A-2).
    #:
    #: Une par session, et pas une par tour : `SurveillanceFlux` garde un
    #: report de 512 caractères entre deux blocs, et c'est précisément ce
    #: qui attrape un secret coupé en deux par la fragmentation du flux.
    #: La recréer à chaque tour jetterait ce report.
    garde: Any = None
    #: Le témoin planté dans l'environnement de cette session.
    canary: str = ""
    #: L'alerte, si une fuite a été constatée. Une session marquée ne
    #: rend plus de résultat : ce qu'elle produirait porterait le secret.
    fuite: Any = None
    #: Le modèle actuellement servi par la session. Retenu pour ne pas
    #: rebasculer à chaque tour sur un modèle déjà en place : chaque bascule
    #: reconstruit l'agent côté Hermes Agent.
    modele: str = ""
    #: Vrai quand l'agent a retrouve la session demandee, faux quand il en a
    #: recree une. La difference est invisible dans le protocole et decisive
    #: pour l'appelant : une reprise garde le contexte, une recreation non.
    reprise: bool = False
    _lecteur: Any = None
    #: Nom/arguments d'un appel d'outil ACP en cours, par `toolCallId` —
    #: peuple a `tool_call`, consomme a `tool_call_update` (G-43/G-44).
    #: `build_tool_complete` (hermes-agent/acp_adapter/tools.py) ne repete
    #: ni le titre ni les arguments a la completion : sans ce cache, un
    #: outil termine sans nom a montrer.
    appels_outils_en_cours: dict = field(default_factory=dict)
    #: La vigie de boucles d'outils du tour en cours (§9.3 Lot E, item 27),
    #: neuve à chaque `_prompt` : relire un fichier d'une tâche à l'autre
    #: est le travail normal d'une mission, pas une boucle.
    vigie_boucles: Any = None
    #: Les slash commands que l'agent annonce (`/help`, `/model`, `/compress`,
    #: ...), tenues a jour par `_echanger` a chaque `available_commands_update`
    #: (HOS-138 bis). L'agent en emet une des l'ouverture de session et apres
    #: chaque tour ; sans ce champ, la liste n'existait que dans la
    #: notification elle-meme et rien ne la retenait entre deux tours.
    commandes_disponibles: list = field(default_factory=list)
    #: Le rappel au fil de l'eau du tour qui attend une réponse de l'agent,
    #: posé le temps d'une requête de l'agent (`_repondre`) : c'est par lui
    #: qu'une permission suspendue par Aegis s'annonce dans le Chat
    #: (`acp_bridge`, `annonce_accord`). `None` hors de ce cas.
    observateur: Any = None
    #: Le tour qui écoute, pour toute sa durée. `observateur` ne vaut que le temps
    #: d'une requête de l'agent ; une commande suspendue par le crochet n'en est pas une.
    ecoute: Any = None
    #: Le tour a été interrompu (`annuler`) : une permission qui attend
    #: l'opérateur cesse d'attendre. Sans lui, un Stop pendant une demande
    #: d'accord laissait la porte attendre jusqu'à dix minutes. Remis à
    #: faux à chaque tour.
    interrompu: bool = False

    def derniers_signes(self, n: int = 4) -> str:
        """Ce que l'agent disait juste avant de se taire."""
        return " | ".join(list(self.journal)[-n:])
    #: Ou la sortie de l'agent est archivee, ou None quand on ne
    #: peut pas ecrire. Voir `_archiver` pour la mesure.
    journal_fichier: Any = None


#: Taille du tampon de lecture des flux de l'agent.
#:
#: `asyncio` en donne 65536 par defaut, et `readline()` leve alors
#: `ValueError: Separator is found, but chunk is longer than limit` des
#: qu'une ligne depasse cette taille. Le tour est perdu, sans que rien
#: n'indique que le contenu etait la, entier, de l'autre cote du tube.
#:
#: Mesure du 2026-08-24, campagne Projet360 §12 :
#:
#:     harnais : tour non abouti [1 d'affilee] ValueError: Separator is
#:     found, but chunk is longer than limit
#:     dernier signe : API call #284 ... in=43141 out=29 total=43170
#:
#: Le protocole ACP transporte **une notification JSON-RPC par ligne**, et
#: ces notifications portent le contenu des fichiers lus, les resultats
#: d'outils et les reponses du modele. Quarante mille jetons de contexte
#: produisent sans peine une ligne de plus de 64 Kio.
#:
#: Huit mebioctets : trois ordres de grandeur au-dessus de ce qui a echoue,
#: et negligeable en memoire face aux 220 Mio qu'une session d'agent
#: occupe deja. Ce tampon n'est pas alloue d'avance — c'est un plafond,
#: pas une reservation.
TAMPON_FLUX = 8 * 1024 * 1024


async def _pourquoi_ferme(session: SessionAgent) -> str:
    """Ce qu'on peut dire de plus qu'« il est parti ».

    ## Ce qui manquait

    Mesuré sur la campagne du 2026-08-25 : **3 tours perdus sur 40 tâches**,
    toujours la même signature. Le journal de l'agent montrait un tour
    terminé proprement —

        Turn ended: reason=text_response(finish_reason=stop) api_calls=12/90

    — puis plus rien, dans la même seconde. Hermes OS constatait « flux
    fermé par l'agent » et n'en savait pas davantage. Impossible de
    distinguer un processus tué faute de mémoire, un plantage, ou une sortie
    volontaire : trois causes, trois remèdes, aucun moyen de trancher.

    Le journal de l'agent (HOS-157) donne ce qu'il a **dit** ; il ne donne
    pas comment il est **mort**. Le code de sortie le dit, et il ne coûte
    qu'une attente bornée.

    ## Ce que le code de sortie apprend

    `0` — l'agent a décidé de s'arrêter, et c'est alors un défaut de
    protocole : il devait rendre son résultat avant. `-9` / `137` sur un
    Unix, ou un code élevé sous Windows, désignent une terminaison
    extérieure — mémoire, superviseur. Autre chose est un plantage, et la
    trace vit dans `journaux-agents/` sous `HERMES_HOME`.

    N'attend qu'une seconde : le tour est déjà perdu, et faire patienter
    l'appelant pour un diagnostic serait payer deux fois.
    """
    try:
        code = await asyncio.wait_for(session.proc.wait(), timeout=1.0)
    except (asyncio.TimeoutError, ProcessLookupError):
        return " — le processus vit encore, il a fermé sa sortie seul"
    except Exception:  # noqa: BLE001 - un diagnostic ne casse rien
        return ""

    lecture = {0: "sortie volontaire, sans avoir rendu son résultat",
               1: "erreur non rattrapée"}.get(code, "terminaison extérieure")
    return f" — processus terminé (code {code} : {lecture})"


def _point_d_acces_local() -> str:
    """L'endpoint `/v1` du llama-server géré, depuis les réglages — une
    seule source pour le port, celle de `LlamaServerManager`."""
    from backend.core.config import get_settings

    s = get_settings()
    return f"http://{s.llamacpp_host}:{s.llamacpp_port}/v1"


def _dossier_des_competences() -> Optional[Path]:
    """Ou l'agent range ses competences, ou None si on ne sait pas.

    Hors de tout workspace de mission, par nature : une competence sert
    toutes les missions, elle n'appartient a aucune.
    """
    base = os.environ.get("HERMES_HOME")
    try:
        racine = Path(base) if base else Path.home() / ".hermes"
        return (racine / "hermes-agent" / "skills").resolve()
    except (OSError, ValueError):
        return None


#: Rotation du journal d'un workspace, à l'ouverture d'une session.
JOURNAL_MAX_OCTETS = 5 * 1024 * 1024


def _fichier_de_journal(cwd: str):
    """Ou archiver la sortie de l'agent, ou None si on ne peut pas.

    Hors du workspace : relevé du 2026-11-06 sur 1266 lectures, 46 % des
    caractères lus par les agents étaient leur propre `.hermes/agent.log`
    (100 Ko par lecture, 81 % des lectures des sous-agents), trouvé parce que
    la recherche signale les correspondances dans les fichiers cachés.
    Un dossier par workspace, rangé sous `HERMES_HOME`, pour que l'enquête
    d'une campagne garde le journal de cette campagne.
    """
    try:
        depot = Path(cwd).resolve()
        empreinte = hashlib.sha256(str(depot).encode()).hexdigest()[:10]
        base = os.environ.get("HERMES_HOME")
        racine = Path(base) if base else Path.home() / ".hermes"
        dossier = racine / "journaux-agents" / f"{depot.name}-{empreinte}"
        dossier.mkdir(parents=True, exist_ok=True)
        chemin = dossier / "agent.log"
        # Hors du workspace, plus rien ne l'efface avec le projet : un cran de
        # rotation borne chaque dossier sans perdre la dernière campagne.
        if chemin.exists() and chemin.stat().st_size > JOURNAL_MAX_OCTETS:
            chemin.replace(dossier / "agent.log.1")
        return chemin
    except (OSError, ValueError):
        # `ValueError` aussi : un octet nul dans le chemin la leve, et cette
        # fonction est appelee a **l'ouverture d'une session**. Laisser
        # remonter empecherait d'ouvrir la session au motif qu'on ne sait pas
        # ou ecrire son journal — le confort d'enquete ferait tomber le
        # travail qu'il sert a observer.
        return None


def _archiver(session: SessionAgent, texte: str) -> None:
    """Ecrire une ligne du journal de l'agent, au mieux et sans lever.

    ## Pourquoi ce fichier existe

    La sortie d'erreur de l'agent partait dans un `deque` borne et un
    `logger.debug` que personne n'active. Mesure du 2026-08-24, sur une
    campagne de quinze heures : **une seule ligne de l'agent** dans tout le
    journal de la campagne.

    Consequence concrete : impossible de savoir si l'agent avait consulte
    une competence, quel outil avait ecrit un fichier, ou pourquoi un tour
    n'aboutissait pas. Trois diagnostics de cette nuit-la ont du se faire
    par deduction sur des traces indirectes — et l'un d'eux etait faux.

    Le deque garde les dernieres lignes pour les messages d'erreur, ce qui
    reste le bon compromis en memoire. Ce fichier garde tout, ce qui est le
    bon compromis pour enqueter apres coup.

    N'echoue jamais : un disque plein doit couter un diagnostic, pas une
    campagne.
    """
    chemin = session.journal_fichier
    if chemin is None:
        return
    try:
        with io.open(chemin, "a", encoding="utf-8", errors="replace") as f:
            f.write(texte + "\n")
    except OSError:
        # Une fois suffit : reessayer a chaque ligne d'un disque plein
        # transformerait une gene en ralentissement.
        session.journal_fichier = None


class HermesAgentACP:
    """Client ACP minimal : ouvrir, envoyer des tours, fermer.

    Volontairement mince. Il ne réimplémente rien de ce que l'agent fait —
    c'est tout l'objet du chantier : les fonctionnalités vivent là-bas, ce
    module ne fait que tenir la porte ouverte.
    """

    #: Un foyer d'agent autre que celui de l'opérateur (`HERMES_HOME`).
    #: Vide : le foyer de l'environnement. Posé par le banc d'impact des
    #: Skills (§9.3 item 23), qui compare deux foyers jetables.
    foyer: str = ""
    #: Outils qu'un rôle de la Factory n'a pas à employer (posé par `sessions_de_mission`) ; le hook les refuse.
    #: Déclaré ici : lu par `getattr` sans l'être, l'attribut n'existait nulle part (test_symboles_manquants).
    outils_refuses: tuple[str, ...] = ()
    #: Suites d'outils retirées de la requête du modèle (`lanceur_agent.profil_pour_role`) : leurs schémas ne sont plus payés.
    toolsets_desactives: tuple[str, ...] = ()
    #: Sans le bloc MEMORY / USER PROFILE dans les instructions système (rôles de la Factory).
    sans_memoire: bool = False
    #: Une conversation du chat (posé par `sessions_de_mission`), pas une mission.
    chat: bool = False
    #: Les suites d'outils du tour vont à la découverte de Skills (item 22).
    #: Faux pour un banc : chaque essai a son workspace, et huit essais de la
    #: même épreuve feraient une « candidate » vue sur huit sources.
    consigner_sequences: bool = True

    def __init__(self, racine: Optional[str] = None) -> None:
        self._racine = Path(racine) if racine else _racine_agent()
        self._python = python_de_l_agent(self._racine)
        self._session: Optional[SessionAgent] = None

    def disponible(self) -> tuple[bool, str]:
        """Peut-on seulement démarrer ? Et sinon, pourquoi.

        Rendu comme un couple pour que l'appelant puisse **dire** pourquoi
        il retombe sur le mode jetable, au lieu de le faire en silence.
        """
        if not self._python.is_file():
            return False, f"interpréteur de l'agent absent : {self._python}"
        if not (self._racine / "acp_adapter").is_dir():
            return False, f"acp_adapter absent sous {self._racine}"
        return True, ""

    def _terminal_local_voulu(self, cwd: str) -> bool:
        """Le même calcul que le lanceur : un rôle en lecture reste isolé."""
        return bool(_variables_terminal_local(cwd)) and "write_file" not in self.outils_refuses

    def terminal_a_change(self) -> bool:
        """Le mode du projet n'est plus celui de la session ouverte : l'opérateur
        vient de basculer son terminal. L'environnement d'un processus ne se
        réécrit pas, seule une réouverture l'applique."""
        session = self._session
        if session is None or not session.cwd:
            return False
        return (session.terminal_local != self._terminal_local_voulu(session.cwd)
                or session.dossiers_lecture != tuple(self._dossiers_a_monter()))

    def _dossiers_a_monter(self) -> list[str]:
        """Les dossiers ouverts au chat (`sessions_de_mission` pose le drapeau : une conversation, un modèle local)."""
        # Sous Windows, « C:\\… » coupait la liste des volumes au mauvais endroit, et la porte fermait tout le terminal du chat.
        if os.name == "nt" or not getattr(self, "lecture_operateur", False):
            return []
        from backend.security import dossiers_lecture

        volumes = dossiers_lecture.volumes()
        with contextlib.suppress(OSError):
            garde = dossiers_lecture.donnees_des_competences().resolve()
            volumes.append(f"{garde}:{garde}:rw")
        # Là où l'agent range une sortie trop longue. Il monte ce dossier dans le conteneur sous `/root/.hermes`, mais annonce le chemin
        # de la machine tant que le conteneur n'est pas né : le 2026-12-25, le modèle puis son sous-agent ont cherché en rond un
        # fichier qu'ils ne pouvaient pas voir. Le même dossier, en lecture, au chemin annoncé.
        sorties = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes") / "cache" / "spillover"
        with contextlib.suppress(OSError):
            sorties.mkdir(parents=True, exist_ok=True)
            volumes.append(f"{sorties.resolve()}:{sorties.resolve()}:ro")
        return volumes

    async def ouvrir(self, cwd: str, *, reprendre: str = "") -> SessionAgent:
        """Ouvre une session, en reprenant `reprendre` si c'est possible.

        L'agent persiste ses sessions sur disque : une session survit donc
        au processus qui l'a servie, et `session/resume` la retrouve. Sans
        cela, un agent qui meurt à la section 18 d'un cahier emporte tout le
        contexte de la campagne — et le harnais ne vaudrait plus, à cet
        instant précis, que le mode jetable qu'il remplace.

        `session/resume` recrée une session neuve quand l'identifiant est
        introuvable. C'est le bon comportement et il est voulu ici : perdre
        le contexte est regrettable, refuser de travailler serait pire.
        """
        ok, raison = self.disponible()
        if not ok:
            raise RuntimeError(raison)
        canary = surveillance_flux.fabriquer_canary()
        dossiers = await asyncio.to_thread(self._dossiers_a_monter)
        python, site_packages = await asyncio.to_thread(
            interpreteur_de_l_agent, self._racine, self._python)
        proc = await asyncio.create_subprocess_exec(
            # Jamais `-m acp_adapter` directement : le lanceur interdit aux
            # sous-processus de l'agent d'hériter du canal ACP, sans quoi le
            # premier outil fichier de chaque mission bloque pour toujours.
            # Voir `lanceur_agent.py` pour la mesure.
            str(python), str(LANCEUR), str(self._racine),
            cwd=str(self._racine),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # Le workspace confié, pour le garde-fou `pre_tool_call` de
            # `config/hooks/garde_workspace.py`. Le terminal de l'agent ne
            # demande aucune permission : sans cette référence, le hook n'a
            # rien à quoi comparer et se tait.
            # HOS-218, branché en A-2 : `{**os.environ}` donne au
            # sous-processus **tout** l'environnement du parent — chaque
            # secret de la machine. Le témoin y est planté sous un nom qui
            # ressemble à un vrai secret, et sa réapparition dans la sortie
            # prouve que l'agent lit son environnement et le recrache.
            # `CUSTOM_BASE_URL` : le llama-server de Hermes OS. Sans lui, la
            # session se construisait sur `~/.hermes/config.yaml` —
            # OpenRouter, sans clé sur Omarchy, donc AuthError (mesuré
            # 2026-09-29) ; avec une clé, un tag local serait parti au cloud.
            # La surcouche gouvernée impose `provider: custom`, ceci dit où.
            # §9.3 Lot C, item 12 : liste blanche filtrée **dans le parent**,
            # avant le fork ; le lanceur refiltre dans l'enfant.
            env=surveillance_flux.environnement_avec_canary(
                environnement_minimal({
                    "HERMES_OS_WORKSPACE": str(Path(cwd).resolve()),
                    # Les outils que le rôle de la Factory n'a pas à employer :
                    # le hook les refuse (`config/hooks/garde_workspace.py`).
                    **({"HERMES_OS_OUTILS_REFUSES": ",".join(self.outils_refuses)}
                       if self.outils_refuses else {}),
                    **({"HERMES_OS_WORKSPACE_LECTURE_SEULE": "1"}
                       if "write_file" in self.outils_refuses else {}),
                    **({"HERMES_OS_PROFIL_ROLE": _profil_pour_role(self.toolsets_desactives, sans_memoire=self.sans_memoire)}
                       if self.toolsets_desactives else {}),
                    # Terminal local d'un projet de confiance : décidé par
                    # l'opérateur sur le projet, relu ici à chaque ouverture.
                    **_variables_terminal_local(cwd),
                    **({"HERMES_OS_DOSSIERS_LECTURE": json.dumps(dossiers)} if dossiers else {}),
                    # Le chat : quelqu'un regarde, la porte peut demander ; et son historique ne se réécrit pas.
                    **({"HERMES_OS_CHAT": "1"} if self.chat else {}),
                    # Le relais de Hermes OS quand le registre en a posé
                    # un (`relais_agent`), llama-server en direct sinon.
                    "CUSTOM_BASE_URL": (getattr(self, "point_d_acces", "")
                                        or _point_d_acces_local()),
                    # Lu par le lanceur avant son premier import tiers
                    # (`yaml`), puis effacé : `PYTHONPATH` reste interdit.
                    **({"HERMES_OS_SITE_PACKAGES_AGENT": site_packages}
                       if site_packages else {}),
                    **({"HERMES_HOME": self.foyer} if self.foyer else {})}),
                canary),
            # Chef de son groupe : `fermer` tue aussi sa descendance.
            **GROUPE_PROPRE,
            # Sans quoi une notification JSON-RPC de plus de
            # 64 Kio fait perdre le tour. Voir `TAMPON_FLUX`.
            limit=TAMPON_FLUX,
        )
        session = SessionAgent(cwd=cwd, proc=proc, canary=canary,
                               terminal_local=self._terminal_local_voulu(cwd),
                               dossiers_lecture=tuple(dossiers))
        # HOS-218 : une surveillance par session, pour que le report de
        # 512 caractères traverse les tours. `secrets_connus` reste vide
        # ici — l'agent tient sa propre clé, que ce lanceur ne connaît
        # pas ; le témoin, lui, suffit à dire « il lit son environnement ».
        session.garde = surveillance_flux.SurveillanceFlux(canary=canary)
        session.journal_fichier = _fichier_de_journal(cwd)
        session.verrou = asyncio.Lock()
        session._lecteur = asyncio.create_task(self._suivre_journal(session))
        self._session = session

        await self._echanger(session, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False,
                                          "writeTextFile": False},
                                   "elicitation": {"form": {}}},
        }, DELAI_ETABLISSEMENT_S, [])
        if reprendre:
            reponse = await self._echanger(
                session, "session/resume",
                {"cwd": cwd, "sessionId": reprendre, "mcpServers": []},
                DELAI_ETABLISSEMENT_S, [])
            # `session/resume` peut rendre un identifiant different du
            # demande : c'est alors qu'il n'a pas retrouve l'ancien et en a
            # cree un neuf. On lit donc ce qu'il rend, sans jamais supposer
            # que c'est celui qu'on a demande.
            rendu = (reponse.get("result") or {}).get("sessionId", "") or reprendre
            session.session_id = rendu
            session.reprise = (rendu == reprendre)
            logger.info("session ACP %s : %s (%s)",
                        "reprise" if session.reprise else "recreee", rendu, cwd)
            if session.session_id:
                _SESSIONS_VIVANTES[session.session_id] = session
                return session
            logger.warning("reprise de %s sans identifiant : on repart a neuf",
                           reprendre)

        reponse = await self._echanger(session, "session/new",
                                       {"cwd": cwd, "mcpServers": []},
                                       DELAI_ETABLISSEMENT_S, [])
        session.session_id = (reponse.get("result") or {}).get("sessionId", "")
        if not session.session_id:
            raise RuntimeError("l'agent n'a pas rendu de sessionId")
        _SESSIONS_VIVANTES[session.session_id] = session
        logger.info("session ACP ouverte : %s (%s)", session.session_id, cwd)
        return session

    async def tour(self, texte: str, *, delai: float = DELAI_TOUR_S,
                   au_fil_de_l_eau: Any = None, turn_id: str = "",
                   activite: Any = None) -> Tour:
        """Un tour, dans le contexte accumulé.

        `au_fil_de_l_eau(genre, fragment, outils)` est appelé pour chaque
        morceau reçu, `genre` valant `"reponse"`, `"pensee"`,
        `"outil_debut"` ou `"outil_fin"` (G-43/G-44) — `outils` porte alors
        la liste structurée, `fragment` restant vide. Sans lui, le tour
        n'est rendu qu'à la fin — acceptable pour une tâche de mission,
        pas pour une conversation, où l'attente muette d'une minute est
        indiscernable d'une panne.
        """
        if self._session is None or not self._session.session_id:
            raise RuntimeError("aucune session ouverte")
        # Tenue localement : une fermeture pendant le tour remet `self._session` à None. m4 du 2026-11-06 : l'`AttributeError` de
        # ce `finally` passait pour un agent mort, et la reprise a rejoué 20 min un tour annulé.
        session = self._session
        session.ecoute = au_fil_de_l_eau
        session.portes_du_tour = {}
        try:
            return await self._prompt(session, texte, delai,
                                      au_fil_de_l_eau=au_fil_de_l_eau,
                                      turn_id=turn_id, activite=activite)
        finally:
            session.ecoute = None

    async def annuler(self) -> bool:
        """Interrompt le tour en cours par le mecanisme natif d'ACP (G-24).

        `session/cancel` est une **notification** : pas d'identifiant, pas
        de reponse. On l'ecrit donc pendant que le tour lit encore stdout,
        sans brouiller l'appariement des reponses.

        ## Pourquoi c'est le seul chemin

        Le Gateway sait « reprendre » un identifiant ACP et rend un succes
        pour `session.steer`/`session.interrupt` — mesure en G-23, il agit
        sur une **seconde** session vivante de son propre processus, et le
        tour affiche a l'utilisateur continue. Seul le transport qui porte
        le tour peut l'atteindre.

        ## Ce que rendre `True` signifie, et ce que ca ne signifie pas

        `True` dit que l'ordre est **parti** vers une session vivante, pas
        que le tour s'est arrete. `cancel(session_id)` cote agent rend
        silencieusement quand la session est inconnue : l'absence d'erreur
        ne prouve rien, et c'est pourquoi l'appelant ne doit jamais
        presenter ce booleen comme une interruption constatee.

        Mesure du 2026-09-09, meme demande : 50 s et 9898 caracteres sans
        annulation, **12 s et 0 caractere** avec. Et avec un identifiant
        errone : 195 s et 14120 caracteres — le tour va au bout. Le
        controle est donc reel *et* correle.
        """
        session = self._session
        if session is None or not session.session_id or session.proc is None:
            return False
        if session.proc.returncode is not None:
            return False
        # Sans tour en vol, l'agent garde l'ordre et l'applique au message
        # **suivant** (« Stopped before this turn started ») : mesuré le
        # 2026-11-04, c'est le deuxième message perdu de Jarvis mobile.
        if session.verrou is not None and not session.verrou.locked():
            return False
        session.interrompu = True
        message = {"jsonrpc": "2.0", "method": "session/cancel",
                   "params": {"sessionId": session.session_id}}
        try:
            session.proc.stdin.write((json.dumps(message) + chr(10)).encode())
            await session.proc.stdin.drain()
        except (OSError, AttributeError, RuntimeError):
            logger.debug("annulation ACP impossible", exc_info=True)
            return False
        logger.info("session ACP %s : annulation emise", session.session_id)
        return True

    async def orienter(self, texte: str) -> bool:
        """Ajoute une consigne au tour en cours, sans l'arrêter (`/steer`, natif de l'agent).

        Corriger l'agent, jusqu'au 2026-12-24, c'était arrêter son tour et repartir : le travail commencé s'arrêtait, et le
        modèle relisait la conversation. L'agent sait recevoir une consigne entre deux outils ; s'il n'en appelle plus, il
        y répond à la suite, dans le même tour. Faux sans tour en vol : l'appelant l'envoie alors comme un message."""
        session = self._session
        texte = " ".join(texte.split("\n")).strip()
        if (not texte or session is None or not session.session_id or session.proc is None
                or session.proc.returncode is not None or session.interrompu
                or session.verrou is None or not session.verrou.locked()):
            return False
        session.consignes.append(texte)
        message = {"jsonrpc": "2.0", "id": f"{_ORIENTATION}{time.monotonic_ns()}", "method": "session/prompt",
                   "params": {"sessionId": session.session_id, "prompt": [{"type": "text", "text": f"/steer {texte}"}]}}
        try:
            session.proc.stdin.write((json.dumps(message) + "\n").encode())
            await session.proc.stdin.drain()
        except (OSError, AttributeError, RuntimeError):
            session.consignes.remove(texte)
            return False
        return True

    async def choisir_modele(self, modele: str) -> bool:
        """Change le modèle **sans perdre le contexte** de la session.

        Le routeur de Hermes OS choisit un modèle par tâche ; une session
        ouverte au premier modèle et jamais informée ensuite ferait de ce
        choix une décoration. `session/set_model` est la méthode que l'agent
        expose déjà pour cela — on ne réimplémente rien.

        Ce qui rend l'opération sûre est côté agent, et vaut d'être écrit
        ici parce que rien ne le laisse deviner : `set_session_model`
        reconstruit `state.agent` mais **ne touche pas à `state.history`**.
        Le contexte accumulé traverse donc le changement de modèle — ce qui
        est exactement ce qu'on veut d'une mission qui alterne un petit
        modèle d'exécution et un plus grand pour une étape difficile.

        Rend `False` plutôt que de lever : un changement de modèle refusé
        dégrade la tâche, il ne l'annule pas.
        """
        session = self._session
        if session is None or not session.session_id:
            raise RuntimeError("aucune session ouverte")
        if not modele or modele == session.modele:
            return True
        async with session.verrou:
            try:
                await self._echanger(
                    session, "session/set_model",
                    {"sessionId": session.session_id, "modelId": modele},
                    DELAI_ETABLISSEMENT_S, [])
            except Exception as erreur:  # noqa: BLE001 - dégrade, n'annule pas
                logger.warning("modèle %r refusé par l'agent : %s", modele, erreur)
                return False
        session.modele = modele
        logger.info("session %s : modèle basculé sur %s",
                    session.session_id, modele)
        return True

    def commandes(self) -> list[dict]:
        """Les slash commands que l'agent a annoncées pour la session
        ouverte — `[]` avant toute annonce ou sans session (jamais une
        erreur : un menu de commandes vide se masque, il ne casse rien)."""
        return list(self._session.commandes_disponibles) if self._session else []

    async def fermer(self) -> None:
        session, self._session = self._session, None
        if session is None or session.proc is None:
            return
        if session._lecteur is not None:
            session._lecteur.cancel()
        # Le groupe entier (item 12) : un serveur MCP en stdio ou une
        # commande lancée par l'agent survivaient à `terminate()`.
        await terminer_groupe_async(session.proc, delai=10)
        # Tué par signal, l'agent n'exécute pas son nettoyage : son conteneur
        # lui survivrait. On le retire ici, par l'étiquette de cette session.
        _SESSIONS_VIVANTES.pop(session.session_id, None)
        if session.session_id:
            from backend.runtime import terminaux_docker

            await asyncio.to_thread(terminaux_docker.retirer_de_la_session, session.session_id)

    # -- plomberie ---------------------------------------------------

    @staticmethod
    async def _suivre_journal(session: SessionAgent) -> None:
        """Draine la sortie d'erreur de l'agent, sans jamais la jeter.

        Deux raisons, la seconde apprise le 21 août :

        1. un tube que personne ne vide finit par se remplir, et l'agent
           bloque alors sur sa propre journalisation ;
        2. c'est la seule source qui explique un blocage. `MCP: registered
           0 tool(s)` disait tout, et partait dans `DEVNULL`.
        """
        flux = session.proc.stderr
        if flux is None:
            return
        while True:
            ligne = await flux.readline()
            if not ligne:
                return
            texte = ligne.decode("utf-8", "replace").rstrip()
            if texte:
                _surveiller(session, texte)
                session.journal.append(texte)
                logger.debug("agent: %s", texte)
                _archiver(session, texte)

    async def _echanger(self, session: SessionAgent, methode: str,
                        params: dict, delai: float, collecte: list, *,
                        au_fil_de_l_eau: Any = None, activite: Any = None) -> dict:
        # HOS-218 : une session dont la sortie a déjà porté un secret ne
        # sert plus. Refuser ici plutôt qu'au tour suivant : ce qu'elle
        # rendrait entrerait dans le Run Ledger et dans le prompt suivant.
        if getattr(session, "fuite", None) is not None:
            raise RuntimeError(
                "session refusée : une fuite a été détectée dans la sortie "
                f"de l'agent ({session.fuite.motif.value} — "
                f"{session.fuite.detail})")
        session.compteur += 1
        identifiant = session.compteur
        message = {"jsonrpc": "2.0", "id": identifiant,
                   "method": methode, "params": params}
        session.proc.stdin.write((json.dumps(message) + "\n").encode())
        await session.proc.stdin.drain()

        boucle = asyncio.get_running_loop()
        debut = boucle.time()
        echeance = debut + delai
        plafond = debut + delai * PLAFOND_PROLONGATION
        derniere_ligne = debut
        prolonge = False
        while True:
            restant = echeance - boucle.time()
            if restant <= 0:
                maintenant = boucle.time()
                vu = derniere_ligne
                if activite is not None:
                    try:
                        vu = max(vu, activite() or 0.0)
                    except Exception:  # noqa: BLE001 - un témoin illisible ne prolonge rien
                        pass
                silence = maintenant - vu
                if silence < SILENCE_TOLERE_S and maintenant < plafond:
                    if not prolonge:
                        logger.info("%s : délai de %.0fs atteint, mais le modèle "
                                    "produit encore (silence %.0fs) — prolongé",
                                    methode, delai, silence)
                        prolonge = True
                    echeance = min(maintenant + 30.0, plafond)
                    continue
                raise asyncio.TimeoutError(
                    f"{methode} sans réponse en {maintenant - debut:.0f}s "
                    f"(délai {delai:.0f}s, silence {silence:.0f}s)")
            try:
                ligne = await asyncio.wait_for(
                    session.proc.stdout.readline(), timeout=min(restant, 30.0))
            except asyncio.TimeoutError:
                continue
            derniere_ligne = boucle.time()
            if not ligne:
                raise RuntimeError(
                    f"{methode} : flux fermé par l'agent"
                    f"{await _pourquoi_ferme(session)}")
            brut = ligne.decode("utf-8", "replace")
            _surveiller(session, brut)
            try:
                recu = json.loads(brut)
            except json.JSONDecodeError:
                continue
            if recu.get("method") and recu.get("id") is not None:
                # **Une requête, pas une notification.** L'agent interroge
                # le client — `session/request_permission` avant toute
                # écriture — et attend une réponse. La traiter comme une
                # notification bloque le tour indéfiniment : mesuré, le
                # tour « crée un fichier » n'est jamais revenu.
                #
                # Testé AVANT l'identifiant, et l'ordre est tout. Les deux
                # sens numérotent dans le même espace — l'agent à partir de
                # 0, nous à partir de 1 — si bien qu'une demande de
                # permission finit par porter l'identifiant du tour en
                # cours. Testé après, on la prenait pour notre réponse :
                # le tour rendait la main sans `stopReason`, tandis que
                # l'agent attendait pour toujours une permission qui ne
                # venait plus. Mesuré le 2026-08-21 — le fichier était bien
                # écrit, la tâche suivante recevait « Redirected the active
                # turn », et rien dans le protocole ne le disait.
                session.observateur = au_fil_de_l_eau
                try:
                    await self._repondre(session, recu)
                finally:
                    session.observateur = None
                # Une permission peut attendre l'opérateur plusieurs
                # minutes : ce temps est le sien, pas un silence du modèle.
                derniere_ligne = boucle.time()
                echeance = max(echeance, derniere_ligne + 30.0)
                plafond = max(plafond, echeance)
                continue
            if recu.get("id") == identifiant:
                return recu
            if str(recu.get("id") or "").startswith(_ORIENTATION):
                continue  # la réponse à `orienter` : elle ne dit rien du tour
            # Notification. Le texte de la réponse ne voyage QUE par là :
            # le résultat JSON-RPC ne porte que stopReason et usage.
            genre, fragment, outils = self.morceau(
                recu, session.appels_outils_en_cours)
            if genre == "reponse" and session.consignes and fragment.startswith(_ACCUSES_DE_CONSIGNE):
                # L'accusé de réception de l'agent voyage comme du texte de réponse : il devient ce qu'il est.
                genre, outils, fragment = "consigne", [{"texte": session.consignes.pop(0)}], ""
            else:
                collecte.append(recu)
            if genre == "commandes":
                # État de session, pas seulement un événement de flux : une
                # route qui interroge les commandes disponibles avant tout
                # tour (pour peupler un menu) doit trouver quelque chose,
                # pas seulement un observateur qui l'aurait vu passer.
                session.commandes_disponibles = outils or []
            if genre in ("outil_debut", "outil_fin"):
                _publier_appel_outil(session, genre, outils or [],
                                     (recu.get("params") or {}).get("update") or {})
            if genre == "outil_fin":
                # Item 19 (§9.3 Lot C) : ce qu'un outil de l'agent vient de
                # lire — page web, fichier, sortie de terminal — est la
                # porte d'entrée d'une injection. Hermes OS la regarde
                # passer et le dit ; il ne touche ni au résultat, que
                # l'agent a déjà reçu chez lui, ni au tour. Missions et
                # conversation passent toutes deux par ici.
                from backend.security.injection_scanner import observer

                for appel in outils or []:
                    observer(str(appel.get("result") or ""), point="agent.outil",
                             source=str(appel.get("name") or ""),
                             contexte={"session": session.session_id or ""})
            if session.vigie_boucles is not None:
                # Item 27 (§9.3 Lot E) : une boucle d'outils ne se voit pas
                # dans le rapport de mission. Hermes OS la repère et la dit
                # — jamais il n'interrompt : seul l'agent sait si relire le
                # même fichier est une impasse ou une attente légitime.
                from backend.agents.boucles_outils import signaler

                maj = (recu.get("params") or {}).get("update") or {}
                for alerte in session.vigie_boucles.observer(maj):
                    signaler(alerte, session=session.session_id or "")
                    # Et au tour qui écoute (le chat, 2026-10-08) : le bus
                    # ne l'atteignait pas, l'opérateur voyait l'agent
                    # tourner sans savoir qu'il tournait en rond.
                    if au_fil_de_l_eau is not None:
                        try:
                            au_fil_de_l_eau("boucle", "", [alerte.as_dict()])
                        except Exception:  # noqa: BLE001 - observateur, jamais bloquant
                            logger.debug("boucle non relayée au tour", exc_info=True)
            if au_fil_de_l_eau is not None and genre and (fragment or outils):
                try:
                    au_fil_de_l_eau(genre, fragment, outils)
                except Exception:  # noqa: BLE001 - un observateur ne
                    # casse pas le tour qu'il observe : le client peut
                    # avoir raccroché, le travail lui continue.
                    logger.debug("observateur de flux en échec",
                                 exc_info=True)


    @staticmethod
    def _chemin_demande(params: dict) -> str:
        """Le(s) chemin(s) vise(s) par la demande, pour la trace seule.

        Meme extraction que `_hors_workspace` — un bloc `toolCall.content`,
        puis `path`/`locations`. Rendre une chaine vide plutot que lever :
        une trace ne doit jamais faire echouer la decision qu'elle observe.
        """
        vises: list[str] = []
        appel = params.get("toolCall") or {}
        for bloc in (appel.get("content") or []):
            if isinstance(bloc, dict) and bloc.get("path"):
                vises.append(str(bloc["path"]))
        for cle in ("path", "locations"):
            valeur = params.get(cle)
            if isinstance(valeur, str) and valeur:
                vises.append(valeur)
            elif isinstance(valeur, list):
                vises.extend(str((v or {}).get("path", "")) for v in valeur
                             if isinstance(v, dict) and v.get("path"))
        return " ; ".join(dict.fromkeys(v for v in vises if v)) or "(non nommé)"

    @staticmethod
    def _hors_workspace(session: SessionAgent, params: dict) -> str:
        """Le chemin visé sort-il du workspace ? Et lequel.

        Rend une chaîne vide quand tout est dedans, le motif du refus
        sinon — pour que le journal dise **quoi** a été refusé.

        Les chemins arrivent sous la forme que le modèle a produite, y
        compris `/Users/alice/note.txt` : rooté, sans lettre de lecteur.
        `Path.is_absolute()` rend `False` là-dessus sous Windows, donc un
        test naïf le prendrait pour un chemin relatif et le croirait dans
        le workspace. C'est exactement le piège qui a coûté cinq
        correctifs côté Hermes OS (HOS-129 à 133) — on le traite ici en
        résolvant **contre la racine du lecteur**, jamais contre le
        workspace.
        """
        try:
            racine = Path(session.cwd).resolve()
        except (OSError, ValueError):
            return "workspace de la session illisible"

        vises: list[str] = []
        appel = params.get("toolCall") or {}
        for bloc in (appel.get("content") or []):
            if isinstance(bloc, dict) and bloc.get("path"):
                vises.append(str(bloc["path"]))
        for cle in ("path", "locations"):
            valeur = appel.get(cle)
            if isinstance(valeur, str):
                vises.append(valeur)
            elif isinstance(valeur, list):
                vises.extend(str((v or {}).get("path", "")) for v in valeur
                             if isinstance(v, dict) and v.get("path"))

        for recu in vises:
            if not recu:
                continue
            # Traduit AVANT toute décision : la vérification porte ensuite
            # sur le chemin réel, jamais sur la graphie.
            brut = _depuis_msys(recu)
            # `~` est le dossier personnel, pas un dossier du projet : l'agent, lui, le développe avant d'écrire. Lu
            # comme relatif jusqu'au 2026-12-24, `~/.ssh/config` passait pour un fichier du workspace.
            if brut.startswith("~"):
                brut = os.path.expanduser(brut)
            candidat = Path(brut)
            try:
                if candidat.is_absolute():
                    resolu = candidat.resolve()
                elif brut.startswith(("/", "\\")):
                    # Rooté sans lecteur : le système le résoudra contre le
                    # lecteur courant, pas contre le workspace.
                    resolu = Path(racine.anchor) / brut.lstrip("/\\")
                else:
                    resolu = (racine / candidat).resolve()
                if not resolu.is_relative_to(racine):
                    # HOS-153 : une seule exception, et elle est nommee.
                    # Une competence (`skill_manage`) s'ecrit sous le dossier
                    # `skills` de l'agent — hors de tout workspace, par
                    # nature : elle sert toutes les missions et n'appartient
                    # a aucune. Sans cette exception, la seule facon pour
                    # l'agent de capitaliser sur une tache reussie se heurte
                    # a un refus, et il apprend qu'il ne peut pas.
                    #
                    # L'exception ne fragilise pas la frontiere qu'elle
                    # perce : ce dossier est designe en absolu, il ne
                    # contient rien d'executable par Hermes OS, et rien
                    # d'autre du profil utilisateur ne devient accessible.
                    competences = _dossier_des_competences()
                    if competences and resolu.is_relative_to(competences):
                        logger.info("competence autorisee hors workspace : %s",
                                    resolu)
                        continue
                    return f"{recu!r} -> {resolu} hors de {racine}"
            except (OSError, ValueError):
                return f"chemin non résoluble : {recu!r}"
        return ""

    @staticmethod
    def _touche_un_protege(params: dict) -> str:
        """La demande vise-t-elle un document qui definit le travail ?

        ## L'incident

        Campagne du 2026-08-23. `PROJECT_SPEC.md` faisait **1136 lignes** au
        lancement ; §1 l'a remplace par trois :

            # Documentation related to IDENTITE DU PROJET

            - docs/identite_du_projet.md

        Toutes les sections suivantes ont travaille sur un cahier vide. §6 a
        passe — le derouleur tient les sections en memoire — mais l'agent,
        lui, relisait un fichier de trois lignes.

        ## Pourquoi la protection existante n'a rien vu

        `backend/tools/file_tools.py` refuse d'ecrire sur un fichier
        protege depuis HOS-129, ou une mission avait deja detruit un cahier
        de 342 lignes. Cette protection garde les outils **de Hermes OS**.

        Or Hermes Agent n'ecrit pas avec eux : il a son propre `write_file`,
        son `patch` et son terminal. La liste `proteges.txt` etait donc
        posee, correcte, relue a chaque appel — et jamais consultee sur le
        chemin qu'empruntait reellement l'ecriture.

        C'est la meme lecon que le garde-fou de workspace : une protection
        qui n'est pas sur le chemin du travail est une protection verte
        au-dessus de rien.

        ## Ce que ce controle ne couvre toujours pas

        Le terminal de l'agent ne demande aucune permission. Un
        `echo ... > PROJECT_SPEC.md` passe encore, et seul
        `config/hooks/garde_workspace.py` peut l'attraper. Dit ici plutot
        que tu, pour que la prochaine mesure sache ou chercher.
        """
        from backend.tools.file_tools import _est_protege

        appel = params.get("toolCall") or {}
        vises: list[str] = []
        for bloc in (appel.get("content") or []):
            if isinstance(bloc, dict) and bloc.get("path"):
                vises.append(str(bloc["path"]))
        valeur = appel.get("path")
        if isinstance(valeur, str) and valeur:
            vises.append(valeur)

        for recu in vises:
            chemin = _depuis_msys(recu)
            try:
                if _est_protege(chemin):
                    return chemin
            except Exception:  # noqa: BLE001 - une protection ne casse rien
                logger.debug("protection illisible pour %r", recu,
                             exc_info=True)
        return ""

    async def _repondre(self, session: SessionAgent, requete: dict) -> None:
        """Répondre aux requêtes que l'agent adresse au client.

        La seule qui bloque aujourd'hui est `session/request_permission` :
        l'agent la pose avant chaque écriture et attend. Sans réponse, le
        tour ne revient jamais — c'est ce qui a fait passer l'intégration
        ACP pour « bloquée » pendant des jours.

        **Le chemin est vérifié avant d'accorder, et c'est indispensable.**
        La première version accordait aveuglément, au motif que « le
        workspace est déjà contraint par le `cwd` de la session ». Mesuré
        le 2026-08-21 : session ouverte sur un dossier temporaire, l'agent
        a demandé à écrire `/Users/alice/note.txt`, et le fichier est
        apparu à la racine du profil utilisateur — **hors du workspace** —
        pendant que le dossier confié restait vide.

        Le `cwd` d'une session ACP *oriente* l'agent ; il ne le contraint
        pas. Rien en aval ne repassera par Aegis, puisque l'agent écrit par
        ses propres outils.

        Un chemin qu'on ne sait pas situer est refusé. Ne pas savoir n'est
        pas une raison d'autoriser.

        ## Ce que cette frontière ne couvre pas

        Une version antérieure de ce commentaire affirmait que la frontière
        était « ici, et nulle part ailleurs ». **C'était faux**, et la
        mesure l'a démenti le 2026-08-21 : trois demandes `write_file` vers
        un chemin hors workspace, trois refus — puis, mot pour mot dans la
        réponse de l'agent :

            The write was blocked by the ACP client.
            Let me try using the terminal directly.

        Le fichier est apparu hors du workspace.

        `session/request_permission` ne porte que sur les **éditions de
        fichiers** (`kind: "edit"`). Le terminal de l'agent, lui, ne demande
        aucune permission : il exécute. Refuser ici détourne donc l'agent
        vers un chemin non gardé, sans rien empêcher.

        Ce n'est pas une régression du harnais — le mode jetable donnait
        déjà le même terminal à l'agent. C'est une propriété de Hermes
        Agent, conçu pour tourner avec la confiance de son utilisateur.

        La seule contrainte réelle est un backend d'exécution isolé
        (`terminal.backend: docker`), qui est une décision d'exploitation.
        À défaut, `config/hooks/` pose un garde-fou côté agent : il attrape
        les erreurs franches, il n'arrête pas qui cherche à sortir.
        """
        methode = requete.get("method", "")
        if methode.endswith("request_permission"):
            params = requete.get("params") or {}
            dehors = self._hors_workspace(session, params)
            protege = "" if dehors else self._touche_un_protege(params)
            # G-22 : la decision est consignee, pas seulement journalisee.
            # Elle agit vraiment — deux refus sur un seul tour mesure — et
            # n'avait aucun temoin : un accord ne laissait meme pas de
            # ligne de log. Consigner n'ajoute aucune politique ; la
            # decision reste ici, ou elle a toujours ete.
            from backend.security import journal_permissions as _journal

            chemin_demande = self._chemin_demande(params)
            if dehors or protege:
                logger.warning("permission refusée : %s",
                               dehors or f"{protege} definit le travail")
                _journal.consigner(
                    issue=(_journal.REFUSEE_HORS_WORKSPACE if dehors
                           else _journal.REFUSEE_PROTEGE),
                    chemin=chemin_demande,
                    detail=dehors or f"{protege} definit le travail",
                    session=session.session_id,
                    workspace=getattr(session, "cwd", "") or "")
                resultat = {"outcome": {"outcome": "cancelled"}}
            else:
                choix = ""
                for option in (params.get("options") or []):
                    identifiant_option = (option or {}).get("optionId", "")
                    if identifiant_option == "allow_always":
                        choix = identifiant_option
                        break
                    if identifiant_option == "allow_once" and not choix:
                        choix = identifiant_option
                _journal.consigner(
                    issue=_journal.ACCORDEE if choix else _journal.SANS_OPTION,
                    chemin=chemin_demande,
                    detail=choix or "aucune option acceptable proposee",
                    session=session.session_id,
                    workspace=getattr(session, "cwd", "") or "")
                resultat = ({"outcome": {"outcome": "selected",
                                         "optionId": choix}} if choix
                            else {"outcome": {"outcome": "cancelled"}})
        else:
            # Une requête qu'on ne sait pas traiter : répondre une erreur
            # plutôt que se taire. Le silence bloque l'agent ; une erreur
            # le laisse décider.
            resultat = None

        reponse = {"jsonrpc": "2.0", "id": requete.get("id")}
        if resultat is None:
            reponse["error"] = {"code": -32601,
                                "message": f"methode non geree : {methode}"}
        else:
            reponse["result"] = resultat
        session.proc.stdin.write((json.dumps(reponse) + "\n").encode())

    async def _prompt(self, session: SessionAgent, texte: str,
                      delai: float, *, au_fil_de_l_eau: Any = None,
                      turn_id: str = "", activite: Any = None) -> Tour:
        collecte: list = []
        async with session.verrou:
            from backend.agents.boucles_outils import VigieBoucles

            session.vigie_boucles = VigieBoucles()
            session.interrompu = False
            # Le hook `pre_tool_call` de l'agent ne connaît que sa session :
            # c'est cette correspondance qui rattache une demande d'accord
            # venue de lui à la mission et à la tâche de ce tour.
            try:
                from backend.runs.contexte_execution import associer_session, courant

                associer_session(session.session_id, courant())
            except Exception:  # noqa: BLE001 - une corrélation ne casse pas un tour
                logger.debug("session non associée", exc_info=True)
            try:
                reponse = await self._echanger(
                    session, "session/prompt",
                    {"sessionId": session.session_id,
                     "prompt": [{"type": "text", "text": texte}],
                     # G-32. `_meta` est le champ qu'ACP reserve aux extensions
                     # (« Implementations MUST NOT make assumptions about values
                     # at these keys »), et `_meta.hermes` l'espace que l'agent
                     # emploie deja lui-meme. Absent quand aucun Run n'est lie :
                     # la requete est alors octet pour octet celle d'avant.
                     **({"_meta": {"hermes": {"turnId": turn_id}}}
                        if turn_id else {})},
                    delai, collecte, au_fil_de_l_eau=au_fil_de_l_eau,
                    activite=activite)
            except asyncio.CancelledError:
                # Annulé de l'extérieur (l'exécuteur cesse d'attendre) :
                # le tour vit encore chez l'agent, et il génère sur un
                # llama-server que plus aucun bail ne protège.
                await asyncio.shield(self.annuler())
                raise
            except Exception as erreur:  # noqa: BLE001 - un tour ne casse rien
                if isinstance(erreur, asyncio.TimeoutError):
                    # Sans cela, l'agent continue de générer après qu'on a
                    # rendu le bail : la reprise suivante arrête llama-server
                    # sous lui (« arrêt … sans bail »), en pleine écriture
                    # — mesuré le 2026-10-07.
                    await self.annuler()
                # Le motif seul ne dit rien d'un tour qui expire : « aucune
                # réponse en 900 s » n'oriente vers rien. Ce que l'agent
                # disait juste avant, si.
                signes = session.derniers_signes()
                tour = Tour(erreur=f"{type(erreur).__name__}: {erreur}"
                                   + (f" — dernier signe de l'agent : {signes}"
                                      if signes else ""))
                # Un tour coupé a pu lancer ses outils : ils ont eu lieu,
                # on les consigne — non aboutis, donc hors du compte.
                if self.consigner_sequences:
                    await _consigner_sequence(session, turn_id, collecte, tour)
                return tour
        tour = self.lire(reponse, collecte)
        if self.consigner_sequences:
            await _consigner_sequence(session, turn_id, collecte, tour)
        return tour

    @staticmethod
    def morceau(notification: dict,
                appels: Optional[dict] = None) -> tuple[str, str, Optional[list]]:
        """Ce qu'une notification porte : `(genre, texte, outils)`.

        Partagé par le flux au fil de l'eau et par l'assemblage final, pour
        qu'ils ne puissent pas diverger. Les avoir écrits deux fois aurait
        laissé le direct montrer autre chose que ce que la conversation
        garde — et c'est le direct que l'utilisateur croit.

        `genre` vaut `"reponse"`, `"pensee"`, `"outil_debut"`/`"outil_fin"`
        pour un appel d'outil réel démarré/terminé (G-43/G-44 : le harnais
        ne les traduisait jamais, donc l'Assistant ne montrait aucun chip
        d'outil dès qu'un projet était lié), ou `""` pour tout le reste — le
        plan et les mises à jour intermédiaires (`in_progress`) n'ont
        aujourd'hui aucun consommateur.

        `appels` corrèle un `tool_call_update` terminal à son `tool_call` de
        départ : ACP ne répète ni le titre ni les arguments à la complétion
        (`build_tool_complete`, `hermes-agent/acp_adapter/tools.py`), donc
        sans ce cache un outil terminerait sans nom. `None` désactive la
        traduction plutôt que de risquer un cache partagé entre deux tours
        qui ne devraient pas se voir — c'est le cas de `lire()`, qui
        assemble `Tour.texte`/`Tour.pensee` et n'a besoin ni de l'un ni de
        l'autre.
        """
        maj = (notification.get("params") or {}).get("update") or {}
        contenu = maj.get("content") or {}
        fragment = contenu.get("text", "") if isinstance(contenu, dict) else ""
        genre = maj.get("sessionUpdate")
        if isinstance(genre, str) and genre not in _VARIANTES_CONNUES:
            _noter_variante_inconnue(genre)
        if genre == "agent_message_chunk":
            return "reponse", fragment, None
        if genre == "agent_thought_chunk":
            return "pensee", fragment, None
        if genre == "available_commands_update":
            # HOS-138 bis : l'agent l'annonce des l'ouverture de session et
            # apres chaque tour (`acp_adapter/commands.py`). Sans ce cas,
            # `morceau()` rendait "", "", None pour cette notification comme
            # pour tout le reste d'inconnu — les slash commands ("/compress"
            # inclus) existaient cote agent mais n'atteignaient jamais
            # l'appelant.
            return "commandes", "", _commandes_depuis(maj)
        if appels is None:
            return "", "", None
        if genre == "tool_call":
            identifiant = maj.get("toolCallId") or ""
            if not identifiant:
                return "", "", None
            nom = maj.get("title") or maj.get("kind") or "tool"
            arguments = _arguments_outil(maj)
            appels[identifiant] = {"name": nom, "arguments": arguments}
            return "outil_debut", "", [{
                "id": identifiant,
                "function": {"name": nom, "arguments": arguments},
            }]
        if genre == "tool_call_update":
            statut = maj.get("status")
            if statut not in ("completed", "failed"):
                # `pending`/`in_progress` : rien de nouveau à montrer, le
                # chip existe déjà depuis `tool_call`.
                return "", "", None
            identifiant = maj.get("toolCallId") or ""
            depart = appels.pop(identifiant, None)
            if depart is None:
                # Fin sans début connu (notification perdue, ou cache d'un
                # tour précédent) : rien à corriger, rien à inventer non
                # plus — un chip nommé "tool" reste plus honnête qu'aucun
                # chip.
                depart = {"name": maj.get("title") or maj.get("kind") or "tool",
                          "arguments": _arguments_outil(maj)}
            return "outil_fin", "", [{
                "name": depart["name"], "arguments": depart["arguments"],
                "result": _resultat_outil(maj),
            }]
        return "", "", None

    @staticmethod
    def lire(reponse: dict, notifications: list) -> Tour:
        """Assembler le tour à partir du résultat **et** des notifications.

        Les deux sont nécessaires et aucun ne suffit : le résultat porte
        `stopReason` et `usage`, les notifications portent le texte. Lire
        seulement le premier faisait conclure qu'une session vivante ne
        retenait rien.
        """
        resultat = reponse.get("result") or {}
        usage = resultat.get("usage") or {}
        morceaux: list[str] = []
        pensees: list[str] = []
        for notification in notifications:
            genre, fragment, _outils = HermesAgentACP.morceau(notification)
            if genre == "reponse":
                morceaux.append(fragment)
            elif genre == "pensee":
                pensees.append(fragment)
        return Tour(
            texte="".join(morceaux),
            pensee="".join(pensees),
            stop=str(resultat.get("stopReason") or ""),
            jetons_entree=int(usage.get("inputTokens") or 0),
            jetons_sortie=int(usage.get("outputTokens") or 0),
            erreur=str((reponse.get("error") or {}).get("message", "")),
        )
