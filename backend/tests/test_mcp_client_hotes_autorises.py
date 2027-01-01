"""Le client MCP sortant ne joint que des hôtes autorisés.

Incident (relevé par l'audit des sorties réseau, §9.3 Lot C item 13,
clos le 2026-10-02) : `POST /mcp/connect` faisait partir une poignée de
main vers n'importe quel hôte — `169.254.169.254`, une machine du réseau,
un nom quelconque. La seule barrière était le jeton d'API. Le refus se
vérifie ici **sans socket** : l'ouvreur injecté échoue le test s'il est
seulement appelé.
"""

from __future__ import annotations

import pytest

from backend.core.config import get_settings
from backend.tools.mcp.mcp_client import MCPClient
from backend.tools.mcp.mcp_models import MCPServer, MCPStatus, MCPTool
from backend.tools.mcp.mcp_registry import MCPRegistry


class _Reponse:
    def __init__(self, corps: bytes) -> None:
        self._corps = corps

    def read(self) -> bytes:
        return self._corps

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _ouvreur_interdit(*_a, **_k):
    raise AssertionError("une socket aurait été ouverte vers un hôte refusé")


def _ouvreur_qui_repond(appels: list):
    def ouvrir(requete, timeout=None):
        appels.append(requete.full_url)
        return _Reponse(b'{"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"version":"1"}}}')
    return ouvrir


@pytest.fixture
def config_par_defaut(monkeypatch):
    monkeypatch.delenv("MCP_CLIENT_ALLOWED_HOSTS", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("hote", [
    "169.254.169.254",            # métadonnées de nuage
    "192.168.1.10",               # le réseau local
    "exemple.invalid",
    "127.0.0.1@169.254.169.254",  # détournement de l'URL construite
    "localhost/../evil",
])
def test_un_hote_hors_liste_est_refuse_avant_toute_socket(config_par_defaut, hote):
    serveur = MCPServer(name="x", host=hote, port=80)
    client = MCPClient(MCPRegistry(), opener=_ouvreur_interdit)

    assert client.connect(serveur) is False
    assert serveur.status == MCPStatus.ERROR
    assert "non autorisé" in serveur.error


@pytest.mark.parametrize("hote", ["localhost", "127.0.0.1", "[::1]", "LOCALHOST"])
def test_la_boucle_locale_reste_joignable_par_defaut(config_par_defaut, hote):
    appels: list = []
    serveur = MCPServer(name="x", host=hote, port=9000)
    client = MCPClient(MCPRegistry(), opener=_ouvreur_qui_repond(appels))

    assert client.connect(serveur) is True
    assert len(appels) == 1


def test_call_et_ping_sont_bornes_aussi():
    """Un serveur déjà marqué connecté (registre relu, état ancien) ne
    rouvre pas la porte : la vérification vit là où naît l'URL."""
    serveur = MCPServer(name="x", host="169.254.169.254", port=80)
    serveur.status = MCPStatus.CONNECTED
    client = MCPClient(MCPRegistry(), opener=_ouvreur_interdit,
                       hotes_autorises=frozenset({"localhost"}))

    appel = client.call(MCPTool(name="t", server_id=serveur.id), serveur, {})
    assert appel.success is False and "non autorisé" in appel.error
    assert client.ping(serveur) is False


def test_un_hote_ajoute_par_la_configuration_est_joignable(monkeypatch):
    monkeypatch.setenv("MCP_CLIENT_ALLOWED_HOSTS", "localhost,mcp.lan")
    get_settings.cache_clear()
    try:
        appels: list = []
        client = MCPClient(MCPRegistry(), opener=_ouvreur_qui_repond(appels))
        assert client.connect(MCPServer(name="x", host="mcp.lan", port=9000)) is True
        assert client.connect(MCPServer(name="y", host="10.0.0.5", port=9000)) is False
        assert appels == ["http://mcp.lan:9000/mcp/"]
    finally:
        get_settings.cache_clear()


def test_l_etoile_leve_la_restriction(monkeypatch):
    monkeypatch.setenv("MCP_CLIENT_ALLOWED_HOSTS", "*")
    get_settings.cache_clear()
    try:
        appels: list = []
        client = MCPClient(MCPRegistry(), opener=_ouvreur_qui_repond(appels))
        assert client.connect(MCPServer(name="x", host="10.0.0.5", port=9000)) is True
    finally:
        get_settings.cache_clear()
