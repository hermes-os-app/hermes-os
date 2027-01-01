"""Le ticker des routines de Hermes Agent, sous bail (§9.3 Lot E, item 25).

L'agent sait exécuter ses routines (`hermes cron tick` : passe les
routines dues, une fois, puis rend la main) ; il ne sait pas le faire
**sous l'autorité runtime de Hermes OS**. Son propre ticker vit dans
`hermes gateway`, qui ne tourne pas ici, et appellerait llama-server en
direct (`model.base_url`), hors de tout bail : §9.1, aucune inférence
sans bail — un passage à 8 h basculerait le modèle d'une mission en
pleine inférence, sans erreur côté mission.

Ce module fait donc tourner `cron tick` lui-même, une fois par minute au
plus, et seulement quand une routine **approuvée** est due
(`routines_agent.faire_respecter`, qui suspend d'abord le reste) :

- un **bail** pour le modèle de l'agent, tenu tout le passage, et le
  relais d'inférence (`relais_agent`, clé `routines`) comme seule adresse
  — chaque requête du passage relève de ce bail, comme un tour de chat ;
- le **profil d'exécution CLI** (`profil_execution_cli`) : en `cron tick`,
  comme en `cli.py --query`, aucun crochet `pre_tool_call` ne tourne, et
  le terminal y est donc fermé ;
- l'**environnement minimal** et le témoin de fuite, comme le mode
  jetable — c'est le même genre de lancement.

Puis il vérifie **sur le disque** : une routine passée doit avoir avancé
son `last_run_at` et laissé une sortie. Un `exit 0` du tick ne prouve rien
(`CLAUDE.md`, « ne jamais croire un succès sur parole »).

**Depuis Hermes Agent 0.22** (migration du 2026-10-23), `cron tick` ne lance plus l'agent lui-même : un tick
sans interface refuse les routines d'agent tant qu'aucun gateway n'est prêt (`cron/scheduler_gateway_gate.py`) et
les confie au gateway, qui les exécute dans son propre processus. Le tick garde donc le même rôle (relever ce qui
est dû, attendre, rendre) mais le job tourne dans un `hermes gateway run` que Hermes OS démarre **pour le
passage**, sous le même bail, le même relais, le même profil et le même environnement minimal, puis arrête
(`gateway_du_passage`). Mesuré dans un dossier isolé avec un faux serveur d'inférence : le job utilise le
`CUSTOM_BASE_URL` du gateway et non le `base_url` du profil. Un gateway déjà vivant n'est jamais réutilisé : il
tournerait avec un autre environnement, sans relais ni bail.

Limites connues : entre la dernière vérification et le démarrage du tick
(~2 s), une routine que l'agent réactiverait passerait — elle serait
alors dite (`non_approuvees_executees`), pas empêchée. Examiné le
2026-10-02 : `cron tick` ne prend aucune liste de routines, il relit le
disque après l'import de l'agent ; Hermes OS ne peut pas raccourcir cette
fenêtre de l'extérieur sans changer de commande. La seule voie sans
toucher à l'agent est `hermes cron run <id>`, routine approuvée par
routine approuvée — mais son chemin (déclenchement planifié, relais vers
une gateway vivante, exécution en arrière-plan, avance de `next_run_at`)
diffère de `tick` et doit être mesuré sur une vraie routine, donc avec
une inférence, avant d'être adopté. Et un `hermes gateway` ou `hermes dashboard` lancé à la main
ferait tourner son propre ticker, hors bail, sur les routines approuvées :
depuis le 2026-10-02, il est cherché à chaque minute et signalé
(`surveiller_tickers_tiers`), pas arrêté — la raison y est écrite.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional

from backend.core.plateforme import SIGKILL

logger = logging.getLogger("hermes_os.runtime.ticker_routines")

#: La granularité de `cron` : une minute.
PERIODE_S = 60.0
#: Combien une routine due cède la place à un travail de la Factory. m9 du 2026-11-07 : le briefing a pris le bail entre deux
#: rôles, évincé Tiel et tenu la carte 29 min, et le constructeur a perdu tout son délai à l'attendre. Borné en deçà des 2 h de
#: rattrapage de l'agent : au-delà, la routine ne serait plus échue pour lui et le briefing ne viendrait pas du tout.
REPORT_FACTORY_MAX_S = 5400.0
#: Le temps qu'un passage peut prendre. Une routine est un tour d'agent
#: complet, outils compris : le briefing mesuré tient en quelques minutes ;
#: au-delà, le groupe de processus est tué.
DELAI_PASSAGE_S = 1200.0
#: Le briefing, lui, fait de vraies recherches sur chaque sujet de veille
#: depuis le 2026-10-16 (demande de l'opérateur : « plus complet, pas juste
#: limité à une minute ») ; sa version de 250 mots tenait en cinq minutes,
#: une veille approfondie n'y tient pas. Il passe à 6 h, quand personne
#: n'attend le modèle.
DELAI_BRIEFING_S = 4500.0
#: Mesuré le 2026-10-26 : à 2700 s le gateway a été tué en pleine veille (le même briefing a pris 27 min le
#: 28, plus de 45 le 26, modèle de 27 Md et recherches en série). 75 min finissent encore vers 6 h 15.
#: Ce qu'une routine sans surveillance n'a pas. Mesuré le 2026-10-23 : le briefing déléguait sa veille à
#: trois sous-agents, et llama-server ne traite qu'une requête à la fois (`-np 1`) ; chaque appel de modèle
#: attendait les autres (127 à 397 s), le tour principal n'avait fait qu'un appel en 37 minutes et le délai
#: ci-dessus l'aurait tué. Sans sous-agents, le même briefing tenait en 21 minutes (2026-10-22, 17 appels).
#: `research` est la suite de `last30days`, dont le moteur exige Python 3.12 là où l'agent tourne en 3.11 :
#: l'outil échouait à chaque appel et coûtait un tour de modèle (4 à 6 minutes) à chaque essai.
#: Le 2026-10-23, GPT-OSS 20B a appelé `vision_analyze` sans argument cinq fois de suite (« image_url is
#: required ») et l'agent s'est arrêté ; LFM 24B s'était perdu dans `tool_call` en cherchant `terminal`. Un
#: briefing ne regarde aucune image, ne pilote aucun navigateur, ne parle pas et ne pose pas de question :
#: moins d'outils offerts, moins d'occasions de s'y perdre (et des schémas plus courts à chaque requête).
TOOLSETS_ROUTINE = ("delegation", "research", "vision", "browser", "tts", "clarify")
#: Combien attendre que llama-server se libère. Une routine n'est pas
#: urgente : elle cède à une mission et repasse à la minute suivante.
ATTENTE_BAIL_S = 30.0
#: Le gateway de l'agent met ~15 s à être « ready » (mesuré : `absent` → `starting` → `ready`).
GATEWAY_PRET_S = 120.0
GATEWAY_ARRET_S = 20.0
#: Le ticker d'un gateway oublié prend sa routine dès l'heure dite, avant le nôtre : il faut être passé avant.
MARGE_GATEWAY_S = 180.0
CLE_RELAIS = "routines"

_etat: dict[str, Any] = {"actif": False, "dernier_passage": None, "en_cours": False,
                         "erreur": None, "tickers_tiers": []}
_passages: deque = deque(maxlen=20)
_tache: Optional[asyncio.Task] = None


_reporte_depuis: Optional[float] = None


def etat() -> dict[str, Any]:
    return {**_etat, "passages": list(_passages)}


def desactive() -> bool:
    """`HERMES_ROUTINES_TICKER=0` l'éteint — la suite de tests le pose : un
    ticker qui lancerait l'agent depuis une application de test toucherait
    le vrai `~/.hermes`."""
    return os.environ.get("HERMES_ROUTINES_TICKER", "1").strip() in ("0", "false", "non")


def modele_de_l_agent() -> str:
    """Le modèle que `cron` emploie pour une routine sans modèle épinglé.

    `cron.model` (réglage natif de l'agent, `cron/scheduler.py`) prime sur
    `model.default`, comme chez l'agent lui-même. Incident du 2026-10-21 :
    `model.default` est passé à l'abonnement Claude, le ticker a servi ce
    nom sous un bail llama-server et le briefing est tombé en « llama-server
    injoignable ». Le cron doit rester sur un modèle local sans que le
    modèle par défaut de l'agent en dépende."""
    import yaml

    from backend.services.routines_agent import _hermes_home

    config = yaml.safe_load((_hermes_home() / "config.yaml").read_text(encoding="utf-8")) or {}
    cron = config.get("cron")
    modele = str(cron.get("model") or "").strip() if isinstance(cron, dict) else ""
    modele = modele or str((config.get("model") or {}).get("default") or "")
    if not modele:
        raise RuntimeError("ni cron.model ni model.default dans la configuration de l'agent")
    return modele


def _commande() -> tuple[list[str], str]:
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    config = HermesAgentCliConfig()
    return [config.python_exe, "-m", "hermes_cli.main", "cron", "tick"], config.agent_root


def sans_terminal_local(env: dict) -> dict:
    """Retire le mode de terminal de l'environnement d'un passage. Une routine tourne sans personne devant : elle
    n'a jamais droit au terminal local (`local_aegis`), même si l'opérateur a ajouté ce nom à
    `HERMES_AGENT_ENV_ALLOWLIST`. Jusque-là, seule la liste blanche l'empêchait."""
    env.pop("HERMES_OS_TERMINAL_MODE", None)
    return env


class GatewayIndisponible(RuntimeError):
    """Le gateway de l'agent n'a pas pu être tenu pour ce passage : rien n'a été lancé."""


_ETAT_GATEWAY = ("import sys\nfrom hermes_cli.gateway_runtime import discover_gateway_endpoint\n"
                 "print(discover_gateway_endpoint(sys.argv[1], timeout=3).state)")


async def _etat_gateway(env: dict, home: str) -> str:
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    config = HermesAgentCliConfig()
    proc = await asyncio.create_subprocess_exec(
        config.python_exe, "-c", _ETAT_GATEWAY, home, cwd=config.agent_root, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        sortie, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
    except asyncio.TimeoutError:
        proc.kill()
        return "inconnu"
    lignes = (sortie or b"").decode("utf-8", "replace").strip().splitlines()
    return lignes[-1].strip() if lignes else "inconnu"


def _arguments(pid: int) -> list[bytes]:
    """La ligne de commande d'un processus vivant. Windows n'a pas de `/proc` : le gateway automatique n'y était jamais reconnu, gardait
    `HERMES_HOME` dix minutes après chaque sonde, et le pont comme un passage de routine se voyaient refuser le leur (2026-12-29)."""
    if os.name != "nt":
        return Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    import psutil

    try:
        return [a.encode() for a in psutil.Process(pid).cmdline()]
    except psutil.Error:  # sorti entre-temps, ou à un autre compte
        return []


def _gateway_automatique(home: str) -> Optional[int]:
    """Le PID du gateway que l'agent a démarré tout seul pour un `cli.py --query`, sinon None.

    `--idle-exit` le distingue d'un `hermes gateway` lancé à la main, qu'on ne tue pas (`surveiller_tickers_tiers`)."""
    try:
        pid = int(json.loads((Path(home) / "gateway.lock").read_text(encoding="utf-8"))["pid"])
        args = _arguments(pid)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid if b"gateway" in args and b"--idle-exit" in args else None


def _agent_en_cours(processus: Any = None) -> bool:
    """Depuis Hermes Agent 0.22.7, `cli.py` se relance sous l'interpréteur du magasin et son argv n'est plus qu'une
    chaîne de `python -I -c "… sys.argv = ['…/cli.py', '--query', …] …"`. Lue comme un argument, elle passait pour
    aucun agent : le 2026-11-05, le ticker a coupé le gateway sous une sonde en plein tour (faux `exit 130`)."""
    from backend.diagnostic import _processus

    def interroge(args: list[str]) -> bool:
        if "--query" in args and any(Path(a).name == "cli.py" for a in args if a):
            return True
        code = args[args.index("-c") + 1] if "-c" in args[:-1] else ""
        return "cli.py'" in code and "'--query'" in code

    return any(interroge(args) for args in (processus or _processus)())


async def retirer_gateway_automatique(home: str, processus: Any = None) -> bool:
    """Arrête un gateway `--idle-exit` oublié, sauf si un `cli.py --query` s'en sert encore.

    Il ne s'arrête jamais seul ici : `gateway/run_idle_exit.py` compte une routine planifiée comme du travail, et
    il y en a toujours une. Le 2026-11-05, celui d'une sonde de la veille a pris le briefing de 5 h hors bail,
    a fait refuser le gateway du passage, puis a perdu llama-server quand le bail a été rendu."""
    pid = _gateway_automatique(home)
    if pid is None or _agent_en_cours(processus):
        return False
    logger.warning("gateway automatique %s arrêté : il passerait les routines hors bail", pid)
    if os.name == "nt":  # `os.kill` d'un processus déjà sorti y lève une `OSError`, que `suppress(ProcessLookupError)` laisse passer
        from backend.core.plateforme import tuer_arbre

        await asyncio.to_thread(tuer_arbre, pid)
        return True
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    fin = time.monotonic() + GATEWAY_ARRET_S
    while Path(f"/proc/{pid}").exists() and time.monotonic() < fin:
        await asyncio.sleep(0.2)
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, SIGKILL)
    return True


#: Assez pour passer d'un onglet de la Garde à l'autre sans rouvrir le gateway (~4 s), assez peu pour ne pas le garder.
PONT_INACTIF_S = 120.0


async def faire_place_aux_routines() -> None:
    """Chaque minute : un pont ouvert se sert de son gateway, sauf juste avant une routine, où elle prime."""
    from backend.api.routes.bridge import pont
    from backend.services import routines_agent

    proche = routines_agent.routine_proche(MARGE_GATEWAY_S)
    await asyncio.to_thread(pont().fermer_si_inactif, PONT_INACTIF_S)
    if pont().connecte() and not proche:
        return
    if proche:
        await asyncio.to_thread(pont().suspendre, "routine imminente")
    try:
        await retirer_gateway_automatique(str(routines_agent._hermes_home()))
    finally:
        if proche:
            pont().reprendre()


@contextlib.asynccontextmanager
async def gateway_du_passage(env: dict, journal: Path):
    """Un `hermes gateway run` pour la durée d'un passage, avec l'environnement du passage.

    Hermes Agent 0.22 exécute les routines dans un gateway (voir l'en-tête du module). Un gateway déjà vivant
    est refusé : il aurait son propre environnement, donc ni relais ni bail. Sa sortie va dans `journal`, que
    l'appelant examine comme celle du tick."""
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    config = HermesAgentCliConfig()
    home = env["HERMES_HOME"]
    # Un seul gateway par `HERMES_HOME` en 0.22 (`gateway.lock`) : celui du pont, ouvert par le cockpit, faisait
    # refuser celui du passage. Le pont est suspendu pour la durée du passage (2026-10-23).
    from backend.api.routes.bridge import pont

    await asyncio.to_thread(pont().suspendre, "passage de routine en cours")
    try:
        async with _gateway_seul(config, env, home, journal) as proc:
            yield proc
    finally:
        pont().reprendre()


@contextlib.asynccontextmanager
async def _gateway_seul(config, env: dict, home: str, journal: Path):
    from backend.security.sous_processus import GROUPE_PROPRE, tuer_groupe

    avant = await _etat_gateway(env, home)
    if avant != "absent" and await retirer_gateway_automatique(home):
        avant = await _etat_gateway(env, home)
    if avant != "absent":
        raise GatewayIndisponible(
            f"un gateway de l'agent est déjà là (état {avant}) : il tournerait hors relais et hors bail")
    journal.parent.mkdir(parents=True, exist_ok=True)
    with open(journal, "wb") as sortie:
        proc = await asyncio.create_subprocess_exec(
            config.python_exe, "-m", "hermes_cli.main", "gateway", "run", "--quiet",
            cwd=config.agent_root, env=env, stdout=sortie, stderr=asyncio.subprocess.STDOUT, **GROUPE_PROPRE)
    try:
        debut = time.monotonic()
        while True:
            if proc.returncode is not None:
                raise GatewayIndisponible(f"le gateway s'est arrêté au démarrage (code {proc.returncode})")
            if await _etat_gateway(env, home) == "ready":
                break
            if time.monotonic() - debut > GATEWAY_PRET_S:
                raise GatewayIndisponible(f"le gateway n'est pas prêt après {GATEWAY_PRET_S:.0f} s")
            await asyncio.sleep(2)
        yield proc
    finally:
        tuer_groupe(proc.pid, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), timeout=GATEWAY_ARRET_S)
        except asyncio.TimeoutError:
            pass
        tuer_groupe(proc.pid)  # SIGKILL : un enfant qui aurait ignoré le SIGTERM


#: Combien attendre une routine que le gateway n'a pas prise : son ticker interne prend une routine échue dès
#: son démarrage (mesuré : 1 s après « ready »), donc une routine qu'on n'a vue réclamée au bout de ce délai
#: n'est pas échue pour l'agent (rattrapage limité à 2 h, voir `routines_agent.declencher`).
ATTENTE_RECLAMATION_S = 300.0
#: Le 2026-10-27, 90 s ne suffisaient pas : le gateway soldait d'abord l'exécution tuée la veille (« interrupted »)
#: pendant que le modèle se chargeait ; le passage a rendu la main à 5 h 02, tué le gateway, et le briefing du
#: jour n'a jamais été lancé (fichier de sortie vide, aucun Telegram).


def _terminee(job: dict, debut: float) -> bool:
    """Une exécution de cette routine, **réclamée depuis `debut`**, a fini (`completed` ou `failed`), et aucune
    n'est encore en cours.

    Lu dans le registre des exécutions de l'agent (`cron/executions.db`). Ni `last_run_at` ni `last_dispatch`
    ne suffisent : au démarrage, le gateway solde l'exécution morte d'un passage précédent (« interrupted »,
    2026-10-23 10 h 34) en avançant `last_run_at` — le passage se croyait fini après 9 s sans rien avoir lancé —
    et `last_dispatch` n'est pas mis à jour pour un lancement manuel (le briefing a fini à 11 h 10, le passage
    attendait encore)."""
    import sqlite3
    from datetime import datetime

    from backend.services.routines_agent import _hermes_home

    if job.get("fire_claim") or job.get("run_claim"):
        return False
    base = _hermes_home() / "cron" / "executions.db"
    try:
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=5)
        try:
            lignes = con.execute(
                "select status, claimed_at from executions where job_id = ? "
                "order by claimed_at desc limit 8", (str(job.get("id")),)).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return False
    depuis = []
    for statut, reclame in lignes:
        try:
            if datetime.fromisoformat(str(reclame)).timestamp() >= debut - 1:
                depuis.append(statut)
        except (TypeError, ValueError):
            continue
    if any(st in ("claimed", "running") for st in depuis):
        return False
    return any(st in ("completed", "failed") for st in depuis)


async def attendre_les_routines(dues: list[dict], debut: float, delai: float, gateway: Any) -> None:
    """Attendre que chaque routine due ait fini, avant d'arrêter le gateway qui l'exécute.

    Le 2026-10-23, le gateway a pris le briefing 2 s après son démarrage ; le tick, lui, ne trouvait « No jobs
    due » et rendait la main en code 0, et le gateway arrêté à ce moment tuait la routine en cours. Une routine
    est finie quand l'agent a avancé son `last_run_at` et levé sa réclamation (`fire_claim`)."""
    from backend.services import routines_agent

    fin = time.monotonic() + delai
    jusqu_a = time.monotonic() + ATTENTE_RECLAMATION_S
    reclamees: set[str] = set()
    while time.monotonic() < fin:
        if getattr(gateway, "returncode", None) is not None:
            raise GatewayIndisponible("le gateway s'est arrêté pendant le passage")
        disque = await asyncio.to_thread(routines_agent.routines_du_disque)
        restantes = []
        for avant in dues:
            job_id = str(avant.get("id"))
            job = disque.get(job_id) or {}
            if job.get("fire_claim"):
                reclamees.add(job_id)
            if _terminee(job, debut):
                continue
            restantes.append(job_id)
        if not restantes:
            return
        if not (set(restantes) & reclamees) and time.monotonic() > jusqu_a:
            return  # rien n'a démarré : `verifier` le dira
        await asyncio.sleep(3)
    raise asyncio.TimeoutError


async def passer(dues: list[dict]) -> dict:
    """Un passage du ticker de l'agent, sous bail. Rend le bilan vérifié."""
    from backend.conversation.harnais import fenetre_de
    from backend.ral.adapters.lanceur_agent import profil_execution_cli
    from backend.runtime import relais_agent
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler
    from backend.security import surveillance_flux
    from backend.security.sous_processus import GROUPE_PROPRE, environnement_minimal, tuer_groupe
    from backend.services import routines_agent

    debut = time.time()
    bilan: dict[str, Any] = {"a": debut, "routines": [j.get("id") for j in dues]}
    delai = delai_du_passage(dues)
    modele = modele_de_l_agent()
    fenetre = fenetre_de(modele) or None
    ordo = get_execution_scheduler()
    try:
        bail = await ordo.accorder_async(
            model=modele, num_ctx=fenetre, source="routines_agent",
            runtime_id="llamacpp", decideur="routines_agent", attente_s=ATTENTE_BAIL_S,
            raison=f"routine(s) due(s) : {', '.join(str(j.get('name')) for j in dues)}")
    except BailRefuse as exc:
        return {**bilan, "statut": "reportee", "raison": f"bail refusé : {exc}"}
    proc = None
    try:
        await relais_agent.servir_sous_bail(bail, modele, fenetre or 0)
        canary = surveillance_flux.fabriquer_canary()
        env = surveillance_flux.environnement_avec_canary(environnement_minimal({
            "HERMES_HOME": str(routines_agent._hermes_home()),
            "HERMES_MANAGED_DIR": profil_execution_cli(
                TOOLSETS_ROUTINE, pythonpath_crochets=str(Path(__file__).resolve().parents[2]), budget_s=delai),
            "CUSTOM_BASE_URL": relais_agent.point_d_acces(CLE_RELAIS),
            # Le relais n'en lit aucune ; l'agent en exige une pour un
            # fournisseur `custom`. Jamais le jeton d'API de Hermes OS.
            "OPENAI_API_KEY": "relais-hermes-os",
            "PYTHONUTF8": "1",
        }), canary)
        # `environnement_minimal` écarte PYTHONPATH exprès (détournement de
        # sys.path), mais les hooks du profil managé sont des
        # `python -m config.hooks.…` qui ne se résolvent que depuis la racine du
        # dépôt. Sans elle, `garde_workspace` échouait en « No module named »,
        # le hook est fail-closed, et chaque read_file/search_files/write_file
        # de la routine était refusé : le briefing du 2026-10-17 s'est arrêté
        # sur « tool_call 8 fois sans progrès ». Même pose que lanceur_agent.
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        sans_terminal_local(env)
        commande, racine = _commande()
        # Encore une fois, juste avant le passage : servir le modèle prend
        # jusqu'à une quinzaine de secondes, assez pour que l'agent, dans un
        # tour de chat, ait déclenché une routine non approuvée (`cronjob`
        # `run` la réactive). La fenêtre restante est le démarrage du tick.
        await asyncio.to_thread(routines_agent.faire_respecter)
        approuvees_avant = {i for i, j in routines_agent.routines_du_disque().items()
                            if routines_agent.statut(j) == routines_agent.APPROUVEE}
        from backend.core import etat

        journal_gw = etat.chemin("routines", "gateway-passage.log")
        with relais_agent.pendant_le_tour(CLE_RELAIS, bail):
            async with gateway_du_passage(env, journal_gw) as gw:
                proc = await asyncio.create_subprocess_exec(
                    *commande, cwd=racine, env=env, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, **GROUPE_PROPRE)
                try:
                    sortie, erreurs = await asyncio.wait_for(proc.communicate(),
                                                             timeout=delai)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    tuer_groupe(proc.pid)
                    raise
                # Le tick rend la main dès que le gateway a pris la routine ; la routine, elle, court encore.
                await attendre_les_routines(dues, debut, max(delai - (time.time() - debut), 60.0), gw)
        texte = (sortie or b"").decode("utf-8", "replace")
        texte_err = (erreurs or b"").decode("utf-8", "replace")
        texte_gw = journal_gw.read_text(encoding="utf-8", errors="replace")[-20000:] if journal_gw.exists() else ""
        bilan.update(code=proc.returncode, sortie=texte[-1500:], erreurs=texte_err[-1500:])
        bilan["routines_verifiees"] = verifier(dues, debut, canary)
        # Le flux du tick lui-même, comme le mode jetable examine le sien
        # (`hermes_agent_cli._surveiller_la_sortie`) : un agent qui recrache
        # son environnement le fait aussi bien dans ses journaux.
        garde = surveillance_flux.SurveillanceFlux(canary=canary)
        for flux in (texte, texte_err, texte_gw):
            alerte = garde.bloc(flux)
            if alerte is not None:
                bilan["fuite"] = f"{alerte.motif.value} — {alerte.detail}"
                for v in bilan["routines_verifiees"]:
                    v["executee"] = False
                break
        # Ce qui a tourné sans figurer parmi les approuvées : la fenêtre
        # ci-dessus a servi. Dit, fort — jamais tu.
        intrus = [i for i, j in routines_agent.routines_du_disque().items()
                  if i not in approuvees_avant and _a_tourne_depuis(j, debut)]
        if intrus:
            bilan["non_approuvees_executees"] = intrus
            logger.error("routine(s) non approuvée(s) exécutée(s) : %s", intrus)
        bilan["statut"] = ("passee" if proc.returncode == 0 and all(
            v["executee"] and v.get("aboutie", True) for v in bilan["routines_verifiees"])
            else "echec")
    except GatewayIndisponible as exc:
        bilan.update(statut="echec", raison=str(exc))
    except asyncio.TimeoutError:
        bilan.update(statut="echec", raison=f"passage au-delà de {delai:.0f} s, tué")
    finally:
        ordo.liberer(bail)
    bilan["duree_s"] = round(time.time() - debut, 1)
    # Le bilan ne vivait qu'en mémoire : le 2026-10-22 un passage a consommé
    # le créneau du briefing sans rien exécuter et rien, nulle part, ne disait
    # ce que `cron tick` avait écrit. Un passage qui n'a pas abouti laisse
    # désormais sa sortie dans le journal.
    if bilan.get("statut") != "passee":
        logger.warning("passage du ticker %s (code %s, %.0f s) : %s | stdout: %s | stderr: %s",
                       bilan.get("statut"), bilan.get("code"), bilan["duree_s"],
                       bilan.get("raison") or [(v["id"], v["executee"], v.get("erreur"))
                                               for v in bilan.get("routines_verifiees") or []],
                       (bilan.get("sortie") or "").strip()[-600:],
                       (bilan.get("erreurs") or "").strip()[-600:])
        try:
            from backend.core import etat

            journal = etat.chemin("routines", "gateway-passage.log")
            if journal.exists():
                logger.warning("journal du gateway du passage : %s",
                               journal.read_text(encoding="utf-8", errors="replace").strip()[-600:])
        except OSError:
            pass
    return bilan


def delai_du_passage(dues: list[dict]) -> float:
    """Le délai d'un passage : celui de sa routine la plus longue."""
    from backend.services import briefing, routines_agent

    if any(routines_agent.genre_de(str(j.get("id"))) == briefing.GENRE for j in dues):
        return DELAI_BRIEFING_S
    return DELAI_PASSAGE_S


def verifier(dues: list[dict], debut: float, canary: str = "") -> list[dict]:
    """Ce que le disque dit de chaque routine due : a-t-elle tourné, et
    qu'a-t-elle laissé ? Le texte rendu est examiné pour le témoin de
    fuite, comme la sortie du mode jetable."""
    from backend.security import surveillance_flux
    from backend.services import briefing, routines_agent

    apres = routines_agent.routines_du_disque()
    verifiees = []
    for avant in dues:
        job_id = str(avant.get("id"))
        job = apres.get(job_id) or {}
        sortie = derniere_sortie(job_id)
        executee = bool(job.get("last_run_at")) and job.get("last_run_at") != avant.get(
            "last_run_at") and sortie is not None and sortie.stat().st_mtime >= debut - 1
        v = {"id": job_id, "executee": executee, "statut": job.get("last_status"),
             "erreur": job.get("last_error"), "sortie": str(sortie) if sortie else None}
        # Tourner n'est pas aboutir : l'agent note « ok » une routine qu'il a
        # lui-même abandonnée.
        arret = arret_de_l_agent(reponse_de(sortie)) if executee and sortie else None
        if arret:
            v.update(aboutie=False, statut="echec", erreur=arret)
        elif executee and sortie and routines_agent.genre_de(job_id) == briefing.GENRE:
            if inacheve := briefing.pas_redige(reponse_de(sortie)):
                v.update(aboutie=False, statut="echec", erreur=inacheve, a_refaire=True)
        if sortie is not None and canary:
            alerte = surveillance_flux.SurveillanceFlux(canary=canary).bloc(
                sortie.read_text(encoding="utf-8", errors="replace"))
            if alerte is not None:
                v.update(executee=False, fuite=f"{alerte.motif.value} — {alerte.detail}")
        verifiees.append(v)
    return verifiees


def _a_tourne_depuis(job: dict, debut: float) -> bool:
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(job.get("last_run_at"))).timestamp() >= debut - 1
    except (TypeError, ValueError):
        return False


def derniere_sortie(job_id: str) -> Optional[Path]:
    from backend.services.routines_agent import _hermes_home

    dossier = _hermes_home() / "cron" / "output" / job_id
    if not dossier.is_dir():
        return None
    fichiers = sorted(dossier.glob("*.md"))
    return fichiers[-1] if fichiers else None


def arret_de_l_agent(reponse: str) -> Optional[str]:
    """La raison, si la « réponse » d'une routine est en fait l'agent qui
    s'arrête avant la fin ; `None` pour une vraie réponse.

    Incident du 2026-10-09 : le briefing de 6 h a buté huit fois sur le même
    outil, le garde-fou de l'agent l'a arrêté, et son message d'arrêt —
    « I stopped retrying… send `continue` » — a été lu à voix haute et
    envoyé sur Telegram comme le briefing du jour, passage noté « ok ».
    Tous les arrêts anormaux de l'agent finissent par inviter à envoyer
    `continue` (`run_agent.py`, `agent/turn_explainers.py`) : une routine
    n'est pas une conversation, personne ne peut le faire. `[CRON_FAILURE]`
    est le marqueur d'échec que la consigne des routines donne à l'agent."""
    texte = (reponse or "").strip()
    if texte.startswith("[CRON_FAILURE]"):
        return "l'agent a déclaré la routine en échec"
    if "send `continue`" in texte:
        if texte.startswith("I stopped retrying"):
            return "l'agent s'est arrêté après plusieurs appels d'outil sans progrès"
        return "l'agent s'est arrêté avant la fin de la routine"
    return None


def reponse_de(sortie: Path) -> str:
    """Le texte de l'agent dans une sortie de routine : ce qui suit le
    dernier `## Response` (même règle que `cron/scheduler_prompt.py`)."""
    texte = sortie.read_text(encoding="utf-8", errors="replace")
    return texte.rpartition("## Response")[2].strip() if "## Response" in texte else ""


def surveiller_tickers_tiers(processus: Any = None) -> list[str]:
    """Un `hermes gateway`/`dashboard` vivant, à chaque minute.

    Décision du 2026-10-02 (écart du Lot E) : **dire, ne pas suspendre**.
    Ce ticker tiers passerait les routines approuvées hors bail ; le
    diagnostic ne le voyait que quand on le lançait. Les deux réponses
    « actives » étaient pires que le mal : tuer le processus, c'est
    arrêter un programme que l'opérateur a lancé lui-même (une passerelle
    de messagerie, par exemple) ; suspendre les routines approuvées, c'est
    couper son briefing pour un risque — une inférence hors bail — qui ne
    se réalise qu'à l'heure d'une routine. Le verrou de `cron tick`
    (`~/.hermes/cron/.tick.lock`) empêche déjà deux passages simultanés.
    Reste à le rendre visible : un événement à l'apparition et à la
    disparition (pas à chaque minute), et l'alerte dans l'état du ticker,
    que le Cerveau affiche.
    """
    from backend.diagnostic import tickers_tiers
    from backend.services.routines_agent import ROUTINES_EVENTS, _tracer

    trouves = tickers_tiers(processus)
    if bool(trouves) != bool(_etat.get("tickers_tiers")):
        _tracer(ROUTINES_EVENTS["ticker_tiers"], {"present": bool(trouves), "processus": trouves})
        if trouves:
            logger.error("ticker de routines tiers vivant, hors bail : %s", trouves)
    _etat["tickers_tiers"] = trouves
    return trouves


def alerte_tickers_tiers() -> Optional[str]:
    tiers = _etat.get("tickers_tiers") or []
    if not tiers:
        return None
    return (f"ticker tiers vivant ({tiers[0]}) : ses routines passeraient hors bail "
            "— l'arrêter, Hermes OS passe déjà les routines approuvées")


def _factory_au_travail() -> bool:
    try:
        from backend.factory.service import orchestrateur

        return orchestrateur().au_travail()
    except Exception:  # noqa: BLE001 - la Factory indisponible n'empêche pas une routine
        logger.debug("état de la Factory illisible", exc_info=True)
        return False


def ceder_a_la_factory(maintenant: Optional[float] = None) -> bool:
    """Vrai tant qu'une routine due doit attendre le travail de la Factory en cours, jamais plus de `REPORT_FACTORY_MAX_S`."""
    global _reporte_depuis
    if not _factory_au_travail():
        return False
    maintenant = time.monotonic() if maintenant is None else maintenant
    if _reporte_depuis is None:
        _reporte_depuis = maintenant
        logger.info("routine due reportée : un travail de la Factory tient la carte")
    return maintenant - _reporte_depuis < REPORT_FACTORY_MAX_S


async def _refaire_une_fois(bilan: dict) -> dict:
    """Un briefing arrêté avant d'être rédigé repart une fois, une seule, dans la même minute du ticker.

    Rien n'a été lu ni envoyé à ce stade. La relance passe par `declencher`, qui refuse une routine non approuvée,
    et par `passer` : même bail, même relais, même contrôle."""
    from backend.services import routines_agent

    ids = [v["id"] for v in bilan.get("routines_verifiees") or [] if v.get("a_refaire") and v["executee"]]
    if not ids:
        return bilan
    logger.warning("briefing arrêté avant d'être rédigé : relancé une fois")
    try:
        await asyncio.to_thread(routines_agent.declencher, ids[0])
        dues = [j for j in await asyncio.to_thread(routines_agent.faire_respecter) if str(j.get("id")) == ids[0]]
        second = await passer(dues) if dues else {}
    except Exception:  # noqa: BLE001 - la relance ratée laisse le premier bilan, qui dit l'échec
        logger.warning("relance du briefing impossible", exc_info=True)
        return bilan
    refaites = {v["id"]: v for v in second.get("routines_verifiees") or [] if v["executee"]}
    if not refaites:
        return bilan
    # Les autres routines du premier passage gardent leur verdict.
    verifiees = [refaites.get(v["id"], v) for v in bilan["routines_verifiees"]]
    return {**bilan, **second, "a": bilan.get("a"), "routines": bilan.get("routines"), "relance": True,
            "routines_verifiees": verifiees,
            "statut": "passee" if all(v["executee"] and v.get("aboutie", True) for v in verifiees) else "echec"}


async def un_tour() -> Optional[dict]:
    """Une minute du ticker : regarder s'il a un rival, faire respecter,
    puis passer si quelque chose est dû."""
    from backend.services import briefing, routines_agent

    try:
        await asyncio.to_thread(surveiller_tickers_tiers)
    except Exception:  # noqa: BLE001 - une lecture de /proc ratée ne bloque pas les routines
        logger.debug("recherche de tickers tiers impossible", exc_info=True)
    await faire_place_aux_routines()
    global _reporte_depuis
    dues = await asyncio.to_thread(routines_agent.faire_respecter)
    if not dues:
        _reporte_depuis = None
        return None
    if ceder_a_la_factory():
        return None
    _reporte_depuis = None
    _etat["en_cours"] = True
    try:
        bilan = await _refaire_une_fois(await passer(dues))
    finally:
        _etat["en_cours"] = False
    _etat["dernier_passage"] = bilan.get("a")
    _passages.appendleft({k: v for k, v in bilan.items() if k not in ("sortie", "erreurs")})
    from backend.services.routines_agent import _tracer

    _tracer("agent.routine.passage", {k: v for k, v in bilan.items()
                                       if k not in ("sortie", "erreurs")})
    for v in bilan.get("routines_verifiees") or []:
        if v["executee"] and routines_agent.genre_de(v["id"]) == briefing.GENRE:
            await briefing.preparer(v["id"], v.get("erreur") if v.get("a_refaire") else None)
    if bilan.get("statut") in ("echec",):
        # Un briefing coupé ou en échec ne disait rien : le 2026-10-23 il a fallu que l'opérateur demande
        # pour apprendre qu'il ne viendrait pas.
        # `preparer` dit déjà l'échec d'un briefing exécuté (message d'arrêt de l'agent) : pas deux messages.
        deja_dit = any(v["executee"] for v in bilan.get("routines_verifiees") or []
                       if routines_agent.genre_de(v["id"]) == briefing.GENRE)
        # Un tick sorti en code 0 qui n'a rien lancé n'a pas échoué : l'agent ne la tenait pas pour échue
        # (« No jobs due », rattrapage limité à 2 h) ; l'alerte du 2026-10-23 à 08 h 01 était fausse.
        pas_due = (bilan.get("code") == 0 and not bilan.get("raison")
                   and not any(v["executee"] for v in bilan.get("routines_verifiees") or []))
        if pas_due:
            logger.info("passage sans routine échue pour l'agent : aucune alerte")
        if not deja_dit and not pas_due and any(routines_agent.genre_de(str(j.get("id"))) == briefing.GENRE
                                for j in dues):
            await briefing.signaler_echec(bilan)
    return bilan


async def sauvegarde_hebdomadaire() -> None:
    """La sauvegarde complète de l'agent, tous les 7 jours, hors des heures du briefing (4 h à 8 h) et jamais
    pendant un passage. Échoue en silence pour le ticker : `outils_agent.sauvegarder` le journalise."""
    from backend.services import outils_agent

    if _etat.get("en_cours") or 4 <= time.localtime().tm_hour < 8:
        return
    if not await asyncio.to_thread(outils_agent.sauvegarde_due):
        return
    # Une tentative par heure au plus : un échec ne boucle pas toutes les minutes.
    derniere = _etat.get("sauvegarde_tentee") or 0.0
    if time.time() - derniere < 3600:
        return
    _etat["sauvegarde_tentee"] = time.time()
    await asyncio.to_thread(outils_agent.sauvegarder)


async def boucle() -> None:
    from backend.services import briefing

    _etat["actif"] = True
    reprise = False
    try:
        while True:
            await asyncio.sleep(PERIODE_S)
            try:
                if not reprise:
                    reprise = True
                    await briefing.reprendre()
                await un_tour()
                await sauvegarde_hebdomadaire()
                # Le Cerveau affiche déjà `erreur` : l'alerte y prend place
                # tant que le rival vit, sans écran nouveau.
                _etat["erreur"] = alerte_tickers_tiers()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - dit, et la minute suivante réessaie
                _etat["erreur"] = f"{type(exc).__name__}: {exc}"
                logger.warning("ticker des routines : %s", _etat["erreur"])
    finally:
        _etat["actif"] = False


def demarrer() -> Optional[asyncio.Task]:
    global _tache
    if desactive():
        logger.info("ticker des routines désactivé (HERMES_ROUTINES_TICKER)")
        return None
    if _tache is None or _tache.done():
        _tache = asyncio.get_running_loop().create_task(boucle(), name="ticker-routines")
    return _tache


async def arreter() -> None:
    global _tache
    if _tache is not None:
        _tache.cancel()
        try:
            await _tache
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
        _tache = None
