"""Relier un téléphone sans compte (2026-12-31) : qui passe, où ça mène, et ce qu'un téléphone retiré perd. Deux vrais points iroh, sans relais."""
from __future__ import annotations

import asyncio
import stat

import iroh.iroh_ffi as iroh
import pytest

from backend.mobile import liaison as module
from backend.mobile import porte, porte_complete
from backend.mobile.appareils import RegistreAppareils, remplacer_registre


@pytest.fixture
def reg(tmp_path, monkeypatch):
    r = RegistreAppareils(tmp_path / "appareils.db")
    remplacer_registre(r)
    monkeypatch.setattr(module, "_fichier", lambda nom: tmp_path / nom)
    yield r
    remplacer_registre(None)


async def _point(alpn=()):
    return await iroh.Endpoint.bind(iroh.EndpointOptions(preset=iroh.preset_n0_disable_relay(), alpns=list(alpn)))


class _Banc:
    """Deux portes factices, la liaison du PC, et un téléphone."""

    def __init__(self, monkeypatch):
        self.mp = monkeypatch

    async def __aenter__(self):
        async def servir(nom, r, w):
            with_ = await r.readline()
            w.write(nom + b":" + with_)
            await w.drain()
            await r.read()
            w.close()

        self.mobile = await asyncio.start_server(lambda r, w: servir(b"mobile", r, w), "127.0.0.1", 0)
        self.complete = await asyncio.start_server(lambda r, w: servir(b"cockpit", r, w), "127.0.0.1", 0)
        self.mp.setattr(porte, "configuration", lambda: ("127.0.0.1", self.mobile.sockets[0].getsockname()[1]))
        self.mp.setattr(porte_complete, "configuration", lambda: ("127.0.0.1", self.complete.sockets[0].getsockname()[1]))
        self.pc = await _point([module.ALPN])
        self.l = module.Liaison()

        async def ouvrir():
            return self.pc, True

        self.l._ouvrir = ouvrir
        await self.l.demarrer()
        self.tel = await _point()
        for _ in range(100):
            if self.l.etat == "pret":
                break
            await asyncio.sleep(0.01)
        return self

    async def __aexit__(self, *_):
        await self.l.arreter()
        await self.tel.close()
        self.mobile.close()
        self.complete.close()

    async def appeler(self, choix: bytes, c=None) -> bytes:
        c = c or await self.tel.connect(self.pc.addr(), module.ALPN)
        flux = await c.open_bi()
        await flux.send().write_all(choix + b"bonjour\n")
        return bytes(await asyncio.wait_for(flux.recv().read(200), 5))


def test_une_cle_inconnue_ne_passe_que_pendant_l_appariement(reg, monkeypatch):
    async def essai():
        async with _Banc(monkeypatch) as b:
            with pytest.raises(iroh.IrohError):
                await b.appeler(b"m")
            reg.creer_code()
            assert await b.appeler(b"m") == b"mobile:bonjour\n"
            assert await b.appeler(b"c") == b"cockpit:bonjour\n"

    asyncio.run(essai())


def test_un_flux_ne_mene_qu_aux_deux_portes(reg, monkeypatch):
    async def essai():
        async with _Banc(monkeypatch) as b:
            reg.creer_code()
            assert await b.appeler(b"x") == b""

    asyncio.run(essai())


def test_un_telephone_apparie_repasse_et_un_telephone_retire_est_coupe(reg, monkeypatch):
    async def essai():
        async with _Banc(monkeypatch) as b:
            ident = reg.apparier(reg.creer_code()["code"], "Téléphone")
            cle = str(b.tel.id())
            assert module.CLE_VALIDE.fullmatch(cle)
            reg.lier(ident.device_id, cle)
            assert not reg.code_en_cours()
            c = await b.tel.connect(b.pc.addr(), module.ALPN)
            assert await b.appeler(b"m", c) == b"mobile:bonjour\n"
            assert b.l.as_dict()["relies"] == 1
            reg.revoquer(ident.device_id)
            b.l.couper(cle)
            await asyncio.wait_for(c.closed(), 5)
            with pytest.raises(iroh.IrohError):
                await b.appeler(b"m")

    asyncio.run(essai())


def test_un_code_expire_ferme_la_connexion_deja_ouverte(reg, monkeypatch):
    monkeypatch.setattr(module, "VERIFICATION_S", 0.05)

    async def essai():
        async with _Banc(monkeypatch) as b:
            reg.creer_code()
            c = await b.tel.connect(b.pc.addr(), module.ALPN)
            assert await b.appeler(b"m", c) == b"mobile:bonjour\n"
            reg._codes.clear()
            await asyncio.wait_for(c.closed(), 5)

    asyncio.run(essai())


def test_coupee_tant_que_l_operateur_ne_l_a_pas_demandee(reg, monkeypatch):
    """Elle sort vers les relais publics d'iroh : jamais au démarrage sans ce geste."""
    lancees = []
    monkeypatch.setattr(module.Liaison, "demarrer", lambda self: lancees.append(1) or asyncio.sleep(0))
    asyncio.run(module.demarrer())
    assert not module.active() and not lancees
    asyncio.run(module.regler(True))
    assert module.active() and lancees


def test_l_identite_du_pc_reste_la_meme_et_n_est_lisible_que_par_lui(reg, tmp_path):
    premiere = module._cle()
    assert module._cle() == premiere and len(premiere) == 32
    assert stat.S_IMODE((tmp_path / "liaison.cle").stat().st_mode) == 0o600


def test_le_relais_le_plus_proche_est_choisi(monkeypatch):
    """Depuis la France, iroh gardait un relais américain alors que l'allemand répondait deux fois plus vite."""
    class _W:
        def close(self):
            pass

    async def ouvrir(hote, port):
        if hote == "mort.exemple":
            raise OSError
        await asyncio.sleep(0.05 if hote == "loin.exemple" else 0)
        return None, _W()

    monkeypatch.setattr(asyncio, "open_connection", ouvrir)
    urls = ["https://mort.exemple./", "https://loin.exemple./", "https://pres.exemple./"]
    assert asyncio.run(module._relais_proche(urls)) == ["https://pres.exemple./"]
    assert asyncio.run(module._relais_proche(urls[:1])) == []


def test_le_qr_ne_porte_que_la_cle_publique_et_le_code(monkeypatch):
    l = module.Liaison()
    monkeypatch.setattr(module, "_liaison", l)
    assert module.adresse_de_liaison("ABCD2345") == ""
    l.etat, l.identifiant = "pret", "a" * 64
    assert module.adresse_de_liaison("ABCD2345") == f"hermes-os://relier?pc={'a' * 64}&code=ABCD2345"


def test_le_meme_telephone_relie_deux_fois_ne_compte_qu_une_fois(reg):
    ids = []
    for _ in range(2):
        ids.append(reg.apparier(reg.creer_code()["code"], "Téléphone").device_id)
        reg.lier(ids[-1], "b" * 64)
    assert [a.id for a in reg.lister() if a.actif] == [ids[1]] and reg.liaison_connue("b" * 64)


def test_les_routes_de_la_liaison_sont_a_l_operateur_et_l_appairage_retient_la_cle(reg, monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from backend.mobile import matrice, routes

    telephone = SimpleNamespace(state=SimpleNamespace(hermes_appareil=object()), headers={})
    for appel in (routes.etat_liaison(telephone), routes.regler_liaison(telephone, {"active": True})):
        with pytest.raises(HTTPException) as refus:
            asyncio.run(appel)
        assert refus.value.status_code == 403
    assert not matrice.autorise("POST", "/api/v1/mobile/liaison", ("chat", "complet"))
    monkeypatch.setattr(routes, "_publier", lambda *_: None)
    for cle, retenue in (("c" * 64, True), ("../../etc", False), ("", False)):
        ident = asyncio.run(routes.apparier({"code": reg.creer_code()["code"], "name": "T", "liaison": cle}))
        assert bool(reg.cle_de_liaison(ident["device_id"])) is retenue


def test_le_mode_complet_s_ouvre_par_la_liaison_sans_adresse_tailscale(reg, monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from backend.mobile import routes

    monkeypatch.setattr(porte_complete, "url_publique", lambda: "")
    ident = reg.apparier(reg.creer_code()["code"], "T")
    reg.regler_portee(ident.device_id, "complet", True)

    def demande(hote):
        return SimpleNamespace(state=SimpleNamespace(hermes_appareil=reg.obtenir(ident.device_id)), headers={"host": hote})

    assert asyncio.run(routes.billet_cockpit(demande(module.HOTE_MOBILE)))["url"].startswith(f"http://{module.HOTE_COCKPIT}/_hermes/entree?t=")
    with pytest.raises(HTTPException):
        asyncio.run(routes.billet_cockpit(demande("ailleurs.exemple")))
    assert porte_complete.hote_autorise(module.HOTE_COCKPIT) and not porte_complete.hote_autorise("cockpit.hermes.localhost.exemple.com")


def test_le_code_tape_mene_a_la_cle_du_pc_puis_ne_repond_plus(reg, monkeypatch):
    """64 caractères ne se recopient pas : les huit du code suffisent à trouver le PC, tant qu'il vaut."""
    async def essai():
        l = module.Liaison()
        l.identifiant = "d" * 64
        points = []

        async def point_du_code(code):
            points.append(await iroh.Endpoint.bind(iroh.EndpointOptions(
                preset=iroh.preset_n0_disable_relay(), secret_key=module.cle_du_code(code), alpns=[module.ALPN_CODE])))
            return points[-1]

        monkeypatch.setattr(l, "_point_du_code", point_du_code)
        code = reg.creer_code()["code"]
        l.annoncer(code)
        while not points:
            await asyncio.sleep(0.02)
        assert str(points[0].id()) == str(iroh.SecretKey.from_bytes(module.cle_du_code(code)).public())
        tel = await _point()
        c = await tel.connect(points[0].addr(), module.ALPN_CODE)
        flux = await c.open_bi()
        await flux.send().write_all(b"?")
        assert bytes(await asyncio.wait_for(flux.recv().read(64), 5)) == b"d" * 64
        c.close(0, b"")
        reg.apparier(code, "Téléphone")
        await asyncio.wait_for(l._annonces[code], 5)
        assert points[0].is_closed()
        await tel.close()

    asyncio.run(essai())


def test_le_code_ne_part_jamais_sur_le_reseau_de_la_maison(reg, monkeypatch):
    """La page d'installation est en clair : la clé et le code restent dans le fragment, que le navigateur n'envoie pas."""
    from types import SimpleNamespace

    from backend.mobile import envoi, routes

    l = module.Liaison()
    l.etat, l.identifiant = "pret", "e" * 64
    monkeypatch.setattr(module, "_liaison", l)
    monkeypatch.setattr(l, "annoncer", lambda code: None)
    monkeypatch.setattr(envoi, "fichier", lambda: "hermes-os.apk")

    async def ouvrir():
        return "http://192.168.1.2:8030/abc/"

    monkeypatch.setattr(envoi, "ouvrir", ouvrir)
    demande = SimpleNamespace(state=SimpleNamespace(hermes_appareil=None))
    r = asyncio.run(routes.creer_appariement(demande, {"envoyer": True}))
    avant, _, fragment = r["liaison_url"].partition("#")
    assert avant == "http://192.168.1.2:8030/abc/" and fragment == f"pc={'e' * 64}&code={r['code']}"
    assert asyncio.run(routes.creer_appariement(demande, {}))["liaison_url"].startswith("hermes-os://relier?")
