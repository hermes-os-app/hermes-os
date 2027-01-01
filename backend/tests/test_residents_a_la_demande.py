"""L'embedding et Decide dorment derrière leur socket ; les sondes de santé ne les réveillent pas (2026-11-12).

Résidents, ils tenaient leur mémoire toute la journée, poussée dans le zram au repos : 8,5 Gio de RAM pris au cache de
fichiers dont Gyro (Strata) a besoin, et Gyro construisait m3 à 7 tok/s au lieu de 33. `/system/models` sondait
l'embedding toutes les 10 s : derrière une socket, chaque sonde l'aurait réveillé.
"""
from __future__ import annotations

import configparser
from pathlib import Path

import httpx
import pytest

from backend.embeddings.client import EmbeddingClient
from backend.integrations.laya import client as laya
from backend.runtime import veille

OMARCHY = Path(__file__).resolve().parents[2] / "packaging" / "omarchy"


def _systemd(monkeypatch, actifs: set[str]):
    monkeypatch.setattr(veille, "_actif", lambda unite: unite in actifs)


def test_endormi_seulement_si_la_socket_ecoute_et_que_le_service_ne_tourne_pas(monkeypatch):
    _systemd(monkeypatch, {"hermes-os-embedding.socket"})
    assert veille.endormi(8095)
    _systemd(monkeypatch, {"hermes-os-embedding.socket", "hermes-os-embedding.service"})
    assert not veille.endormi(8095)
    _systemd(monkeypatch, set())
    assert not veille.endormi(8095)
    assert not veille.endormi(8000)


def test_la_sonde_de_l_embedding_ne_se_connecte_pas_a_un_service_endormi(monkeypatch):
    _systemd(monkeypatch, {"hermes-os-embedding.socket"})

    def interdit(*a, **k):
        raise AssertionError("la sonde a réveillé l'embedding")

    monkeypatch.setattr(httpx.Client, "get", interdit)
    assert EmbeddingClient("http://127.0.0.1:8095").disponible()


def test_la_sante_de_decide_endormi_est_prete_sans_connexion(monkeypatch):
    _systemd(monkeypatch, {"hermes-os-decide.socket"})
    monkeypatch.setattr(laya, "moteur", lambda: "decide")
    monkeypatch.delenv("HERMES_DECIDE_PORT", raising=False)
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Decide réveillé")))
    assert laya.sante() == {"status": "ready", "en_veille": True, "moteur": "decide"}


def _unite(nom: str) -> configparser.ConfigParser:
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    c.read_string((OMARCHY / nom).read_text())
    return c


@pytest.mark.parametrize("nom,public,interne", [("embedding", 8095, 18095), ("resume", 8096, 18096),
                                                ("decide", 8099, 18099)])
def test_socket_relais_et_service_s_enchainent_sur_les_bons_ports(nom, public, interne):
    socket, relais, service = (_unite(f"hermes-os-{nom}.socket"), _unite(f"hermes-os-{nom}-relais.service"),
                               _unite(f"hermes-os-{nom}.service"))
    assert socket["Socket"]["ListenStream"] == f"127.0.0.1:{public}"
    assert socket["Socket"]["Service"] == f"hermes-os-{nom}-relais.service"
    assert relais["Unit"]["Requires"] == f"hermes-os-{nom}.service"
    assert relais["Service"]["ExecStart"].endswith(f"127.0.0.1:{interne}")
    assert "--exit-idle-time" in relais["Service"]["ExecStart"]
    assert service["Unit"]["StopWhenUnneeded"] == "yes"
    assert str(interne) in service["Service"]["Environment"]
    assert str(interne) in service["Service"]["ExecStartPost"]
    # Activé par sa socket seulement : un WantedBy=default.target le garderait résident pour toujours.
    assert "Install" not in service


def test_les_prereglages_activent_les_sockets_pas_les_services():
    lignes = [l for l in (OMARCHY / "presets.conf").read_text().splitlines() if l and not l.startswith("#")]
    assert lignes and all(".service" not in l for l in lignes)


def test_la_sonde_ne_tient_pas_eveille_un_service_qui_tourne(monkeypatch):
    """2026-11-13 : éveillé, l'embedding était sondé sur `/health` toutes les 10 s ; chaque sonde remettait à zéro sa veille
    (900 s). Il tournait depuis 20 h (6,2 Gio), Decide aussi (3 Gio), et Gyro (22,8 Gio avec son cache) a été refusé."""
    _systemd(monkeypatch, {"hermes-os-embedding.socket", "hermes-os-embedding.service",
                           "hermes-os-decide.socket", "hermes-os-decide.service"})

    def interdit(*a, **k):
        raise AssertionError("la sonde a remis à zéro la veille du service")

    monkeypatch.setattr(httpx.Client, "get", interdit)
    monkeypatch.setattr(httpx, "get", interdit)
    assert EmbeddingClient("http://127.0.0.1:8095").disponible()
    monkeypatch.setattr(laya, "moteur", lambda: "decide")
    monkeypatch.delenv("HERMES_DECIDE_PORT", raising=False)
    assert laya.sante() == {"status": "ready", "en_veille": False, "moteur": "decide"}


def test_sans_socket_la_sonde_http_reste_la_regle(monkeypatch):
    _systemd(monkeypatch, set())
    assert not veille.a_la_demande(8095) and not veille.a_la_demande(8000)
