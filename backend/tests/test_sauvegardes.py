"""Audit C9 (2026-12-23) : des copies de 14 et 19 Go pleines de caches, jamais relues, sur un seul disque. Et du 15 novembre
au 13 décembre, toutes en échec sans que personne ne le voie."""
from __future__ import annotations

import shutil
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import diagnostic
from backend.sauvegardes import __main__ as commande
from backend.sauvegardes import chiffre, copie


@pytest.fixture
def machine(tmp_path, monkeypatch):
    racine, clair, coffre = tmp_path / "etat", tmp_path / "hdd1", tmp_path / "hdd2"
    for d in (racine / "db", racine / "config", racine / "logs", racine / "cache", clair, coffre):
        d.mkdir(parents=True)
    monkeypatch.setattr(copie.etat, "racine", lambda: racine)
    monkeypatch.setattr(copie, "autres_disques", lambda _r: [{"point": str(d), "libre": 1, "total": 1} for d in (clair, coffre)])
    monkeypatch.setattr(chiffre, "fichier_de_cle", lambda: tmp_path / "config" / "cle.txt")
    with closing(sqlite3.connect(racine / "db" / "hermes.db")) as c, c:
        c.execute("CREATE TABLE souvenirs (t TEXT)")
        c.executemany("INSERT INTO souvenirs VALUES (?)", [(str(i),) for i in range(500)])
    (racine / "config" / "roles.json").write_text("{}")
    for ecarte in ("cache/x.bin", "checkpoints/ab12/contenu/essai.db", "voix/moteurs/poids.bin", "tau2-venv/lib.py",
                   "jarvis/navigateur-pc/Cookies"):
        f = racine / ecarte
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * 1000)
    (racine / "voix" / "preferences.json").write_text("{}")
    return SimpleNamespace(racine=racine, clair=clair, coffre=coffre, tmp=tmp_path)


@pytest.fixture(params=["gpg", "cryptography"])
def outil(request, monkeypatch):
    if request.param == "gpg" and not shutil.which("gpg"):
        pytest.skip("gpg absent")
    if request.param == "cryptography":
        monkeypatch.setattr(chiffre.shutil, "which", lambda n: None)
    return request.param


# ── Ce qui part ────────────────────────────────────────────────────────

def test_ni_essais_ni_caches_ni_profil_de_navigateur(machine):
    assert set(copie._fichiers(machine.racine)) == {"db/hermes.db", "config/roles.json", "voix/preferences.json"}
    e = copie.estimer(machine.racine)
    assert e["bases"] == 1 and {x["chemin"] for x in e["ecartes"]} >= {"checkpoints", "voix/moteurs", "tau2-venv"}


def test_un_dossier_nouveau_est_sauve_sans_etre_declare(machine):
    """L'inverse a déjà coûté : `checkpoints` puis `workflows` manquaient à une liste écrite à la main."""
    (machine.racine / "nouveau").mkdir()
    (machine.racine / "nouveau" / "a.json").write_text("{}")
    assert "nouveau/a.json" in set(copie._fichiers(machine.racine))


# ── Copier, puis restaurer pour de vrai ────────────────────────────────

def test_les_deux_copies_se_restaurent_et_la_chiffree_ne_se_lit_pas(machine, outil):
    notes = machine.tmp / "Notes"
    notes.mkdir()
    (notes / "accueil.md").write_text("bonjour")
    copie.regler(str(machine.clair), str(machine.coffre), [str(notes)])
    r = copie.sauvegarder()
    assert not r.get("echec_copie") and not r.get("echec_chiffree")
    assert (r["copie"]["bases"], r["copie"]["lignes"]) == (1, 500)
    chiffree = Path(r["chiffree"]["fichier"])
    assert chiffree.suffix == {"gpg": ".gpg", "cryptography": ".hos"}[outil]
    assert b"souvenirs" not in chiffree.read_bytes() and b"accueil.md" not in chiffree.read_bytes()
    essai = copie.tester_la_restauration()
    assert essai["fait"] and essai["fichier"] == str(chiffree) and (essai["bases"], essai["lignes"]) == (1, 500)
    # La base, les deux fichiers de config, les préférences de voix, la note.
    assert essai["fichiers"] == r["copie"]["fichiers"] == 5
    assert not [p for p in (machine.racine / "cache").iterdir() if p.is_dir()]  # rien ne reste du dossier temporaire
    assert not copie.essai_du()


def test_la_copie_chiffree_seule_suffit(machine):
    copie.regler("", str(machine.coffre), [])
    copie.sauvegarder()
    assert not list(machine.clair.iterdir()) and copie.tester_la_restauration()["fait"]


def test_une_copie_abimee_ou_une_mauvaise_cle_est_un_echec_dit(machine, outil):
    copie.regler("", str(machine.coffre), [])
    f = Path(copie.sauvegarder()["chiffree"]["fichier"])
    entier = f.read_bytes()
    f.write_bytes(entier[:-40])
    assert not copie.tester_la_restauration()["fait"]
    f.write_bytes(entier)
    assert copie.tester_la_restauration()["fait"]
    chiffre.fichier_de_cle().write_text("AUTRE\n")
    essai = copie.tester_la_restauration()
    assert not essai["fait"] and essai["detail"]


def test_une_base_qui_a_perdu_des_lignes_fait_echouer_l_essai(machine, monkeypatch):
    copie.regler(str(machine.clair), "", [])
    vrai = copie._copier_base
    monkeypatch.setattr(copie, "_copier_base", lambda s, c: vrai(s, c) + 1)
    copie.sauvegarder()
    essai = copie.tester_la_restauration()
    assert not essai["fait"] and "500 lignes au lieu de 501" in essai["detail"]


def test_un_fichier_nomme_base_qui_n_en_est_pas_une_n_arrete_pas_la_copie(machine):
    """Un fichier vide nommé « *.db » a fait échouer toutes les copies pendant un mois."""
    (machine.racine / "db" / "*.db").write_bytes(b"")
    (machine.racine / "db" / "fausse.db").write_bytes(b"pas une base" * 100)
    copie.regler(str(machine.clair), "", [])
    r = copie.sauvegarder()
    assert r["copie"]["ratees"] == ["db/fausse.db"] and copie.tester_la_restauration()["fait"]


def _illisible(monkeypatch, nom):
    vrai = open

    def ouvrir(chemin, *a, **k):
        if str(chemin).endswith(nom):
            raise OSError(22, "Invalid argument")
        return vrai(chemin, *a, **k)

    monkeypatch.setattr(copie, "open", ouvrir, raising=False)


def test_un_lien_de_linux_vu_de_windows_n_arrete_pas_la_copie(machine, monkeypatch):
    """Relevé sous Windows le 2026-12-29 : un seul `venv/bin/python` posé par Docker, et plus aucune sauvegarde ne se faisait."""
    lien = machine.racine / "projets" / "a" / "venv" / "bin" / "python"
    lien.parent.mkdir(parents=True)
    lien.write_text("x")
    _illisible(monkeypatch, "bin/python")
    copie.regler(str(machine.clair), "", [])
    r = copie.sauvegarder()
    assert r["echec_copie"] is None and r["copie"]["ratees"] == ["hermes-os/projets/a/venv/bin/python"]
    assert copie.tester_la_restauration()["fait"]


def test_un_disque_de_sauvegarde_plein_arrete_toujours_la_copie(machine, monkeypatch):
    def plein(*_a, **_k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(copie.tarfile.TarFile, "addfile", plein)
    copie.regler(str(machine.clair), "", [])
    assert "No space left" in copie.sauvegarder()["echec_copie"]["raison"]


# ── Où et quand ────────────────────────────────────────────────────────

def test_un_disque_debranche_ne_fait_jamais_ecrire_sur_le_disque_systeme(machine, monkeypatch):
    copie.regler(str(machine.clair), str(machine.coffre), [])
    monkeypatch.setattr(copie, "autres_disques", lambda _r: [{"point": str(machine.coffre), "libre": 1, "total": 1}])
    r = copie.sauvegarder()
    assert "pas branché" in r["echec_copie"]["raison"] and not list(machine.clair.iterdir())
    assert r["chiffree"]["bases"] == 1  # l'échec de l'une n'empêche pas l'autre


def test_un_dossier_ordinaire_n_est_pas_un_disque(machine):
    with pytest.raises(copie.SauvegardeImpossible, match="autre disque"):
        copie.regler(str(machine.tmp), "", [])


def test_la_rotation_ne_touche_que_ses_propres_fichiers(machine):
    copie.regler(str(machine.clair), "", [])
    d = machine.clair / "Sauvegardes" / "hermes-os"
    d.mkdir(parents=True)
    for nom in ("hermes-os-2020-01-01.tar.zst", "hermes-os-2020-01-08.tar.zst", "photos.tar.zst"):
        (d / nom).write_bytes(b"x")
    copie.sauvegarder()
    noms = {p.name for p in d.iterdir()}
    # Une seule copie gardée, la nouvelle (demandé le 2026-12-23) ; le fichier de l'opérateur reste.
    assert len(noms) == 2 and "photos.tar.zst" in noms and not any("2020" in n for n in noms)


def test_la_cle_est_privee_et_ne_change_jamais(machine):
    f = chiffre.creer_la_cle()
    avant = f.read_text()
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and len(avant.replace("-", "").strip()) == 50
    assert chiffre.creer_la_cle().read_text() == avant


# ── Le dire ────────────────────────────────────────────────────────────

def test_la_garde_signale_une_copie_ratee_vieille_ou_jamais_restauree():
    statut = lambda r: [c.statut for c in diagnostic._sauvegardes(r)]  # noqa: E731
    recente, ok = {"le": time.time() - 86400}, {"fait": True, "lignes": 5}
    assert statut({}) == [diagnostic.ALERTE]
    assert statut({"copie": recente, "essai": ok}) == [diagnostic.OK, diagnostic.OK]
    assert statut({"copie": {"le": time.time() - 20 * 86400}, "essai": ok})[0] == diagnostic.ALERTE
    assert statut({"copie": recente, "echec_copie": {"raison": "disque plein"}, "essai": ok})[0] == diagnostic.ECHEC
    assert statut({"copie": recente, "essai": {"fait": False, "detail": "abîmée"}})[1] == diagnostic.ECHEC


def test_la_commande_rend_un_echec_au_minuteur(machine, capsys):
    """Un code 0 sur un échec laisserait l'unité systemd verte."""
    assert commande.main([]) == 1 and "Aucun disque" in capsys.readouterr().err
    copie.regler(str(machine.clair), "", [])
    assert commande.main([]) == 0 and copie.resultats()["essai"]["fait"]


def test_la_route_ne_rend_jamais_la_cle(machine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.sauvegardes import routes

    monkeypatch.setattr(routes, "autres_disques", copie.autres_disques)
    monkeypatch.setattr(routes, "_estimation", None)
    ordres = []
    monkeypatch.setattr(routes, "_systemctl", lambda *a: ordres.append(a) or "enabled")
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    assert client.put("/sauvegardes/reglages", json={"disque": "/etc"}).status_code == 422
    d = client.put("/sauvegardes/reglages", json={"disque_chiffre": str(machine.coffre)})
    assert d.json()["cle"].endswith("cle.txt") and chiffre.fichier_de_cle().read_text().strip() not in d.text
    assert ("enable", "--now", "hermes-os-sauvegarde.timer") in ordres
    client.put("/sauvegardes/reglages", json={})
    assert ("disable", "--now", "hermes-os-sauvegarde.timer") in ordres
