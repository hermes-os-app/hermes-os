"""Un fichier à la syntaxe fausse est refusé à l'écriture, dans la session du modèle (2026-11-11).

m9 du 2026-11-07 : « SyntaxError: missing ) after argument list » écrit par le constructeur, trouvé par les tests une fois
le rôle fini, puis une réparation entière pour une parenthèse.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from config.hooks import garde_workspace, syntaxe_a_l_ecriture as syntaxe

RACINE = Path(__file__).resolve().parents[2]
node = pytest.mark.skipif(shutil.which("node") is None, reason="node absent de cette machine")


def test_m9_un_python_qui_ne_compile_pas_n_est_pas_ecrit():
    faute = syntaxe.defaut("src/calc.py", "def add(a, b):\n    return (a + b\n")
    assert faute.startswith("ligne ") and "never closed" in faute
    assert syntaxe.defaut("src/calc.py", "def add(a, b):\n    return a + b\n") == ""


def test_le_refus_dit_le_fichier_la_ligne_et_quoi_faire():
    message = syntaxe.refus({"path": "/workspace/app/main.py", "content": "x = = 1\n"})
    assert "/workspace/app/main.py n'a pas été écrit" in message and "ligne 1" in message and "en entier" in message
    assert syntaxe.refus({"path": "/workspace/app/main.py", "content": "x = 1\n"}) == ""


def test_un_manifeste_json_ou_toml_casse_est_refuse():
    assert "ligne 1" in syntaxe.defaut("package.json", '{"name": "x",}')
    assert syntaxe.defaut("package.json", '{"name": "x"}') == ""
    assert syntaxe.defaut("pyproject.toml", "[project\nname = 'x'\n")
    assert syntaxe.defaut("pyproject.toml", "[project]\nname = 'x'\n") == ""


@node
def test_m9_un_javascript_a_la_parenthese_manquante_est_refuse():
    assert "SyntaxError" in syntaxe.defaut("src/semver.js", "export function f(a) {\n  return g(a;\n}\n")


@node
def test_un_js_valide_comme_module_ou_comme_script_passe():
    """Le crochet ne voit pas le `package.json` : il ne refuse que ce qui est faux dans les deux lectures."""
    assert syntaxe.defaut("src/a.js", "export const a = 1;\n") == ""
    assert syntaxe.defaut("src/b.js", "const fs = require('fs');\nmodule.exports = { fs };\n") == ""
    assert syntaxe.defaut("src/c.mjs", "import fs from 'node:fs';\nawait Promise.resolve(fs);\n") == ""


@pytest.mark.parametrize("chemin, contenu", [
    ("README.md", "# titre (\n"),
    ("index.html", "<div><p>ouvert"),
    ("styles.css", "a { color: red"),
    ("gabarit.py.j2", "{% if x %}\ndef f(:\n"),
    ("vide.py", "   \n"),
    ("", "def f(:\n"),
    ("gros.py", "x = (\n" + "1,\n" * 250_000),
])
def test_dans_le_doute_le_fichier_s_ecrit(chemin, contenu):
    """Un refus à tort bloquerait un rôle ; un oubli est rattrapé par la porte de fin."""
    assert syntaxe.defaut(chemin, contenu) == ""


def test_un_contenu_qui_n_est_pas_du_texte_ne_fait_pas_planter_le_crochet():
    for contenu in (None, 12, ["x"], {"a": 1}):
        assert syntaxe.defaut("a.py", contenu) == ""
    assert syntaxe.defaut("a.py", "x = '\x00'\n".replace("'\x00'", "\x00")) == ""


def test_node_absent_ou_trop_lent_laisse_ecrire(monkeypatch):
    monkeypatch.setattr(syntaxe.shutil, "which", lambda nom: None)
    assert syntaxe.defaut("a.js", "function (") == ""
    monkeypatch.setattr(syntaxe.shutil, "which", lambda nom: "/bin/sleep")

    def _trop_lent(*a, **kw):
        raise subprocess.TimeoutExpired("node", 3)
    monkeypatch.setattr(syntaxe.subprocess, "run", _trop_lent)
    assert syntaxe.defaut("a.js", "function (") == ""


def test_le_crochet_d_ecriture_refuse_avant_que_le_fichier_existe(tmp_path, monkeypatch):
    """Par le vrai chemin : `garde_workspace.verdict`, celui que Hermes Agent appelle avant chaque `write_file`."""
    monkeypatch.delenv("HERMES_OS_OUTILS_REFUSES", raising=False)
    cible = tmp_path / "app.py"
    refus = garde_workspace.verdict({"tool_name": "write_file",
                                     "tool_input": {"path": str(cible), "content": "def f(:\n    pass\n"}}, str(tmp_path))
    assert refus and refus["action"] == "block" and "syntaxe est fausse" in refus["message"]
    assert garde_workspace.verdict({"tool_name": "write_file",
                                    "tool_input": {"path": str(cible), "content": "def f():\n    pass\n"}}, str(tmp_path)) is None


def test_le_crochet_tourne_avec_la_seule_bibliotheque_standard():
    """Il est lancé par l'interpréteur de l'agent, qui n'a pas les dépendances de Hermes OS (HOS-103)."""
    p = subprocess.run([sys.executable, "-I", "-S", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); from config.hooks import syntaxe_a_l_ecriture as s; "
                        "print(s.refus({'path': 'a.py', 'content': 'x = ('}))", str(RACINE)],
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and "n'a pas été écrit" in p.stdout, p.stderr[-500:]
