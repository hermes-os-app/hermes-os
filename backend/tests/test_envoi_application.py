"""La page qui donne l'application au téléphone (2026-12-31) : la seule à écouter sur le réseau de la maison, donc la plus bornée."""
from __future__ import annotations

import asyncio

import pytest

from backend.mobile import envoi


@pytest.fixture
def page(tmp_path, monkeypatch):
    (tmp_path / "installer.html").write_text("<h1>Hermes OS</h1>")
    (tmp_path / "icone-192.png").write_bytes(b"png")
    (tmp_path / "hermes-os.apk").write_bytes(b"application" * 1000)
    (tmp_path / "jarvis.apk").write_bytes(b"adresse du PC de l'auteur")
    monkeypatch.setattr(envoi, "RACINE", tmp_path)
    monkeypatch.setattr(envoi, "adresse_locale", lambda: "127.0.0.1")
    monkeypatch.setattr(envoi, "_port", lambda: 0)
    return tmp_path


async def _lire(adresse: str, chemin: str = "", methode: str = "GET") -> tuple[int, bytes]:
    _, _, reste = adresse.partition("//")
    hote, _, base = reste.partition("/")
    r, w = await asyncio.open_connection(*hote.split(":"))
    w.write(f"{methode} {chemin if chemin.startswith('/') else '/' + base + chemin} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    brut = await asyncio.wait_for(r.read(), 5)
    w.close()
    tete, _, corps = brut.partition(b"\r\n\r\n")
    return int(tete.split()[1]), corps


def test_elle_donne_l_application_neutre_et_rien_d_autre(page):
    async def essai():
        a = await envoi.ouvrir()
        try:
            assert (await _lire(a))[1] == b"<h1>Hermes OS</h1>"
            assert await _lire(a, "hermes-os.apk") == (200, b"application" * 1000)
            assert {k: envoi.etat()[k] for k in ("pages", "envois", "recus")} == {"pages": 1, "envois": 1, "recus": 1}
            for refus in ("jarvis.apk", "../jarvis.apk", "/", "/hermes-os.apk", "/mobile/", "/api/v1/mobile/devices", "%2e%2e/jarvis.apk"):
                assert (await _lire(a, refus))[0] == 404, refus
            assert (await _lire(a, methode="POST"))[0] == 405
        finally:
            await envoi.fermer()

    asyncio.run(essai())


def test_elle_se_ferme_seule_et_change_d_adresse_a_chaque_fois(page, monkeypatch):
    monkeypatch.setattr(envoi, "DUREE_S", 0.05)

    async def essai():
        a = await envoi.ouvrir()
        b = await envoi.ouvrir()
        assert a.rsplit("/", 2)[1] != b.rsplit("/", 2)[1]
        await asyncio.sleep(0.2)
        assert not envoi.etat()["ouvert"]
        with pytest.raises(OSError):
            await _lire(b)

    asyncio.run(essai())


@pytest.mark.parametrize("ip, attendue", [("192.168.1.13", "192.168.1.13"), ("10.0.0.4", "10.0.0.4"), ("90.58.0.1", ""), ("100.64.0.5", ""), ("127.0.0.1", "")])
def test_elle_n_ecoute_que_sur_un_reseau_prive(monkeypatch, ip, attendue):
    """Sur une adresse publique, elle serait ouverte à tout Internet."""
    class Prise:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def connect(self, _): pass
        def getsockname(self): return (ip, 1)

    monkeypatch.setattr(envoi.socket, "socket", Prise)
    assert envoi.adresse_locale() == attendue


def test_sans_fichier_rien_ne_s_ouvre(page):
    (page / "hermes-os.apk").unlink()
    assert asyncio.run(envoi.ouvrir()) is None and not envoi.etat()["disponible"]
