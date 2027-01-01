"""Tout dans un fichier, repris sur un autre PC (proposition 55, 2026-12-26).

Incidents empêchés : un secret emporté avec les réglages ; une reprise qui efface ce qui était là ; une reprise coupée au
milieu qui laisse deux moitiés ; le journal (`-wal`) de l'ancienne base rejoué sur la neuve.
"""
from __future__ import annotations

import io
import os
import sqlite3
import tarfile

import pytest

from backend.core import etat
from backend.sauvegardes import chiffre, valise

PHRASE = "trois mots simples"


def _pc(monkeypatch, dossier):
    monkeypatch.setenv("HERMES_DATA_DIR", str(dossier / "etat"))
    monkeypatch.setenv("HERMES_HOME", str(dossier / "agent"))
    monkeypatch.setenv("XDG_DOWNLOAD_DIR", str(dossier / "telechargements"))
    (dossier / "telechargements").mkdir(parents=True, exist_ok=True)
    (dossier / "agent").mkdir(exist_ok=True)
    etat.racine.cache_clear()
    return etat.racine()


def _base(chemin, n):
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(chemin) as c:
        c.execute("CREATE TABLE IF NOT EXISTS conversation_session (id TEXT)")
        c.executemany("INSERT INTO conversation_session VALUES (?)", [(str(i),) for i in range(n)])


@pytest.fixture
def valise_faite(tmp_path, monkeypatch):
    r = _pc(monkeypatch, tmp_path / "ancien")
    _base(r / "db" / "hermes.db", 7)
    for nom, texte in {"config/reflexion_par_modele.json": "{}", "config/cles_api.json": "SECRET", "config/installation.json": "x",
                       "mobile/appareils.json": "SECRET", "skills/article/tokenizer.md": "un skill", "jarvis/carnet.json": "[]"}.items():
        (r / nom).parent.mkdir(parents=True, exist_ok=True)
        (r / nom).write_text(texte)
    for nom, texte in {"SOUL.md": "ame", ".env": "SECRET", "auth.json": "SECRET", "memories/MEMORY.md": "souvenir"}.items():
        p = tmp_path / "ancien" / "agent" / nom
        p.parent.mkdir(exist_ok=True)
        p.write_text(texte)
    fichier = valise.faire(PHRASE)["fichier"]
    neuf = _pc(monkeypatch, tmp_path / "neuf")
    yield fichier, neuf, tmp_path / "neuf" / "agent"
    etat.racine.cache_clear()


def test_aucun_secret_ni_reglage_de_la_machine_ne_part(tmp_path, monkeypatch, valise_faite):
    _pc(monkeypatch, tmp_path / "ancien")
    noms = {n for _, n in valise.contenu()}
    assert noms == {"hermes-os/db/hermes.db", "hermes-os/config/reflexion_par_modele.json", "hermes-os/skills/article/tokenizer.md",
                    "hermes-os/jarvis/carnet.json", "agent/SOUL.md", "agent/memories/MEMORY.md"}
    assert b"SECRET" not in open(valise_faite[0], "rb").read()


def test_la_reprise_attend_le_demarrage_et_n_efface_rien(valise_faite):
    fichier, neuf, agent = valise_faite
    _base(neuf / "db" / "hermes.db", 2)
    (neuf / "db" / "hermes.db-wal").write_text("ancien journal")
    r = valise.preparer(fichier, PHRASE)
    assert (r["conversations"], r["ici"]) == (7, 2)
    assert valise._conversations(neuf / "db" / "hermes.db") == 2, "rien ne change avant le redémarrage"
    fini = valise.appliquer()
    assert fini and fini["fait"]
    assert valise._conversations(neuf / "db" / "hermes.db") == 7
    assert not (neuf / "db" / "hermes.db-wal").exists()
    assert (agent / "SOUL.md").read_text() == "ame"
    ecart = next((neuf / "quarantaine").iterdir())
    assert (ecart / "db" / "hermes.db-wal").read_text() == "ancien journal"
    assert valise.appliquer() is None


def test_une_reprise_coupee_remet_tout_comme_avant(valise_faite, monkeypatch):
    fichier, neuf, _ = valise_faite
    _base(neuf / "db" / "hermes.db", 2)
    valise.preparer(fichier, PHRASE)
    vrai, n = valise.shutil.move, {"n": 0}

    def casse(a, b):
        n["n"] += 1
        if n["n"] == 5:
            raise OSError("disque plein")
        return vrai(a, b)

    monkeypatch.setattr(valise.shutil, "move", casse)
    r = valise.appliquer()
    assert r and not r["fait"] and "disque plein" in r["detail"]
    assert valise._conversations(neuf / "db" / "hermes.db") == 2


def test_une_mauvaise_phrase_ou_un_fichier_abime_ne_laisse_rien(valise_faite):
    fichier, neuf, _ = valise_faite
    with pytest.raises(valise.ValiseImpossible, match="phrase de passe"):
        valise.preparer(fichier, "une autre phrase")
    octets = bytearray(open(fichier, "rb").read())
    octets[len(octets) // 2] ^= 1
    open(fichier, "wb").write(octets)
    with pytest.raises(valise.ValiseImpossible):
        valise.preparer(fichier, PHRASE)
    assert valise.en_attente() is None and not (neuf / "demenagement" / "entrant").exists()


def test_une_valise_forgee_ne_sort_pas_de_ses_dossiers(valise_faite, tmp_path):
    f = tmp_path / "forgee.hermes"
    sel = os.urandom(16)
    with open(f, "wb") as s:
        s.write(valise._ENTETE + sel)
        c = chiffre._Ecrivain(s, valise._secret(PHRASE, sel))
        with tarfile.open(fileobj=c, mode="w|gz") as t:
            for nom, corps in (("manifeste.json", b'{"version": 1}'), ("agent/../../dehors", b"x"), ("agent/.env", b"x"), ("hermes-os/mobile/a", b"x")):
                i = tarfile.TarInfo(nom)
                i.size = len(corps)
                t.addfile(i, io.BytesIO(corps))
        c.finir()
    with pytest.raises(valise.ValiseImpossible, match="vide"):
        valise.preparer(str(f), PHRASE)


def test_une_phrase_trop_courte_se_refuse(valise_faite):
    with pytest.raises(valise.ValiseImpossible, match="au moins"):
        valise.lancer("faire", phrase="court")
