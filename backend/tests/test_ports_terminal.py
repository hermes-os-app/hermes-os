"""Incident 2026-10-21 : un serveur de développement lancé dans le terminal
isolé était injoignable depuis l'hôte (réseau interne, aucun port publié).

Le relais ne se publie que sur le loopback, jamais sur un port privilégié, et
part avec le terminal qu'il sert. Docker est simulé ici ; la preuve réelle
(page servie par un faux terminal, lue sur 127.0.0.1) est dans le CHANGELOG.
"""
import subprocess

import pytest
import yaml

from backend.runtime import ports_terminal as pt
from backend.runtime.proxy_sortie import RACINE


class Docker:
    def __init__(self, terminal="hermes-abc", relais=""):
        self.appels, self.terminal, self.relais = [], terminal, relais

    def __call__(self, *args):
        self.appels.append(args)
        out = ""
        if args[0] == "ps" and "label=hermes-agent=1" in args:
            out = self.terminal
        elif args[0] == "ps":
            out = self.relais
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture
def docker(monkeypatch):
    d = Docker()
    monkeypatch.setattr(pt, "_docker", d)
    return d


def test_expose_sur_le_loopback_seulement(docker):
    r = pt.exposer("sess1", 5173)
    run = next(a for a in docker.appels if a[0] == "run")
    assert "127.0.0.1:5173:5173" in run
    assert not any(x.startswith("0.0.0.0") or x == "5173:5173" for x in run)
    assert "CIBLE=hermes-abc:5173" in run
    assert r["url"] == "http://127.0.0.1:5173"
    assert ("network", "connect", "hermes-os-egress", "hermes-os-port-sess1-5173") in docker.appels


@pytest.mark.parametrize("port", [0, 22, 80, 1023, 65536])
def test_port_hors_plage_refuse(docker, port):
    with pytest.raises(pt.PortRefuse):
        pt.exposer("sess1", port)
    assert not any(a[0] == "run" for a in docker.appels)


def test_session_sans_terminal_refusee(monkeypatch):
    monkeypatch.setattr(pt, "_docker", Docker(terminal=""))
    with pytest.raises(pt.PortRefuse):
        pt.exposer("sess1", 5173)


def test_les_relais_partent_avec_la_session(monkeypatch):
    d = Docker(relais="hermes-os-port-s-1\ts\t5173\nhermes-os-port-t-1\tt\t3000")
    monkeypatch.setattr(pt, "_docker", d)
    assert pt.retirer_de_la_session("s") == ["hermes-os-port-s-1"]
    assert ("rm", "-f", "hermes-os-port-s-1") in d.appels


def test_relais_sans_terminal_ramasse(monkeypatch):
    d = Docker(terminal="", relais="hermes-os-port-s-1\ts\t5173")
    monkeypatch.setattr(pt, "_docker", d)
    assert pt.ramasser_orphelins() == ["hermes-os-port-s-1"]


def test_script_du_relais_present():
    assert (RACINE / "config" / "docker" / "proxy" / "relais_port.py").is_file()


def test_arret_dur_des_boucles_active_dans_le_profil():
    """Six scripts `pefile` en échec d'affilée, rien ne l'arrêtait : l'arrêt dur
    de l'agent (éteint par défaut en ACP) est allumé pour les missions."""
    conf = yaml.safe_load((RACINE / "config" / "hermes-agent-managed" / "config.yaml")
                          .read_text(encoding="utf-8"))
    assert conf["tool_loop_guardrails"]["hard_stop_enabled"] is True
