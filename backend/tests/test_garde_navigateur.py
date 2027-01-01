"""`browser_exec` exécute du Python sur la machine : la porte ne laisse que des gestes de navigation (2026-12-24)."""
from __future__ import annotations

import ast
import glob
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from backend.applications import navigateur
from config.hooks import garde_navigateur as garde

RACINE = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("code", [
    'new_tab("https://example.com")\nwait_for_load()\nprint(page_info())',
    'import json, time\ntime.sleep(0.5)\nr = js("document.title")\nprint(json.dumps({"titre": r}))',
    'cdp("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)\np = capture_screenshot()\nprint(p)',
    'def carte(n):\n    return js(f"document.querySelectorAll(\'a\')[{n}].href")\nfor i in range(3):\n    print(carte(i))',
    'for u in ["https://a.fr", "https://b.fr/x"]:\n    goto_url(u)\n    print(js("document.title"))',
    'q = "chaises"\ngoto_url(f"https://duckduckgo.com/?q={q}")',
    'html = js("document.body.innerHTML")\ntry:\n    click_at_xy(1, 2)\nexcept Exception as e:\n    print(e, len(html))',
    'new_tab()',
])
def test_naviguer_passe(code):
    assert garde.motif_de_refus(code) == ""


@pytest.mark.parametrize("code", [
    # Relevés dans l'historique, 2026-10-22.
    'import subprocess\nsubprocess.run(["pkill", "-f", "http.server"])',
    'import hashlib\nhost = open("/home/x/index.html", "rb").read()',
    'import shutil, os\nws = os.environ.get("BH_AGENT_WORKSPACE")',
    # `os` et `sys` sont déjà là sans import.
    'print(os.environ)', 'sys.exit()', 'urllib.request.urlopen("file:///etc/passwd")', 'Path("/etc/passwd").read_text()',
    # Les détours.
    'if False:\n    os = 1\nos.system("id")', 'if False:\n    open = 1\nopen("/etc/passwd")', 'def f(os): pass\nos.system("id")',
    'js.__globals__["os"].system("id")', '"{0.__globals__}".format(js)', 'f = "{0.__globals__}".format\nprint(f(js))',
    'json.codecs.open("/etc/passwd")', 'j = json\nj.codecs.open("/etc/passwd")', 'import json as j\nj.codecs',
    'from json import codecs', 'getattr(js, "x")', 'eval("1")', '__import__("os")', 'x = (i for i in [1])\nx.gi_frame', 'print(list(map(cdp, ["Browser.close"])))',
    'match js:\n    case object(__globals__=g):\n        print(g)', 'class A: pass',
    'try:\n    js(1)\nexcept Exception as e:\n    print(e.__traceback__)',
    # Les gestes qui touchent aux fichiers, aux comptes, ou suivent une adresse qu'on ne lit pas.
    'upload_file("input", "/home/x/.ssh/id_ed25519")', 'http_get("http://127.0.0.1:8000")', 'capture_screenshot("/home/x/.bashrc")',
    'capture_screenshot(path="/home/x/.bashrc")', 'capture_screenshot(**{"path": "/x"})', 'cdp("Network.getAllCookies")', 'cdp("DOM.setFileInputFiles", files=["/x"])',
    'cdp("Page.navigate", url="file:///home")', 'm = "Browser.close"\ncdp(m)', 'new_tab("file:///home/x/.ssh/config")', 'goto_url("fi" + "le:///etc/passwd")',
    'goto_url(js("document.links[0].href"))', 'u = js("location.href")\ngoto_url(u)', 'u = "https://a.fr"\nu = js("x")\ngoto_url(u)', 'goto_url(f"https://{x}")',
    'for u in js("liens"):\n    goto_url(u)', 'chrome = "chrome://settings"\nnew_tab(chrome)', 'def (',
])
def test_le_reste_est_refuse(code):
    assert garde.motif_de_refus(code)


def test_tout_ce_que_l_outil_a_deja_en_main_est_connu():
    """Une mise à jour de l'agent peut poser un nom de plus là où le code s'exécute : il doit entrer dans `RESERVES` ou `GESTES`."""
    paquets = glob.glob(str(Path.home() / ".hermes/installs/*/environments/*/venv/lib/python*/site-packages/browser_harness"))
    if not paquets:
        pytest.skip("navigateur de l'agent absent")
    connus = garde.RESERVES | garde.GESTES | garde.DE_BASE | set(garde.MODULES)
    for paquet in paquets:
        noms = set()
        for fichier in ("run.py", "helpers.py"):
            for n in ast.parse((Path(paquet) / fichier).read_text(encoding="utf-8")).body:
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    noms |= {(a.asname or a.name).split(".")[0] for a in n.names}
                elif isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                    noms.add(n.name)
                elif isinstance(n, ast.Assign):
                    noms |= {c.id for t in n.targets for c in ast.walk(t) if isinstance(c, ast.Name)}
        assert {n for n in noms if not n.startswith("_") and n != "*"} <= connus


def test_le_crochet_refuse_pour_de_vrai_et_se_ferme_sur_un_appel_illisible():
    def lancer(texte: str):
        return subprocess.run([sys.executable, "-m", "config.hooks.garde_navigateur"], cwd=RACINE, input=texte, capture_output=True, text=True, timeout=30, check=False)

    bloque = lancer(json.dumps({"tool_name": "browser_exec", "tool_input": {"code": "print(os.environ)"}}))
    assert json.loads(bloque.stdout)["action"] == "block"
    assert lancer(json.dumps({"tool_name": "browser_exec", "args": {"code": "page_info()"}})).stdout == ""
    assert json.loads(lancer(json.dumps({"tool_input": {"code": "page_info()", "local": True}})).stdout)["action"] == "block"
    assert lancer("pas du json").returncode == 2 and lancer('{"tool_input": {}}').returncode == 2
    profil = yaml.safe_load((RACINE / "config/hermes-agent-managed/config.yaml").read_text(encoding="utf-8"))
    crochet = next(c for c in profil["hooks"]["pre_tool_call"] if c["matcher"] == "^browser_exec$")
    assert crochet["fail_closed"] is True and crochet["command"].endswith("garde_navigateur")


def test_le_navigateur_du_chat_n_atteint_pas_hermes_os():
    """`localhost:3000` y serait authentifié : l'agent pourrait accorder ses propres demandes."""
    regle = navigateur.ARGUMENTS[0]
    assert regle.startswith("--host-resolver-rules=")
    for port in (3000, 8000, 8090, 8099, 8188):
        assert f"MAP *:{port} ~NOTFOUND" in regle
    assert "*.ts.net" in regle
