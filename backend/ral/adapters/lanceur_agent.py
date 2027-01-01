"""Le canal de protocole n'appartient qu'au protocole (HOS-138).

Ce fichier est exécuté par l'interpréteur Hermes Agent, à la place de
`python -m acp_adapter`. Il applique trois invariants avant de céder la main :

* aucun sous-processus lancé par l'agent n'hérite du canal ACP ;
* l'agent ne reçoit pas l'environnement complet du processus Hermes OS ;
* le profil ACP désactive les toolsets d'exécution et installe un hook
  fail-closed, car la configuration `disabled_toolsets` peut être ignorée par
  certaines versions de l'ACP upstream.

Le hook workspace reste une défense en profondeur. Il n'est jamais décrit
comme une sandbox : la frontière système est l'interdiction des capacités
localement exécutables tant qu'un backend réellement isolé n'est pas garanti.
"""
from __future__ import annotations

import copy
import json
import os
import re
import runpy
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Iterable

_MUET = subprocess.DEVNULL
RANGS = {"stdin": 3, "stdout": 4}

ENV_AUTORISES = frozenset({
    "HOME", "USER", "LOGNAME", "SHELL", "PATH", "PWD", "OLDPWD", "TERM",
    "COLORTERM", "LANG", "LC_ALL", "TMPDIR", "TMP", "TEMP", "TZ", "DISPLAY",
    "WAYLAND_DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
    "XDG_SESSION_TYPE", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "HERMES_HOME",
    "HERMES_CONFIG", "HERMES_OS_WORKSPACE", "HERMES_WRITE_SAFE_ROOT",
    "HERMES_CANARY_TOKEN", "HERMES_OS_TERMINAL_MODE", "HERMES_OS_OUTILS_REFUSES", "HERMES_OS_WORKSPACE_LECTURE_SEULE",
    "HERMES_OS_DOSSIERS_LECTURE", "HERMES_OS_CHAT", "HERMES_OS_PROFIL_ROLE", "OLLAMA_HOST", "OLLAMA_MODELS", "HSA_OVERRIDE_GFX_VERSION",
    "ROCR_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "PYTHONUNBUFFERED",
    # Le llama-server géré, posé par `hermes_agent_acp.py`. Absent d'ici
    # jusqu'au 2026-09-30 : le filtre le jetait, et l'agent retombait sur
    # le `base_url` de la surcouche managée — `:8090`, qui n'était juste
    # que parce que c'est le port par défaut (mesuré, §9.3 Lot C item 12).
    "CUSTOM_BASE_URL",
    # PYTHONPATH deliberately excluded: same sys.path-hijack risk as
    # LD_PRELOAD/LD_LIBRARY_PATH, which this allowlist already excludes.
    # The agent has its own interpreter/venv (see hermes_agent_cli.py) and
    # doesn't need it to find its own dependencies.
})
ENV_PREFIXES_AUTORISES = ("LC_", "XDG_")
if os.name == "nt":
    # Même ajout que `backend/security/sous_processus.py`, recopié : ce fichier tourne dans l'interpréteur de l'agent.
    ENV_AUTORISES |= {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE", "USERNAME", "HOMEDRIVE",
                      "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"}


def museler(args: tuple, kwargs: dict) -> dict:
    complete = dict(kwargs)
    for canal, rang in RANGS.items():
        if len(args) > rang:
            continue
        if complete.get(canal) is None:
            complete[canal] = _MUET
    return complete


def environnement_isole(base: dict[str, str]) -> dict[str, str]:
    """Construit l'environnement minimal transmis à Hermes Agent."""
    noms = set(ENV_AUTORISES)
    for nom in base.get("HERMES_AGENT_ENV_ALLOWLIST", "").split(","):
        propre = nom.strip()
        if propre and propre.isidentifier():
            noms.add(propre)
    return {
        nom: valeur
        for nom, valeur in base.items()
        if nom in noms or nom.startswith(ENV_PREFIXES_AUTORISES)
    }


def isoler_les_sous_processus() -> None:
    """Rend stdin/stdout muets pour tout enfant qui ne les demande pas."""
    original = subprocess.Popen.__init__

    def __init__(self, *args, **kwargs):
        return original(self, *args, **museler(args, kwargs))

    subprocess.Popen.__init__ = __init__


def configurer_racine_ecriture() -> str:
    workspace = os.environ.get("HERMES_OS_WORKSPACE", "").strip()
    if workspace:
        racine = os.path.abspath(workspace)
        racines = [racine]
        if fichiers_dans_le_conteneur():
            # Smoke test 2026-10-07 : sous conteneur, `write_file` vise
            # `/workspace/…` — le seul chemin qui atteint l'hôte — et l'agent
            # le refusait comme hors de la racine hôte. Dans le conteneur,
            # `/workspace` *est* ce workspace, et rien d'autre n'y est monté.
            racines.append(_terminal_isole().MONTAGE)
        # Dans le chat, c'est la porte ACP qui tranche une écriture hors du projet (accord, dossier ouvert, refus :
        # `backend/security/ecritures_hors_projet.py`). Cette racine-ci refusait avant qu'elle soit interrogée. La
        # liste des fichiers d'identifiants de l'agent reste, elle, appliquée sous toutes les racines.
        if os.environ.get(_terminal_isole().VARIABLE_CHAT) == "1":
            racines.append(os.sep)
        os.environ["HERMES_WRITE_SAFE_ROOT"] = os.pathsep.join(racines)
        return racine
    existante = os.environ.get("HERMES_WRITE_SAFE_ROOT", "").strip()
    return os.path.abspath(existante) if existante else ""


def _racine_repo() -> Path:
    return Path(__file__).resolve().parents[3]


def dossier_execution_gouvernee() -> str:
    """Le dossier fail-closed partagé par le harnais ACP, le mode jetable
    et la sonde agentique.

    **Doit être un dossier, pas un fichier.** L'agent installé ne lit
    jamais `HERMES_CONFIG` pour choisir sa configuration —
    `hermes_cli.config.get_config_path()` vaut inconditionnellement
    `$HERMES_HOME/config.yaml`. Le seul levier réel pour imposer une
    politique par-dessus la configuration réelle de l'utilisateur est la
    surcouche « managed scope » (`hermes_cli/managed_scope.py`) :
    `$HERMES_MANAGED_DIR/config.yaml`, fusionnée par-dessus
    `$HERMES_HOME/config.yaml` dans `load_config()`. Mesuré 2026-09-17 sous
    l'interpréteur réel de l'agent : pointer `HERMES_CONFIG` vers un fichier
    n'avait strictement aucun effet sur `load_config()`, alors que pointer
    `HERMES_MANAGED_DIR` vers ce dossier y fait apparaître
    `agent.disabled_toolsets`/`hooks.pre_tool_call`.

    Une seule définition de "ce qui doit être désactivé" : le dupliquer
    finirait par diverger sans que rien ne le signale, exactement le défaut
    mesuré derrière HOS-141 (un hook mort depuis des mois, sans alerte).
    """
    return str(_racine_repo() / "config" / "hermes-agent-managed")


def chemin_config_execution_gouvernee() -> str:
    """Le fichier réellement lu par le lecteur de configuration de l'agent
    une fois `HERMES_MANAGED_DIR` posé sur `dossier_execution_gouvernee()`."""
    return str(Path(dossier_execution_gouvernee()) / "config.yaml")


#: Les seuls toolsets qu'un profil d'exécution gouvernée doit désactiver.
#: Partagé par `enregistrer_les_hooks` (harnais ACP) et
#: `verifier_toolsets_desactives` (mode jetable) pour que les deux chemins
#: exigent exactement la même politique, jamais deux définitions qui
#: pourraient diverger.
TOOLSETS_EXECUTION_REQUIS = frozenset({"terminal", "code_execution"})

#: Le matcher exact attendu par le hook fail-closed. `process_manage` est
#: le vrai tool_name de contrôle de processus de fond dans l'agent
#: installé (`process` seul ne le couvre pas — mesuré 2026-09-17).
MATCHER_HOOK_EXECUTION = "^(terminal|process|process_manage|execute_code)$"


def _yaml():
    """PyYAML, ou le module YAML de l'agent, qui en a les mêmes fonctions. Depuis la 1.0, une installation neuve de l'agent
    n'apporte plus PyYAML : ce lanceur s'arrêtait à son premier `import yaml` et aucune mission ne démarrait. Une installation
    ancienne le gardait, donc rien ne le montrait (CI du 2026-12-24)."""
    try:
        import yaml
    except ModuleNotFoundError:
        import hermes_yaml as yaml  # type: ignore[no-redef]
    return yaml


def _terminal_isole():
    """`config/hooks/terminal_isole.py`, importable aussi depuis ce script
    lancé sous l'interpréteur de l'agent, avant que `main` ne pose
    `PYTHONPATH`."""
    racine = str(_racine_repo())
    if racine not in sys.path:
        sys.path.insert(0, racine)
    from config.hooks import terminal_isole

    return terminal_isole


def environnement_terminal() -> dict[str, str]:
    """Les `TERMINAL_*` du profil gouverné, à poser dans l'environnement de
    l'agent. Sans eux, l'agent ne les lit dans sa configuration qu'au
    premier appel de terminal — après le crochet qui doit en décider, et
    qui fermerait donc (mesuré : variable absente = non isolé)."""
    yaml = _yaml()

    profil = yaml.safe_load(Path(chemin_config_execution_gouvernee()).read_text(encoding="utf-8")) or {}
    terminal = profil.get("terminal")
    isole = _terminal_isole()
    if isole.ecart_du_profil(terminal):
        return {}
    # Un projet de confiance (réglage de l'opérateur, posé par Hermes OS à
    # l'ouverture de la session) : terminal local, chaque commande sous Aegis
    # (`acp_tool_guard`). Le profil reste le socle isolé ; le mode vient d'une
    # variable que seul le parent peut poser.
    # Sauf pour un rôle qui n'écrit pas : le terminal local ignore le montage `:ro`, et un rôle de relecture d'un
    # projet de confiance aurait retrouvé l'écriture au terminal (relevé le 2026-10-29). Il reste isolé, en lecture.
    if (os.environ.get(isole.VARIABLE_MODE) == isole.MODE_LOCAL_AEGIS
            and os.environ.get(isole.VARIABLE_LECTURE_SEULE) != "1"):
        return isole.environnement_local_aegis(os.environ.get("HERMES_OS_WORKSPACE", ""))
    # Le profil est le socle fermé (aucun réseau). La sortie filtrée s'y ajoute
    # seulement si l'opérateur l'a demandée (`sortie_reseau: filtree`) ET que
    # le proxy tourne vraiment : sinon le terminal reste sans réseau, jamais
    # sur un réseau ouvert (décision du 2026-10-21).
    if profil.get("sortie_reseau") == "filtree" and isole.reseau_filtre_pret():
        terminal = isole.profil_filtre(terminal)
    # Un rôle qui n'écrit pas : son terminal ne voit le workspace qu'en lecture.
    workspace = os.environ.get("HERMES_OS_WORKSPACE", "")
    if os.environ.get(isole.VARIABLE_LECTURE_SEULE) == "1" and workspace:
        terminal = {**terminal, "docker_volumes": [*(terminal.get("docker_volumes") or []),
                                                    isole.volume_lecture_seule(workspace)]}
    # Les dossiers que l'opérateur ouvre au chat, vérifiés un à un ; un volume d'une autre forme n'ouvre rien.
    ouverts = isole.volumes_ouverts(os.environ)
    if ouverts:
        terminal = {**terminal, "docker_volumes": [*(terminal.get("docker_volumes") or []), *ouverts]}
    return isole.environnement(terminal)


def fichiers_dans_le_conteneur() -> bool:
    """Les outils de fichiers de l'agent voient-ils le conteneur plutôt que
    l'hôte ? Oui dès que le profil isole le terminal : `tools/file_tools.py`
    de l'agent passe par l'environnement du terminal. Le workspace y est
    `terminal_isole.MONTAGE`, et un chemin hôte y écrit dans le vide
    (smoke test du 2026-10-07, voir `terminal_isole.vers_hote`)."""
    try:
        return environnement_terminal().get(_terminal_isole().variable("backend")) == "docker"
    except (OSError, ValueError):
        return False


def verifier_profil_execution_gouvernee() -> str:
    """Charge et valide le profil fail-closed partagé, ou lève. Rend le
    dossier à passer dans `HERMES_MANAGED_DIR`.

    Point d'entrée unique pour tout appelant qui lance Hermes Agent en
    sous-processus **sans** passer par le harnais ACP (`hermes_agent_cli`,
    `agentic_probe` — mesuré 2026-09-17, deux chemins distincts qui
    copiaient chacun `os.environ` et ne fixaient jamais de surcouche
    managée, donc lançaient l'agent avec son profil par défaut, sans
    `disabled_toolsets`, sous le toolset `coding` qui embarque `terminal`).
    Centraliser ici évite qu'un troisième appelant réinvente une troisième
    vérification qui pourrait diverger des deux premières.

    Lit le fichier directement (pas d'import agent-only) : cette fonction
    doit être appelable depuis l'interpréteur de Hermes OS, avant même
    qu'un sous-processus agent existe. Elle ne se fie pas au comportement
    fail-open de la surcouche managée côté agent (`managed_scope.py` :
    fichier absent/invalide → politique ignorée, en silence hormis un
    log) — Hermes OS doit refuser de lancer, pas laisser l'agent démarrer
    sans la politique.
    """
    yaml = _yaml()

    dossier = dossier_execution_gouvernee()
    fichier = chemin_config_execution_gouvernee()
    try:
        contenu = yaml.safe_load(Path(fichier).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as erreur:
        raise RuntimeError(
            f"profil de sécurité d'exécution illisible ({fichier}): "
            f"{type(erreur).__name__}: {erreur}") from erreur
    if not isinstance(contenu, dict):
        raise RuntimeError(f"profil de sécurité d'exécution invalide ({fichier})")
    verifier_toolsets_desactives(contenu)
    return dossier


def verifier_toolsets_desactives(config: dict) -> None:
    """Lève si le profil chargé n'interdit pas l'exécution locale.

    Fonction pure : ni import agent-only, ni accès disque. Utilisable
    depuis l'interpréteur de Hermes OS (mode jetable) comme depuis celui
    de l'agent (`enregistrer_les_hooks`), sur un dict déjà chargé.
    """
    agent_cfg = config.get("agent") or {}
    disabled = {
        str(item).strip()
        for item in (agent_cfg.get("disabled_toolsets") or [])
        if str(item).strip()
    }
    manquants = TOOLSETS_EXECUTION_REQUIS - disabled
    # 2026-10-01, décision de l'opérateur : le terminal peut rester ouvert
    # s'il tourne dans un conteneur isolé — la même règle que les crochets
    # appliquent à chaque appel (`config/hooks/terminal_isole.py`).
    # `code_execution` reste exigé fermé dans tous les cas.
    if "terminal" in manquants and _terminal_isole().ecart_du_profil(config.get("terminal")) == "":
        manquants = manquants - {"terminal"}
    if manquants:
        raise RuntimeError(
            "toolsets d'exécution non désactivés dans le profil : "
            + ", ".join(sorted(manquants)))


#: Le seul autre écart admis par `dossier_profil_role` : il ferme, il n'ouvre rien.
MEMOIRE_COUPEE = {"memory_enabled": False, "user_profile_enabled": False}


def profil_pour_role(toolsets: "Iterable[str]", *, sans_memoire: bool = False) -> str:
    """Le profil gouverné d'un rôle : le profil partagé, plus des suites d'outils retirées de la requête.

    Le garde-fou `politique_du_role` refuse un outil à l'appel, mais son schéma restait dans chaque requête
    (~16 000 caractères pour les rôles de la Factory, mesuré le 2026-10-22). Seule `agent.disabled_toolsets`
    le retire. Le profil dérivé ne change que cette clé ; le lanceur refuse tout autre écart
    (`dossier_profil_role`). Rend le dossier à passer dans `HERMES_OS_PROFIL_ROLE`.

    `sans_memoire` retire aussi le bloc figé MEMORY / USER PROFILE des instructions système (2026-11-06) : foyer,
    briefing et la messagerie n'ont rien à faire dans le prompt d'un rôle de la Factory, qui les payait à chaque ouverture."""
    import hashlib

    yaml = _yaml()

    from backend.core import etat

    partage_dir = verifier_profil_execution_gouvernee()
    partage = yaml.safe_load((Path(partage_dir) / "config.yaml").read_text(encoding="utf-8")) or {}
    agent = dict(partage.get("agent") or {})
    desactives = [str(t) for t in (agent.get("disabled_toolsets") or [])]
    agent["disabled_toolsets"] = desactives + sorted(set(toolsets) - set(desactives))
    profil = {**partage, "agent": agent}
    if sans_memoire:
        profil["memory"] = {**(partage.get("memory") or {}), **MEMOIRE_COUPEE}
    texte = yaml.safe_dump(profil, allow_unicode=True, sort_keys=False)
    empreinte = hashlib.sha256(texte.encode("utf-8")).hexdigest()[:12]
    fichier = etat.chemin("config", "profils-agent-role", empreinte, "config.yaml")
    if not fichier.is_file() or fichier.read_text(encoding="utf-8") != texte:
        provisoire = fichier.with_suffix(".tmp")
        provisoire.write_text(texte, encoding="utf-8")
        provisoire.replace(fichier)
    return str(fichier.parent)


def dossier_profil_role(candidat: str) -> str:
    """Le dossier de profil à imposer : `candidat` s'il ne diffère du profil partagé que par des suites
    d'outils retirées en plus, le profil partagé sinon. Jamais un profil plus permissif : hooks, terminal
    et modèle doivent être identiques, et aucune suite désactivée du profil partagé ne peut être rouverte."""
    base = dossier_execution_gouvernee()
    if not candidat:
        return base
    try:
        yaml = _yaml()

        a = yaml.safe_load((Path(base) / "config.yaml").read_text(encoding="utf-8")) or {}
        b = yaml.safe_load((Path(candidat) / "config.yaml").read_text(encoding="utf-8")) or {}
        retires_a = set((a.get("agent") or {}).get("disabled_toolsets") or [])
        retires_b = set((b.get("agent") or {}).get("disabled_toolsets") or [])
        a.get("agent", {}).pop("disabled_toolsets", None)
        (b.get("agent") or {}).pop("disabled_toolsets", None)
        if b.get("memory") == {**(a.get("memory") or {}), **MEMOIRE_COUPEE}:
            a["memory"] = b["memory"]
        if retires_a <= retires_b and a == b:
            return candidat
    except Exception:  # noqa: BLE001 — illisible : le profil partagé, jamais moins strict
        pass
    sys.stderr.write("[lanceur] profil de rôle refusé : profil partagé imposé\n")
    return base


def profil_execution_cli(supplementaires: "Iterable[str]" = (), *, pythonpath_crochets: str = "", budget_s: float = 0.0) -> str:
    """Le profil des lancements `cli.py --query` (mode jetable, sonde
    agentique) : le profil partagé, terminal **désactivé** en plus. Rend le
    dossier à passer dans `HERMES_MANAGED_DIR`.

    Deux raisons, mesurées le 2026-10-01 :

    1. **Aucun crochet n'y tourne.** L'agent n'enregistre ses crochets
       `pre_tool_call` qu'au démarrage ACP (`enregistrer_les_hooks`) ; en
       `--query`, la suppression de toolsets est le seul levier
       (`hermes_agent_cli._profil_execution_gouvernee`). Le terminal rouvert
       dans Docker le même jour n'y était donc vérifié par rien à chaque
       appel — seulement par la configuration.
    2. **Il y est aveugle.** Sous isolation par session
       (`container_persistent: false`), l'agent ne monte dans le conteneur
       que le dossier qu'une session ACP a enregistré
       (`tools/terminal_tool._resolve_task_host_cwd`) : en `--query`,
       `/workspace` est vide. Premier essai réel du banc d'impact des
       Skills : l'agent a fouillé le conteneur puis tenté un `git clone`
       sans réseau. Un fichier écrit au terminal y est perdu, sans erreur.

    Les outils de fichiers restent, mais passent eux aussi par le conteneur
    (`fichiers_dans_le_conteneur`, mesuré en ACP le 2026-10-07) ; ce qu'ils
    y voient en `--query`, où `/workspace` est vide, n'est pas mesuré. Plus strict
    que le profil partagé, jamais moins — vérifié sans l'exemption
    d'isolation que le harnais ACP, lui, peut accorder.

    `supplementaires` : des suites d'outils retirées en plus (une routine sans surveillance n'a ni sous-agents ni
    outil de recherche externe : `ticker_routines.TOOLSETS_ROUTINE`).

    `pythonpath_crochets` : la racine du dépôt, posée devant chaque crochet `python -m config.hooks.…` par
    `env PYTHONPATH=…`. Dans le gateway de Hermes Agent 0.22, l'environnement des crochets est épuré et
    `PYTHONPATH` n'y arrive plus : `garde_workspace` et `politique_du_role` échouaient (« No module named
    'config' »), fermés par défaut, et le briefing du 2026-10-23 ne pouvait plus ni lire un fichier ni appeler un
    outil de Hermes OS.

    `budget_s` : le temps annoncé à l'agent, qui reçoit l'ordre de conclure à 80 %. Celui du profil partagé (20 min) vient
    de l'Atelier ; le briefing, qui a 75 min, concluait à la seizième minute depuis le 2026-11-04."""
    yaml = _yaml()

    from backend.core import etat

    # Le contrôle partagé d'abord : un profil absent ou illisible lève ici
    # l'erreur de refus attendue, pas un `FileNotFoundError` en aval.
    partage_dir = verifier_profil_execution_gouvernee()
    partage = yaml.safe_load((Path(partage_dir) / "config.yaml").read_text(encoding="utf-8")) or {}
    agent = dict(partage.get("agent") or {})
    desactives = [str(t) for t in (agent.get("disabled_toolsets") or [])]
    en_plus = set(TOOLSETS_EXECUTION_REQUIS) | {str(t) for t in supplementaires}
    agent["disabled_toolsets"] = desactives + sorted(en_plus - set(desactives))
    if budget_s:
        agent["run_budget_seconds"] = int(budget_s)
    # `/workspace` est le dossier du conteneur des sessions ACP. Le terminal étant retiré ici, il ne désigne plus rien,
    # et l'agent 0.22 refuse d'ouvrir une session sur un dossier absent de l'hôte (2026-11-04).
    terminal = {k: v for k, v in (partage.get("terminal") or {}).items() if k != "cwd"}
    profil = {**partage, "agent": agent, "terminal": terminal}
    if pythonpath_crochets:
        crochets = copy.deepcopy(partage.get("hooks") or {})
        for evenement in crochets.values():
            for crochet in evenement if isinstance(evenement, list) else []:
                commande = str(crochet.get("command") or "")
                if commande.startswith("python -m config.hooks."):
                    crochet["command"] = f"env PYTHONPATH={shlex.quote(pythonpath_crochets)} {commande}"
        profil["hooks"] = crochets
    manquants = TOOLSETS_EXECUTION_REQUIS - set(agent["disabled_toolsets"])
    if manquants:  # pragma: no cover — construit juste au-dessus
        raise RuntimeError(f"profil CLI incomplet : {sorted(manquants)}")
    suffixe = "-" + "-".join(sorted({str(t) for t in supplementaires})) if supplementaires else ""
    if pythonpath_crochets:
        suffixe += "-crochets"
    if budget_s:
        suffixe += f"-{int(budget_s)}s"
    fichier = etat.chemin("config", f"profil-agent-cli{suffixe}", "config.yaml")
    provisoire = fichier.with_suffix(".tmp")
    provisoire.write_text(yaml.safe_dump(profil, allow_unicode=True, sort_keys=False),
                          encoding="utf-8")
    provisoire.replace(fichier)
    return str(fichier.parent)


#: Un nom inconnu, un code qui ne compile pas, une définition écrasée : jamais une affaire de goût.
REGLES_DU_CODE = ("E9", "F63", "F7", "F82", "F811")


def controle_du_code() -> dict:
    """Après chaque écriture d'un fichier Python, `ruff` dit à l'agent les noms inconnus que cette écriture vient d'ajouter.

    L'agent ne contrôlait que la syntaxe : `jsn.loads(…)` passait, et l'erreur ne se voyait qu'à l'exécution, des minutes plus tard
    (2026-12-27). `ruff` est déjà là pour l'Atelier et répond en 0,02 s. `{}` s'il manque : rien ne se télécharge.
    Les fichiers écrits dans un conteneur n'y passent pas, c'est l'agent qui le décide."""
    dossier = _racine_repo() / ".venv"
    exe = next((f for f in (dossier / "bin" / "ruff", dossier / "Scripts" / "ruff.exe") if f.is_file()), None)
    if exe is None:
        return {}
    return {
        "enabled": True, "install_strategy": "manual", "wait_timeout": 3.0, "warmup_timeout": 5.0,
        # Sans cette valeur, un seul démarrage raté coupe le contrôle jusqu'à la fin de la session.
        "broken_retry_seconds": 30.0,
        "servers": {"pyright": {"disabled": True}, "ruff-hermes": {
            "command": [str(exe), "server"], "extensions": [".py"], "root_markers": [".git", "pyproject.toml", "requirements.txt"],
            # `editorOnly` : les règles de style d'un projet ne sont pas des erreurs à corriger au milieu d'un travail.
            "initialization_options": {"settings": {"configurationPreference": "editorOnly", "lint": {"select": list(REGLES_DU_CODE)}}}}},
    }


#: Ce qu'une lecture rend d'un coup dans une conversation. Mesuré le 2026-12-27 : pour un numéro de port, Qwen4 ouvrait les 1 825
#: lignes de `models.yaml`, 43 000 jetons, 25 s de lecture avant de répondre. L'agent indique toujours où reprendre.
LECTURE_DU_CHAT = {"lignes": 500, "caracteres": 24_000, "terminal": 24_000}


#: Greffon livré avec Hermes Agent, éteint par défaut : vingt-cinq motifs (`pickle.load`, `yaml.load`, `verify=False`…) relus dans
#: ce que l'agent vient d'écrire. Il avertit dans la réponse de l'outil, il ne bloque pas : l'agent corrige au tour suivant.
GREFFONS_LIVRES = ("security-guidance",)


def greffons_actifs() -> list[str]:
    """Les greffons de l'opérateur, plus ceux de Hermes OS. Le profil **remplace** la liste de `~/.hermes/config.yaml` : n'écrire que
    les nôtres éteindrait les siens en silence. Ce qu'il a éteint le reste."""
    try:
        siens = _yaml().safe_load((Path(os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")) / "config.yaml").read_text(encoding="utf-8"))
        siens = (siens or {}).get("plugins") or {}
    except Exception:  # noqa: BLE001 - configuration absente ou illisible : ne toucher à rien
        return []
    actifs, eteints = siens.get("enabled") or [], siens.get("disabled") or []
    if not isinstance(actifs, list) or not isinstance(eteints, list):
        return []
    return [*actifs, *(g for g in GREFFONS_LIVRES if g not in actifs and g not in eteints)]


def competences_eteintes() -> list[str]:
    """Celles que l'opérateur a éteintes partout, plus celles qu'il a rangées pour le chat (`skills/competences_chat.py`). Le profil
    remplace la liste de sa configuration : n'écrire que les nôtres rallumerait les siennes."""
    from backend.skills.competences_chat import rangees

    if not (cachees := rangees()):
        return []
    siennes = ((_yaml().safe_load((Path(os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")) / "config.yaml")
                                  .read_text(encoding="utf-8")) or {}).get("skills") or {}).get("disabled") or []
    return sorted({*(siennes if isinstance(siennes, list) else [siennes]), *cachees})


def profil_avec_pythonpath(dossier: str, *, chat: bool = False) -> str:
    """Le dossier de profil `dossier`, dont chaque crochet `python -m config.hooks.…` porte `env PYTHONPATH=<dépôt>`.

    Hermes Agent 0.22 épure l'environnement des crochets : `PYTHONPATH` n'y
    arrive plus, `garde_workspace`, `politique_du_role`, `acp_tool_guard` et
    `chemins_hote_mcp` échouaient (« No module named 'config' ») et, fermés par
    défaut, refusaient tout outil — la Factory du 2026-10-28 concluait « les
    hooks bloquent », et le contrôle de l'arrière-plan lui donnait raison.

    Deux essais ont échoué avant celui-ci, mesurés : réécrire la commande dans
    la config chargée par le lanceur (l'agent resynchronise ses crochets depuis
    `load_config()`), puis envelopper `shell_hooks._spawn` (les crochets
    s'exécutent dans un autre processus que celui du lanceur). Seul le fichier
    de configuration est vu par tous : on le dérive, sans jamais toucher au
    profil du dépôt."""
    import hashlib

    yaml = _yaml()

    from backend.core import etat

    profil = yaml.safe_load((Path(dossier) / "config.yaml").read_text(encoding="utf-8")) or {}
    if controle := controle_du_code():
        profil["lsp"] = {**(profil.get("lsp") or {}), **controle}
    greffons = greffons_actifs()
    if greffons:
        profil["plugins"] = {**(profil.get("plugins") or {}), "enabled": greffons}
    # L'agent prépare d'avance le résumé de sa prochaine compaction. Sur un service en ligne, c'est gratuit ; ici la demande passe par le seul modèle
    # chargé, au milieu de la conversation. Mistral n'en garde qu'une en mémoire : 38 s pour résumer 1 989 jetons, 533 s pour en relire 176 158, puis
    # le résumé jeté, « pas plus petit que ce qu'il remplace » (2026-12-30).
    profil.setdefault("compression", {})["prepare_ahead"] = False
    if chat:
        # Une mission lit un fichier pour le modifier en entier ; une conversation cherche une réponse.
        profil["file_read_max_chars"] = LECTURE_DU_CHAT["caracteres"]
        profil["tool_output"] = {**(profil.get("tool_output") or {}), "max_lines": LECTURE_DU_CHAT["lignes"],
                                 "max_bytes": LECTURE_DU_CHAT["terminal"]}
        # L'élagage à chaud réécrit le milieu de l'historique. Le serveur local ne garde que ce qui n'a pas changé depuis
        # le début : chaque passage faisait relire toute la conversation (2 relectures complètes pour 13 sorties
        # d'outils raccourcies, 2026-12-21). Une mission est courte et y gagne ; une conversation y perd des minutes.
        profil.setdefault("compression", {})["proactive_prune_tokens"] = 0
        # Et un navigateur que l'opérateur voit, avec un profil gardé (`applications/navigateur.py`). Le chat seul : une
        # mission n'a personne devant l'écran.
        from backend.applications import navigateur

        if eteintes := competences_eteintes():
            profil["skills"] = {**(profil.get("skills") or {}), "disabled": eteintes}
        profil["browser"] = {**(profil.get("browser") or {}), **navigateur.pour_l_agent()}
        # L'agent 1.0 veut son navigateur dans le conteneur du terminal, dont l'image n'a pas d'écran : il refusait de
        # s'ouvrir (2026-12-24). Sur la machine, donc, mais son code passe par `garde_navigateur` et Hermes OS lui est fermé.
        profil["bot_desktop"] = {**(profil.get("bot_desktop") or {}), "placement": "gateway"}
    prefixe = f"env PYTHONPATH={shlex.quote(str(_racine_repo()))} "
    for evenement in (profil.get("hooks") or {}).values():
        for crochet in evenement if isinstance(evenement, list) else []:
            commande = str(crochet.get("command") or "")
            if commande.startswith("python -m config.hooks."):
                crochet["command"] = prefixe + commande
    contenu = yaml.safe_dump(profil, allow_unicode=True, sort_keys=False)
    empreinte = hashlib.sha256((dossier + contenu).encode()).hexdigest()[:12]
    fichier = etat.chemin("config", f"profil-acp-{empreinte}", "config.yaml")
    if not fichier.is_file() or fichier.read_text(encoding="utf-8") != contenu:
        provisoire = fichier.with_suffix(f".{os.getpid()}.tmp")
        provisoire.write_text(contenu, encoding="utf-8")
        provisoire.replace(fichier)
    return str(fichier.parent)


def servir_acp_ici(racine: str) -> str:
    """Le serveur ACP interne, quand l'agent installé n'en a plus (1.1.0 et suivantes).

    Une session y passe par un gateway permanent, un autre processus : ni nos gardes, ni le relais, ni le bail de la carte ne
    l'y suivent. `integrations/acp_interne` est le serveur que l'agent avait la veille de sa 1.1.0, branché sur son cœur actuel."""
    try:
        if "class SessionManager" in (Path(racine) / "acp_adapter" / "session.py").read_text(encoding="utf-8"):
            return "serveur ACP interne : celui de l'agent"
    except OSError:
        pass
    sys.path.insert(0, str(_racine_repo() / "integrations" / "acp_interne"))
    # Chargé tout de suite : l'agent remet son propre dossier en tête de `sys.path` plus tard.
    import acp_adapter  # noqa: F401
    return "serveur ACP interne : celui gardé par Hermes OS"


def forcer_agent_local() -> str:
    """Le serveur ACP exécute les tours **dans ce processus**, pas dans le gateway du profil.

    Hermes Agent 0.22.5 : `HermesACPAgent()` sans `session_manager` rend un
    `GatewayACPAgent`, simple « vue » d'un `hermes gateway run` unique par
    `HERMES_HOME`, démarré avec l'environnement de la **première** session et
    partagé ensuite. Mesuré le 2026-10-28 sur la Factory : le gateway né de la
    spécification (rôle en lecture seule, `HERMES_OS_OUTILS_REFUSES` avec
    `write_file`) servait aussi le constructeur, qui se voyait refuser
    l'écriture — et le workspace, le profil de rôle, le terminal et les crochets
    de la première session valaient pour toutes. Une session par rôle, avec son
    propre environnement, ne tient que dans un processus par session : on
    redonne à l'agent son gestionnaire de sessions local (chemin de 0.21, que
    les autres correctifs de ce lanceur supposent déjà)."""
    import acp.agent  # noqa: F401  (le paquet doit se charger avant la classe)
    from acp_adapter import server

    cible = server.HermesACPAgent
    if getattr(cible.__new__, "_hermes_os", False):
        return "agent local déjà imposé"

    def __new__(cls, session_manager=None):  # noqa: N807
        return object.__new__(cls)

    __new__._hermes_os = True
    cible.__new__ = __new__
    return "agent local imposé (pas de gateway partagé)"


def enregistrer_les_hooks() -> str:
    """Charge le profil ACP et refuse un démarrage sans la politique requise.

    Vérifie `HERMES_MANAGED_DIR`, pas `HERMES_CONFIG` : c'est le seul des
    deux que `load_config()` fusionne réellement (mesuré 2026-09-17, voir
    `dossier_execution_gouvernee`). `load_config()` ci-dessous applique
    déjà la surcouche managée ; revérifier `disabled_toolsets`/`hooks` sur
    son résultat, plutôt que faire confiance au fusionnage, couvre le cas
    fail-open de `managed_scope.py` — dossier absent ou fichier corrompu
    n'y lève jamais, seulement un log.
    """
    try:
        from agent.shell_hooks import register_from_config
        from hermes_cli.config import load_config

        dossier_managed = os.environ.get("HERMES_MANAGED_DIR", "")
        if not dossier_managed or not (Path(dossier_managed) / "config.yaml").is_file():
            raise RuntimeError(
                "dossier de politique managée absent ou incomplet : "
                f"{dossier_managed or '(vide)'}")
        config = load_config()
        verifier_toolsets_desactives(config)

        hooks = config.get("hooks") or {}
        pre_tool_call = hooks.get("pre_tool_call") or []
        garde_trouve = any(
            isinstance(item, dict)
            and str(item.get("command") or "").strip().endswith("python -m config.hooks.acp_tool_guard")
            and bool(item.get("fail_closed"))
            and str(item.get("matcher") or "").strip() == MATCHER_HOOK_EXECUTION
            for item in pre_tool_call
        )
        if not garde_trouve:
            raise RuntimeError("hook pre_tool_call ACP fail-closed absent du profil de sécurité")

        # Hermes Agent defaults to an interactive hook-consent path. This
        # profile is repository-owned, validated immediately above, and its
        # sole pre-tool hook is itself the mandatory security boundary. Pass
        # the explicit upstream switch rather than relying on an undocumented
        # local config key such as `hooks_auto_accept`.
        register_from_config(config, accept_hooks=True)
        isole = _terminal_isole()
        ecart = isole.ecart_de_l_environnement(os.environ)
        return ("hook pre_tool_call enregistré, exécution locale interdite, "
                + ("terminal Docker isolé ouvert" if not ecart
                   else "terminal local sous Aegis" if isole.mode_du_terminal(os.environ) == isole.MODE_LOCAL_AEGIS
                   else f"terminal fermé ({ecart})"))
    except Exception as erreur:
        raise RuntimeError(f"politique ACP de sécurité impossible à charger : {type(erreur).__name__}: {erreur}") from erreur


def corriger_compress_acp() -> str:
    """`/compress` par ACP ne réinjecte plus le prompt système dans lui-même.

    Hermes Agent 0.21.5 : `acp_adapter/commands.py` passe
    `system_message=agent._cached_system_prompt` à `compress_now`, dont la
    propre docstring dit que passer le prompt en cache « duplicated the
    identity block (#15281) » — le constructeur l'ajoute en contexte
    par-dessus le prompt qu'il reconstruit. Run 8 du 2026-10-07 : 21 815
    → 43 632 caractères (2 × 21 815 + `\n\n`) à la première compression
    lancée par Hermes OS, et chaque suivante l'empile encore. La
    compression devenait déficitaire : ~29 700 jetons avant, ~36 400 après.

    `None` est la valeur que l'agent attend (« makes `_compress_context`
    rebuild the prompt ») et celle de sa compression automatique. Correctif
    à retirer quand l'agent amont ne passera plus le prompt en cache."""
    try:
        import agent.conversation_compression_manual as manuel
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"correctif /compress non posé ({type(erreur).__name__})"
    origine = manuel.compress_now
    if getattr(origine, "_hermes_os", False):
        return "correctif /compress déjà posé"

    def compress_now(agent, *args, system_message=None, **kwargs):
        if system_message and system_message == getattr(agent, "_cached_system_prompt", None):
            system_message = None
        return origine(agent, *args, system_message=system_message, **kwargs)

    compress_now._hermes_os = True
    manuel.compress_now = compress_now
    return "correctif /compress posé"


def brancher_les_questions(attente_s: float = 900.0) -> str:
    """`clarify` pose sa question à Hermes OS, une à la fois, en `elicitation/create`.

    Le serveur local imposé par `forcer_agent_local` ne donne pas de `clarify_callback` à l'agent : seule la vue du gateway sait
    demander. L'outil répondait « not available in this execution context » (essai réel du 2026-12-25). Le format et la lecture
    de la réponse restent ceux de l'agent (`acp_adapter/elicitation.py`)."""
    import asyncio
    import concurrent.futures as cf
    import time

    try:
        import acp.agent  # noqa: F401  (le paquet doit se charger avant la classe)
        from acp_adapter import elicitation, server

        origine = server.HermesACPAgent._wire_turn_callbacks
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même, sans questions à choix
        return f"questions à choix non branchées ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "questions à choix déjà branchées"

    def _wire_turn_callbacks(self, state, session_id, conn, loop):
        rappels = origine(self, state, session_id, conn, loop)
        agent = state.agent

        def demander(questions):
            reponses: dict = {}
            for q in questions:
                attente = asyncio.run_coroutine_threadsafe(
                    conn._conn.send_request(elicitation.ELICITATION_METHOD,
                                            elicitation.build_clarify_elicitation(session_id, q)), loop)
                fin = time.monotonic() + attente_s
                while True:
                    try:
                        rendu = elicitation.elicited_answer(attente.result(timeout=0.5))
                        break
                    except cf.TimeoutError:
                        # « Arrêter » pendant la question : le fil de l'agent est ici, lui seul peut la lâcher.
                        arret = bool(getattr(agent, "_interrupt_requested", False))
                        if arret or time.monotonic() > fin:
                            attente.cancel()
                            return {"answers": reponses, "outcome": "cancelled" if arret else "timed_out"}
                reponses[q["qid"]] = rendu or None
            return {"answers": reponses, "outcome": "submitted"}

        agent.clarify_callback = demander if conn else None
        return rappels

    _wire_turn_callbacks._hermes_os = True
    server.HermesACPAgent._wire_turn_callbacks = _wire_turn_callbacks
    return "questions à choix branchées"


def attendre_les_sous_agents() -> str:
    """`delegate_task` attend son sous-agent dans le tour, au lieu de le détacher.

    Détaché, son résultat « revient comme un nouveau message » par le gateway ; le serveur local n'a personne pour le recevoir. Essai
    réel du 2026-12-25 : le modèle a annoncé « le sous-agent a fini » alors qu'il lisait encore sa demande, et le résultat était
    perdu. L'agent sait déjà attendre (`delegation.gateway_mode: inline`), mais ne lit ce réglage que dans le gateway."""
    try:
        import acp.agent  # noqa: F401
        from acp_adapter import session
        from agent.subagents.config import gateway_delegation_inline_scope

        origine = session.SessionManager._make_agent
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"sous-agents non attendus ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "sous-agents déjà attendus dans le tour"

    def _make_agent(self, **kwargs):
        with gateway_delegation_inline_scope(True):
            agent = origine(self, **kwargs)
        # Les outils se reconstruisent quand un serveur MCP arrive en retard, hors de cette portée : l'agent le retient.
        agent._delegation_inline = True
        return agent

    _make_agent._hermes_os = True
    session.SessionManager._make_agent = _make_agent
    return "sous-agents attendus dans le tour"


def couper_l_ame_de_l_operateur(profil: str) -> str:
    """Un profil sans mémoire (`profil_pour_role(sans_memoire=True)`, rôles de la Factory) perd aussi `SOUL.md`.

    Mesuré le 2026-11-12 : 7 600 caractères (~2 500 jetons) en tête de chaque fenêtre d'un rôle, payés à chaque
    ouverture : le contrat de conversation avec l'opérateur, son style de réponse, et le foyer (noms, dates de
    naissance) que `MEMOIRE_COUPEE` retirait déjà de la mémoire pour la même raison. Un rôle de la Factory rend un
    livrable que Hermes OS analyse, il ne converse avec personne. L'agent n'a pas de réglage pour cela :
    `load_soul_md` rend `None` (l'identité par défaut de l'agent prend la place) et les fichiers de contexte ne
    rechargent pas `SOUL.md` à sa place (`skip_soul`)."""
    try:
        yaml = _yaml()

        memoire = (yaml.safe_load((Path(profil) / "config.yaml").read_text(encoding="utf-8")) or {}).get("memory") or {}
    except Exception as erreur:  # noqa: BLE001 - illisible : l'âme reste, rien ne s'ouvre
        return f"SOUL.md gardé ({type(erreur).__name__})"
    if any(memoire.get(cle) != valeur for cle, valeur in MEMOIRE_COUPEE.items()):
        return "SOUL.md gardé"
    try:
        import agent.prompt_builder as pb
    except Exception as erreur:  # noqa: BLE001
        return f"SOUL.md non coupé ({type(erreur).__name__})"
    if getattr(pb.load_soul_md, "_hermes_os", False):
        return "SOUL.md déjà coupé"
    contexte = pb.build_context_files_prompt

    def sans_ame(*args, **kwargs):
        return None

    def contexte_sans_ame(*args, **kwargs):
        kwargs["skip_soul"] = True
        return contexte(*args, **kwargs)

    sans_ame._hermes_os = True
    pb.load_soul_md = sans_ame
    pb.build_context_files_prompt = contexte_sans_ame
    return "SOUL.md coupé (rôle sans mémoire)"


def corriger_lecture_des_editions() -> str:
    """L'approbation d'une édition relit le fichier côté hôte, pas dans le conteneur.

    Hermes Agent 0.21.5 : avec le terminal Docker, les outils fichiers
    s'exécutent dans le conteneur et nomment `/workspace/...`. La
    préparation du diff d'approbation (`acp_adapter/edit_approval.py`)
    relit ce chemin **sur l'hôte**, où il n'existe pas : `write_file` passe
    (« fichier neuf »), mais **chaque** `patch` échoue sur « Failed to read
    file ». Run Pong du 2026-10-07 : l'agent s'est rabattu sur des
    réécritures complètes de `PongView.kt`, une réflexion longue à chaque
    fois, et Hermes OS a signalé une boucle d'outils.

    `/workspace` est le montage du workspace de la session
    (`docker_mount_cwd_to_workspace`, profil gouverné) ; `HERMES_OS_WORKSPACE`
    est sa racine sur l'hôte, posée par `hermes_agent_acp.py`."""
    racine = os.environ.get("HERMES_OS_WORKSPACE", "")
    if not racine:
        return "correctif édition non posé (HERMES_OS_WORKSPACE absent)"
    try:
        import acp_adapter.edit_approval as edition
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"correctif édition non posé ({type(erreur).__name__})"
    origine = edition._read_text_if_exists
    if getattr(origine, "_hermes_os", False):
        return "correctif édition déjà posé"

    def _read_text_if_exists(path: str):
        chemin = str(path)
        if chemin == "/workspace" or chemin.startswith("/workspace/"):
            hote = Path(racine) / chemin[len("/workspace"):].lstrip("/")
            if hote.exists() or not Path(chemin).exists():
                chemin = str(hote)
        elif not chemin.startswith(("/", "~")):
            # Relatif : l'agent le dit depuis son répertoire de travail, la
            # racine du workspace — et Hermes OS lui demande justement des
            # chemins relatifs (`chemin_vu_par_l_agent`). Relu depuis le
            # répertoire du processus hôte, il n'existait jamais.
            chemin = str(Path(racine) / chemin)
        return origine(chemin)

    _read_text_if_exists._hermes_os = True
    edition._read_text_if_exists = _read_text_if_exists
    return "correctif édition posé"


def _projet_sous_son_nom_du_conteneur(origine, racine: str):
    """`_host_text` de l'agent, où le projet s'appelle `/workspace` quand les fichiers passent par le conteneur."""
    vers_conteneur = _terminal_isole().chemin_hote_perdu
    racines = dict.fromkeys((racine, os.path.realpath(racine)))

    def _host_text(texte, container_paths, *args, **kwargs):
        rendu = origine(texte, container_paths, *args, **kwargs)
        if not container_paths:
            return rendu
        return next((nom for r in racines if (nom := vers_conteneur(str(rendu), r))), rendu)

    _host_text._hermes_os = True
    return _host_text


def _taire_l_alerte_sur_le_projet(chemins) -> None:
    """L'agent compare le chemin écrit au nom du projet sur la machine : `/workspace/page.html` était dit « hors du projet » à chaque
    écriture réussie (essai du 2026-12-30), de quoi la refaire pour rien. L'alerte reste pour ce qui sort vraiment du projet."""
    avertir = getattr(chemins, "_path_resolution_warning", None)
    if avertir is None:
        return
    montage = _terminal_isole().MONTAGE

    def _path_resolution_warning(chemin, resolu, task_id="default"):
        if chemins._uses_container_paths(task_id) and (str(resolu) == montage or str(resolu).startswith(montage + "/")):
            return None
        return avertir(chemin, resolu, task_id)

    chemins._path_resolution_warning = _path_resolution_warning
    if outil := sys.modules.get("tools.builtin.files.tool"):  # il en garde sa propre référence
        outil._path_resolution_warning = _path_resolution_warning


def nommer_le_projet_dans_le_conteneur() -> str:
    """Le dossier du projet a son nom de la machine pour l'agent, et `/workspace` dans le conteneur où travaillent ses outils de fichiers.

    Partout : depuis Hermes Agent 1.0, un chemin relatif se résout contre le dossier de la session, donc contre son nom de la machine. `somme.py`
    devenait `/home/…/nuit/somme.py`, que le conteneur n'a pas : le pont refusait (« Edit approval denied »), sans dire quoi écrire à la place, et
    l'essai de nuit du 2026-12-30 s'est arrêté sans fichier. Seul un agent qui avait déjà ouvert son terminal, ou écrivait `/workspace/…`, passait.

    Sous Windows, en plus :

    Hermes Agent 1.0.6 assemble les chemins du conteneur à la manière de Linux, où `C:\\…` n'est pas un chemin complet : `notes.txt` devenait
    `<dossier de l'agent>/C:\\…\\projet/notes.txt`. Créer un fichier par un chemin relatif était refusé (« Edit approval denied ») et par son chemin
    de Windows, écrit dans le vide : neuf minutes de détours pour une ligne de texte (2026-12-28). Le projet et les compétences, montés tous
    les deux, y prennent leur nom ; tout autre chemin de la machine est refusé, avec la voie à prendre."""
    racine = os.environ.get("HERMES_OS_WORKSPACE", "")
    if not racine:
        return "chemins du projet non traduits (HERMES_OS_WORKSPACE absent)"
    try:
        import terminal_backends.workspace_paths as chemins
        origine, propre = chemins._host_text, chemins._normalize_without_host_deref
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"chemins du projet non traduits ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "chemins du projet déjà traduits"
    if os.name != "nt":
        chemins._host_text = _projet_sous_son_nom_du_conteneur(origine, racine)
        _taire_l_alerte_sur_le_projet(chemins)
        return "chemins du projet traduits vers le conteneur"
    import re

    foyers = {os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes"), str(Path.home() / ".hermes"),
              os.path.join(os.environ.get("LOCALAPPDATA") or str(Path.home()), "hermes")}
    lieux = [(racine, _terminal_isole().MONTAGE), *((os.path.join(f, "skills"), "/root/.hermes/skills") for f in foyers)]
    git_bash = re.compile(r"^/(?:(?:cygdrive|mnt)/)?([A-Za-z])/")

    def la_bas(texte) -> "str | None":
        clair = git_bash.sub(r"\1:/", str(texte)).replace("\\", "/")
        for ici, nom in lieux:
            base = ici.replace("\\", "/").rstrip("/")
            if clair[:len(base)].lower() == base.lower() and clair[len(base):len(base) + 1] in ("", "/"):  # Windows ignore les majuscules
                return nom + clair[len(base):].rstrip("/")
        return None

    def _host_text(texte, container_paths, *args, **kwargs):
        rendu = origine(texte, container_paths, *args, **kwargs)  # « ~ » y devient « C:\Users\… »
        if not container_paths:
            return rendu
        voulu = la_bas(rendu)
        if voulu is None and re.match(r"^[A-Za-z]:[\\/]", str(rendu)):
            raise ValueError(f"{texte} est hors du projet : tes outils de fichiers ne voient que {lieux[0][1]}. Pour ce fichier de la "
                             "machine, passe par cockpit_do avec `fichiers.lire` ou `fichiers.ecrire`")
        return voulu or rendu

    def _normalize_without_host_deref(chemin):
        return propre(la_bas(chemin) or str(chemin).replace("\\", "/"))

    avertir = getattr(chemins, "_path_resolution_warning", None)

    def _path_resolution_warning(chemin, resolu, task_id="default"):
        # L'outil passe `Path("/workspace/…")`, qui s'écrit `\workspace\…` ici : chaque écriture était dite « hors du projet » (2026-12-28).
        try:
            if chemins._uses_container_paths(task_id):
                if str(chemin).startswith("/"):  # complet : pas d'alerte, comme sous Linux
                    return None
                resolu = propre(str(resolu).replace("\\", "/"))
            return avertir(chemin, resolu, task_id)
        except Exception:  # noqa: BLE001 - une autre version de l'agent : un avis de moins, jamais une écriture perdue
            return None

    _host_text._hermes_os = True
    chemins._host_text, chemins._normalize_without_host_deref = _host_text, _normalize_without_host_deref
    chemins._path_resolution_warning = _path_resolution_warning
    if outil := sys.modules.get("tools.builtin.files.tool"):  # il en garde sa propre référence
        outil._path_resolution_warning = _path_resolution_warning
    return "chemins de Windows traduits vers le conteneur"


def garder_le_terminal_pose() -> str:
    """Le terminal choisi par Hermes OS survit au pont `terminal.*` de l'agent.

    `apply_terminal_config_to_env` réécrit les variables `TERMINAL_*` d'après la configuration dès qu'elle a une section
    `terminal`, et le profil gouverné en a une : le socle Docker, sans réseau ni dossier ouvert. Mesuré deux fois :
    - 2026-11-05, projet de confiance : `TERMINAL_ENV=local` redevenait `docker` pendant que le préambule annonçait les
      chemins de la machine ;
    - 2026-12-24, terminal isolé : les dossiers ouverts à l'assistant, le montage `:ro` d'un relecteur et le proxy
      disparaissaient. La porte, qui les attend, refusait alors **toute** commande : 6 sur 6 dans une conversation du
      chat, et chaque relecteur de la Factory depuis la veille.

    Le profil reste le socle fermé (`verifier_toolsets_desactives`), et la porte vérifie toujours l'environnement à la
    lettre : seules les variables `TERMINAL_*` posées par `environnement_terminal` sont rétablies après chaque passage."""
    if os.environ.get(_terminal_isole().variable("backend")) is None:
        return "aucun terminal posé"
    try:
        from hermes_cli import config as configuration
    except Exception as erreur:  # noqa: BLE001 - le crochet fermera le terminal
        return f"terminal non maintenu ({type(erreur).__name__})"
    if getattr(configuration.apply_terminal_config_to_env, "_hermes_os", False):
        return "terminal déjà maintenu"
    fixes = {nom: valeur for nom, valeur in os.environ.items() if nom.startswith("TERMINAL_")}
    origine = configuration.apply_terminal_config_to_env

    def apply_terminal_config_to_env(*, env=None, config=None, override=None):
        rendu = origine(env=env, config=config, override=override)
        (os.environ if env is None else env).update(fixes)
        return rendu

    apply_terminal_config_to_env._hermes_os = True
    configuration.apply_terminal_config_to_env = apply_terminal_config_to_env
    return "terminal maintenu"


def remettre_le_nom_de_l_outil() -> str:
    """Un nom d'outil écrit à côté de la liste d'appels revient dans chaque appel.

    2026-12-26, premier essai réel de la mini-application : Qwen4 écrit `{"calls": [{"arguments": …}], "name": "x"}`. L'agent
    répondait « calls[0] requires a 'name' », Qwen4 renvoyait le même appel quatre fois, puis réécrivait dix-huit fois le même
    fichier. L'intention n'est pas ambiguë : aucun appel n'a de nom, un seul est donné. Un appel déjà nommé n'est jamais touché.
    Le nom retrouvé suit ensuite le chemin d'un appel bien formé, portes d'Aegis comprises : tout passe par cette fonction."""
    try:
        from tools import deferral
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"nom d'outil non rattrapé ({type(erreur).__name__})"
    origine = getattr(deferral, "normalize_tool_call_entries", None)
    if origine is None or getattr(origine, "_hermes_os", False):
        return "nom d'outil : rien à poser"

    def normalize_tool_call_entries(args):
        return origine(nom_dans_les_appels(args))

    normalize_tool_call_entries._hermes_os = True
    deferral.normalize_tool_call_entries = normalize_tool_call_entries
    return f"nom d'outil rattrapé, {_rendre_le_resultat_a_son_appel()}"


def _rendre_le_resultat_a_son_appel() -> str:
    """Le résultat d'un appel réparé porte le nom de l'outil exécuté, l'historique garde celui que le modèle avait écrit.

    2026-12-30 : l'agent apparie les deux par leur nom. `mails_nettoyer` exécuté par `cockpit_do` : le résultat passait pour étranger et le
    modèle lisait à sa place « [Orphan recovery: … its effect is UNKNOWN] ». Il refaisait donc une suppression déjà faite, neuf fois."""
    try:
        from session_rules import recovery
        origine = recovery._bridged_target_names
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"résultats non rattachés ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "résultats déjà rattachés"

    def _bridged_target_names(tc):
        ecrits = origine(tc)
        try:
            fonction = tc.get("function") if isinstance(tc, dict) else getattr(tc, "function", None)
            lire = fonction.get if isinstance(fonction, dict) else lambda cle: getattr(fonction, cle, None)
            if lire("name") != "tool_call":
                return ecrits
            args = lire("arguments")
            args = json.loads(args, strict=False) if isinstance(args, str) else args
            appels = nom_dans_les_appels(args).get("calls")
            appels = json.loads(appels, strict=False) if isinstance(appels, str) else appels
            repares = tuple(str(a["name"]) for a in appels if a.get("name"))
        except (AttributeError, KeyError, TypeError, ValueError):
            return ecrits
        return (*repares, *(n for n in ecrits if n not in repares))

    _bridged_target_names._hermes_os = True
    recovery._bridged_target_names = _bridged_target_names
    return "résultats rattachés à leur appel"


OUTIL_DU_COCKPIT = "mcp__hermes_ollama__cockpit_do"


def corriger_la_description(reponse):
    """Un outil introuvable qui porte le nom d'une action : on rend l'appel à faire, pas « relance la recherche »."""
    try:
        lu = json.loads(reponse)
        manquants = [n for n in lu.get("not_found") or [] if isinstance(n, str)]
    except (ValueError, AttributeError, TypeError):
        return reponse
    actions = [a for a in map(_action_nommee, manquants) if a]
    if not actions:
        return reponse
    lu["hint"] = (f"Ce ne sont pas des outils mais des actions. Appelle directement {OUTIL_DU_COCKPIT} "
                  + json.dumps({"action": actions[0], "params": {}}, ensure_ascii=False)
                  + " ; si le nom n'est pas le bon, il te rend les vrais. Ne cherche pas ailleurs.")
    return json.dumps(lu, ensure_ascii=False)


def rendre_l_action_cherchee() -> str:
    """`tool_describe` d'un nom inventé (`mails_list`) mène à l'action, au lieu de renvoyer à la recherche d'outils.

    2026-12-28 : faute de `mcp__hermes_ollama__mails_list`, Qwen4 suivait le conseil « relance `tool_search` » et y trouvait le
    Gmail d'un service en ligne."""
    try:
        from tools import deferral
        origine = deferral.dispatch_tool_describe
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"actions cherchées comme des outils : non rattrapées ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "actions cherchées : rien à poser"

    def dispatch_tool_describe(*args, **kwargs):
        return corriger_la_description(origine(*args, **kwargs))

    dispatch_tool_describe._hermes_os = True
    deferral.dispatch_tool_describe = dispatch_tool_describe
    return "actions cherchées comme des outils rattrapées"


def donner_le_cockpit_directement() -> str:
    """`cockpit_do` figure dans la liste d'outils de l'agent, en plus du catalogue à la demande.

    2026-12-26 : derrière `tool_call`, la page d'une mini-application est enfermée dans quatre niveaux de JSON. Qwen4 fermait
    une accolade de trop, relisait « calls is not valid JSON », et recommençait vingt-sept fois. Appelé directement, il
    n'écrit que `action` et `params`. L'ancien chemin reste ouvert : l'outil garde aussi sa place dans le catalogue."""
    try:
        from tools import deferral
        origine = deferral.classify_tools
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"cockpit derrière tool_call ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "cockpit : rien à poser"

    def classify_tools(tool_defs, defer_tools=None):
        visibles, differes = origine(tool_defs, defer_tools)
        direct = [d for d in differes if (d.get("function") or {}).get("name") == OUTIL_DU_COCKPIT]
        return visibles + direct, differes

    classify_tools._hermes_os = True
    deferral.classify_tools = classify_tools
    return "cockpit donné directement"


def _vise_le_cockpit(appel) -> bool:
    """`{"action": "factory.creer", "params": …}` : un seul outil de l'agent se demande ainsi."""
    demande = appel.get("arguments") if isinstance(appel, dict) else None
    if isinstance(demande, str):
        try:
            demande = json.loads(demande, strict=False)
        except ValueError:
            return False
    return (isinstance(demande, dict) and set(demande) <= {"action", "params"}
            and re.fullmatch(r"[a-z]+\.[a-z_]+", str(demande.get("action") or "")) is not None)


#: `mcp__hermes_ollama__routines.lister` : l'action, prise pour un outil. Aucun outil de l'agent n'a de point dans son nom.
_ACTION_PRISE_POUR_UN_OUTIL = re.compile(r"(?:mcp__hermes_ollama__)?(?:cockpit_do[._:]+)?([a-z]+\.[a-z_]+)")


#: `mcp__hermes_ollama__mail_lister` : l'action inventée d'après les vraies, avec un souligné. Six refus et une minute de recherche pour
#: « quels mails attendent une réponse ? » (2026-12-28).
_ACTION_SOULIGNEE = re.compile(r"mcp__hermes_ollama__([a-z]+)_([a-z_]+)")


def _action_nommee(nom):
    """L'action que ce nom d'outil demande, ou `""`. Un outil qui existe n'est jamais pris pour une action."""
    if exacte := _ACTION_PRISE_POUR_UN_OUTIL.fullmatch(nom):
        return exacte[1]
    if not (devinee := _ACTION_SOULIGNEE.fullmatch(nom)):
        return ""
    try:
        from tools.registry import registry
        connus = registry.get_all_tool_names()
    except Exception:  # noqa: BLE001 - sans la liste des outils, on ne devine pas
        return ""
    # Une liste sans aucun outil de Hermes OS ne prouve pas que celui-ci manque.
    if nom in connus or not any(str(n).startswith("mcp__hermes_ollama__") for n in connus):
        return ""
    return f"{devinee[1]}.{devinee[2]}"


def action_dans_le_nom(appel):
    """`{"name": "…routines.lister", "arguments": {…}}` demande `cockpit_do` avec cette action.

    2026-12-27, banc de trente questions : sept refus de suite pour « j'ai quoi dans mon agenda cette semaine ? ». La consigne
    cite les actions par leur nom, Qwen4 les appelle par leur nom. Une action inconnue sera refusée par `cockpit_do`, avec la
    liste des vraies ; ses portes et ses accords s'appliquent comme à un appel bien écrit."""
    if not isinstance(appel, dict):
        return appel
    action = _action_nommee(str(appel.get("name") or ""))
    if not action:
        return appel
    params = appel.get("arguments")
    if isinstance(params, str):
        try:
            params = json.loads(params, strict=False) if params.strip() else {}
        except ValueError:
            return appel
    if params is not None and not isinstance(params, dict):
        return appel
    params = dict(params or {})
    # `{"action": "agenda.lire", "params": {…}}` écrit en plus dans les arguments : on garde ce qu'il y a dedans.
    if set(params) <= {"action", "params"} and isinstance(params.get("params"), dict):
        params = params["params"]
    params.pop("action", None)
    return {**appel, "name": OUTIL_DU_COCKPIT, "arguments": {"action": action, "params": params}}


def nom_dans_les_appels(args):
    if not isinstance(args, dict):
        return args
    repare = _nom_dans_les_appels(args)
    appels = repare.get("calls")
    if isinstance(appels, str):
        try:
            appels = json.loads(appels, strict=False)
        except ValueError:
            return repare
    if appels is None and repare.get("name"):
        appels = [repare]
    if not isinstance(appels, list):
        return repare
    refaits = [action_dans_le_nom(a) for a in appels]
    return repare if all(n is a for n, a in zip(refaits, appels)) else {"calls": refaits}


def _nom_dans_les_appels(args):
    nom, appels = args.get("name"), args.get("calls")
    if isinstance(appels, str):
        try:
            appels = json.loads(appels, strict=False)
        except ValueError:
            return args
    appels = [appels] if isinstance(appels, dict) else appels
    if not isinstance(appels, list) or not appels or any(not isinstance(a, dict) or a.get("name") for a in appels):
        return args
    if not isinstance(nom, str) or not nom.strip():
        # Sous 1.1.1, Qwen4 a envoyé cinq fois de suite sa mini-application sans aucun nom d'outil (2026-12-26).
        if not all(_vise_le_cockpit(a) for a in appels):
            return args
        nom = OUTIL_DU_COCKPIT
    return {"calls": [{**a, "name": nom} for a in appels]}


_CHEMIN_ECRIT = re.compile(r"(?:~|/)[\w.@+-]*(?:/[\w.@+ -]*[\w@+-])+/?")


def chemins_ecrits(texte: str) -> list[str]:
    """Les chemins de `texte` qui existent. Un nom peut porter des espaces (« Obsidian Vault ») : on retire les mots de trop."""
    trouves = []
    for brut in _CHEMIN_ECRIT.findall(str(texte)[-20_000:]):
        c = brut.rstrip("/.")
        while " " in c and not Path(c).expanduser().exists():
            c = c.rsplit(" ", 1)[0].rstrip("/.,;:")
        if len(Path(c).parts) > 2 and Path(c).expanduser().exists():
            trouves.append(c)
    return trouves


def chemin_voulu(demande: str, cites: "Iterable[str]") -> str:
    """Le chemin que l'opérateur a écrit et que `demande` déforme : même fin, et il existe. `""` si aucun, ou si plusieurs."""
    fin = Path(demande).parts[-2:]
    trouves = {c for c in cites if c != demande and (Path(c).expanduser().parts[-2:] == fin) and Path(c).expanduser().exists()}
    if not trouves:
        # Un fichier d'un dossier cité : `<dossier cité>/config/x.yaml` quand l'agent a déformé le début.
        for c in cites:
            racine = Path(c).expanduser()
            if racine.is_dir() and racine.name in Path(demande).parts:
                reste = Path(demande).parts[Path(demande).parts.index(racine.name) + 1:]
                if (racine.joinpath(*reste)).exists() and str(racine.joinpath(*reste)) != demande:
                    trouves.add(str(racine.joinpath(*reste)))
    return trouves.pop() if len(trouves) == 1 else ""


def rappeler_le_chemin_ecrit() -> str:
    """« Fichier absent » dit aussi quel chemin l'opérateur a écrit, quand l'agent l'a recopié de travers.

    2026-12-27 : `/home/…/Projects/…/jarvis.yaml` recopié en `/home/…/Documents/…`. Qwen4 a cherché quatorze fois, puis répondu
    d'après une vieille copie du projet, sans le dire. On ne lit rien à sa place : le chemin rendu repasse par toutes les portes."""
    try:
        from acp_adapter import server
        from tools.builtin.files import tool
        extraire = server._extract_text
        lire, chercher = tool.read_file_tool, tool.search_tool
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"chemins écrits non rappelés ({type(erreur).__name__})"
    if getattr(lire, "_hermes_os", False):
        return "chemins écrits : rien à poser"
    cites: dict[str, None] = {}

    def _extract_text(prompt):
        texte = extraire(prompt)
        cites.update(dict.fromkeys(chemins_ecrits(texte)))
        while len(cites) > 200:
            cites.pop(next(iter(cites)))
        return texte

    def rappeler(rendu, chemin):
        if not isinstance(rendu, str) or "not found:" not in rendu[:400]:
            return rendu
        voulu = chemin_voulu(str(chemin or ""), list(cites))
        try:
            corps = json.loads(rendu)
        except ValueError:
            return rendu
        if not voulu or not isinstance(corps, dict):
            return rendu
        corps["chemin_ecrit_par_l_operateur"] = f"{voulu} — c'est celui-ci qu'il a donné, ne cherche pas ailleurs."
        return json.dumps(corps, ensure_ascii=False)

    def read_file_tool(path, *args, **kwargs):
        return rappeler(lire(path, *args, **kwargs), path)

    def search_tool(pattern, target="content", path=".", *args, **kwargs):
        return rappeler(chercher(pattern, target, path, *args, **kwargs), path)

    read_file_tool._hermes_os = True
    server._extract_text = _extract_text
    tool.read_file_tool, tool.search_tool = read_file_tool, search_tool
    return "chemins écrits rappelés"


def lire_a_plusieurs() -> str:
    """Les outils de Hermes OS annoncés en lecture seule partent ensemble quand le modèle les demande ensemble.

    L'agent n'offre qu'un réglage par serveur (`supports_parallel_tool_calls`), qui lancerait aussi deux écritures à la fois.
    L'annotation `readOnlyHint` dit outil par outil ce qui ne fait que lire (`backend/mcp_server/server.py`) : on ne suit
    qu'elle, et l'agent l'a déjà retenue à la connexion."""
    try:
        from tools.mcp import manager
        origine = manager.is_mcp_tool_parallel_safe
        magasin = manager._store
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"lectures une par une ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "lectures : rien à poser"

    def is_mcp_tool_parallel_safe(tool_name):
        if origine(tool_name):
            return True
        if not str(tool_name).startswith("mcp__hermes_ollama__"):
            return False
        nom = tool_name.removeprefix("mcp__hermes_ollama__")
        with magasin.lock:
            return any(lectures.get(nom) is True for lectures in magasin.tool_read_only_hints.values())

    is_mcp_tool_parallel_safe._hermes_os = True
    manager.is_mcp_tool_parallel_safe = is_mcp_tool_parallel_safe
    return "lectures simultanées permises"


#: L'agent avertit au 5e appel identique. Trois avertissements ignorés de plus, et son propre arrêt termine le tour.
REPETITIONS_AVANT_ARRET = 8
#: Un refus de relire (« BLOCKED: You have read this exact file region 10 times ») : l'agent ne le compte pas comme un échec, et son
#: texte change à chaque fois, donc pas non plus comme une répétition. Il commence au 5e appel.
REFUS_AVANT_ARRET = 4


#: Rangé hors de `cache/scratch`, que l'agent vide de lui-même.
COPIE_DES_COMPETENCES = "cache/hermes-os-competences"


def partager_la_copie_des_competences() -> str:
    """Une seule copie des compétences pour tous les terminaux, au lieu d'une par conversation.

    Un seul lien dans `~/.hermes/skills` suffit pour que l'agent recopie tout le dossier (984 fichiers, 55 Mo) avant d'ouvrir un
    terminal ; la copie part à sa sortie, sauf s'il est arrêté, ce qu'il est toujours. Le 2026-12-27 : 93 copies en un jour, 5 Go.
    Le conteneur monte ce dossier en lecture seule : la copie peut servir à tous, tant que les compétences n'ont pas changé."""
    try:
        from terminal_backends import credential_files as fichiers
    except ImportError as exc:
        return f"copie des compétences : agent sans terminal en conteneur ({exc})"
    origine = fichiers._safe_skills_path

    def _safe_skills_path(skills_dir) -> str:
        import shutil
        import tempfile

        dossier = Path(skills_dir)
        if not any(p.is_symlink() for p in dossier.rglob("*")):
            return str(skills_dir)
        try:
            copies = Path(os.path.expanduser(os.environ.get("HERMES_HOME") or "~/.hermes")) / COPIE_DES_COMPETENCES
            voulue = copies / empreinte_des_competences(dossier, fichiers._walk_skill_tree)
            if voulue.is_dir():
                os.utime(voulue)  # le ramassage garde ce qui a servi il y a peu
                return str(voulue)
            copies.mkdir(parents=True, exist_ok=True)
            en_cours = Path(tempfile.mkdtemp(prefix=".en-cours-", dir=copies))
            en_cours.chmod(0o755)
            for base, noms in fichiers._walk_skill_tree(dossier):
                (en_cours / base.relative_to(dossier)).mkdir(parents=True, exist_ok=True)
                for f in noms:
                    shutil.copy2(f, en_cours / f.relative_to(dossier))
            try:
                en_cours.rename(voulue)
            except OSError:  # un autre terminal vient de la poser
                shutil.rmtree(en_cours, ignore_errors=True)
            return str(voulue)
        except OSError:
            return origine(skills_dir)

    fichiers._safe_skills_path = _safe_skills_path
    return "copie des compétences : une seule, partagée"


def empreinte_des_competences(dossier: Path, parcourir) -> str:
    import hashlib

    h = hashlib.sha256(str(dossier).encode())
    for _base, noms in parcourir(dossier):
        for f in noms:
            etat_f = f.stat()
            h.update(f"{f.relative_to(dossier)}\0{etat_f.st_mtime_ns}\0{etat_f.st_size}\n".encode())
    return h.hexdigest()[:16]


def suivre_les_regles_avant() -> str:
    """Les règles « avant une action » de l'opérateur, à la porte que l'agent passe avant **chaque** outil.

    Un crochet de plus aurait lancé un processus par appel ; ici, une requête locale de quelques millisecondes. Fermé en cas de
    doute, comme la porte Aegis : Hermes OS muet, l'action n'a pas lieu."""
    try:
        from hermes_cli import plugins
    except ImportError as exc:
        return f"règles avant une action : agent sans greffons ({exc})"
    from config.hermes_agent_hooks import aegis_gate

    origine = plugins._dispatch_pre_tool_call_hooks

    def _dispatch_pre_tool_call_hooks(tool_name, args, **ids):
        if refus := _refus_d_une_regle(aegis_gate, str(tool_name), args if isinstance(args, dict) else {}, str(ids.get("session_id") or "")):
            return refus, None
        return origine(tool_name, args, **ids)

    plugins._dispatch_pre_tool_call_hooks = _dispatch_pre_tool_call_hooks
    return "règles avant une action : lues avant chaque outil"


def _refus_d_une_regle(porte, outil: str, args: dict, session_id: str) -> str:
    # Un fichier entier n'a pas à voyager : la règle lit la commande ou le chemin.
    corps = {"tool_name": outil, "tool_input": {k: v[:20_000] if isinstance(v, str) else v for k, v in args.items()}, "session_id": session_id}
    try:
        d = porte._appel("POST", "/security/avant", corps)
        if d.get("verdict") == "attendre":
            issue = porte._attendre_la_decision(d["approval_id"])
            if issue != "approved":
                return {"refused": "accord refusé par l'opérateur : ne recommence pas, réponds-lui"}.get(
                    issue, "l'opérateur n'a pas répondu à temps : rien n'a été fait, dis-le-lui")
            d = porte._appel("POST", "/security/avant", corps)
    except (OSError, ValueError, KeyError) as exc:
        return f"règles de l'opérateur illisibles ({exc}) : action retenue par prudence"
    return "" if d.get("verdict") == "allow" else str(d.get("raison") or "retenu par une règle de l'opérateur")


def arreter_les_repetitions() -> str:
    """Un appel identique répété malgré les avertissements de l'agent finit le tour.

    2026-12-26 : pour un fichier Excel déjà créé, Qwen4 a relancé 169 fois la même vérification, carte à 100 %, en lisant
    chaque fois « tu l'as déjà fait 168 fois ». L'agent n'arrête un tour que sur des **échecs** ; une réussite répétée ne
    rencontrait que son budget d'itérations. On ne choisit rien à sa place : c'est son compteur, son verdict `halt` et sa
    réponse de fin, qu'il ne déclenchait pas ici. Un sondage (`process`) reste exempté par lui, avant d'arriver là."""
    try:
        from agent import tool_guardrails
        classe = tool_guardrails.ToolCallGuardrailController
        origine = classe._steer
    except Exception as erreur:  # noqa: BLE001 - l'agent démarre quand même
        return f"répétitions non bornées ({type(erreur).__name__})"
    if getattr(origine, "_hermes_os", False):
        return "répétitions : rien à poser"

    def _steer(self, code, tool_name, count, signature, **details):
        verdict = origine(self, code, tool_name, count, signature, **details)
        if count < REPETITIONS_AVANT_ARRET:
            return verdict
        _dire_l_arret_en_francais()
        return self._decide("halt", code, tool_name, count, signature, message=verdict.message)

    _steer._hermes_os = True
    classe._steer = _steer
    _arreter_les_relectures_refusees(classe)
    return f"répétitions bornées à {REPETITIONS_AVANT_ARRET}"


def _arreter_les_relectures_refusees(classe) -> None:
    """Le même appel refusé `REFUS_AVANT_ARRET` fois termine le tour.

    2026-12-28, contrôle de sécurité d'un projet de trois fichiers : `app.py` relu 53 fois de suite, une par seconde, chacune refusée,
    jusqu'à ce qu'on arrête à la main."""
    try:
        from tools.results import is_guardrail_refusal
        apres, a_neuf = classe.after_call, classe.reset_for_turn
    except Exception:  # noqa: BLE001 - l'agent démarre quand même, le reste de l'arrêt est posé
        return

    def reset_for_turn(self):
        self._refus_hermes_os = {}
        return a_neuf(self)

    def after_call(self, tool_name, args, result, **options):
        verdict = apres(self, tool_name, args, result, **options)
        if verdict.should_halt or not is_guardrail_refusal(result):
            return verdict
        cle = (tool_name, json.dumps(args, sort_keys=True, default=str))
        refus = self.__dict__.setdefault("_refus_hermes_os", {})
        refus[cle] = refus.get(cle, 0) + 1
        if refus[cle] < REFUS_AVANT_ARRET:
            return verdict
        _dire_l_arret_en_francais()
        return self._decide("halt", "idempotent_no_progress_steer", tool_name, refus[cle], verdict.signature)

    classe.reset_for_turn, classe.after_call = reset_for_turn, after_call


def _dire_l_arret_en_francais() -> None:
    agent = getattr(sys.modules.get("run_agent"), "AIAgent", None)
    if agent is not None and hasattr(agent, "_toolguard_controlled_halt_response"):
        agent._toolguard_controlled_halt_response = lambda self, verdict: (
            f"Je me suis arrêté : je répétais le même appel ({verdict.tool_name}, {verdict.count} fois) sans avancer. "
            "Ce qui était déjà fait est gardé. Dis-moi « continue » pour que je reprenne autrement.")


def git_sans_piege(env: dict[str, str]) -> dict[str, str]:
    """L'agent lance `git status` sur l'hôte à chaque ouverture de session (`agent/coding_context.py`), dans un projet dont son
    conteneur peut écrire `.git/config` : voir `backend/security/git_sur.py`. Un projet de confiance garde ses crochets : là,
    chaque commande passe déjà par l'opérateur."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("hermes_os_git_sur", Path(_racine_repo()) / "backend" / "security" / "git_sur.py")
    git_sur = importlib.util.module_from_spec(spec)  # par son fichier : le paquet `backend.security` n'a pas ses dépendances ici
    spec.loader.exec_module(git_sur)
    isole = _terminal_isole()
    if env.get(isole.variable("backend")) != "docker":
        return {**env, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false"}
    try:
        return git_sur.environnement(os.environ.get("HERMES_OS_WORKSPACE") or os.getcwd(), env)
    except git_sur.DepotPiege as exc:
        raise SystemExit(f"[lanceur] {exc}") from exc


def main(argv: list[str] | None = None) -> None:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if not arguments:
        raise SystemExit("usage : lanceur_agent.py <racine-hermes-agent> [...]")
    racine, reste = arguments[0], arguments[1:]
    sys.path.insert(0, racine)
    # Lancé par l'interpréteur géré (sans quoi l'agent se relance hors de ce
    # lanceur), qui n'a pas encore ses dépendances : `yaml` ci-dessous.
    site_packages = os.environ.pop("HERMES_OS_SITE_PACKAGES_AGENT", "")
    if site_packages and site_packages not in sys.path:
        sys.path.append(site_packages)
    isoler_les_sous_processus()
    ecriture = configurer_racine_ecriture()
    environnement_agent = environnement_isole(dict(os.environ))
    # HERMES_MANAGED_DIR et PYTHONPATH sont fixés par le dépôt après
    # filtrage. Un parent ne peut donc pas remplacer la politique avec son
    # propre dossier managé.
    profil = profil_avec_pythonpath(dossier_profil_role(os.environ.get("HERMES_OS_PROFIL_ROLE", "")),
                                    chat=os.environ.get(_terminal_isole().VARIABLE_CHAT) == "1")
    environnement_agent["HERMES_MANAGED_DIR"] = profil
    environnement_agent["PYTHONPATH"] = str(_racine_repo())
    # Le terminal isolé du profil, s'il y en a un (`environnement_terminal`).
    environnement_agent.update(environnement_terminal())
    environnement_agent = git_sans_piege(environnement_agent)
    os.environ.clear()
    os.environ.update(environnement_agent)
    os.environ["HERMES_MANAGED_DIR"] = profil
    os.environ["PYTHONPATH"] = str(_racine_repo())

    sys.stderr.write(f"[lanceur] racine d'écriture: {ecriture or 'non définie'}\n")
    sys.stderr.write(f"[lanceur] environnement isolé: {len(environnement_agent)} variable(s)\n")
    sys.stderr.write(f"[lanceur] {enregistrer_les_hooks()}\n")
    sys.stderr.write(f"[lanceur] {servir_acp_ici(racine)}\n")
    sys.stderr.write(f"[lanceur] {forcer_agent_local()}\n")
    sys.stderr.write(f"[lanceur] {corriger_compress_acp()}\n")
    sys.stderr.write(f"[lanceur] {brancher_les_questions()}\n")
    sys.stderr.write(f"[lanceur] {attendre_les_sous_agents()}\n")
    sys.stderr.write(f"[lanceur] {couper_l_ame_de_l_operateur(profil)}\n")
    sys.stderr.write(f"[lanceur] {corriger_lecture_des_editions()}\n")
    sys.stderr.write(f"[lanceur] {nommer_le_projet_dans_le_conteneur()}\n")
    sys.stderr.write(f"[lanceur] {garder_le_terminal_pose()}\n")
    sys.stderr.write(f"[lanceur] {remettre_le_nom_de_l_outil()}\n")
    sys.stderr.write(f"[lanceur] {donner_le_cockpit_directement()}\n")
    sys.stderr.write(f"[lanceur] {rendre_l_action_cherchee()}\n")
    sys.stderr.write(f"[lanceur] {arreter_les_repetitions()}\n")
    sys.stderr.write(f"[lanceur] {lire_a_plusieurs()}\n")
    sys.stderr.write(f"[lanceur] {rappeler_le_chemin_ecrit()}\n")
    sys.stderr.write(f"[lanceur] {suivre_les_regles_avant()}\n")
    sys.stderr.write(f"[lanceur] {partager_la_copie_des_competences()}\n")
    sys.stderr.flush()

    sys.argv = ["acp_adapter", *reste]
    runpy.run_module("acp_adapter", run_name="__main__")


if __name__ == "__main__":
    main()
