"""Un fichier dont la syntaxe est fausse n'est pas écrit : le modèle l'apprend tout de suite, dans sa session.

Jusqu'au 2026-11-11 la syntaxe n'était vérifiée qu'à la porte de fin (`backend/factory/porte_fin.py`), une fois le rôle
arrêté : l'erreur revenait par une réparation, dans une nouvelle intervention, plusieurs minutes plus tard. m9 du
2026-11-07 : « SyntaxError: missing ) after argument list » trouvé par les tests, puis une réparation entière.
SWE-agent (Yang et al., 2024) refuse de même une édition que le linter rejette, et mesure que c'est ce qui évite au
modèle d'empiler des corrections sur un fichier cassé.

Appelé par `garde_workspace` sur `write_file`, donc avant l'écriture : le contenu complet est dans les arguments. `patch`
n'est pas couvert, son résultat n'existe qu'après. Ne dépend que de la bibliothèque standard : ce crochet tourne dans
l'environnement de l'agent, pas celui de Hermes OS. Dans le doute (extension inconnue, outil absent, délai), il laisse
écrire : un refus à tort bloquerait un rôle, un oubli est rattrapé par la porte de fin.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

#: Au-delà, la vérification coûterait plus que le crochet n'a de temps (5 s) ; la porte de fin reste là.
TAILLE_MAX = 400_000
DELAI_NODE_S = 3.0
_JS = (".js", ".mjs", ".cjs")
#: Un gabarit n'est pas du code tant qu'il n'est pas rendu.
_GABARITS = (".j2", ".jinja", ".jinja2", ".tmpl", ".tpl", ".mustache")


def _python(chemin: str, contenu: str) -> str:
    try:
        compile(contenu, chemin, "exec", dont_inherit=True)
    except SyntaxError as exc:
        if not exc.lineno:
            return ""  # octet nul, encodage : pas une faute que le modèle corrige en relisant sa ligne
        ligne = (exc.text or "").strip()
        return f"ligne {exc.lineno} : {exc.msg}" + (f" — `{ligne[:120]}`" if ligne else "")
    except (ValueError, RecursionError):
        return ""  # source trop imbriquée, octet nul selon la version de Python
    return ""


def _json(contenu: str) -> str:
    try:
        json.loads(contenu)
    except json.JSONDecodeError as exc:
        return f"ligne {exc.lineno}, colonne {exc.colno} : {exc.msg}"
    except RecursionError:
        return ""
    return ""


def _toml(contenu: str) -> str:
    try:
        import tomllib
    except ImportError:  # Python < 3.11
        return ""
    try:
        tomllib.loads(contenu)
    except tomllib.TOMLDecodeError as exc:
        return str(exc)
    return ""


def _javascript(chemin: str, contenu: str) -> str:
    node = shutil.which("node")
    if not node:
        return ""
    suffixe = os.path.splitext(chemin)[1].lower()
    # Un `.js` se lit comme module ou comme script selon le `package.json` du projet, que ce crochet ne voit pas : on
    # ne refuse que ce qui est faux dans les deux lectures.
    essais = (suffixe,) if suffixe in (".mjs", ".cjs") else (".mjs", ".cjs")
    erreurs = []
    for s in essais:
        try:
            with tempfile.NamedTemporaryFile("w", suffix=s, encoding="utf-8", delete=False) as f:
                f.write(contenu)
            p = subprocess.run([node, "--check", f.name], capture_output=True, text=True,  # noqa: S603
                               timeout=DELAI_NODE_S, encoding="utf-8", errors="replace")
        except (OSError, subprocess.SubprocessError):
            return ""
        finally:
            try:
                os.unlink(f.name)
            except (OSError, UnboundLocalError):
                pass
        if p.returncode == 0:
            return ""
        erreurs.append((p.stderr or "").replace(f.name, os.path.basename(chemin)))
    lignes = [l for l in erreurs[0].splitlines() if l.strip()]
    message = next((l.strip() for l in lignes if l.startswith("SyntaxError")), "")
    if not message:
        return ""  # node a échoué pour une autre raison que la syntaxe
    position = next((l.split(":")[-1].strip() for l in lignes[:1] if ":" in l), "")
    return (f"ligne {position} : " if position.isdigit() else "") + message


def defaut(chemin: str, contenu: object) -> str:
    """La faute de syntaxe de `contenu`, vide s'il n'y en a pas ou si ce fichier ne se vérifie pas."""
    if not isinstance(contenu, str) or not chemin or not contenu.strip() or len(contenu) > TAILLE_MAX:
        return ""
    bas = chemin.lower()
    if bas.endswith(_GABARITS):
        return ""
    if bas.endswith(".py"):
        return _python(os.path.basename(chemin), contenu)
    if bas.endswith(".json"):
        return _json(contenu)
    if bas.endswith(".toml"):
        return _toml(contenu)
    if bas.endswith(_JS):
        return _javascript(chemin, contenu)
    return ""


def refus(args: dict) -> str:
    """Le message de refus d'un `write_file`, vide si le fichier peut s'écrire."""
    chemin = str(args.get("path") or args.get("file_path") or args.get("filename") or "")
    faute = defaut(chemin, args.get("content"))
    if not faute:
        return ""
    return (f"Refusé par Hermes OS : {chemin} n'a pas été écrit, sa syntaxe est fausse — {faute}. "
            "Corrige cette faute et écris de nouveau le fichier en entier.")
