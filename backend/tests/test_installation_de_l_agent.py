"""Hermes OS sans Hermes Agent : il démarre, le dit, et l'installe d'un clic (2026-12-31)."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import urllib.error
from types import SimpleNamespace

import pytest

from backend.installation import agent, registre, service
from backend.installation.commandes import InstallationEchouee
from backend.jarvis import carnet
from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig, HermesAgentCliRuntime
from backend.ral.runtime import RuntimeStatus
from backend.sds import runtime as sds
from installer import etapes
from installer import verifications
from installer.paquet import AGENT_COMMIT, GIT_D_UN_BLOC
from installer.systeme import Execution


def _reseau(monkeypatch, contenu: bytes) -> list[str]:
    demandes: list[str] = []
    monkeypatch.setattr(agent.urllib.request, "urlopen", lambda url, timeout: demandes.append(url) or io.BytesIO(contenu))
    return demandes


def test_le_script_verifie_est_celui_de_la_version_livree():
    """Changer `AGENT_COMMIT` sans relever l'empreinte du nouveau script refuserait toute installation."""
    assert agent.EMPREINTE_POUR == AGENT_COMMIT


def test_un_script_different_n_est_jamais_lance(tmp_path, monkeypatch):
    _reseau(monkeypatch, b"rm -rf ~")
    monkeypatch.setattr(agent, "executer", lambda *a, **k: pytest.fail("lancé"))
    with pytest.raises(InstallationEchouee, match="rien n'a été lancé"):
        agent.installer(lambda m: None, lambda a, b: None)


def test_l_agent_s_installe_puis_se_relie_et_demarre(tmp_path, monkeypatch):
    script = b"#!/bin/bash"
    demandes = _reseau(monkeypatch, script)
    monkeypatch.setattr(agent, "EMPREINTE", hashlib.sha256(script).hexdigest())
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "agent"))
    (tmp_path / "agent").mkdir()
    (tmp_path / "agent").chmod(0o777)
    lances: list[list[str]] = []
    envois: list[dict] = []
    monkeypatch.setattr(agent, "executer", lambda c, *a, **k: (lances.append(c), envois.append(k.get("env") or {})))
    monkeypatch.setattr(agent, "reveiller", lambda: True)
    notes: list[str] = []
    agent.installer(notes.append, lambda a, b: None)
    assert AGENT_COMMIT in demandes[0] and "--non-interactive" in lances[0] and str(tmp_path / "agent" / "hermes-agent") in lances[0]
    # Sans ce réglage, GitHub coupe la réception de l'agent (HTTP 408, Ubuntu 24.04 neuf, 2026-12-31).
    assert envois[0].items() >= GIT_D_UN_BLOC.items() and lances[1][3:] == ["config", "http.postBuffer", GIT_D_UN_BLOC["GIT_CONFIG_VALUE_0"]]
    assert all(f"{c}={v}" in verifications.INSTALLER_AGENT for c, v in GIT_D_UN_BLOC.items())
    # Ouvert aux autres comptes, l'agent refuse de démarrer : trois essais « en échec » dans un Linux neuf.
    assert os.name == "nt" or (tmp_path / "agent").stat().st_mode & 0o777 == 0o700
    assert "mcp_servers" in (tmp_path / "agent" / "config.yaml").read_text()
    monkeypatch.setattr(agent, "reveiller", lambda: False)
    with pytest.raises(InstallationEchouee, match="ne répond pas"):
        agent.installer(notes.append, lambda a, b: None)


def _refus(monkeypatch, *codes: int) -> list[str]:
    suite, notes = list(codes), []
    monkeypatch.setattr(agent.time, "sleep", lambda s: None)

    def ouvrir(url, timeout):
        if suite:
            raise urllib.error.HTTPError(url, suite.pop(0), "refus", None, None)
        return io.BytesIO(b"script")

    monkeypatch.setattr(agent.urllib.request, "urlopen", ouvrir)
    return notes


def test_un_refus_passager_de_github_est_redemande(monkeypatch):
    """Le premier clic d'un Linux neuf a rendu « HTTP Error 429 », sans nouvel essai ni explication (2026-12-31)."""
    notes = _refus(monkeypatch, 429, 503)
    assert agent._lire("https://exemple.test", notes.append) == b"script" and len(notes) == 2
    with pytest.raises(InstallationEchouee, match="quelques minutes"):
        agent._lire("https://exemple.test", _refus(monkeypatch, 429, 429, 429, 429).append)


def test_une_adresse_disparue_n_est_pas_redemandee(monkeypatch):
    notes = _refus(monkeypatch, 404)
    with pytest.raises(InstallationEchouee, match="404"):
        agent._lire("https://exemple.test", notes.append)
    assert notes == []


def test_sans_agent_hermes_os_demarre_puis_l_agent_se_reveille(tmp_path, monkeypatch):
    """Le serveur refusait de démarrer : la page qui propose de l'installer ne s'ouvrait jamais."""
    moteur = HermesAgentCliRuntime(HermesAgentCliConfig(python_exe=str(tmp_path / "python"), cli_py=str(tmp_path / "cli.py")))
    support = sds.RuntimeHolder()
    monkeypatch.setattr(sds, "get_holder", lambda: SimpleNamespace(bus=SimpleNamespace(publish=lambda *a, **k: None)))
    monkeypatch.setattr(sds, "get_runtime_holder", lambda: support)
    monkeypatch.setattr(sds.RuntimeFactory, "create", lambda *a, **k: moteur)
    asyncio.run(sds.init_runtime_registry_in_holder(default_runtime="hermes-agent"))
    assert support.runtime is moteur and moteur.status == RuntimeStatus.ERROR
    assert agent.reveiller() is False
    (tmp_path / "python").touch()
    (tmp_path / "cli.py").touch()
    assert agent.reveiller() is True and moteur.status == RuntimeStatus.STARTED


def test_l_accueil_se_montre_a_une_premiere_installation_seulement(tmp_path, monkeypatch):
    monkeypatch.setattr(etapes, "dossier_donnees", lambda: tmp_path)
    etapes.accueil_a_montrer(Execution(systeme="Linux"))
    f = tmp_path / "config" / "installation.json"
    assert json.loads(f.read_text()) == {"accueil": True}
    f.unlink()
    (tmp_path / "db").mkdir()
    etapes.accueil_a_montrer(Execution(systeme="Linux"))
    assert not f.exists(), "une installation qui a déjà servi n'est pas accueillie de nouveau"


def test_le_prenom_et_la_ville_se_reglent_depuis_le_pc(tmp_path, monkeypatch):
    # Un carnet à lui : le prénom restait dans celui de toute la suite, et deux essais de la voix échouaient selon l'ordre (2026-12-31).
    propre = carnet.Carnet()
    propre._fichier = tmp_path / "carnet.json"
    monkeypatch.setattr(carnet, "_carnet", propre)
    monkeypatch.setattr(service, "fichier", lambda: tmp_path / "installation.json")
    monkeypatch.setattr(registre, "elements", lambda: [])
    vue = service.se_presenter(" Anna ", "Lyon")
    assert vue["identite"] == {"prenom": "Anna", "ville": "Lyon"} and vue["accueil"] is False
    (tmp_path / "installation.json").write_text('{"accueil": true}')
    assert service.vue()["accueil"] is True
