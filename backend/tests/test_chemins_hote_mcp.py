"""Incident 2026-10-21 : `mcp__rea__open_binary` sur `/workspace/…` -> ENOENT.

rea tourne sur l'hôte, le workspace n'est sur `/workspace` que dans le
conteneur ; le modèle a refait l'analyse avec `pefile` et la mission « utilise
rea » s'est terminée sans rea. Et, dans le même test, `rtk: command not found`
à chaque commande du terminal isolé (plugin `rtk-rewrite` de l'hôte).
"""
import json
import subprocess
import sys
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[2]
HOOK = RACINE / "config" / "hooks" / "chemins_hote_mcp.py"
PROFIL = RACINE / "config" / "hermes-agent-managed" / "config.yaml"


def _hook(args, workspace="/home/u/proj", outil="mcp__rea__x"):
    env = {"HERMES_OS_WORKSPACE": workspace, "PATH": "/usr/bin"} if workspace else {"PATH": "/usr/bin"}
    out = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_name": outil, "tool_input": args}),
                         capture_output=True, text=True, env=env, check=True).stdout
    return json.loads(out) if out.strip() else None


def test_chemin_du_conteneur_traduit_vers_l_hote():
    r = _hook({"path": "/workspace/a b.exe", "liste": ["/workspace", "/etc/x"]})
    assert r == {"action": "modify", "args": {
        "path": "/home/u/proj/a b.exe", "liste": ["/home/u/proj", "/etc/x"]}}


def test_evasion_par_point_point_refusee_pas_traduite():
    assert _hook({"path": "/workspace/../etc/passwd"})["action"] == "block"


def test_prefixe_voisin_et_args_sans_chemin_laisses_tels_quels():
    assert _hook({"path": "/workspaceX/a", "n": 3}) is None


def test_sans_racine_hote_on_ne_devine_rien():
    assert _hook({"path": "/workspace/a"}, workspace="") is None


def test_profil_declare_le_crochet_rea():
    conf = yaml.safe_load(PROFIL.read_text(encoding="utf-8"))
    cmds = {h["matcher"]: h for h in conf["hooks"]["pre_tool_call"]}
    h = cmds["^mcp__(rea|hermes_ollama)__.+$"]
    assert h["command"] == "python -m config.hooks.chemins_hote_mcp" and h["fail_closed"] is True
    # `rtk-rewrite` n'est plus écarté : c'est l'image qui porte `rtk`.
    assert "rtk-rewrite" not in (conf.get("plugins") or {}).get("disabled", [])


def test_l_image_du_terminal_embarque_rtk():
    """Incident 2026-10-21 : le plugin `rtk-rewrite` réécrit chaque commande en
    `rtk <cmd>` ; sans le binaire dans le conteneur, exit 127 à chaque appel."""
    dossier = RACINE / "config" / "docker" / "android"
    assert "COPY rtk /usr/local/bin/rtk" in (dossier / "Dockerfile").read_text(encoding="utf-8")
    assert "cp \"$RTK\" ./rtk" in (dossier / "construire.sh").read_text(encoding="utf-8")
    assert "rtk" in (dossier / ".gitignore").read_text(encoding="utf-8").split()


def test_le_motif_couvre_le_nom_reel_de_l_outil():
    """Le matcher de l'agent est un `fullmatch` : `^mcp__rea__` sans `.+$` ne
    couvrait jamais `mcp__rea__open_binary` (mesuré 2026-10-21, crochet muet)."""
    import re
    conf = yaml.safe_load(PROFIL.read_text(encoding="utf-8"))
    motif = next(h["matcher"] for h in conf["hooks"]["pre_tool_call"] if "chemins_hote_mcp" in h["command"])
    assert re.fullmatch(motif, "mcp__rea__open_binary")
    assert re.fullmatch(motif, "mcp__hermes_ollama__files_list")
    assert not re.fullmatch(motif, "terminal")


def test_chemin_relatif_d_un_outil_de_fichiers_ancre_au_workspace():
    """Incident 2026-10-21 : `files_apply(path="RAPPORT_RE.md")` refusé, résolu
    depuis le répertoire du serveur MCP et non depuis le workspace."""
    r = _hook({"path": "RAPPORT_RE.md"}, outil="mcp__hermes_ollama__files_apply")
    assert r == {"action": "modify", "args": {"path": "/home/u/proj/RAPPORT_RE.md"}}
    assert _hook({"path": "../x"}, outil="mcp__hermes_ollama__files_read")["action"] == "block"
    # Un autre outil n'est pas réécrit : seul `files_*` a ce défaut.
    assert _hook({"path": "RAPPORT_RE.md"}, outil="mcp__rea__open_binary") is None
