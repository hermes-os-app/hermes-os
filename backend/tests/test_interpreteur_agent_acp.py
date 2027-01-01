"""Incident du 2026-10-28 : ni chat ni Factory, « initialize : flux fermé par
l'agent — processus terminé (code 1) ».

Hermes Agent 0.22 se relance dans son interpréteur géré quand `sys.executable`
n'en est pas un. Lancé par l'ancien `venv/bin/python`, il sautait notre lanceur
(et ses gardes) puis mourait sur un import relatif. Ces tests veillent à ce que
le lancement passe par l'interpréteur que l'agent désigne, sans jamais ouvrir
`PYTHONPATH` à l'agent.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from backend.ral.adapters import hermes_agent_acp as acp
from backend.ral.adapters import lanceur_agent


def _faux_run(sortie: str):
    def run(*_a, **_k):
        return subprocess.CompletedProcess([], 0, stdout=sortie, stderr="")
    return run


def test_l_interpreteur_vient_de_l_agent_et_pas_du_vieux_venv(tmp_path, monkeypatch):
    python = tmp_path / "python3"
    python.write_text("")
    paquets = tmp_path / "site-packages"
    paquets.mkdir()
    monkeypatch.setattr(acp, "_INTERPRETEURS", {})
    monkeypatch.setattr(acp.subprocess, "run", _faux_run(
        "bruit\n" + json.dumps({"python": str(python), "site_packages": str(paquets)})))
    vieux = tmp_path / "venv" / "bin" / "python"
    assert acp.interpreteur_de_l_agent(tmp_path, vieux) == (python, str(paquets))


def test_un_agent_muet_garde_le_repli_sans_le_memoriser(tmp_path, monkeypatch):
    monkeypatch.setattr(acp, "_INTERPRETEURS", {})

    def panne(*_a, **_k):
        raise subprocess.CalledProcessError(1, "x")

    monkeypatch.setattr(acp.subprocess, "run", panne)
    vieux = tmp_path / "python"
    assert acp.interpreteur_de_l_agent(tmp_path, vieux) == (vieux, "")
    assert acp._INTERPRETEURS == {}


def test_le_lanceur_ajoute_les_paquets_de_l_agent_puis_efface_la_variable(tmp_path, monkeypatch):
    import sys
    paquets = str(tmp_path / "paquets")
    monkeypatch.setenv("HERMES_OS_SITE_PACKAGES_AGENT", paquets)
    monkeypatch.setattr(sys, "path", list(sys.path))
    # On s'arrête juste après l'amorce : la racine n'existe pas.
    monkeypatch.setattr(lanceur_agent, "isoler_les_sous_processus",
                        lambda: (_ for _ in ()).throw(SystemExit(0)))
    try:
        lanceur_agent.main([str(tmp_path)])
    except SystemExit:
        pass
    import os
    assert paquets in sys.path
    assert "HERMES_OS_SITE_PACKAGES_AGENT" not in os.environ


def test_les_crochets_acp_portent_pythonpath_car_l_agent_0_22_epure_leur_environnement(tmp_path, monkeypatch):
    """Factory du 2026-10-28 : « hook python -m config.hooks.garde_workspace
    failed closed » (`No module named 'config'`), donc aucun outil de fichier
    et un builder qui conclut que le workspace est verrouillé. Corriger la
    config chargée ou envelopper `_spawn` ne suffisait pas (les crochets
    tournent hors du processus du lanceur) : le profil lui-même est dérivé."""
    import yaml

    from backend.core import etat

    monkeypatch.setattr(etat, "chemin", lambda *p: (tmp_path.joinpath(*p).parent.mkdir(parents=True, exist_ok=True) or tmp_path.joinpath(*p)))
    source = tmp_path / "source"
    source.mkdir()
    (source / "config.yaml").write_text(yaml.safe_dump({"hooks": {"pre_tool_call": [
        {"matcher": ".+", "command": "python -m config.hooks.garde_workspace"},
        {"matcher": ".+", "command": "echo autre"},
    ]}}), encoding="utf-8")
    derive = lanceur_agent.profil_avec_pythonpath(str(source))
    commandes = [c["command"] for c in yaml.safe_load(
        (Path(derive) / "config.yaml").read_text(encoding="utf-8"))["hooks"]["pre_tool_call"]]
    assert commandes[0].startswith("env PYTHONPATH=")
    assert commandes[0].endswith("python -m config.hooks.garde_workspace")
    assert commandes[1] == "echo autre"
    # Le profil du dépôt n'est jamais réécrit.
    assert "PYTHONPATH" not in (source / "config.yaml").read_text(encoding="utf-8")


def test_le_serveur_acp_s_execute_dans_son_processus_et_pas_dans_un_gateway_partage(monkeypatch):
    """Factory du 2026-10-28 : le gateway né de la spécification (lecture seule)
    servait aussi le constructeur, qui se voyait refuser `write_file`. Hermes
    Agent 0.22.5 : `HermesACPAgent()` sans gestionnaire de sessions rend une
    simple vue d'un gateway unique par HERMES_HOME, à l'environnement de la
    première session."""
    import sys
    import types

    class Agent:
        def __new__(cls, session_manager=None):
            if session_manager is None:
                return "GATEWAY"
            return object.__new__(cls)

    paquet = types.ModuleType("acp_adapter")
    serveur = types.ModuleType("acp_adapter.server")
    serveur.HermesACPAgent = Agent
    acp = types.ModuleType("acp")
    acp.agent = types.ModuleType("acp.agent")
    for nom, mod in (("acp_adapter", paquet), ("acp_adapter.server", serveur),
                     ("acp", acp), ("acp.agent", acp.agent)):
        monkeypatch.setitem(sys.modules, nom, mod)
    paquet.server = serveur

    assert isinstance(Agent(), str)
    lanceur_agent.forcer_agent_local()
    assert isinstance(Agent(), Agent)
    assert "déjà" in lanceur_agent.forcer_agent_local()


def test_la_sonde_vise_le_meme_dossier_que_le_lancement(tmp_path, monkeypatch):
    """Essai Windows du 2026-12-24 : posée sans HERMES_HOME, la question recevait la réponse d'un autre dossier de
    données ; l'agent partait sous le mauvais interpréteur et se relançait hors du lanceur et de ses gardes."""
    recus = {}

    def faux_run(commande, **options):
        recus.update(options)
        raise OSError("sans suite")

    monkeypatch.setattr(acp.subprocess, "run", faux_run)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    acp.interpreteur_de_l_agent(tmp_path / "hermes-agent", tmp_path / "python")
    assert recus["env"]["HERMES_HOME"] == str(tmp_path)
