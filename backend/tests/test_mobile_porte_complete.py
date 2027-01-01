"""La porte complète (Cockpit entier sur le téléphone) ne s'ouvre qu'à un appareil titulaire de `complet`.

Incident empêché : le Cockpit ajoute lui-même le jeton d'API à chaque appel ; le mettre sur le tailnet sans garde
aurait donné la machine entière à tout appareil du réseau. Ces tests tiennent la garde (billet, cookie, appareil
rejugé à chaque requête) et le relais vers un faux Cockpit.
"""
from __future__ import annotations

import asyncio
import inspect

import httpx
import pytest

from backend.mobile import appareils, matrice, porte_complete
from backend.mobile.appareils import PORTEES, PORTEES_DEFAUT, RegistreAppareils

HOTE = "alice.example.ts.net:8443"


class Horloge:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def horloge():
    return Horloge()


@pytest.fixture
def registre(tmp_path, horloge, monkeypatch):
    monkeypatch.setenv("HERMES_MOBILE_OS_URL", f"https://{HOTE}")
    r = RegistreAppareils(tmp_path / "appareils.db", horloge=horloge)
    appareils.remplacer_registre(r)
    yield r
    appareils.remplacer_registre(None)
    porte_complete.remplacer_sessions(None)


def _appareil(registre, *, complet: bool):
    ident = registre.apparier(registre.creer_code((*PORTEES_DEFAUT, "complet") if complet else PORTEES_DEFAUT)["code"], "Poco")
    return ident.device_id


def _flux(statut, entetes, corps: bytes) -> httpx.Response:
    """Une réponse en flux, comme celle d'un vrai Cockpit (un `content=` la donne déjà lue)."""
    return httpx.Response(statut, headers=entetes, stream=httpx.ByteStream(corps))


def _porte(horloge, vu):
    """La porte devant un faux Cockpit qui note ce qu'il reçoit."""
    def cockpit(requete: httpx.Request) -> httpx.Response:
        vu.append(requete)
        if requete.url.path == "/redirige":
            return _flux(307, {"location": "http://localhost:3000/ailleurs"}, b"-")
        if requete.url.path == "/dashboard":
            return _flux(200, {"content-type": "text/html"},
                         b"<html><head><title>x</title></head><body>cockpit</body></html>")
        return _flux(200, {"content-type": "application/json"}, b'{"ok":true}')

    sessions = porte_complete.Sessions(horloge)
    porte_complete.remplacer_sessions(sessions)
    app = porte_complete.PorteComplete()
    app._client = httpx.AsyncClient(transport=httpx.MockTransport(cockpit), follow_redirects=False)
    return app, sessions


def _client(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"https://{HOTE}",
                             headers={"host": HOTE})


def _entrer(client, sessions, appareil_id):
    async def f():
        billet = sessions.emettre_billet(appareil_id)
        r = await client.get(f"/_hermes/entree?t={billet}")
        assert r.status_code == 200 and b"url=/" in r.content
        return r
    return f


def test_sans_cookie_la_porte_est_fermee(registre, horloge):
    vu = []
    app, _ = _porte(horloge, vu)

    async def f():
        async with _client(app) as c:
            return await c.get("/dashboard")
    assert asyncio.run(f()).status_code == 401
    assert vu == []  # rien n'a atteint le Cockpit


def test_un_billet_donne_un_cookie_securise_et_sert_une_fois(registre, horloge):
    vu = []
    app, sessions = _porte(horloge, vu)
    appareil = _appareil(registre, complet=True)

    async def f():
        async with _client(app) as c:
            billet = sessions.emettre_billet(appareil)
            r = await c.get(f"/_hermes/entree?t={billet}")
            second = await c.get(f"/_hermes/entree?t={billet}")
            return r, second
    r, second = asyncio.run(f())
    cookie = r.headers["set-cookie"]
    assert r.status_code == 200 and b"url=/" in r.content
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Strict" in cookie
    assert second.status_code == 401  # un billet ne sert qu'une fois


def test_un_billet_perime_est_refuse(registre, horloge):
    vu = []
    app, sessions = _porte(horloge, vu)
    appareil = _appareil(registre, complet=True)
    billet = sessions.emettre_billet(appareil)
    horloge.t += porte_complete.DUREE_BILLET_S + 1

    async def f():
        async with _client(app) as c:
            return await c.get(f"/_hermes/entree?t={billet}")
    assert asyncio.run(f()).status_code == 401


def test_le_cockpit_est_relaye_avec_host_origin_du_poste_et_sans_notre_cookie(registre, horloge):
    vu = []
    app, sessions = _porte(horloge, vu)
    appareil = _appareil(registre, complet=True)

    async def f():
        async with _client(app) as c:
            entree = await _entrer(c, sessions, appareil)()
            sid = entree.headers["set-cookie"].split(";")[0]
            ok = await c.post("/api/v1/x", headers={"origin": f"https://{HOTE}", "cookie": f"autre=1; {sid}"},
                              content=b"{}")
            page = await c.get("/dashboard")
            redir = await c.get("/redirige")
            return ok, page, redir
    ok, page, redir = asyncio.run(f())
    envoye = vu[0]
    assert ok.status_code == 200
    assert envoye.headers["host"] == "localhost:3000" and envoye.headers["origin"] == "http://localhost:3000"
    assert porte_complete.COOKIE not in envoye.headers.get("cookie", "") and "autre=1" in envoye.headers["cookie"]
    assert b'rel="manifest"' in page.content and b"cockpit" in page.content  # le Cockpit s'installe en application web
    assert redir.headers["location"] == f"https://{HOTE}/ailleurs"


def test_un_appareil_sans_complet_ou_revoque_ne_passe_plus(registre, horloge):
    vu = []
    app, sessions = _porte(horloge, vu)
    appareil = _appareil(registre, complet=True)

    async def f():
        async with _client(app) as c:
            await _entrer(c, sessions, appareil)()
            avant = (await c.get("/dashboard")).status_code
            registre.regler_portee(appareil, "complet", False)
            sans = (await c.get("/dashboard")).status_code
            registre.regler_portee(appareil, "complet", True)
            retabli = (await c.get("/dashboard")).status_code
            registre.revoquer(appareil)
            revoque = (await c.get("/dashboard")).status_code
            return avant, sans, retabli, revoque
    assert asyncio.run(f()) == (200, 401, 200, 401)


def test_un_hote_inconnu_est_refuse(registre, horloge):
    app, _ = _porte(horloge, [])

    async def f():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://evil.example",
                                     headers={"host": "evil.example"}) as c:
            return await c.get("/_hermes/manifeste")
    assert asyncio.run(f()).status_code == 421


def test_le_manifeste_est_public_et_installable(registre, horloge):
    app, _ = _porte(horloge, [])

    async def f():
        async with _client(app) as c:
            return await c.get("/_hermes/manifeste"), await c.get("/_hermes/icone-192.png")
    manifeste, icone = asyncio.run(f())
    assert manifeste.json()["display"] == "standalone" and manifeste.json()["scope"] == "/"
    assert icone.status_code == 200 and icone.headers["content-type"] == "image/png"


def test_complet_ne_s_accorde_jamais_d_office(registre):
    assert "complet" not in PORTEES_DEFAUT and "complet" in PORTEES
    assert "complet" not in registre.creer_code()["scopes"]
    assert not matrice.autorise("POST", "/api/v1/mobile/os/ticket", PORTEES_DEFAUT)
    assert matrice.autorise("POST", "/api/v1/mobile/os/ticket", PORTEES)


def test_la_suite_ne_reprend_pas_le_port_de_la_porte_complete():
    """2026-10-30 : chaque test démarrant l'application tentait de lier le 8021, tenu par le vrai backend ; 377 erreurs
    « address already in use ». La suite désactive l'écouteur comme elle le fait pour le 8020."""
    import os

    assert os.environ["HERMES_MOBILE_OS_PORT"] == "0"


def test_toute_la_coquille_hors_ligne_existe_et_se_sert_avec_son_type():
    """Un seul fichier manquant à `addAll` et le service worker ne s'installe plus. Un module servi en
    `application/octet-stream` laisserait Jarvis sans figure."""
    import re
    from pathlib import Path

    from backend.mobile.porte import _TYPES

    racine = Path(__file__).resolve().parents[2]
    coquille = re.search(r"const COQUILLE = \[(.*?)\];", (racine / "mobile/sw.js").read_text(encoding="utf-8"), re.S)
    chemins = re.findall(r'"/mobile/([^"]+)"', coquille.group(1))
    assert "js/nuee.js" in chemins
    for relatif in chemins:
        fichier = racine / "mobile" / relatif
        assert fichier.is_file(), relatif
        assert fichier.suffix in _TYPES or fichier.suffix == ".woff2", relatif


def test_l_entree_ne_redirige_pas_pour_garder_le_cookie_strict():
    """2026-11-05, « Accès fermé » depuis l'application Jarvis : ouverte par Android, une redirection HTTP restait une
    navigation étrangère et le navigateur retenait le cookie. Mesuré sous Chromium : 303 sans cookie, page de passage avec."""
    assert b'http-equiv="refresh"' in porte_complete._PASSAGE
    assert "location" not in inspect.getsource(porte_complete.PorteComplete._entrer)


def test_seule_la_porte_complete_peut_s_ouvrir_en_cadre(monkeypatch):
    """Dans un onglet, le mode complet gardait les barres de Chrome, même depuis l'application installée."""
    from backend.mobile import porte

    monkeypatch.setattr(porte_complete, "url_publique", lambda: "https://pc.tailnet.ts.net:8443")
    assert porte._csp().endswith("; frame-src https://pc.tailnet.ts.net:8443")
    monkeypatch.setattr(porte_complete, "url_publique", lambda: "")
    assert "frame-src" not in porte._csp()
