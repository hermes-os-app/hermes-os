"""Hermes Mobile — appareils, jetons, garde, porte (§9.3b Lot A).

Les incidents empêchés :

* le jeton d'API global embarqué dans un téléphone — perdre le téléphone,
  c'est perdre la machine, et le révoquer, c'est couper le Cockpit ;
* un jeton d'appareil qui ouvrirait plus que ses portées, ou une route que
  le Cockpit seul doit atteindre (gestion des appareils, accord en
  arborescence, MCP, relais de l'agent) ;
* `tailscale serve` pointé sur l'API entière, où le jeton global
  marcherait depuis le tailnet.

Les tests de garde passent par l'application réelle (`create_app`) : c'est
l'assemblage qui pose la garde.
"""
from __future__ import annotations

import os

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.mobile import appareils
from backend.mobile.appareils import ErreurAppariement, RegistreAppareils


class Horloge:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def horloge():
    return Horloge()


@pytest.fixture
def registre(tmp_path, horloge):
    r = RegistreAppareils(tmp_path / "appareils.db", horloge=horloge)
    appareils.remplacer_registre(r)
    yield r
    appareils.remplacer_registre(None)


# ── Registre ────────────────────────────────────────────────────────────

def test_un_code_ne_sert_qu_une_fois(registre):
    code = registre.creer_code(["chat"])["code"]
    ident = registre.apparier(code, "Pixel")
    assert ident.access_token.startswith("hmd_")
    assert ident.refresh_token.startswith("hmr_")
    assert ident.scopes == ("chat",)
    with pytest.raises(ErreurAppariement):
        registre.apparier(code, "Pixel bis")


def test_un_code_expire_apres_cinq_minutes(registre, horloge):
    code = registre.creer_code()["code"]
    horloge.t += appareils.DUREE_CODE_S + 1
    with pytest.raises(ErreurAppariement):
        registre.apparier(code, "Pixel")


def test_la_force_brute_sur_les_codes_est_plafonnee(registre):
    code = registre.creer_code()["code"]
    for _ in range(appareils.ECHECS_MAX):
        with pytest.raises(ErreurAppariement):
            registre.apparier("AAAAAAAA", "x")
    # Même le bon code est refusé pendant la fenêtre : sinon le plafond
    # n'arrêterait qu'un attaquant malchanceux.
    with pytest.raises(ErreurAppariement, match="trop d'essais"):
        registre.apparier(code, "Pixel")


def test_une_portee_inconnue_est_refusee(registre):
    with pytest.raises(ValueError):
        registre.creer_code(["root"])


def test_seules_les_empreintes_sont_stockees(registre, tmp_path):
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    contenu = (tmp_path / "appareils.db").read_bytes()
    assert ident.access_token.encode() not in contenu
    assert ident.refresh_token.encode() not in contenu


def test_le_rafraichissement_tourne_et_l_ancien_jeton_d_acces_meurt(registre):
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    neuf = registre.rafraichir(ident.refresh_token)
    assert neuf.refresh_token != ident.refresh_token
    assert registre.authentifier(ident.access_token) is None
    assert registre.authentifier(neuf.access_token).id == ident.device_id


def test_un_rafraichissement_rejoue_revoque_l_appareil(registre):
    """Un jeton déjà tourné qui revient a été copié : on ne devine pas
    lequel des deux porteurs est légitime."""
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    neuf = registre.rafraichir(ident.refresh_token)
    with pytest.raises(ErreurAppariement, match="réutilisé"):
        registre.rafraichir(ident.refresh_token)
    assert registre.authentifier(neuf.access_token) is None
    with pytest.raises(ErreurAppariement):
        registre.rafraichir(neuf.refresh_token)
    assert registre.obtenir(ident.device_id).revoque_a is not None


def test_le_jeton_d_acces_expire_en_une_heure(registre, horloge):
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    horloge.t += appareils.DUREE_ACCES_S + 1
    assert registre.authentifier(ident.access_token) is None
    # …et le rafraîchissement le remplace.
    assert registre.authentifier(registre.rafraichir(ident.refresh_token).access_token)


def test_la_revocation_coupe_le_jeton_d_acces_tout_de_suite(registre):
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    assert registre.revoquer(ident.device_id)
    assert registre.authentifier(ident.access_token) is None
    with pytest.raises(ErreurAppariement):
        registre.rafraichir(ident.refresh_token)


def test_un_abonnement_push_remplace_le_precedent(registre):
    # Un appareil n'a qu'un seul navigateur : un second `subscribe` (le
    # même navigateur qui ravitaille son abonnement, ou une réinstallation
    # de la PWA) écrase le premier plutôt que d'en garder un mort.
    ident = registre.apparier(registre.creer_code(["missions"])["code"], "Pixel")
    registre.enregistrer_push(ident.device_id, "https://fcm.example/1", "p1", "a1")
    registre.enregistrer_push(ident.device_id, "https://fcm.example/2", "p2", "a2")
    abonnes = registre.abonnes_push()
    assert len(abonnes) == 1
    appareil, sub = abonnes[0]
    assert appareil.id == ident.device_id
    assert sub == {"endpoint": "https://fcm.example/2", "keys": {"p256dh": "p2", "auth": "a2"}}


def test_la_revocation_supprime_l_abonnement_push(registre):
    # Un appareil révoqué ne doit plus recevoir de notification : la clé
    # de chiffrement qu'il avait donnée n'a plus d'opérateur derrière.
    ident = registre.apparier(registre.creer_code(["missions"])["code"], "Pixel")
    registre.enregistrer_push(ident.device_id, "https://fcm.example/1", "p1", "a1")
    assert registre.revoquer(ident.device_id)
    assert registre.abonnes_push() == []


def test_le_registre_survit_a_un_redemarrage(registre, tmp_path, horloge):
    ident = registre.apparier(registre.creer_code()["code"], "Pixel")
    relu = RegistreAppareils(tmp_path / "appareils.db", horloge=horloge)
    assert relu.authentifier(ident.access_token).nom == "Pixel"


# ── Garde, sur l'application réelle ─────────────────────────────────────

@pytest.fixture(scope="module")
def app():
    from backend.main import create_app
    return create_app()


def _client(app) -> TestClient:
    c = TestClient(app)
    c.headers.pop("X-Hermes-Token", None)
    return c


def _operateur() -> dict:
    return {"X-Hermes-Token": os.environ["HERMES_API_TOKEN"]}


def _apparier(client, portees=None) -> dict:
    r = client.post("/api/v1/mobile/pairing", headers=_operateur(),
                    json={"scopes": portees} if portees else {})
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    r = client.post("/api/v1/mobile/pair", json={"code": code, "name": "Pixel test"})
    assert r.status_code == 200, r.text
    return r.json()


def test_l_appariement_complet_par_l_api(app, registre):
    client = _client(app)
    r = client.post("/api/v1/mobile/pairing", headers=_operateur(), json={})
    corps = r.json()
    assert len(corps["code"]) == 8 and corps["qr_svg"].startswith("<svg")
    ident = client.post("/api/v1/mobile/pair",
                        json={"code": corps["code"], "name": "Pixel"}).json()
    bearer = {"Authorization": f"Bearer {ident['access_token']}"}
    moi = client.get("/api/v1/mobile/me", headers=bearer).json()
    assert moi["device"]["nom"] == "Pixel"
    assert {c["name"] for c in moi["commands"]} >= {"mission.pause", "runtime.models"}
    listes = client.get("/api/v1/mobile/devices", headers=_operateur()).json()["devices"]
    assert [d["id"] for d in listes] == [ident["device_id"]]


def test_un_appareil_ne_peut_pas_creer_de_code_ni_lister_les_appareils(app, registre):
    client = _client(app)
    bearer = {"Authorization": f"Bearer {_apparier(client)['access_token']}"}
    assert client.post("/api/v1/mobile/pairing", headers=bearer, json={}).status_code == 403
    assert client.get("/api/v1/mobile/devices", headers=bearer).status_code == 403


def test_sans_jeton_la_creation_de_code_est_refusee(app, registre):
    assert _client(app).post("/api/v1/mobile/pairing", json={}).status_code == 401


def test_un_code_faux_est_un_401(app, registre):
    r = _client(app).post("/api/v1/mobile/pair", json={"code": "ZZZZZZZZ"})
    assert r.status_code == 401


@pytest.mark.parametrize("methode,chemin", [
    ("GET", "/api/v1/missions"),
    ("GET", "/api/v1/factory/travaux"),
    ("GET", "/api/v1/system/execution-leases"),
    ("GET", "/api/v1/security/approvals"),
])
def test_les_portees_ouvrent_les_routes_du_cockpit(app, registre, methode, chemin):
    client = _client(app)
    bearer = {"Authorization": f"Bearer {_apparier(client)['access_token']}"}
    assert client.request(methode, chemin, headers=bearer).status_code == 200


@pytest.mark.parametrize("methode,chemin", [
    # Hors de toute portée : gestion, mémoire, fichiers, MCP, relais.
    ("GET", "/api/v1/system/assembly"),
    ("GET", "/api/v1/memory/search"),
    ("POST", "/api/v1/system/runtime-services/all/stop"),
    ("POST", "/api/v1/runtime/resources/unload"),
    ("GET", "/api/v1/relais-agent/x/v1/models"),
    # L'accord en arborescence ne se donne pas du téléphone.
    ("POST", "/api/v1/security/approvals/abc"),
    # Les routes historiques sans préfixe ne sont pas ouvertes.
    ("GET", "/missions"),
])
def test_un_jeton_d_appareil_n_ouvre_rien_hors_matrice(app, registre, methode, chemin):
    client = _client(app)
    bearer = {"Authorization": f"Bearer {_apparier(client)['access_token']}"}
    assert client.request(methode, chemin, headers=bearer).status_code == 403


def test_push_cle_publique_puis_abonnement_par_l_api(app, registre):
    client = _client(app)
    bearer = {"Authorization": f"Bearer {_apparier(client)['access_token']}"}
    cle = client.get("/api/v1/mobile/push/public-key", headers=bearer).json()["cle"]
    assert len(cle) > 40  # un point non compressé encodé, pas une chaîne vide
    r = client.post("/api/v1/mobile/push/subscribe", headers=bearer,
                    json={"endpoint": "https://fcm.example/x", "keys": {"p256dh": "p", "auth": "a"}})
    assert r.status_code == 200
    r = client.post("/api/v1/mobile/push/subscribe", headers=bearer, json={"endpoint": "https://fcm.example/x"})
    assert r.status_code == 422  # sans les clés : rien à chiffrer pour ce navigateur
    assert client.post("/api/v1/mobile/push/unsubscribe", headers=bearer, json={}).status_code == 200


def test_une_portee_absente_ferme_ses_routes(app, registre):
    client = _client(app)
    bearer = {"Authorization": f"Bearer {_apparier(client, ['chat'])['access_token']}"}
    assert client.get("/api/v1/missions", headers=bearer).status_code == 403
    assert client.get("/api/v1/conversation/sessions", headers=bearer).status_code == 200


def test_un_appareil_revoque_est_refuse_immediatement(app, registre):
    client = _client(app)
    ident = _apparier(client)
    bearer = {"Authorization": f"Bearer {ident['access_token']}"}
    r = client.post("/api/v1/mobile/revoke", headers=_operateur(),
                    json={"device_id": ident["device_id"]})
    assert r.status_code == 200
    assert client.get("/api/v1/missions", headers=bearer).status_code == 401


def test_un_appareil_ne_revoque_que_lui_meme(app, registre):
    client = _client(app)
    a = _apparier(client)
    b = _apparier(client)
    r = client.post("/api/v1/mobile/revoke",
                    headers={"Authorization": f"Bearer {a['access_token']}"},
                    json={"device_id": b["device_id"]})
    assert r.status_code == 403
    r = client.post("/api/v1/mobile/revoke",
                    headers={"Authorization": f"Bearer {a['access_token']}"}, json={})
    assert r.status_code == 200 and r.json()["device_id"] == a["device_id"]


def test_le_jeton_global_ne_survit_pas_a_la_revocation_d_un_appareil(app, registre):
    """Révoquer un téléphone ne coupe pas le Cockpit (pas de rotation du
    jeton principal)."""
    client = _client(app)
    ident = _apparier(client)
    client.post("/api/v1/mobile/revoke", headers=_operateur(),
                json={"device_id": ident["device_id"]})
    assert client.get("/api/v1/system/assembly", headers=_operateur()).status_code == 200


def test_websocket_avec_jeton_en_sous_protocole(app, registre):
    client = _client(app)
    jeton = _apparier(client)["access_token"]
    with client.websocket_connect("/api/v1/ws", subprotocols=["hermes", f"bearer.{jeton}"]) as ws:
        # Le navigateur exige que le serveur choisisse un protocole offert.
        assert ws.accepted_subprotocol == "hermes"


def test_websocket_hors_portee_refusee(app, registre):
    client = _client(app)
    jeton = _apparier(client, ["chat"])["access_token"]
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws", subprotocols=["hermes", f"bearer.{jeton}"]):
            pass


def test_une_origine_du_cockpit_n_elargit_pas_un_jeton_d_appareil(app, registre):
    client = _client(app)
    jeton = _apparier(client, ["chat"])["access_token"]
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
                "/api/v1/ws", subprotocols=["hermes", f"bearer.{jeton}"],
                headers={"Origin": "http://localhost:3000"}):
            pass


# ── Porte distante ──────────────────────────────────────────────────────

@pytest.fixture
def porte(app, tmp_path):
    from backend.mobile.porte import PorteMobile

    (tmp_path / "index.html").write_text("<!doctype html><title>Hermes</title>")
    return TestClient(PorteMobile(app, racine_client=tmp_path))


def _sans(client):
    client.headers.pop("X-Hermes-Token", None)
    return client


def test_la_porte_sert_le_client_et_redirige_la_racine(porte):
    c = _sans(porte)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mobile/"
    r = c.get("/mobile/")
    assert r.status_code == 200 and "Hermes" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_la_porte_ne_sort_pas_du_dossier_du_client(porte):
    c = _sans(porte)
    # Normalisé par le client ou non, le chemin ne doit jamais rendre un
    # fichier hors de `mobile/` : 401 (plus sous /mobile) ou 404.
    for chemin in ("/mobile/../../backend/main.py", "/mobile/%2e%2e/%2e%2e/backend/main.py",
                   "/mobile/..%2f..%2fbackend/main.py"):
        r = c.get(chemin)
        assert r.status_code in (401, 404), chemin
        assert "create_app" not in r.text


def test_la_porte_refuse_le_jeton_global(porte, registre):
    """Même valide : le jeton d'API ne doit avoir aucune raison de quitter
    la machine."""
    c = _sans(porte)
    assert c.get("/api/v1/system/assembly", headers=_operateur()).status_code == 401
    assert c.get("/api/v1/missions", headers=_operateur()).status_code == 401
    assert c.post("/api/v1/mobile/pairing", headers=_operateur(), json={}).status_code == 401


def test_la_porte_refuse_mcp_et_le_relais(porte, registre, app):
    jeton = _apparier(_client(app))["access_token"]
    c = _sans(porte)
    bearer = {"Authorization": f"Bearer {jeton}"}
    assert c.get("/mcp/", headers=bearer).status_code in (401, 403)
    assert c.get("/api/v1/relais-agent/x/v1/models", headers=bearer).status_code == 403


def test_la_porte_laisse_apparier_et_servir_un_appareil(porte, registre, app):
    code = _client(app).post("/api/v1/mobile/pairing", headers=_operateur(),
                             json={}).json()["code"]
    c = _sans(porte)
    ident = c.post("/api/v1/mobile/pair", json={"code": code, "name": "Pixel"}).json()
    r = c.get("/api/v1/missions", headers={"Authorization": f"Bearer {ident['access_token']}"})
    assert r.status_code == 200
    r = c.post("/api/v1/mobile/auth", json={"refresh_token": ident["refresh_token"]})
    assert r.status_code == 200 and r.json()["access_token"].startswith("hmd_")


def test_la_porte_websocket_sans_jeton_d_appareil_refusee(porte):
    c = _sans(porte)
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/api/v1/ws", headers={"Origin": "http://localhost:3000"}):
            pass


@pytest.mark.parametrize("hote,attendu", [
    ("127.0.0.1", True), ("::1", True), ("localhost", True),
    ("100.101.102.103", True), ("fd7a:115c:a1e0::1", True),
    ("0.0.0.0", False), ("192.168.1.20", False), ("::", False), ("exemple.fr", False),
])
def test_la_porte_n_ecoute_que_sur_la_boucle_ou_tailscale(hote, attendu):
    from backend.mobile.porte import hote_autorise

    assert hote_autorise(hote) is attendu


def test_le_qr_est_une_image_svg_autonome(app, registre):
    """Incident du 2026-10-08 : le Cockpit affiche le QR en
    `<img src="data:image/svg+xml…">`, et le SVG de `svg_inline()` n'avait
    pas d'espace de noms — le navigateur ne le décodait pas, l'opérateur
    voyait un cadre vide. Un SVG autonome doit déclarer `xmlns`."""
    import xml.etree.ElementTree as ET

    r = _client(app).post("/api/v1/mobile/pairing", headers=_operateur(), json={})
    racine = ET.fromstring(r.json()["qr_svg"])
    assert racine.tag == "{http://www.w3.org/2000/svg}svg"


def test_l_appairage_tient_90_jours_et_previent_avant_de_finir(tmp_path):
    """Le 6 décembre 2026, l'application du téléphone a perdu son appairage sans un mot, 30 jours après sa dernière ouverture."""
    import time

    from backend.mobile.notifications import avertir_des_expirations

    h = Horloge(time.time())
    r = RegistreAppareils(tmp_path / "a.db", horloge=h)
    ident = r.apparier(r.creer_code(["chat"])["code"], "Poco")
    [a] = r.lister()
    assert a.expire_a == pytest.approx(h.t + 90 * 86400)
    assert not a.expire

    envois = []
    noter = lambda titre, corps: envois.append(corps)  # noqa: E731
    assert avertir_des_expirations(r, noter, h.t + 10 * 86400) == []
    assert avertir_des_expirations(r, noter, h.t + 83 * 86400 + 60) == ["Poco"]
    assert avertir_des_expirations(r, noter, h.t + 89 * 86400 + 60) == ["Poco"]
    assert "dans 7 jours" in envois[0] and "demain" in envois[1]
    r.revoquer(ident.device_id)
    assert avertir_des_expirations(r, noter, h.t + 89 * 86400 + 60) == []


def test_le_cockpit_ne_garde_qu_un_seul_ce_pc(tmp_path):
    r = RegistreAppareils(tmp_path / "a.db")
    for _ in range(3):
        r.apparier(r.creer_code(["chat"])["code"], "Ce PC")
    r.apparier(r.creer_code(["chat"])["code"], "Poco")
    assert sorted(a.nom for a in r.lister() if a.actif) == ["Ce PC", "Poco"]
