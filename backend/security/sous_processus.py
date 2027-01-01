"""Ce qu'un sous-processus reçoit, et comment il meurt (§9.3 Lot C, item 12).

## L'environnement : une liste blanche, pas une copie

Cinq lanceurs d'agent — CLI, ACP, les deux passerelles de
`hermes_agent_bridge.py`, la sonde agentique — et le client oh-my-pi
partaient de `os.environ.copy()`. Tout ce que porte le processus du
backend passait donc à un agent qui exécute des outils : la session de
l'opérateur aujourd'hui, les clés d'API que §9.4 va y amener demain. Le
témoin de HOS-218 disait *si* l'agent recrachait son environnement ; rien
ne réduisait *ce qu'il y trouvait*.

Hermes Agent n'a besoin d'aucun secret de Hermes OS : il lit les siens
dans `~/.hermes/.env`. Ce qu'on lui passe, on le nomme (`ajouts`).

Le lanceur ACP (`ral/adapters/lanceur_agent.py`) filtrait déjà, **dans
l'enfant**, sous l'interpréteur de l'agent. Il garde sa liste — il ne peut
pas importer `backend` — et devient une seconde couche : le filtrage a
désormais lieu avant le `fork`, là où le parent décide.

`HERMES_AGENT_ENV_ALLOWLIST` (virgules) ajoute des noms, comme dans le
lanceur : l'opérateur qui veut passer une variable à l'agent la nomme.

## L'arbre : un groupe de processus, tué en entier

`proc.kill()` tue le Python de l'agent, pas ce qu'il a lancé — un serveur
MCP en stdio, une commande de terminal, un `npm run dev`. Ceux-là
survivaient, rattachés à systemd, jusqu'à l'arrêt du service. Lancé avec
`start_new_session=True`, l'agent est chef de son propre groupe ;
`os.killpg` atteint alors toute sa descendance qui n'a pas elle-même
changé de session.
"""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from pathlib import Path
from collections.abc import Iterable, Mapping

from backend.core.plateforme import DETACHE, SIGKILL, WINDOWS, tuer_arbre

# Union des deux listes qui existaient (`lanceur_agent.ENV_AUTORISES`,
# `integrations/omarchy/environment._RUNTIME_ENV_KEYS`). Rien qui porte
# un secret : identité, chemins, locale, session graphique, GPU.
NOMS_AUTORISES = frozenset({
    "HOME", "USER", "LOGNAME", "SHELL", "PATH", "PWD", "OLDPWD", "TERM",
    "COLORTERM", "LANG", "LC_ALL", "TMPDIR", "TMP", "TEMP", "TZ", "DISPLAY",
    "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "HERMES_HOME",
    "HERMES_CONFIG", "OLLAMA_HOST", "OLLAMA_MODELS", "HSA_OVERRIDE_GFX_VERSION",
    "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "ROCM_PATH",
    "PYTHONUNBUFFERED",
    # PYTHONPATH, LD_PRELOAD, LD_LIBRARY_PATH exclus : ils détournent ce
    # que l'enfant charge. L'agent a son propre interpréteur.
})
PREFIXES_AUTORISES = ("LC_", "XDG_")
if WINDOWS:
    # Sans SYSTEMROOT, Python n'ouvre pas une prise réseau ; sans PATHEXT, `npm` et `git` sont introuvables.
    NOMS_AUTORISES |= {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME", "HOMEDRIVE",
                       "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "CUDA_PATH", "CUDA_VISIBLE_DEVICES"}


def environnement_minimal(ajouts: Mapping[str, str] | None = None, *,
                          base: Mapping[str, str] | None = None,
                          noms: Iterable[str] = ()) -> dict[str, str]:
    """L'environnement d'un sous-processus : la liste blanche, les noms
    que l'opérateur a ajoutés, puis ce que l'appelant pose explicitement."""
    source = os.environ if base is None else base
    permis = set(NOMS_AUTORISES) | set(noms)
    for nom in source.get("HERMES_AGENT_ENV_ALLOWLIST", "").split(","):
        if nom.strip().isidentifier():
            permis.add(nom.strip())
    env = {k: v for k, v in source.items()
           if k in permis or k.startswith(PREFIXES_AUTORISES)}
    if WINDOWS:
        # Sans HERMES_HOME, l'agent prend là `%LOCALAPPDATA%\hermes`, pas le `~\.hermes` où Hermes OS l'installe : il
        # y préparait un second environnement, se relançait hors de notre lanceur et mourait (essai du 2026-12-24).
        env.setdefault("HERMES_HOME", str(Path.home() / ".hermes"))
    env.update({k: str(v) for k, v in (ajouts or {}).items()})
    return env


# À passer à `Popen` / `create_subprocess_exec` : l'enfant devient chef
# de son groupe, que `tuer_groupe` peut ensuite viser en entier.
GROUPE_PROPRE = DETACHE


def tuer_groupe(pid: int | None, sig: int = SIGKILL) -> None:
    """Signale tout le groupe dont `pid` est le chef. Sans effet si le
    groupe n'existe plus — l'arrêt d'un processus mort n'est pas une
    erreur."""
    # Jamais notre propre groupe : sans `start_new_session`, le pid d'un
    # enfant n'est chef d'aucun groupe (killpg échoue), mais un pid faux ou
    # recyclé qui tomberait sur le nôtre tuerait le backend lui-même.
    if not isinstance(pid, int) or pid <= 1 or pid == (os.getpgrp() if hasattr(os, "getpgrp") else os.getpid()):
        return
    tuer_arbre(pid, sig)


def terminer_groupe(proc: subprocess.Popen, delai: float = 10.0) -> None:
    """SIGTERM au groupe, attente, puis SIGKILL au groupe.

    Le SIGKILL final part **même si le chef est déjà sorti** : un agent qui
    meurt proprement sur SIGTERM peut laisser derrière lui un enfant qui,
    lui, a ignoré le signal."""
    pid = getattr(proc, "pid", None)
    tuer_groupe(pid, signal.SIGTERM)
    # Le chef aussi, directement : s'il n'a pas été lancé en groupe propre,
    # `killpg` n'a rien atteint.
    try:
        proc.terminate()
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.wait(timeout=delai)
    except subprocess.TimeoutExpired:
        proc.kill()
    tuer_groupe(pid, SIGKILL)
    try:
        proc.wait(timeout=delai)
    except subprocess.TimeoutExpired:
        pass


def executer_groupe(commande, *, timeout: float | None = None,
                    capture_output: bool = False, input=None,
                    **kwargs) -> subprocess.CompletedProcess:
    """`subprocess.run`, mais l'enfant est chef de son groupe et, au délai
    ou à toute interruption, **le groupe entier** meurt.

    `subprocess.run(timeout=…)` ne tue que l'enfant direct. La sonde
    agentique et oh-my-pi lancent un agent qui lance à son tour des outils ;
    ceux-là survivaient au délai (oh-my-pi, 2026-09-19 : des `bun` encore
    actifs des minutes après leur test, cause alors non isolée — d'où son
    interrupteur). Même contrat que
    `subprocess.run` pour le reste : `TimeoutExpired` relevé, code de
    sortie non vérifié.

    Point d'injection des tests : ils remplacent *cette* fonction dans le
    module appelant, jamais `subprocess.run`, que ce code n'appelle pas.
    """
    if capture_output:
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    if input is not None:
        kwargs["stdin"] = subprocess.PIPE
    with subprocess.Popen(commande, **kwargs, **GROUPE_PROPRE) as proc:
        try:
            stdout, stderr = proc.communicate(input, timeout=timeout)
        except BaseException:
            # Pas de `communicate()` de vidange ensuite : un descendant sorti
            # du groupe (setsid) garderait le tube ouvert et la bloquerait.
            terminer_groupe(proc, delai=5.0)
            raise
    return subprocess.CompletedProcess(commande, proc.returncode, stdout, stderr)


async def terminer_groupe_async(proc: asyncio.subprocess.Process,
                                delai: float = 10.0) -> None:
    pid = getattr(proc, "pid", None)
    tuer_groupe(pid, signal.SIGTERM)
    try:
        proc.terminate()
    except (OSError, ProcessLookupError):
        pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=delai)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except (OSError, ProcessLookupError):
            pass
    tuer_groupe(pid, SIGKILL)
    try:
        await asyncio.wait_for(proc.wait(), timeout=delai)
    except asyncio.TimeoutError:
        pass

