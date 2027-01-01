"""L'essai de nuit juge le résultat, jamais « success » (2026-12-26) : l'Atelier est resté bloqué un mois sans un test rouge."""
import asyncio
import json

import httpx
import pytest

from backend import diagnostic, essai_de_nuit as nuit


@pytest.fixture(autouse=True)
def isole(tmp_path, monkeypatch):
    monkeypatch.setattr(nuit, "_fichier", lambda: tmp_path / "r.json")
    monkeypatch.setattr(nuit, "_dossier", lambda: tmp_path / "essais-factory" / "nuit")
    vrai = asyncio.sleep
    monkeypatch.setattr(nuit.asyncio, "sleep", lambda _s: vrai(0))
    monkeypatch.setattr(nuit, "_heure", lambda: 1.0)
    monkeypatch.setattr(nuit, "_studio_allume", lambda: True)
    return tmp_path


def _brancher(monkeypatch, tmp_path, *, reponse="391", statut="COMPLETED", ecrit=True, studio=True, principal="pret"):
    appels = []
    ouvert = {"travail": False}  # comme la vraie route : un travail bloqué ne s'efface pas, et son projet n'en prend pas d'autre

    def servir(r: httpx.Request) -> httpx.Response:
        p = r.url.path
        appels.append((r.method, p))
        if p.endswith("/conversation/start"):
            assert json.loads(r.content)["ephemere"] is True
            return httpx.Response(200, json={"session_id": "conv_eph_1"})
        if p.endswith("/stream"):
            assert json.loads(r.content)["discret"] is True, "« Réponse prête : après 2 min » sur un PC neuf où personne n'avait rien demandé (2027-01-01)"
            return httpx.Response(200, text=json.dumps({"kind": "content", "text": reponse}) + "\n")
        if p.endswith("/installation"):
            return httpx.Response(200, json={"elements": [{"id": "base", "etat": "pret"}, {"id": "principal", "etat": principal}]})
        if p.endswith("/projects"):
            return httpx.Response(200, json={"id": "p1"})
        if p.endswith("/factory/travaux"):
            if ouvert["travail"]:
                return httpx.Response(409, json={"detail": "le travail t1 est encore ouvert sur ce projet"})
            ouvert["travail"] = statut == "BLOCKED"
            if ecrit:
                (tmp_path / "essais-factory" / "nuit" / "somme.py").write_text("def somme(a, b):\n    return a + b\n")
            return httpx.Response(200, json={"id": "t1"})
        if p.endswith("/factory/travaux/t1/annuler"):
            ouvert["travail"] = False
        if p.endswith("/factory/travaux/t1"):
            if r.method == "DELETE" and ouvert["travail"]:
                return httpx.Response(409, json={"detail": "travail BLOCKED"})
            return httpx.Response(200, json={"statut": statut, "raison_blocage": "verdict_invalide"})
        if p.endswith("/studio/night"):
            f = tmp_path / "essai-de-nuit_1.png"
            f.write_bytes(b"x" * 20_000)
            if r.method == "POST":
                return httpx.Response(200, json={"success": studio, "error": "ComfyUI éteint"})
            return httpx.Response(200, json={"en_cours": False, "rapport": {"plans": [{"fichiers": [str(f)]}]}})
        return httpx.Response(200, json={})

    monkeypatch.setattr(nuit, "_client", lambda: httpx.AsyncClient(base_url="http://h/api/v1", transport=httpx.MockTransport(servir)))
    return appels


def test_en_plein_jour_le_travail_a_le_temps_de_finir(monkeypatch, isole, tmp_path):
    """2026-12-26 : cliqué à 17 h, l'essai annulait le travail au bout de 20 s, « pas fini avant 4 h 15 »."""
    monkeypatch.setattr(nuit, "_heure", lambda: 17.4)
    appels = _brancher(monkeypatch, tmp_path)
    statuts = iter(["BUILDING", "BUILDING", "COMPLETED"])
    base = nuit._client()

    class Client:
        async def __aenter__(self): return self
        async def __aexit__(self, *_): return None
        def __getattr__(self, nom): return getattr(base, nom)
        async def get(self, chemin):
            r = await base.get(chemin)
            return httpx.Response(200, json={"statut": next(statuts)}) if chemin.endswith("/t1") else r

    monkeypatch.setattr(nuit, "_client", Client)
    assert _etats(asyncio.run(nuit.passer((nuit.atelier,), borne=False))) == {"atelier": "ok"}
    assert ("POST", "/api/v1/factory/travaux/t1/annuler") not in appels


def test_comfyui_arrete_se_demarre_au_clic_et_reste_arrete_la_nuit(monkeypatch, isole, tmp_path):
    appels = _brancher(monkeypatch, tmp_path)
    monkeypatch.setattr(nuit, "_studio_allume", lambda: False)
    monkeypatch.setattr(nuit, "_libre", lambda: True)
    assert _etats(asyncio.run(nuit.passer((nuit.image,)))) == {"image": "passe"}
    assert not [a for a in appels if "comfyui" in a[1]]
    asyncio.run(nuit.passer((nuit.image,), borne=False))
    assert ("POST", "/api/v1/studio/comfyui/restart") in appels


def _etats(r):
    return {n: e["etat"] for n, e in r["essais"].items()}


def test_les_trois_reussissent_et_la_conversation_s_efface(monkeypatch, isole):
    appels = _brancher(monkeypatch, isole)
    assert _etats(asyncio.run(nuit.passer(borne=False))) == {"question": "ok", "atelier": "ok", "image": "ok"}
    assert ("DELETE", "/api/v1/conversation/conv_eph_1") in appels
    assert diagnostic._essai_de_nuit()[0].statut == diagnostic.OK


def test_fini_sans_fichier_est_un_echec(monkeypatch, isole):
    _brancher(monkeypatch, isole, ecrit=False, reponse="400")
    r = asyncio.run(nuit.passer(borne=False))
    assert _etats(r) == {"question": "echec", "atelier": "echec", "image": "ok"}
    c = diagnostic._essai_de_nuit()[0]
    assert c.statut == diagnostic.ECHEC and "somme.py n'existe pas" in c.raison


def test_un_travail_bloque_dit_pourquoi_et_se_range_la_nuit_suivante(monkeypatch, isole):
    appels = _brancher(monkeypatch, isole, statut="BLOCKED")
    assert "verdict_invalide" in asyncio.run(nuit.passer(borne=False))["essais"]["atelier"]["dit"]
    # Le 2026-12-30, le travail bloqué la veille tenait encore le projet : l'essai suivant était refusé avant de commencer.
    assert "verdict_invalide" in asyncio.run(nuit.passer(borne=False))["essais"]["atelier"]["dit"]
    assert ("DELETE", "/api/v1/factory/travaux/t1") in appels


def test_studio_eteint_n_est_ni_un_succes_ni_une_panne(monkeypatch, isole):
    _brancher(monkeypatch, isole, studio=False)
    assert _etats(asyncio.run(nuit.passer(borne=False)))["image"] == "passe"


def test_carte_prise_rien_ne_part(monkeypatch, isole):
    appels = _brancher(monkeypatch, isole)
    monkeypatch.setattr(nuit, "_libre", lambda: False)
    assert set(_etats(asyncio.run(nuit.passer())).values()) == {"passe"}
    assert appels == [] and diagnostic._essai_de_nuit()[0].statut == diagnostic.ALERTE


def test_il_n_efface_pas_une_image_qui_n_est_pas_la_sienne(monkeypatch, isole):
    _brancher(monkeypatch, isole)
    mienne = isole / "Orphee_1.png"
    mienne.write_bytes(b"x")
    nuit._garder({"le": 0, "essais": {"image": {"fichier": str(mienne)}}})
    asyncio.run(nuit.passer(borne=False))
    assert mienne.exists()


def test_un_pc_leger_ne_passe_pas_sa_nuit_sur_un_travail_impossible(monkeypatch, tmp_path):
    """Windows neuf sans carte graphique, 2027-01-01 : l'essai y lançait un travail de l'Atelier sur LFM3, 16 384 jetons pour 65 536 voulus."""
    appels = _brancher(monkeypatch, tmp_path, principal="impossible")
    assert _etats(asyncio.run(nuit.passer(borne=False))) == {"question": "ok", "atelier": "passe", "image": "ok"}
    assert not [a for a in appels if "/factory/" in a[1]]
