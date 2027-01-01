"""Les règles « avant une action » (2026-12-27) : elles retiennent ou rappellent, elles n'autorisent jamais."""
import sys
import types

import pytest

from backend.ral.adapters import lanceur_agent
from backend.security import porte_execution, regles_avant as R


@pytest.fixture(autouse=True)
def _rangement(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "_fichier", lambda: tmp_path / "avant.json")
    R._rappelees.clear()


def _regle(**v):
    return R.ajouter({"avant": "commande", "alors": "refuser", "contient": "", "texte": "", **v})


def test_sans_regle_rien_n_est_retenu():
    assert R.examiner("terminal", {"command": "ls"}, "s")["verdict"] == "allow"


def test_refuser_ne_vise_que_ce_qui_est_nomme():
    _regle(contient="docker", texte="pas de conteneur ici")
    d = R.examiner("terminal", {"command": "Docker ps"}, "s")
    assert d["verdict"] == "deny" and "pas de conteneur ici" in d["raison"]
    assert R.examiner("terminal", {"command": "ls"}, "s")["verdict"] == "allow"
    assert R.examiner("read_file", {"path": "docker.md"}, "s")["verdict"] == "allow"


def test_le_contenu_d_un_fichier_ne_declenche_pas_la_regle():
    _regle(avant="fichier", contient="docker")
    assert R.examiner("write_file", {"path": "notes.md", "content": "parler de docker"}, "s")["verdict"] == "allow"
    assert R.examiner("write_file", {"path": "docker/x.yml", "content": ""}, "s")["verdict"] == "deny"
    assert R.examiner("patch", {"patch": "*** Update File: docker/x.yml\n+ a"}, "s")["verdict"] == "deny"


def test_une_consigne_se_rappelle_une_fois_par_conversation():
    _regle(avant="action", contient="courriels", alors="rappeler", texte="signe toujours « Cordialement »")
    appel = ("mcp__hermes_ollama__cockpit_do", {"action": "courriels.brouillon", "params": {"id": "3"}})
    d = R.examiner(*appel, "s1")
    assert d["verdict"] == "deny" and "Cordialement" in d["raison"] and "refais ton appel" in d["raison"]
    assert R.examiner(*appel, "s1")["verdict"] == "allow"
    assert R.examiner(*appel, "s2")["verdict"] == "deny"


def test_demander_attend_puis_laisse_passer_cet_appel_seulement(monkeypatch):
    accordes: set[str] = set()

    def porte(*, cle, **_):
        return types.SimpleNamespace(ouverte=cle in accordes, issue="en_attente", approbation_id=cle, raison="r")
    monkeypatch.setattr(porte_execution, "accord_ou_demande", porte)
    _regle(contient="rm", alors="demander")
    d = R.examiner("terminal", {"command": "rm a"}, "s")
    assert d["verdict"] == "attendre"
    accordes.add(d["approval_id"])
    assert R.examiner("terminal", {"command": "rm a"}, "s")["verdict"] == "allow"
    assert R.examiner("terminal", {"command": "rm b"}, "s")["verdict"] == "attendre"


def test_la_plus_stricte_l_emporte():
    _regle(contient="git", alors="rappeler", texte="x")
    _regle(contient="push")
    assert "refusé" in R.examiner("terminal", {"command": "git push"}, "s")["raison"]


@pytest.mark.parametrize("v", [{"avant": "tout"}, {"alors": "rappeler"}, {"avant": "x"}, {"alors": "autoriser"}])
def test_une_regle_bancale_se_refuse(v):
    with pytest.raises(R.RegleRefusee):
        _regle(**v)


def test_une_regle_eteinte_ou_retiree_ne_retient_plus():
    r = _regle()
    R.basculer(r["id"], False)
    assert R.examiner("terminal", {"command": "ls"}, "s")["verdict"] == "allow"
    R.retirer(r["id"])
    assert R.lister() == []
    with pytest.raises(KeyError):
        R.retirer(r["id"])


class TestCoteAgent:
    @pytest.fixture()
    def agent(self, monkeypatch):
        greffons = types.ModuleType("hermes_cli.plugins")
        greffons._dispatch_pre_tool_call_hooks = lambda nom, args, **ids: ("aegis dit non" if nom == "interdit" else None, None)
        paquet = types.ModuleType("hermes_cli")
        paquet.plugins = greffons
        monkeypatch.setitem(sys.modules, "hermes_cli", paquet)
        monkeypatch.setitem(sys.modules, "hermes_cli.plugins", greffons)
        from config.hermes_agent_hooks import aegis_gate

        assert "chaque outil" in lanceur_agent.suivre_les_regles_avant()
        return greffons, aegis_gate

    def test_une_regle_ne_leve_pas_un_refus_d_aegis(self, agent, monkeypatch):
        greffons, porte = agent
        monkeypatch.setattr(porte, "_appel", lambda *a: {"verdict": "allow"})
        assert greffons._dispatch_pre_tool_call_hooks("interdit", {}, session_id="s") == ("aegis dit non", None)

    def test_hermes_os_muet_retient_l_action(self, agent, monkeypatch):
        greffons, porte = agent

        def muet(*a):
            raise OSError("connexion refusée")
        monkeypatch.setattr(porte, "_appel", muet)
        assert "retenue par prudence" in greffons._dispatch_pre_tool_call_hooks("terminal", {}, session_id="s")[0]

    @pytest.mark.parametrize("issue, passe", [("approved", True), ("refused", False), ("timeout", False)])
    def test_la_decision_de_l_operateur_est_attendue(self, agent, monkeypatch, issue, passe):
        greffons, porte = agent
        reponses = iter([{"verdict": "attendre", "approval_id": "a"}, {"verdict": "allow"}])
        monkeypatch.setattr(porte, "_appel", lambda *a: next(reponses))
        monkeypatch.setattr(porte, "_attendre_la_decision", lambda i: issue)
        assert (greffons._dispatch_pre_tool_call_hooks("terminal", {}, session_id="s")[0] is None) is passe

    def test_la_fonction_interceptee_existe_dans_l_agent_installe(self):
        from pathlib import Path

        f = Path.home() / ".hermes/hermes-agent/hermes_cli/plugins.py"
        if not f.exists():
            pytest.skip("agent absent")
        assert "def _dispatch_pre_tool_call_hooks(" in f.read_text(encoding="utf-8")
