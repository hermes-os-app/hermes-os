"""Le terminal de Hermes Agent n'est permis que dans un conteneur jetable.

Décision de l'opérateur (2026-10-01) : rouvrir le terminal de l'agent, dans
Docker. Il avait été coupé parce qu'il ne demande aucune permission —
mesuré le 2026-08-21, trois écritures refusées par Aegis, puis « Let me try
using the terminal directly » et le fichier hors du workspace. Dans un
conteneur, ce qu'il peut toucher se réduit à ce qu'on y monte.

Une seule définition de « isolé », lue par les trois gardes qui en
décident : le lanceur (avant de démarrer l'agent, sur le profil), et les
deux crochets `pre_tool_call` (à chaque appel, sur l'environnement du
processus). Deux définitions divergeraient, et la plus laxiste gagnerait.

Isolé veut dire, tout à la fois :

- backend `docker` (Docker sans privilèges root sur cette machine) ;
- un conteneur **par session**, détruit avec elle, jamais réutilisé d'un
  processus à l'autre — sinon le conteneur d'une conversation verrait le
  workspace monté par une autre ;
- le workspace de la session monté sur `/workspace`, **et rien d'autre** :
  aucun volume, aucune variable transmise, aucun argument `docker run` ;
- sans route directe vers Internet : soit aucun réseau (`docker_network:
  false`), soit — décision du 2026-10-21 — le seul réseau interne
  `RESEAU_FILTRE` (Docker `--internal`), dont l'unique voisin est le proxy de
  sortie à liste blanche et journal (`backend/runtime/proxy_sortie.py`). Les
  deux formes sont exigées *à la lettre* : `docker_network: true` seul, un
  autre réseau, ou une autre variable d'environnement referment le terminal.

Ce que l'agent monte de lui-même, en **lecture seule**, et qu'aucune clé de
profil ne retire (relevé par `docker inspect` le 2026-10-01) : ses caches
(`~/.hermes/cache/*`, `images`, `attachments`) et une copie épurée de ses
Skills — rien qu'il ne lise déjà par ses propres outils. Et, s'ils
existaient, les fichiers d'identifiants qu'une Skill déclare
(`required_credential_files`, `tools/credential_files.py` de l'agent) : la
Skill Google Workspace en déclare deux, absents de cette machine. Sans
réseau, ils ne serviraient qu'à être lus ; c'est la limite connue.

Sans dépendance hors bibliothèque standard : les crochets tournent sous
l'interpréteur de l'agent (voir `acp_tool_guard.py`).
"""
from __future__ import annotations

import json
from typing import Any, Mapping

#: Ce que chaque clé du profil doit valoir. `None` : vide (liste, dict ou
#: chaîne vide).
EXIGENCES: dict[str, Any] = {
    "backend": "docker",
    "container_persistent": False,
    "docker_persist_across_processes": False,
    "docker_mount_cwd_to_workspace": True,
    "docker_network": False,
    "docker_volumes": None,
    "docker_forward_env": None,
    "docker_env": None,
    "docker_extra_args": None,
    "docker_shared_container_key": None,
}

#: Le réseau interne du mode « sortie filtrée » et ce qu'il impose, au caractère
#: près. Une seule définition, lue par le lanceur et les deux crochets.
RESEAU_FILTRE = "hermes-os-egress"
PROXY_CONTENEUR = "hermes-os-egress-proxy"
PROXY_FILTRE = f"http://{PROXY_CONTENEUR}:3128"
EXTRA_ARGS_FILTRE = ["--network", RESEAU_FILTRE]
#: Les seuls volumes que le mode filtré monte : les caches des gestionnaires de
#: paquets, en volumes nommés (jamais un chemin de l'hôte). Sans eux chaque
#: session retéléchargeait tout. Liste fermée, comparée à la lettre : un autre
#: volume referme le terminal. Limite connue : un cache partagé entre sessions
#: est un vecteur d'empoisonnement entre elles (pip met en cache des réponses
#: HTTP) ; npm vérifie l'intégrité de ce qu'il relit. Purgeable depuis l'interface.
CACHES_PAQUETS = [
    "hermes-os-cache-pip:/root/.cache/pip",
    "hermes-os-cache-npm:/root/.npm",
    "hermes-os-cache-cargo:/root/.cargo/registry",
]
ENV_FILTRE = {
    "HTTP_PROXY": PROXY_FILTRE, "HTTPS_PROXY": PROXY_FILTRE,
    "http_proxy": PROXY_FILTRE, "https_proxy": PROXY_FILTRE,
    "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1",
}

#: Le terminal local d'un projet de confiance (décision de l'opérateur du
#: 2026-10-21) : sur l'hôte, sans isolation, mais **chaque commande** est
#: soumise à Aegis et attend un humain (`acp_tool_guard`). Il se reconnaît à
#: l'environnement du processus agent — posé par Hermes OS à l'ouverture de la
#: session, depuis le réglage du projet — et à rien d'autre : ni le modèle ni
#: une commande ne peuvent le poser, l'environnement d'un parent ne se réécrit pas.
MODE_LOCAL_AEGIS = "local_aegis"
VARIABLE_MODE = "HERMES_OS_TERMINAL_MODE"


def mode_du_terminal(env: Mapping[str, str]) -> str:
    """`isole`, `local_aegis` ou `ferme` — pour l'environnement d'un processus agent."""
    if ecart_de_l_environnement(env) == "":
        return "isole"
    if env.get(VARIABLE_MODE) == MODE_LOCAL_AEGIS and env.get(variable("backend")) == "local":
        return MODE_LOCAL_AEGIS
    return "ferme"


def environnement_local_aegis(workspace: str = "") -> dict[str, str]:
    """Les variables d'une session au terminal local : l'agent lit `TERMINAL_ENV`
    avant son profil, qui reste Docker (le socle isolé). Le répertoire de travail
    est le workspace de l'hôte : `/workspace`, celui du profil, n'y existe pas."""
    env = {variable("backend"): "local", VARIABLE_MODE: MODE_LOCAL_AEGIS}
    if workspace:
        env[variable("cwd")] = workspace
    return env


#: Les outils que l'isolation rouvre. `execute_code` reste fermé : il n'a
#: pas été demandé, et un outil de moins hors d'Aegis vaut mieux qu'un de plus.
OUTILS_ROUVERTS = frozenset({"terminal", "process", "process_manage"})


def variable(cle: str) -> str:
    """Le nom de variable d'environnement que l'agent lit pour `cle`
    (`hermes_cli.config.TERMINAL_CONFIG_ENV_MAP`)."""
    return "TERMINAL_ENV" if cle == "backend" else f"TERMINAL_{cle.upper()}"


def _booleen(valeur: Any) -> bool | None:
    if isinstance(valeur, bool):
        return valeur
    texte = str(valeur).strip().lower()
    if texte in ("true", "1", "yes", "oui", "on"):
        return True
    if texte in ("false", "0", "no", "non", "off"):
        return False
    return None


def _vide(valeur: Any) -> bool:
    if valeur in (None, "", [], {}):
        return True
    if isinstance(valeur, str):
        try:
            return json.loads(valeur) in ([], {}, "", None)
        except ValueError:
            return False
    return False


def _decode(valeur: Any) -> Any:
    if isinstance(valeur, str):
        try:
            return json.loads(valeur)
        except ValueError:
            return valeur
    return valeur


def _ecart(cle: str, valeur: Any, attendu: Any) -> str:
    if isinstance(attendu, (list, dict)):
        return "" if _decode(valeur) == attendu else f"{cle} doit valoir {json.dumps(attendu)}"
    if attendu is None:
        return "" if _vide(valeur) else f"{cle} doit être vide"
    if isinstance(attendu, bool):
        return "" if _booleen(valeur) is attendu else f"{cle} doit valoir {str(attendu).lower()}"
    return "" if str(valeur or "").strip().lower() == attendu else f"{cle} doit valoir {attendu}"


def profil_filtre(terminal: Mapping[str, Any]) -> dict[str, Any]:
    """Le profil `terminal` tel qu'il devient quand la sortie filtrée est
    ouverte : le socle sans réseau, plus — et seulement — le réseau interne et
    les variables du proxy. Le profil du dépôt reste le socle fermé."""
    return {**terminal, "docker_network": True, "docker_volumes": list(CACHES_PAQUETS),
            "docker_extra_args": list(EXTRA_ARGS_FILTRE), "docker_env": dict(ENV_FILTRE)}


_cache_pret: dict[str, Any] = {"quand": 0.0, "valeur": False}


def reseau_filtre_pret(duree_cache_s: float = 10.0) -> bool:
    """Le réseau interne existe-t-il (réellement `--internal`) et le proxy
    tourne-t-il, rattaché au bridge ET au réseau interne ? Lu sur Docker,
    jamais supposé. Bibliothèque standard seulement (le lanceur tourne sous
    l'interpréteur de l'agent). Faux au moindre doute : le terminal retombe
    alors sans réseau, jamais sur un réseau ouvert."""
    import subprocess
    import time

    if time.monotonic() - _cache_pret["quand"] < duree_cache_s:
        return bool(_cache_pret["valeur"])
    pret = False
    try:
        interne = subprocess.run(["docker", "network", "inspect", RESEAU_FILTRE, "-f", "{{.Internal}}"],
                                 capture_output=True, text=True, timeout=10, check=False, encoding="utf-8", errors="replace")
        proxy = subprocess.run(["docker", "inspect", PROXY_CONTENEUR, "-f",
                                "{{.State.Running}} {{json .NetworkSettings.Networks}}"],
                               capture_output=True, text=True, timeout=10, check=False, encoding="utf-8", errors="replace")
        if interne.returncode == 0 and interne.stdout.strip() == "true" and proxy.returncode == 0:
            tete, _, reste = proxy.stdout.strip().partition(" ")
            reseaux = json.loads(reste or "{}")
            pret = tete == "true" and RESEAU_FILTRE in reseaux and "bridge" in reseaux
    except (OSError, ValueError, subprocess.SubprocessError):
        pret = False
    _cache_pret.update(quand=time.monotonic(), valeur=pret)
    return pret


#: Posée par le parent pour une session du chat : quelqu'un regarde, donc la porte peut demander (2026-12-24).
VARIABLE_CHAT = "HERMES_OS_CHAT"

#: Posée par le parent pour une session dont le rôle ne doit rien écrire : le
#: workspace se monte alors `:ro`. Test du site, 2026-10-22 : refuser
#: `write_file` ne suffisait pas, un rôle en lecture seule écrivait au
#: terminal (`cat > /workspace/index.html << EOF`), et une heuristique sur la
#: ligne de commande ne ferme que les contournements qu'elle connaît.
VARIABLE_LECTURE_SEULE = "HERMES_OS_WORKSPACE_LECTURE_SEULE"


#: Les dossiers que l'opérateur ouvre à l'assistant du chat, en lecture ou en écriture (2026-12-23,
#: `backend/security/dossiers_lecture.py`). Posée par le parent, comme les autres : la liste JSON exacte des volumes.
VARIABLE_DOSSIERS_LECTURE = "HERMES_OS_DOSSIERS_LECTURE"


def volumes_ouverts(env: Mapping[str, str]) -> list[str] | None:
    """Les volumes de `VARIABLE_DOSSIERS_LECTURE`, `None` si l'un d'eux n'est pas un accès que l'opérateur sait donner.

    Trois formes, rien d'autre : un dossier à son propre chemin (`:ro`, ou `:rw` s'il l'a ouvert en écriture), un masque
    vide, `/dev/null` sur une clé. Toutes en chemin absolu, aucune sur le workspace."""
    brut = env.get(VARIABLE_DOSSIERS_LECTURE)
    if not brut:
        return []
    try:
        volumes = json.loads(brut)
    except ValueError:
        return None
    if not isinstance(volumes, list):
        return None
    for v in volumes:
        parties = v.split(":") if isinstance(v, str) else []
        if len(parties) != 3 or parties[2] not in ("ro", "rw") or not all(p.startswith("/") for p in parties[:2]):
            return None
        source, cible, droit = parties
        # L'écriture ne vaut que pour un dossier à son propre chemin, jamais pour un masque (2026-12-24).
        if droit == "rw" and source != cible:
            return None
        if cible in ("/", MONTAGE) or cible.startswith(MONTAGE + "/") or ".." in cible.split("/"):
            return None
        if source != cible and source != "/dev/null" and not source.endswith("/cache/dossier-vide"):
            return None
    return volumes


def volume_lecture_seule(workspace: str) -> str:
    """Le seul volume en plus que le terminal d'un rôle en lecture seule
    admet : le workspace de la session, au point de montage du profil, `:ro`."""
    return f"{workspace}:{MONTAGE}:ro"


def exigences(reseau_filtre: bool, workspace_lecture_seule: str = "", ouverts: list[str] | None = None) -> dict[str, Any]:
    """Ce que chaque clé doit valoir, selon que le terminal est sans réseau ou
    sur le réseau interne filtré, et que le workspace est monté en lecture
    seule ou non. Rien d'autre n'est isolé."""
    exigees = dict(EXIGENCES) if not reseau_filtre else {
        **EXIGENCES, "docker_network": True, "docker_volumes": CACHES_PAQUETS,
        "docker_extra_args": EXTRA_ARGS_FILTRE, "docker_env": ENV_FILTRE}
    if workspace_lecture_seule:
        # Avec un volume explicite sur /workspace, l'agent ne monte pas le cwd
        # en lecture-écriture (`_mount_args` : `workspace_explicitly_mounted`).
        exigees["docker_volumes"] = [*(CACHES_PAQUETS if reseau_filtre else []),
                                     volume_lecture_seule(workspace_lecture_seule)]
    if ouverts:
        exigees["docker_volumes"] = [*(exigees["docker_volumes"] or []), *ouverts]
    return exigees


def _motif(filtre: bool, ecart: str) -> str:
    """`docker_network: true` n'est permis qu'à la lettre du réseau filtré : un
    écart dit d'abord ce qui est en jeu, pour qu'on ne lise pas « réseau ouvert »."""
    if filtre and not ecart.startswith("docker_network"):
        return f"docker_network true exige le réseau interne filtré exact : {ecart}"
    return ecart


def _filtre_demande(valeur: Any) -> bool:
    return _booleen(valeur) is True


def ecart_du_profil(terminal: Any) -> str:
    """`""` si la section `terminal` du profil isole, sinon pourquoi pas."""
    if not isinstance(terminal, Mapping):
        return "aucune section terminal"
    filtre = _filtre_demande(terminal.get("docker_network"))
    for cle, attendu in exigences(filtre).items():
        ecart = _ecart(cle, terminal.get(cle), attendu)
        if ecart:
            return _motif(filtre, ecart)
    return ""


def ecart_de_l_environnement(env: Mapping[str, str]) -> str:
    """`""` si l'environnement du processus agent isole, sinon pourquoi pas.

    Une variable absente n'est pas « par défaut » : le défaut de l'agent est
    le moins isolé (conteneur persistant, partagé, réseau ouvert)."""
    filtre = _filtre_demande(env.get(variable("docker_network")))
    lecture_seule = ""
    if env.get(VARIABLE_LECTURE_SEULE) == "1":
        lecture_seule = str(env.get("HERMES_OS_WORKSPACE") or "")
        if not lecture_seule:
            return "workspace en lecture seule demandé sans workspace"
    ouverts = volumes_ouverts(env)
    if ouverts is None:
        return f"{VARIABLE_DOSSIERS_LECTURE} : volume autre qu'un accès en lecture"
    for cle, attendu in exigences(filtre, lecture_seule, ouverts).items():
        nom = variable(cle)
        if attendu is not None and nom not in env:
            return f"{nom} absent"
        ecart = _ecart(cle, env.get(nom), attendu)
        if ecart:
            return _motif(filtre, ecart)
    return ""


def environnement(terminal: Mapping[str, Any]) -> dict[str, str]:
    """Les variables `TERMINAL_*` qui disent au processus agent ce que dit le
    profil — posées par le lanceur, pour que la décision ne dépende pas du
    moment où l'agent relit sa configuration."""
    sortie: dict[str, str] = {}
    for cle, valeur in terminal.items():
        if isinstance(valeur, (list, dict)):
            sortie[variable(cle)] = json.dumps(valeur)
        elif isinstance(valeur, bool):
            sortie[variable(cle)] = "true" if valeur else "false"
        elif valeur is not None:
            sortie[variable(cle)] = str(valeur)
    return sortie


#: Où le conteneur monte le workspace de la session
#: (`docker_mount_cwd_to_workspace`, exigé ci-dessus).
MONTAGE = "/workspace"


def vers_hote(chemin: str, racine: str) -> str:
    """Le chemin hôte d'un chemin vu dans le conteneur, ou `chemin` tel quel.

    Smoke test du 2026-10-07 : sous isolation, les outils de *fichiers* de
    l'agent passent eux aussi par le conteneur (`tools/file_tools.py`,
    `_get_file_ops` → l'environnement du terminal). Un `write_file` vers le
    chemin hôte du workspace a répondu « completed » et rien n'est apparu
    sur le disque : il avait écrit dans le système de fichiers jetable du
    conteneur. Le seul chemin qui atteint l'hôte est `/workspace/…` — que
    toute garde raisonnant en chemins hôtes prenait pour une sortie du
    workspace. Une sortie par `..` reste telle quelle, donc refusée."""
    import posixpath

    if not racine or not isinstance(chemin, str):
        return chemin
    normal = posixpath.normpath(chemin.strip()) if chemin.strip() else chemin
    if normal == MONTAGE:
        return racine
    if normal.startswith(MONTAGE + "/"):
        return posixpath.join(racine, normal[len(MONTAGE) + 1:])
    return chemin


def chemin_hote_perdu(chemin: str, racine: str) -> str:
    """Le chemin `/workspace/…` à employer quand `chemin` vise le workspace
    par son chemin **hôte** — qui, dans le conteneur, n'existe pas : l'écrire
    le perd sans erreur. `""` sinon."""
    import posixpath

    if not racine or not isinstance(chemin, str) or not chemin.strip().startswith("/"):
        return ""
    normal = posixpath.normpath(chemin.strip())
    base = posixpath.normpath(racine)
    if normal == base:
        return MONTAGE
    if normal.startswith(base.rstrip("/") + "/"):
        return posixpath.join(MONTAGE, normal[len(base.rstrip("/")) + 1:])
    return ""
