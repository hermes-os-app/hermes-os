"""22 000 jetons lus avant le premier mot, et rien ne disait de quoi ils étaient faits (2026-12-27)."""
from __future__ import annotations

import json
import sqlite3
import time

import pytest
import yaml

from backend.runtime import poids_du_depart as poids
from backend.skills import competences_chat as competences


@pytest.fixture(autouse=True)
def etat(tmp_path, monkeypatch):
    monkeypatch.setattr(poids, "_fichier", lambda: tmp_path / "poids.json")
    monkeypatch.setattr(competences, "_fichier", lambda: tmp_path / "rangees.json")
    monkeypatch.setattr(poids, "_dernier", {})
    return tmp_path


CORPS = {"messages": [
    {"role": "system", "content": "# Secret du foyer\n" + "mot " * 200 + "\n## Skills\n  - tdd: écrire le test d'abord\n  - cuisine: des recettes\n"},
    {"role": "user", "content": [{"type": "text", "text": "[Consignes de session]\n" + "règle " * 100}]}],
    "tools": [{"type": "function", "function": {"name": "terminal", "description": "x" * 300}}]}


def test_la_pesee_garde_des_titres_et_des_tailles_jamais_le_texte(etat):
    poids.noter(CORPS, "qwen4")
    d = poids.dernier()
    assert d["total"] == d["jetons_outils"] + d["jetons_consigne_agent"] + d["jetons_consigne_hermes_os"] > 400
    assert [c["nom"] for c in d["competences"]] and {c["nom"] for c in d["competences"]} == {"tdd", "cuisine"}
    assert "mot mot" not in (etat / "poids.json").read_text() and "recettes" not in (etat / "poids.json").read_text()


def test_seul_le_premier_appel_se_pese_et_la_pesee_survit_a_un_redemarrage(monkeypatch):
    poids.noter({**CORPS, "messages": [*CORPS["messages"], {"role": "assistant", "content": "oui"}]}, "qwen4")
    assert poids.dernier() == {}
    poids.noter(CORPS, "qwen4")
    monkeypatch.setattr(poids, "_dernier", {})
    assert poids.dernier()["modele"] == "qwen4"


def test_une_base_illisible_ne_vaut_pas_jamais_ouverte(etat, monkeypatch):
    poids.noter(CORPS, "qwen4")
    from backend.services import echecs_outils

    monkeypatch.setattr(echecs_outils, "base", lambda: etat / "absente.db")
    assert {c["ouvertures"] for c in competences.bilan()["pesee"]["competences"]} == {None}
    with sqlite3.connect(etat / "state.db") as c:
        c.execute("CREATE TABLE messages (role TEXT, tool_calls TEXT, timestamp REAL)")
        appel = json.dumps([{"function": {"name": "skill_view", "arguments": json.dumps({"name": "dossier/tdd"})}}])
        c.execute("INSERT INTO messages VALUES ('assistant', ?, ?)", (appel, time.time()))
        c.execute("INSERT INTO messages VALUES ('assistant', ?, ?)", (appel, time.time() - 90 * 86400))
    monkeypatch.setattr(echecs_outils, "base", lambda: etat / "state.db")
    assert {c["nom"]: c["ouvertures"] for c in competences.bilan()["pesee"]["competences"]} == {"tdd": 1, "cuisine": 0}


def test_ranger_vaut_pour_le_chat_seul_et_garde_ce_que_l_operateur_a_eteint(etat, monkeypatch):
    from backend.ral.adapters import lanceur_agent

    monkeypatch.setenv("HERMES_HOME", str(etat / "agent"))
    (etat / "agent").mkdir()
    (etat / "agent" / "config.yaml").write_text("skills:\n  disabled: [notion]\n")
    (etat / "profil").mkdir()
    (etat / "profil" / "config.yaml").write_text("model: {}\n")

    def eteintes(chat):
        from pathlib import Path

        dossier = lanceur_agent.profil_avec_pythonpath(str(etat / "profil"), chat=chat)
        return (yaml.safe_load((Path(dossier) / "config.yaml").read_text()).get("skills") or {}).get("disabled")

    assert eteintes(True) is None  # rien de rangé : la liste de l'opérateur s'applique, sans copie
    competences.ranger(["cuisine"], True)
    assert eteintes(True) == ["cuisine", "notion"] and eteintes(False) is None
    assert competences.ranger(["cuisine"], False) == []


def test_un_bloc_de_consigne_se_retire_dans_un_essai_et_pas_ailleurs():
    from backend.conversation import contexte_du_tour, ephemere

    entier = contexte_du_tour._amorce_du_chat("", session_id="s")
    for bloc in contexte_du_tour.BLOCS_DE_CONSIGNE:
        assert len(contexte_du_tour._amorce_du_chat("", session_id="s", sans=frozenset({bloc}))) <= len(entier)
    assert "Omarchy (le bureau" not in contexte_du_tour._amorce_du_chat("", sans=frozenset({"omarchy"}))
    ephemere.retirer_des_consignes("conv_vraie", ["omarchy"])
    assert ephemere.consignes_retirees("conv_vraie") == frozenset()
    ephemere.retirer_des_consignes(ephemere.PREFIXE + "x", ["omarchy"])
    assert ephemere.consignes_retirees(ephemere.PREFIXE + "x") == {"omarchy"}
    ephemere._retirees.clear()


def test_l_agent_sait_que_git_est_masque_et_qu_un_espace_se_met_entre_guillemets():
    """Au banc : douze `git log` dans un terminal où `.git` est vide, et un coffre « introuvable » faute de guillemets."""
    from backend.security import dossiers_lecture

    dit = dossiers_lecture.annonce([{"nom": "Coffre", "chemin": "/d/Mon Coffre", "present": True}])
    assert "git_log" in dit and '`ls "/d/Mon Coffre"`' in dit
