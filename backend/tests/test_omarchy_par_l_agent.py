"""Omarchy atteignable par l'agent, chaque écriture accordée par l'opérateur
(2026-10-08).

Les incidents :

* « le modèle ne sait pas où chercher les plugins ou fichiers racine
  Omarchy » — son conteneur ne monte que `/workspace` ; le 2026-10-02 il a
  tenté `~/.config/omarchy/bar/…`, un dossier qu'Omarchy 4 n'a plus ;
* toute écriture des outils Omarchy tombait sur le refus dur d'Aegis
  (`~/.config` hors de `ALLOWED_PATHS`) : `omarchy_config_write` n'avait
  jamais pu écrire ;
* un outil MCP synchrone tourne dans la boucle d'événements : attendre
  l'opérateur y aurait gelé tout le backend.
"""
from __future__ import annotations

import asyncio
import hashlib
import inspect
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.agents.aegis import AegisAgent, PermissionMatrix, load_security_config
from backend.security.aegis_engine import ActionRequest, AegisDecision, AegisEngine, Verdict


# ── La frontière ─────────────────────────────────────────────────────────


@pytest.fixture
def aegis_reel(tmp_path, monkeypatch):
    """Le vrai `_resolve_decision`, sur la vraie politique, avec un
    dossier personnel jetable."""
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    agent = object.__new__(AegisAgent)
    agent._engine = AegisEngine(PermissionMatrix(load_security_config()), [str(tmp_path / "depot")])
    return agent, tmp_path


def _action(type_, chemin):
    return ActionRequest(action_type=type_, description="essai", target_path=str(chemin),
                         requesting_agent="omarchy")


def test_une_ecriture_omarchy_demande_l_operateur_au_lieu_du_refus_dur(aegis_reel):
    agent, home = aegis_reel
    decision = agent._resolve_decision(_action("omarchy_write", home / ".config/hypr/bindings.lua"))
    assert decision.verdict is Verdict.REQUIRE_HUMAN_VALIDATION


def test_la_lecture_omarchy_et_le_paquet_sont_permis(aegis_reel):
    agent, home = aegis_reel
    assert agent._resolve_decision(
        _action("omarchy_read", home / ".config/omarchy/shell.json")).verdict is Verdict.ALLOW
    assert agent._resolve_decision(
        _action("omarchy_read", "/usr/share/omarchy/default/hypr/bindings.lua")).verdict is Verdict.ALLOW


def test_l_ouverture_ne_vaut_que_pour_omarchy(aegis_reel):
    """Le reste du disque reste derrière la frontière dure, et une écriture
    ordinaire n'hérite pas des racines Omarchy."""
    agent, home = aegis_reel
    assert agent._resolve_decision(_action("omarchy_write", home / ".ssh/id_rsa")).verdict is Verdict.DENY
    assert agent._resolve_decision(
        _action("file_write", home / ".config/hypr/bindings.lua")).verdict is Verdict.DENY
    assert agent._resolve_decision(
        _action("omarchy_write", "/usr/share/omarchy/default/hypr/bindings.lua")).verdict is Verdict.DENY


# ── L'écriture : liée à son contenu, attendue, reprise ───────────────────


class _AegisQuiAccorde:
    """Demande l'opérateur, puis accorde une fois l'accord déposé."""

    def __init__(self):
        self.actions = []

    def evaluate(self, action):
        self.actions.append(action)
        if len(self.actions) == 1:
            return AegisDecision(verdict=Verdict.REQUIRE_HUMAN_VALIDATION, reason="accord requis",
                                 action_type=action.action_type, approval_id="ap-omarchy")
        return AegisDecision(verdict=Verdict.ALLOW, reason="accord consommé",
                             action_type=action.action_type)


def test_l_ecriture_accordee_reprend_et_est_verifiee(tmp_path, monkeypatch):
    from backend.integrations.omarchy import config
    from backend.security import annonce_accord

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".config/hypr").mkdir(parents=True)
    (tmp_path / ".config/hypr/bindings.lua").write_text("-- ancien\n")
    suite = iter(["pending", "approved"])
    monkeypatch.setattr("backend.security.porte_execution.statut_de",
                        lambda _i: {"status": next(suite, "approved")})
    monkeypatch.setattr(annonce_accord, "INTERVALLE_S", 0.0)
    annonces = []
    aegis = _AegisQuiAccorde()
    porte = annonce_accord.AegisQuiAttend(aegis, lambda k, c: annonces.append((k, c)),
                                          SimpleNamespace(is_set=lambda: False), attente_s=5)

    r = config.write_config(".config/hypr/bindings.lua", "-- neuf\n", porte)
    assert r["executed"] and r["verified"]
    assert (tmp_path / ".config/hypr/bindings.lua").read_text() == "-- neuf\n"
    # La carte montrait ce qui allait changer.
    assert "+-- neuf" in annonces[0][1]["diff"]
    # Un accord pour ce contenu-là, et pas un autre.
    discriminants = dict(aegis.actions[0].discriminants)
    assert discriminants["contenu_sha256"] == hashlib.sha256(b"-- neuf\n").hexdigest()
    assert aegis.actions[0].action_type == "omarchy_write"


def test_sans_decision_l_agent_sait_qu_il_ne_doit_pas_conclure(monkeypatch):
    from backend.integrations.omarchy import agent

    r = agent._apres_attente({"verdict": "require_human_validation", "approval_id": "x"})
    assert "do not claim" in r["next_step"].lower()


# ── La surface MCP de l'agent ───────────────────────────────────────────


def test_les_outils_qui_attendent_ne_gelent_pas_la_boucle():
    """FastMCP appelle un outil synchrone dans la boucle d'événements."""
    from backend.integrations.omarchy import agent

    for outil in (agent.omarchy_config_write, agent.omarchy_plugin_file_write,
                  agent.omarchy_hook_write, agent.omarchy_plugin_clone):
        assert inspect.iscoroutinefunction(outil), outil.__name__


def test_aucun_outil_mcp_n_expose_d_enveloppe_d_aegis():
    """`porte` est interne : exposé, le modèle pourrait y écrire."""
    from backend.mcp_server.server import create_mcp_server

    outils = asyncio.run(create_mcp_server().list_tools())
    noms = {t.name: t for t in outils}
    for nom in ("omarchy_layout", "omarchy_reference_read", "omarchy_plugin_file_write",
                "omarchy_hook_write", "omarchy_plugin_clone", "omarchy_config_write"):
        assert nom in noms
        assert "porte" not in noms[nom].inputSchema.get("properties", {})


def test_la_carte_dit_ou_sont_les_fichiers_et_par_quel_outil(tmp_path, monkeypatch):
    from backend.integrations.omarchy import agent

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".config/omarchy/plugins/moi.horloge").mkdir(parents=True)
    (tmp_path / ".config/omarchy/plugins/moi.horloge/manifest.json").write_text("{}")
    (tmp_path / ".config/omarchy/hooks/theme-set.d").mkdir(parents=True)
    carte = agent.omarchy_layout()
    assert "/workspace" in carte["access_rule"]
    assert "moi.horloge" in carte["plugins"]["installed_user_plugins"]
    assert carte["hooks"]["event_dirs"] == ["theme-set.d"]
    assert carte["package"]["writable"] is False


def test_la_lecture_du_paquet_ne_sort_pas_du_paquet():
    from backend.integrations.omarchy import agent

    assert agent._dans_le_paquet("../../etc/passwd") is None
    assert agent._dans_le_paquet("default/hypr") == Path("/usr/share/omarchy/default/hypr").resolve()


# ── La carte d'accord dans le tour de chat (harnais) ─────────────────────


def test_la_cible_d_un_appel_omarchy_est_sa_vraie_place(tmp_path, monkeypatch):
    from backend.conversation import accords_omarchy

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert accords_omarchy.cible_attendue(
        "mcp_hermes-ollama_omarchy_plugin_file_write", {"relative_path": "moi.horloge/Bar.qml"}
    ) == ("chemin", str(tmp_path / ".config/omarchy/plugins/moi.horloge/Bar.qml"))
    assert accords_omarchy.cible_attendue("omarchy_plugin_clone", {"plugin_id": "omarchy.clock"}) == (
        "commande", "plugin clone omarchy.clock")
    assert accords_omarchy.cible_attendue("read_file", {"path": "x"}) is None


def _veiller(monkeypatch, candidates, statuts):
    from backend.conversation import accords_omarchy

    monkeypatch.setattr(accords_omarchy, "_candidates", lambda *_a: candidates)
    monkeypatch.setattr(accords_omarchy, "INTERVALLE_S", 0.0)
    monkeypatch.setattr(accords_omarchy, "CHERCHE_S", 0.2)
    suite = iter(statuts)
    monkeypatch.setattr("backend.security.porte_execution.statut_de",
                        lambda _i: {"status": next(suite, statuts[-1])})
    annonces = []
    asyncio.run(accords_omarchy.veiller(
        "omarchy_config_write", {"relative_path": ".config/hypr/bindings.lua", "content": "x"},
        lambda k, c: annonces.append((k, c))))
    return annonces


def test_la_demande_de_l_agent_s_annonce_puis_se_resout(monkeypatch):
    annonces = _veiller(monkeypatch, [{"id": "ap-1", "action_type": "omarchy_write",
                                       "description": "Write Omarchy user configuration",
                                       "reason": "accord requis"}], ["pending", "approved"])
    assert [k for k, _ in annonces] == ["approval_required", "approval_resolved"]
    assert annonces[0][1]["approval_id"] == "ap-1"
    assert annonces[1][1]["issue"] == "approved"


def test_deux_demandes_possibles_et_rien_n_est_annonce(monkeypatch):
    """Ambiguïté = aucune carte : elle pourrait accorder la mauvaise action."""
    deux = [{"id": "a"}, {"id": "b"}]
    assert _veiller(monkeypatch, deux, ["pending"]) == []
