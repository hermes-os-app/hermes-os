"""Chaque rôle de la Factory se voit refuser, à l'appel, ce qui le détournerait
de son rôle — sans que la demande de l'opérateur ait à le dire.

Test du site de présentation, 2026-10-21 : lfm2.5-24b-a2b, en spécification
puis en planification, a écrit `index.html`, `styles.css` et `taches.json` avec
`write_file` au lieu de rendre sa réponse en texte. La garde `ecriture_interdite`
l'a vu — après coup, en bloquant tout le travail. Autres détournements
constatés : un rédacteur qui répond par une question que personne ne lira
(brainstorming), un agent qui délègue.
"""
from __future__ import annotations

import pytest

from backend.factory.roles import ROLES_ATTENDUS, registre
from backend.ral.adapters import lanceur_agent
from backend.ral.adapters.sessions_de_mission import _outils_refuses
from config.hooks import garde_workspace


ECRITURE = {"tool_name": "write_file", "arguments": {"path": "index.html", "content": "<h1>x</h1>"}}


def _refuse(monkeypatch, role):
    monkeypatch.setenv("HERMES_OS_OUTILS_REFUSES", ",".join(registre().role(role).outils_refuses))


def test_un_role_en_lecture_seule_se_voit_refuser_toute_ecriture(monkeypatch, tmp_path):
    _refuse(monkeypatch, "MISSION_PLANNING")
    for outil in ("write_file", "patch", "mcp__hermes_ollama__files_apply",
                  "mcp__hermes_ollama__write_document", "mcp__hermes_ollama__git_commit"):
        v = garde_workspace.verdict({**ECRITURE, "tool_name": outil}, str(tmp_path))
        assert v and v["action"] == "block" and "lecture seule" in v["message"]
        assert "texte" in v["message"]    # il dit quoi faire à la place


def test_le_constructeur_et_la_reparation_gardent_l_ecriture(monkeypatch):
    for role in ("FACTORY_BUILDER", "TARGETED_REPAIR"):
        _refuse(monkeypatch, role)
        assert garde_workspace.refus_du_role("write_file") is None
        assert garde_workspace.refus_du_role("patch") is None


@pytest.mark.parametrize("role", ROLES_ATTENDUS)
def test_aucun_role_ne_pose_de_question_ni_ne_delegue(monkeypatch, role):
    _refuse(monkeypatch, role)
    assert "personne ne répondra" in garde_workspace.refus_du_role("clarify")["message"]
    assert "sans déléguer" in garde_workspace.refus_du_role("delegate_task")["message"]


def test_lire_reste_permis_en_lecture_seule(monkeypatch):
    _refuse(monkeypatch, "CODE_REVIEW")
    for outil in ("read_file", "search_files", "terminal"):
        assert garde_workspace.refus_du_role(outil) is None


def test_sans_la_variable_rien_n_est_impose(monkeypatch):
    monkeypatch.delenv("HERMES_OS_OUTILS_REFUSES", raising=False)
    assert garde_workspace.refus_du_role("write_file") is None
    assert garde_workspace.refus_du_role("clarify") is None


def test_la_variable_traverse_le_filtre_d_environnement_de_l_agent():
    assert "HERMES_OS_OUTILS_REFUSES" in lanceur_agent.ENV_AUTORISES


@pytest.mark.parametrize("role", ROLES_ATTENDUS)
def test_la_session_de_chaque_role_recoit_sa_politique(role):
    attendu = registre().role(role).outils_refuses
    assert _outils_refuses(f"travail:fact_1:{role}") == attendu
    assert ("write_file" in attendu) is (not registre().role(role).ecrit)


def test_une_session_qui_n_est_pas_un_role_de_la_factory_n_est_pas_touchee():
    for cle in ("projet:p1", "mission:m1", "travail:fact_1:ROLE_INCONNU", ""):
        assert _outils_refuses(cle) == ()


# ── le terminal : l'agent refusé sur write_file s'en va écrire au shell ────────
# Septième essai du site (2026-10-21) : lfm2.5-24b, en planification, a vu quatre
# `write_file`/`patch` refusés puis a créé `index.html` et `assets/style.css` avec
# des commandes du terminal.

ECRIT = [
    "cat > index.html <<'EOF'\n<h1>x</h1>\nEOF",
    "echo '<h1>x</h1>' > index.html",
    "printf 'a' >> assets/style.css",
    "mkdir -p assets && touch assets/style.css",
    "ls | tee liste.txt",
    "sed -i 's/a/b/' index.html",
    "cp images/a.png assets/a.png",
    "mv index.html old.html",
    "rm -f index.html",
    "python3 -c \"open('index.html','w').write('x')\"",
    "python3 -c \"from pathlib import Path; Path('a').write_text('x')\"",
]
LIT = [
    "ls -la", "cat index.html", "grep -n 'h1' index.html", "python3 -m pytest -q 2>&1 | tail -5",
    "curl -s localhost:8000 | head -5", "find . -name '*.png' | wc -l", "sed -n 1,5p index.html",
    "ls > /dev/null 2>&1", "ls > /tmp/liste.txt", "mkdir -p /tmp/x && cp index.html /tmp/x/",
    "python3 -c \"print(open('index.html').read()[:40])\"", "wc -c index.html styles.css",
]


@pytest.mark.parametrize("commande", ECRIT)
def test_un_role_en_lecture_seule_n_ecrit_pas_par_le_terminal(monkeypatch, commande):
    _refuse(monkeypatch, "MISSION_PLANNING")
    refus = garde_workspace.refus_du_role("terminal", {"command": commande})
    assert refus and refus["action"] == "block" and "lecture seule" in refus["message"], commande


@pytest.mark.parametrize("commande", LIT)
def test_lire_et_verifier_au_terminal_reste_permis(monkeypatch, commande):
    _refuse(monkeypatch, "MISSION_PLANNING")
    assert garde_workspace.refus_du_role("terminal", {"command": commande}) is None, commande


def test_le_constructeur_ecrit_au_terminal(monkeypatch):
    _refuse(monkeypatch, "FACTORY_BUILDER")
    assert garde_workspace.refus_du_role("terminal", {"command": "echo x > index.html"}) is None


# ── le câblage : un hook qui ne reçoit pas l'outil n'a aucun effet ─────────────
# Huitième essai du site (2026-10-21) : les refus du terminal et de MCP vivaient
# dans `garde_workspace`, dont le matcher ne couvre que write_file/patch/read_file/
# search_files. Les tests appelaient la fonction ; l'agent, lui, n'appelait jamais le hook.

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[2]


def _hooks_du_profil():
    profil = yaml.safe_load((RACINE / "config" / "hermes-agent-managed" / "config.yaml").read_text(encoding="utf-8"))
    return profil["hooks"]["pre_tool_call"]


@pytest.mark.parametrize("outil", ["terminal", "execute_code", "clarify", "delegate_task", "send_message",
                                   "write_file", "patch", "mcp__hermes_ollama__files_apply"])
def test_le_profil_de_l_agent_appelle_la_politique_du_role_pour_cet_outil(outil):
    hooks = [h for h in _hooks_du_profil() if h["command"].endswith("politique_du_role")]
    assert hooks, "politique_du_role n'est pas déclaré dans le profil gouverné"
    assert any(re.fullmatch(h["matcher"], outil) for h in hooks), outil


def _lancer_le_hook(env_extra, charge):
    env = {**os.environ, "PYTHONPATH": str(RACINE), **env_extra}
    env.pop("HERMES_OS_OUTILS_REFUSES", None) if "HERMES_OS_OUTILS_REFUSES" not in env_extra else None
    r = subprocess.run([sys.executable, "-m", "config.hooks.politique_du_role"], input=json.dumps(charge),
                       capture_output=True, text=True, cwd=RACINE, env=env, timeout=20)
    return r.returncode, r.stdout.strip()


def test_le_hook_refuse_l_ecriture_au_terminal_d_un_role_en_lecture_seule():
    refuses = ",".join(registre().role("MISSION_PLANNING").outils_refuses)
    code, sortie = _lancer_le_hook({"HERMES_OS_OUTILS_REFUSES": refuses}, {
        "tool_name": "terminal", "tool_input": {"command": "cat > /workspace/index.html << 'EOF'\n<h1>x</h1>\nEOF"}})
    assert code == 0 and json.loads(sortie)["action"] == "block"


def test_le_hook_ne_fait_rien_sans_liste_posee():
    code, sortie = _lancer_le_hook({}, {"tool_name": "terminal", "tool_input": {"command": "echo x > index.html"}})
    assert code == 0 and sortie == ""


def test_vision_analyze_n_est_ouverte_qu_au_role_a_modele_de_vision():
    """Test du site, 2026-10-21 : `vision_analyze` d'un rôle à modèle texte
    partait vers un fournisseur de vision hors du local ; huit analyses
    d'images en parallèle, puis l'agent s'est coupé."""
    from backend.factory.roles import registre

    roles = registre().roles
    assert "vision_analyze" not in roles["UI_REVIEW"].outils_refuses
    for rid, role in roles.items():
        if rid != "UI_REVIEW":
            assert "vision_analyze" in role.outils_refuses, rid
