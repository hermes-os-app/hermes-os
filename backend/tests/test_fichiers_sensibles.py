"""Liste des fichiers sensibles (§9.3 Lot C, item 15).

L'incident empêché : `.env` était le seul nom qu'un garde connaissait
(`tools/tool_sandbox.py`, sans appelant). Une clé SSH, un certificat,
`.netrc`, `.pgpass`, le jeton d'API de Hermes OS lui-même se lisaient
sans que rien ne s'en aperçoive — par `files_read` si le chemin était
dans un workspace, par le `read_file` natif de l'agent, qu'aucun hook ne
gardait, n'importe où sur le disque.
"""
from __future__ import annotations

import pytest

from config.hooks.fichiers_sensibles import motif_sensible


@pytest.mark.parametrize("chemin", [
    "/home/u/.ssh/id_ed25519", "/home/u/.ssh/id_rsa", "proj/.ssh/cle_sans_nom",
    "/home/u/.gnupg/private-keys-v1.d/abc.key", "/home/u/.aws/credentials",
    "/home/u/.kube/config", "/home/u/.docker/config.json",
    "proj/.env", "proj/.env.local", "proj/.env.production", "PROJ/.ENV",
    "/home/u/.netrc", "/home/u/.pgpass", "/home/u/.npmrc", "/home/u/.pypirc",
    "/home/u/.git-credentials", "certs/server.pem", "certs/server.key",
    "certs/client.p12", "vault.kdbx", "/home/u/.config/hermes-os/api_token",
    "/home/u/.hermes/.env", "/home/u/.hermes/auth.json",
    "/home/u/.config/gh/hosts.yml", "C:\\Users\\x\\.ssh\\id_ed25519",
    "./.env", "a/../.env",
])
def test_sensible(chemin):
    assert motif_sensible(chemin) is not None


@pytest.mark.parametrize("chemin", [
    "/home/u/.ssh/id_ed25519.pub", "/home/u/.ssh/known_hosts",
    "/home/u/.ssh/authorized_keys", "proj/.env.example", "proj/.env.sample",
    "proj/.env.template", "proj/keys.py", "proj/README.md", "proj/environment.py",
    "proj/hosts.yml", "proj/config.json", "proj/package.json", "", None,
])
def test_pas_sensible(chemin):
    assert motif_sensible(chemin) is None


def test_le_hook_de_l_agent_peut_l_importer_sans_backend():
    """Le hook tourne sous l'interpréteur de l'agent, sans SQLAlchemy. Un
    import de `backend` dans ce module le ferait mourir — en silence, comme
    le 2026-09-19."""
    import ast
    import config.hooks.fichiers_sensibles as module

    arbre = ast.parse(open(module.__file__, encoding="utf-8").read())
    importes = {n.names[0].name.split(".")[0] for n in ast.walk(arbre) if isinstance(n, ast.Import)}
    importes |= {n.module.split(".")[0] for n in ast.walk(arbre)
                 if isinstance(n, ast.ImportFrom) and n.module}
    assert importes <= {"__future__", "posixpath"}, importes


# ── Branché sur Aegis : les outils de Hermes OS (MCP `files_read`…) ──────

@pytest.mark.parametrize("nom", [".env", "server.key", "id_ed25519"])
def test_aegis_demande_l_operateur_pour_lire_un_secret(security_config, tmp_path, nom):
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    moteur = AegisEngine(PermissionMatrix(dict(security_config)), [str(tmp_path)])
    decision = moteur.evaluate(ActionRequest(
        action_type="file_read", description="lire", target_path=str(tmp_path / nom)))
    assert decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION
    assert "item 15" in decision.reason


def test_aegis_laisse_lire_un_fichier_ordinaire(security_config, tmp_path):
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    moteur = AegisEngine(PermissionMatrix(dict(security_config)), [str(tmp_path)])
    for nom in ("README.md", ".env.example"):
        decision = moteur.evaluate(ActionRequest(
            action_type="file_read", description="lire", target_path=str(tmp_path / nom)))
        assert decision.verdict is Verdict.ALLOW, nom


def test_aegis_hors_liste_blanche_reste_un_refus(security_config, tmp_path):
    """Le secret ne transforme pas un refus dur en simple demande : hors de
    la liste blanche, `.ssh/id_ed25519` reste refusé, jamais « validable »."""
    from backend.security.aegis_engine import ActionRequest, AegisEngine, Verdict
    from backend.security.permission_matrix import PermissionMatrix

    moteur = AegisEngine(PermissionMatrix(dict(security_config)), [str(tmp_path / "ws")])
    decision = moteur.evaluate(ActionRequest(
        action_type="file_read", description="lire",
        target_path=str(tmp_path / ".ssh" / "id_ed25519")))
    assert decision.verdict is Verdict.DENY


# ── Branché sur le hook de l'agent : ses outils natifs ─────────────────

@pytest.mark.parametrize("outil,args", [
    ("read_file", {"path": "~/.ssh/id_ed25519"}),
    ("read_file", {"path": "~/.config/hermes-os/api_token"}),
    ("read_file", {"path": "certs/server.pem"}),        # relatif au workspace
    ("search_files", {"pattern": "BEGIN", "path": "~/.ssh"}),
    ("write_file", {"path": "~/.netrc", "content": "x"}),
])
def test_le_hook_de_l_agent_refuse_un_secret(outil, args, tmp_path):
    from config.hooks.garde_workspace import verdict

    # Forme réelle du fil : l'agent transmet `args` (agent/shell_hooks.py
    # `_payload_fields`), sérialisé en `tool_input`.
    reponse = verdict({"tool_name": outil, "tool_input": args}, str(tmp_path))
    assert reponse is not None and reponse["action"] == "block"


def test_le_hook_refuse_meme_sans_workspace_confie():
    from config.hooks.garde_workspace import verdict

    reponse = verdict({"tool_name": "read_file", "tool_input": {"path": "~/.pgpass"}}, "")
    assert reponse is not None and reponse["action"] == "block"


def test_le_hook_laisse_lire_un_fichier_ordinaire(tmp_path):
    from config.hooks.garde_workspace import verdict

    for chemin in ("README.md", ".env.example", "~/.ssh/id_ed25519.pub"):
        assert verdict({"tool_name": "read_file", "tool_input": {"path": chemin}},
                       str(tmp_path)) is None, chemin


def test_le_profil_manage_declare_le_hook_pour_les_lectures():
    import re
    import yaml
    from pathlib import Path

    racine = Path(__file__).resolve().parents[2]
    config = yaml.safe_load((racine / "config/hermes-agent-managed/config.yaml").read_text())
    motifs = [h["matcher"] for h in config["hooks"]["pre_tool_call"]
              if "garde_workspace" in h["command"]]
    for outil in ("read_file", "search_files", "write_file", "patch"):
        assert any(re.search(m, outil) for m in motifs), outil
