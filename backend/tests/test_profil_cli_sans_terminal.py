"""Le terminal fermé en `cli.py --query` (mode jetable, sonde agentique),
2026-10-01.

Incident : le terminal rouvert dans Docker le matin même l'était aussi pour
ces chemins, où l'agent n'enregistre aucun crochet — rien n'y revérifiait
l'isolation à chaque appel — et où, sous isolation par session, le
conteneur ne monte aucun dossier : premier essai réel du banc d'impact des
Skills, `/workspace` vide, `git clone` tenté sans réseau.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from backend.ral.adapters import lanceur_agent


def _lire(dossier: str) -> dict:
    return yaml.safe_load((Path(dossier) / "config.yaml").read_text(encoding="utf-8"))


def test_le_profil_cli_ferme_le_terminal_et_ne_change_rien_d_autre():
    partage = _lire(lanceur_agent.dossier_execution_gouvernee())
    cli = _lire(lanceur_agent.profil_execution_cli())
    assert {"terminal", "code_execution"} <= set(cli["agent"]["disabled_toolsets"])
    cli["agent"]["disabled_toolsets"] = [t for t in cli["agent"]["disabled_toolsets"]
                                         if t in partage["agent"]["disabled_toolsets"]]
    # `/workspace` n'existe que dans le conteneur des sessions ACP, et l'agent 0.22 refuse un dossier absent de l'hôte.
    assert partage["terminal"].pop("cwd") == "/workspace"
    assert cli == partage


def test_il_passe_le_controle_strict_sans_l_exemption_d_isolation():
    """L'exemption « terminal isolé » vaut pour le harnais ACP, où un
    crochet revérifie chaque appel. Le profil CLI doit tenir sans elle."""
    cli = _lire(lanceur_agent.profil_execution_cli())
    cli.pop("terminal", None)  # plus d'isolation à invoquer
    lanceur_agent.verifier_toolsets_desactives(cli)


def test_un_profil_partage_affaibli_n_en_produit_pas(tmp_path, monkeypatch):
    dossier = tmp_path / "affaibli"
    dossier.mkdir()
    (dossier / "config.yaml").write_text(yaml.safe_dump({"agent": {"disabled_toolsets": []}}))
    monkeypatch.setattr(lanceur_agent, "dossier_execution_gouvernee", lambda: str(dossier))
    with pytest.raises(RuntimeError):
        lanceur_agent.profil_execution_cli()


def test_la_sonde_agentique_le_recoit(monkeypatch):
    from backend.model_intelligence import agentic_probe
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    vu = {}

    class _Fini:
        returncode, stdout, stderr = 0, "", ""

    def _faux(command, **kwargs):
        vu["env"] = kwargs["env"]
        return _Fini()

    monkeypatch.setattr(agentic_probe, "executer_groupe", _faux)
    agentic_probe._probe_once("m", HermesAgentCliConfig())
    assert "terminal" in _lire(vu["env"]["HERMES_MANAGED_DIR"])["agent"]["disabled_toolsets"]
    assert not any(k.startswith("TERMINAL_") for k in vu["env"])
