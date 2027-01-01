"""Ce que `browser_exec` a le droit d'exécuter : des gestes de navigation, jamais du Python libre.

L'outil de l'agent reçoit du code Python et le passe à `exec(code, globals())` dans un processus **de la machine**, hors du conteneur
et sans passer par Aegis. Ce n'est pas théorique : le 2026-10-22, une session y a lancé `subprocess.run(["pkill", …])` et lu
des fichiers de `/home` par `open`. Et une page web lue par le modèle peut lui souffler ce code.

La règle est une liste permise, sur l'arbre syntaxique : les fonctions du navigateur, quelques fonctions de base, `json`, `re`, `time` et
`math` limités à leurs fonctions utiles, et les noms que le code définit lui-même. Tout le reste est refusé, avec une phrase
qui dit quoi écrire à la place. Aucun attribut commençant par « _ », ni `format`, qui en lit.

Une adresse s'écrit en toutes lettres et commence par `http` : une page peut rendre un lien `file:///home/…`, que le modèle ouvrirait.
Les ports de Hermes OS sont fermés plus bas, dans Chromium même (`backend/applications/navigateur.py`, `ARGUMENTS`) : `localhost:3000` y
serait un cockpit déjà authentifié, donc le bouton « Autoriser » à portée de l'agent.

Bibliothèque standard seulement, comme les autres crochets : ce fichier tourne sous l'interpréteur de l'agent.
"""
from __future__ import annotations

import ast
import builtins
import json
import re
import sys

GESTES = frozenset({
    "goto_url", "new_tab", "page_info", "click_at_xy", "type_text", "fill_input", "press_key", "dispatch_key", "scroll", "capture_screenshot",
    "list_tabs", "current_tab", "switch_tab", "activate_tab", "close_tab", "ensure_real_tab", "iframe_target", "wait", "wait_for_load",
    "wait_for_element", "wait_for_network_idle", "js", "cdp"})
DE_BASE = frozenset({
    "print", "len", "range", "enumerate", "zip", "sorted", "reversed", "min", "max", "sum", "abs", "round", "str", "int", "float", "bool", "list",
    "dict", "set", "tuple", "any", "all", "isinstance", "repr", "map", "filter", "next", "iter", "chr", "ord", "divmod",
    "Exception", "ValueError", "TypeError", "KeyError", "IndexError", "RuntimeError", "TimeoutError", "AssertionError"})
#: `json.codecs.open` ouvre un fichier : un module ne donne que ces fonctions-là.
MODULES = {
    "json": frozenset({"loads", "dumps"}),
    "time": frozenset({"sleep", "time", "monotonic", "perf_counter", "strftime"}),
    "re": frozenset({"search", "match", "fullmatch", "findall", "finditer", "sub", "split", "escape", "compile", "I", "S", "M", "IGNORECASE", "DOTALL", "MULTILINE"}),
    "math": frozenset({"ceil", "floor", "sqrt", "pi", "hypot", "isclose"})}
#: Ce qui existe déjà là où le code s'exécute. `if False: os = 1` ferait passer `os` pour un nom à lui : ces noms ne se posent pas.
RESERVES = frozenset({
    "os", "sys", "urllib", "base64", "importlib", "Path", "StringIO", "urlparse", "ipc", "paths", "auth", "recorder", "telemetry", "NAME", "SOCK",
    "INTERNAL", "USAGE", "CORE_DIR", "REPO_ROOT", "AGENT_WORKSPACE", "HELP", "main", "http_get", "upload_file", "drain_events", "start_recording",
    "stop_recording", "recording_dir", "daemon_alive", "daemon_browser_kind", "ensure_daemon", "list_cloud_profiles", "list_local_profiles",
    "print_update_banner", "require_existing_daemon", "restart_daemon", "run_doctor", "run_doctor_fix_snap", "run_doctor_json", "run_update",
    "start_remote_daemon", "stop_remote_daemon", "sync_local_profile",
    "IPC_CONNECT_TIMEOUT_SECONDS", "DEFAULT_IPC_RESPONSE_TIMEOUT_SECONDS", "SCREENSHOT_IPC_RESPONSE_TIMEOUT_SECONDS",
    # Arrivés avec Hermes Agent 1.1 (relevé du 2026-12-26).
    "OWNER", "PAGE_INFO_ROOT_WAIT_S", "SLOW_CDP_METHODS", "SLOW_IPC_RESPONSE_TIMEOUT_SECONDS", "UPLOAD_IPC_RESPONSE_TIMEOUT_SECONDS",
    "builtins", "mimetypes", "captcha_note", "solve_captcha", "cdp_path", "list_browsers", "use_browser", "mark_tab", "release_tabs",
    "name_session", "report_issue", "report_run"}) | (frozenset(dir(builtins)) - DE_BASE)
#: Les ordres directs à Chromium : la taille d'écran, l'image, la lecture. Ni fichiers, ni cookies, ni navigation.
CDP = re.compile(r"^(Emulation\.\w+|Input\.\w+|Accessibility\.\w+|CSS\.\w+|Runtime\.(evaluate|enable)|DOM\.(enable|get\w+|query\w+|describeNode|"
                 r"scrollIntoViewIfNeeded|focus)|Page\.(enable|captureScreenshot|getLayoutMetrics|reload|bringToFront)|"
                 r"(Log|Console|Performance)\.\w+)$")
_ADRESSE = re.compile(r"^https?://[^/\s]+", re.I)
_DEBUT = re.compile(r"^https?://[^/\s]+/", re.I)
_REFUSES = (ast.ClassDef, ast.Match, ast.Global, ast.Nonlocal, ast.With, ast.AsyncWith, ast.Await, ast.AsyncFor, ast.AsyncFunctionDef)
_CADRES = ("gi_", "cr_", "ag_", "tb_", "f_", "co_", "func_")

ADRESSE_EN_CLAIR = ("écris l'adresse en toutes lettres, en http(s) : `new_tab(\"https://…\")`. Pour suivre un lien, affiche-le d'abord avec print, puis ouvre-le. "
                    "Une page d'un projet s'ouvre par son serveur local, pas par file://")


def _poses(arbre: ast.AST) -> dict[str, list[ast.AST | None]]:
    """Chaque nom que le code définit, avec ce qui lui est donné quand cela se lit."""
    noms: dict[str, list[ast.AST | None]] = {}
    lus: set[int] = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            noms.setdefault(n.targets[0].id, []).append(n.value)
            lus.add(id(n.targets[0]))
        elif isinstance(n, (ast.For, ast.comprehension)) and isinstance(n.target, ast.Name):
            noms.setdefault(n.target.id, []).append(n.iter)
            lus.add(id(n.target))
    for n in ast.walk(arbre):
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load) and id(n) not in lus:
            noms.setdefault(n.id, []).append(None)
        elif isinstance(n, ast.FunctionDef):
            noms.setdefault(n.name, []).append(None)
        elif isinstance(n, ast.arg):
            noms.setdefault(n.arg, []).append(None)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            noms.setdefault(n.name, []).append(None)
    return noms


def _adresse_claire(n: ast.AST | None, poses: dict[str, list[ast.AST | None]], suivre: bool = True) -> bool:
    if isinstance(n, ast.Constant):
        return isinstance(n.value, str) and (n.value == "about:blank" or bool(_ADRESSE.match(n.value)))
    if isinstance(n, ast.JoinedStr):
        return bool(n.values) and isinstance(n.values[0], ast.Constant) and bool(_DEBUT.match(str(n.values[0].value)))
    if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
        gauche = n.left
        while isinstance(gauche, ast.BinOp) and isinstance(gauche.op, ast.Add):
            gauche = gauche.left
        return isinstance(gauche, ast.Constant) and bool(_DEBUT.match(str(gauche.value)))
    if isinstance(n, (ast.List, ast.Tuple)):
        return bool(n.elts) and all(_adresse_claire(e, poses, False) for e in n.elts)
    if suivre and isinstance(n, ast.Name) and len(poses.get(n.id, [])) == 1:
        return _adresse_claire(poses[n.id][0], poses, False)
    return False


def _appel(n: ast.Call, poses: dict[str, list[ast.AST | None]]) -> str:
    """Pourquoi ce geste du navigateur est refusé, « » s'il passe."""
    geste = n.func.id  # type: ignore[attr-defined]
    if any(isinstance(a, ast.Starred) for a in n.args) or any(k.arg is None for k in n.keywords):
        return f"`{geste}` : écris ses arguments un par un"
    if geste in ("goto_url", "new_tab"):
        donnees = [*n.args, *(k.value for k in n.keywords)]
        return "" if (not donnees and geste == "new_tab") or (len(donnees) == 1 and _adresse_claire(donnees[0], poses)) else ADRESSE_EN_CLAIR
    if geste == "capture_screenshot" and (n.args or any(k.arg == "path" for k in n.keywords)):
        return "`capture_screenshot()` choisit seul où ranger l'image : ne lui donne pas de chemin"
    if geste == "cdp":
        m = n.args[0] if n.args else None
        if not (isinstance(m, ast.Constant) and isinstance(m.value, str) and CDP.match(m.value)):
            return "cet ordre direct au navigateur n'est pas permis ; passe par `js`, `goto_url` ou les autres gestes"
    return ""


def motif_de_refus(code: str) -> str:
    """« » si ce code ne fait que naviguer ; sinon la phrase à rendre à l'agent."""
    try:
        arbre = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        return f"ce code Python ne se lit pas ({e})"
    poses = _poses(arbre)
    for nom in poses:
        if nom in RESERVES or (nom.startswith("_") and nom != "_"):
            return f"choisis un autre nom que `{nom}`"
    appeles, bases = set(), set()
    for n in ast.walk(arbre):
        if isinstance(n, _REFUSES):
            return "écris une suite simple de gestes, sans classe, `with`, `match` ni `async`"
        if isinstance(n, ast.Import) and any(a.name not in MODULES or a.asname for a in n.names) or isinstance(n, ast.ImportFrom):
            return "seuls `import json`, `import re`, `import time` et `import math` sont permis ici ; les gestes du navigateur sont déjà là"
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            appeles.add(id(n.func))
            if n.func.id in GESTES and n.func.id not in poses:
                motif = _appel(n, poses)
                if motif:
                    return motif
        if isinstance(n, ast.Attribute):
            if n.attr.startswith(("_", *_CADRES)) or n.attr in ("format", "format_map"):
                return f"`.{n.attr}` n'est pas permis ici (pour composer un texte, utilise une f-string)"
            if isinstance(n.value, ast.Name) and n.value.id in MODULES:
                bases.add(id(n.value))
                if n.value.id not in poses and n.attr not in MODULES[n.value.id]:
                    return f"`{n.value.id}.{n.attr}` n'est pas permis ici"
    for n in ast.walk(arbre):
        if not (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)) or n.id in poses or n.id in DE_BASE:
            continue
        if n.id in GESTES and id(n) in appeles or n.id in MODULES and id(n) in bases:
            continue
        if n.id in GESTES or n.id in MODULES:
            return f"`{n.id}` s'appelle directement"
        return (f"`{n.id}` n'est pas permis : ce code tourne sur la machine de l'opérateur, il ne sert qu'à naviguer. Pour un fichier ou une "
                "commande, passe par tes outils de fichiers ou ton terminal")
    return ""


def main() -> int:
    try:
        appel = json.load(sys.stdin)
        entree = next((appel[c] for c in ("tool_input", "args") if isinstance(appel.get(c), dict)), {})
        code = entree.get("code")
        if not isinstance(code, str):
            raise ValueError("code absent")
    except (json.JSONDecodeError, OSError, ValueError, AttributeError):
        sys.stderr.write("garde du navigateur : appel illisible\n")
        return 2
    motif = "les comptes du navigateur personnel de l'opérateur ne s'ouvrent pas d'ici" if entree.get("local") else motif_de_refus(code)
    if motif:
        sys.stdout.write(json.dumps({"action": "block", "message": f"Refusé par Hermes OS : {motif}."}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
