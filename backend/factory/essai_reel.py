"""L'essai réel : lancer le livrable comme l'opérateur le lancera, et regarder ce qu'il répond (B2, Factory v4).

Des tests verts et un README cohérent n'engagent pas que l'app démarre : `TestClient` charge l'application en mémoire sans
passer par la commande de lancement, et une route peut lever 500 sur un chemin qu'aucun test n'exerce. Ici, rien n'est
supposé : l'app tourne dans le conteneur de l'atelier, **sans réseau**, et on lit les codes HTTP ou le code de sortie.

Trois genres, détectés sur le disque, sans modèle :

* **api** : une app ASGI (`uvicorn module:objet` du README, sinon un `objet = FastAPI(...)` trouvé dans le code). Elle est
  lancée sur le port 8000, puis chaque route GET sans paramètre de chemin de son `openapi.json` est appelée. Un code 5xx,
  ou un serveur qui s'arrête au démarrage, est un défaut.
* **node** : un `package.json` avec un script `start` ; lancé avec `PORT=8000`, on appelle `/`.
* **cli** : un script Python à la racine qui lit ses arguments (`argparse`, `click`, `typer`) ; `--help` doit rendre 0.

Un site statique n'est pas concerné : il a déjà son essai dans Chromium (`lancement.mesurer_rendu`).
"""
from __future__ import annotations

import ast
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Optional

from backend.factory import atelier
from backend.factory.lancement import _UVICORN

logger = logging.getLogger("hermes_os.factory.essai_reel")

DELAI_S = 180
PORT = 8000
#: Au-delà, l'essai devient un banc de charge : la porte veut savoir si l'app tient debout, pas tout parcourir.
ROUTES_MAX = 12
MARQUE = "@@ESSAI@@"
_IGNORES = atelier._IGNORES | {"tests", "test"}
_CLI = re.compile(r"\bimport\s+(argparse|click|typer)\b|\bfrom\s+(argparse|click|typer)\b")

#: Exécuté dans le conteneur. Sans dépendance : la bibliothèque standard de l'image suffit.
_SONDE = r'''
import json, os, subprocess, sys, time, urllib.request, urllib.error
plan = json.loads(sys.argv[1])
res = {"genre": plan["genre"], "requetes": [], "defauts": []}
def appeler(chemin):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:%(port)d{chemin}", timeout=8) as r:
            return r.status, r.read(200000)
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception as e:
        return None, str(e).encode()
if plan["genre"] == "cli":
    p = subprocess.run(plan["argv"], capture_output=True, text=True, timeout=30)
    res["code_sortie"] = p.returncode
    res["sortie"] = (p.stdout + p.stderr)[-1500:]
    if p.returncode != 0:
        res["defauts"].append(f"`{' '.join(plan['argv'][1:])}` rend le code {p.returncode}")
else:
    env = dict(os.environ, PORT="%(port)d", HOST="127.0.0.1")
    journal = open("/tmp/serveur.log", "w")
    srv = subprocess.Popen(plan["argv"], cwd=plan.get("dossier") or ".", stdout=journal, stderr=subprocess.STDOUT, env=env)
    sonde = "/openapi.json" if plan["genre"] == "api" else "/"
    debut, pret = time.time(), None
    while time.time() - debut < 45:
        if srv.poll() is not None:
            break
        code, corps = appeler(sonde)
        if code is not None:
            pret = (code, corps)
            break
        time.sleep(0.5)
    res["demarrage_s"] = round(time.time() - debut, 1)
    if pret is None:
        etat = f"s'est arrêté (code {srv.returncode})" if srv.poll() is not None else "ne répond pas après 45 s"
        res["defauts"].append(f"le serveur {etat}")
    else:
        chemins = ["/"]
        if plan["genre"] == "api" and pret[0] >= 500:  # la notice `/docs` cassée passait sans un mot (2026-12-28)
            res["defauts"].append(f"GET /openapi.json rend {pret[0]}")
        if plan["genre"] == "api" and pret[0] == 200:
            try:
                spec = json.loads(pret[1])
                chemins = [c for c, ops in (spec.get("paths") or {}).items() if "get" in ops and "{" not in c] or ["/"]
            except ValueError:
                res["defauts"].append("openapi.json illisible")
        for c in chemins[:%(max)d]:
            code, _ = appeler(c)
            res["requetes"].append({"methode": "GET", "chemin": c, "code": code})
            if code is None or code >= 500:
                res["defauts"].append(f"GET {c} rend {code if code is not None else 'aucune réponse'}")
    if srv.poll() is None:
        srv.terminate()
        try:
            srv.wait(5)
        except subprocess.TimeoutExpired:
            srv.kill()
    journal.close()
    if res["defauts"]:
        res["sortie"] = open("/tmp/serveur.log").read()[-1500:]
print("%(marque)s" + json.dumps(res))
''' % {"port": PORT, "max": ROUTES_MAX, "marque": MARQUE}


def _module_de(racine: Path, fichier: Path) -> str:
    rel = fichier.relative_to(racine).with_suffix("")
    parties = list(rel.parts)
    if parties[-1] == "__init__":
        parties.pop()
    return ".".join(parties)


def _nom_appel(c: ast.Call) -> str:
    return c.func.id if isinstance(c.func, ast.Name) else getattr(c.func, "attr", "")


def _app_asgi(racine: Path) -> Optional[tuple[str, str]]:
    """`module:objet` d'une app FastAPI/Starlette trouvée dans le code, hors tests."""
    for f in sorted(racine.rglob("*.py")):
        if any(p in _IGNORES or p.startswith(".") for p in f.relative_to(racine).parts[:-1]) or f.name.startswith("test_"):
            continue
        try:
            arbre = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            continue
        # `app = FastAPI(...)`, ou une fonction usine du même fichier qui la construit (`app = create_app()`, le m4 du
        # 2026-11-07 : l'aperçu répondait « rien à prévisualiser » sur une API qui tournait).
        usines = {n.name for n in arbre.body if isinstance(n, ast.FunctionDef)
                  and any(isinstance(c, ast.Call) and _nom_appel(c) in ("FastAPI", "Starlette") for c in ast.walk(n))}
        for n in arbre.body:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and len(n.targets) == 1 \
                    and isinstance(n.targets[0], ast.Name):
                nom = _nom_appel(n.value)
                if nom in ("FastAPI", "Starlette") or nom in usines:
                    return _module_de(racine, f), n.targets[0].id
    return None


def detecter(workspace: str) -> Optional[dict[str, Any]]:
    """Le plan d'essai (`genre`, `argv`, `dossier`), ou None quand le livrable n'est ni une API, ni une app Node, ni une CLI."""
    racine = Path(workspace)
    python = f"/workspace/{atelier.VENV}/bin/python"
    cible = None
    for readme in [p for p in racine.glob("README*") if p.is_file()]:
        trouve = _UVICORN.findall(readme.read_text(encoding="utf-8", errors="replace"))
        if trouve:
            cible = trouve[0]
            break
    cible = cible or _app_asgi(racine)
    if cible:
        return {"genre": "api", "cible": f"{cible[0]}:{cible[1]}",
                "argv": [python, "-m", "uvicorn", f"{cible[0]}:{cible[1]}", "--host", "127.0.0.1", "--port", str(PORT)]}
    for pj in sorted(racine.glob("package.json")) + sorted(racine.glob("*/package.json")):
        if any(p in _IGNORES for p in pj.relative_to(racine).parts):
            continue
        try:
            scripts = json.loads(pj.read_text(encoding="utf-8")).get("scripts") or {}
        except (OSError, ValueError):
            continue
        if "start" in scripts:
            dossier = str(pj.parent.relative_to(racine)) or "."
            return {"genre": "node", "cible": f"{dossier}/package.json", "dossier": dossier, "argv": ["npm", "start", "--silent"]}
    for f in sorted(racine.glob("*.py")):
        if f.name.startswith(("test_", "conftest", "setup")):
            continue
        texte = f.read_text(encoding="utf-8", errors="replace")
        if _CLI.search(texte) and "__main__" in texte:
            return {"genre": "cli", "cible": f.name, "argv": [python, f.name, "--help"]}
    return None


def essayer(workspace: str, projet_id: Optional[str] = None, *, aegis: Any = None) -> dict[str, Any]:
    """Lance le livrable dans l'atelier et rend `ran`, `genre`, `requetes`, `defauts`, `sortie`.

    `ran` faux : rien n'a été mesuré (pas d'app à lancer, atelier indisponible, refus d'Aegis) ; ce n'est pas un défaut du
    code, et la porte laisse passer en le disant."""
    plan = detecter(workspace)
    if plan is None:
        return {"ran": False, "raison": "ni API, ni app Node, ni CLI à lancer"}
    if not atelier.actif(workspace):
        return {"ran": False, "genre": plan["genre"], "raison": "atelier inactif sur ce workspace"}
    prep = atelier.preparer(workspace, projet_id, aegis=aegis)
    if prep.get("statut") == "echec":
        return {"ran": False, "genre": plan["genre"], "environnement": True,
                "raison": f"atelier non préparé ({prep.get('cause')})"}
    refus = atelier._autoriser(workspace, projet_id, f"essai réel ({plan['genre']})", aegis)
    if refus:
        return {"ran": False, "genre": plan["genre"], "raison": refus}
    try:
        exe = atelier._docker()
    except atelier.AtelierIndisponible as exc:
        return {"ran": False, "genre": plan["genre"], "environnement": True, "raison": str(exc)}
    argv = [exe, "run", "--rm", "--network", "none", "--cpus", "2", "--memory", atelier.memoire_conteneur(),
            *atelier._monter(workspace), atelier.IMAGE, "python3", "-c", _SONDE, json.dumps(plan)]
    try:
        p = atelier._executer_conteneur(argv, DELAI_S)
    except subprocess.TimeoutExpired:
        return {"ran": False, "genre": plan["genre"], "raison": f"essai interrompu après {DELAI_S} s"}
    sortie = (p.stdout or "") + (p.stderr or "")
    ligne = next((l for l in reversed(sortie.splitlines()) if l.startswith(MARQUE)), None)
    if ligne is None:
        # La sonde elle-même n'a pas fini : c'est l'environnement, pas l'app (le code de l'app tourne dans un sous-processus).
        return {"ran": False, "genre": plan["genre"], "environnement": True,
                "raison": "la sonde n'a rien rendu", "sortie": sortie[-1500:]}
    res = json.loads(ligne[len(MARQUE):])
    logger.info("essai réel %s (%s) : %d requête(s), %d défaut(s)", workspace, plan["genre"],
                len(res.get("requetes") or []), len(res.get("defauts") or []))
    return {"ran": True, "cible": plan["cible"], **res}


def resume(res: dict[str, Any]) -> str:
    """Une ligne pour l'interface et le rapport : « essai réel : 6 requêtes, 0 code 5xx »."""
    if not res.get("ran"):
        return f"essai réel non mesuré : {res.get('raison', '?')}"
    if res.get("genre") == "cli":
        return f"essai réel : `{res.get('cible')} --help` rend {res.get('code_sortie')}"
    reqs = res.get("requetes") or []
    erreurs = sum(1 for r in reqs if r.get("code") is None or r["code"] >= 500)
    return f"essai réel ({res.get('genre')}) : {len(reqs)} requête(s), {erreurs} en erreur" + \
        (f", démarré en {res['demarrage_s']} s" if "demarrage_s" in res else "")


def probleme(res: dict[str, Any]) -> str:
    """Le texte du défaut à réparer, ou « »."""
    if not res.get("ran") or not res.get("defauts"):
        return ""
    texte = "essai réel du livrable (lancé dans le conteneur, sans réseau) : " + " ; ".join(res["defauts"][:8])
    if res.get("sortie"):
        texte += f"\nSortie :\n{res['sortie'][-1200:]}"
    return texte
