"""L'aperçu d'un livrable (Factory v4, C4/E1).

Incidents empêchés : un aperçu de site qui sert un fichier hors du workspace (`../`, `.hermes`, `.git`) ; un conteneur
d'aperçu oublié qui garde sa mémoire réservée pour toujours (règle : arrêt après 15 min sans usage) ; un socket périmé pris
pour le relais prêt (essai réel du 2026-11-14 : « connexion refusée » à la première requête).
Preuve réelle du même jour : `essai-p5-api` en `--network none`, `/sante` 200 par le socket, `/docs` pointe vers la route.
"""
from __future__ import annotations

import time

import pytest

from backend.factory import apercu


@pytest.fixture(autouse=True)
def _propre():
    apercu._actifs.clear()
    yield
    apercu._actifs.clear()


def test_un_site_statique_se_sert_sans_conteneur_et_jamais_hors_du_workspace(tmp_path):
    (tmp_path / "index.html").write_text("<h1>x</h1>")
    (tmp_path / "css").mkdir()
    (tmp_path / "css" / "a.css").write_text("h1{}")
    (tmp_path / ".hermes").mkdir()
    (tmp_path / ".hermes" / "secret.json").write_text("{}")
    (tmp_path.parent / "voisin.txt").write_text("non")
    res = apercu.demarrer("t1", str(tmp_path))
    assert res["ok"] and res["genre"] == "statique"
    assert apercu.fichier_statique("t1", "").name == "index.html"
    assert apercu.fichier_statique("t1", "css/a.css").name == "a.css"
    assert apercu.fichier_statique("t1", "../voisin.txt") is None
    assert apercu.fichier_statique("t1", ".hermes/secret.json") is None


def test_rien_a_previsualiser_est_dit_sans_rien_lancer(tmp_path):
    (tmp_path / "notes.txt").write_text("x")
    res = apercu.demarrer("t2", str(tmp_path))
    assert res["ok"] is False and "rien à prévisualiser" in res["raison"]
    assert apercu.etat("t2") == {"actif": False}


def test_un_apercu_sans_usage_depuis_15_min_est_arrete(tmp_path, monkeypatch):
    arretes = []
    monkeypatch.setattr(apercu, "arreter_conteneur", arretes.append)
    apercu._actifs["vieux"] = apercu.Apercu("vieux", "api", str(tmp_path), "hos-apercu-vieux", "/x.sock",
                                            dernier_usage=time.monotonic() - apercu.INACTIVITE_S - 1)
    apercu._actifs["frais"] = apercu.Apercu("frais", "api", str(tmp_path), "hos-apercu-frais", "/y.sock")
    assert apercu.nettoyer_inactifs() == ["vieux"]
    assert arretes == ["hos-apercu-vieux"] and "frais" in apercu._actifs


def test_le_relais_porte_le_ménage_du_socket_perime():
    import inspect

    source = inspect.getsource(apercu.demarrer)
    assert source.index("unlink(missing_ok=True)") < source.index('"run", "-d"')


def test_un_backend_redemarre_retire_les_conteneurs_d_apercu_qu_il_ne_connait_plus(tmp_path, monkeypatch):
    import subprocess

    arretes = []
    monkeypatch.setattr(apercu, "arreter_conteneur", arretes.append)
    monkeypatch.setattr(apercu.atelier, "_docker", lambda: "docker")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "hos-apercu-connu\nhos-apercu-perdu\n", ""))
    apercu._actifs["connu"] = apercu.Apercu("connu", "api", str(tmp_path), "hos-apercu-connu", "/s")
    assert apercu.retirer_orphelins() == ["hos-apercu-perdu"] and arretes == ["hos-apercu-perdu"]


def _client(monkeypatch, tmp_path, reponse=None):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.factory import routes

    monkeypatch.setattr(routes, "_lire", lambda tid: {"id": tid, "workspace": str(tmp_path), "projet_id": None})
    if reponse is not None:
        async def _relais(*_a, **_k):
            return reponse
        monkeypatch.setattr(apercu, "relayer", _relais)
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app), routes.router.prefix


def test_une_page_generee_n_a_jamais_les_droits_du_cockpit(tmp_path, monkeypatch):
    """2026-12-23 : l'aperçu s'ouvrait sur l'adresse du Cockpit, scripts actifs. Le proxy ajoutant le jeton, une page écrite
    par un modèle pouvait approuver sa propre demande à Aegis. L'isolement vient du serveur : « Ouvrir à part » n'a pas de cadre."""
    (tmp_path / "index.html").write_text("<!doctype html><html><head><title>x</title></head></html>", encoding="utf-8")
    (tmp_path / "app.js").write_text("1", encoding="utf-8")
    client, base = _client(monkeypatch, tmp_path)
    monkeypatch.setitem(apercu._actifs, "t1", apercu.Apercu(tid="t1", genre="statique", workspace=str(tmp_path)))

    for fichier in ("", "index.html", "app.js"):
        r = client.get(f"{base}/travaux/t1/apercu/site/{fichier}")
        regle = r.headers["content-security-policy"]
        assert r.status_code == 200 and regle.startswith("sandbox") and "allow-same-origin" not in regle, fichier


def test_une_app_ne_peut_pas_lever_son_isolement(tmp_path, monkeypatch):
    import httpx

    client, base = _client(monkeypatch, tmp_path, httpx.Response(
        200, text="<html><body>ok</body></html>", headers={"content-type": "text/html", "content-security-policy": "default-src *"}))

    r = client.get(f"{base}/travaux/t1/apercu/app/")
    assert r.headers["content-security-policy"] == apercu.ISOLEMENT["Content-Security-Policy"]
    # La question préalable du navigateur (une page isolée est étrangère à son app) ne doit pas atteindre l'app.
    q = client.options(f"{base}/travaux/t1/apercu/app/notes", headers={"Access-Control-Request-Method": "POST", "Origin": "null"})
    assert q.status_code == 204 and q.headers["access-control-allow-origin"] == "*"


def test_le_stockage_de_remplacement_passe_avant_les_scripts_de_la_page():
    page = apercu.avec_stockage(b"<!DOCTYPE html>\n<html lang=fr><head><meta charset=utf-8><script>localStorage.x</script></head></html>")
    assert page.startswith(b"<!DOCTYPE html>") and page.index(b"defineProperty") < page.index(b"localStorage.x")
    assert apercu.avec_stockage(b"<!doctype html><p>nu").startswith(b"<!doctype html><script>")
