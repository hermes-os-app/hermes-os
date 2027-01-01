"""Le bruitage au Studio (2026-12-13, montage-video §5) : banque, puis Openverse CC0, puis earshot, classés à l'écoute.

Avant, chaque son passait par des scripts hors du Studio, et un son choisi sur son nom de fichier pouvait être autre
chose (« rain window » ramenait des essuie-glaces).
"""
from __future__ import annotations

import json

import httpx
import pytest

from backend.studio import bruitage


@pytest.fixture
def racine(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_STUDIO_GENERATIONS", str(tmp_path))
    (tmp_path / "Bibliotheque" / "sons" / "impact").mkdir(parents=True)
    (tmp_path / "Bibliotheque" / "sons" / "impact" / "porte.wav").write_bytes(b"x")
    return tmp_path


def _faux_classement(monkeypatch, verdicts):
    def classer(description, chemins, top=8):
        return [{"path": c, "z": 3.0 if verdicts.get(c.rsplit("/", 1)[-1].split("_")[0]) == "strong" else 1.0,
                 "verdict": verdicts.get(c.rsplit("/", 1)[-1].split("_")[0], "no match")} for c in chemins]
    monkeypatch.setattr(bruitage, "classer", classer)
    # Le chemin essayé ici est celui d'une machine qui a earshot ; sans lui, `trouver` en prend un autre (`_sans_oreille`).
    monkeypatch.setattr(bruitage, "_earshot", lambda: "earshot")


def test_un_son_juste_dans_la_banque_suffit(racine, monkeypatch):
    _faux_classement(monkeypatch, {"porte.wav": "strong"})
    monkeypatch.setattr(bruitage, "openverse", lambda *a, **k: pytest.fail("Openverse appelé alors que la banque suffit"))
    r = bruitage.trouver("a door slams")
    assert r["candidats"][0]["source"] == "banque" and r["etapes"] == ["banque : 1 classé(s)"]


def test_openverse_ne_garde_que_cc0_et_domaine_public_avec_credit(racine, monkeypatch):
    def repondre(requete: httpx.Request):
        if requete.url.host == "api.openverse.org":
            assert requete.url.params["license"] == "cc0,pdm"
            return httpx.Response(200, json={"results": [
                {"id": "aaaaaaaa1", "title": "Door slam", "license": "cc0", "duration": 1200, "filetype": "mp3",
                 "url": "https://cdn.example/a.mp3", "creator": "x", "foreign_landing_url": "https://s/a"},
                {"id": "bbbbbbbb2", "title": "Door NC", "license": "by-nc", "duration": 1200, "filetype": "mp3",
                 "url": "https://cdn.example/b.mp3"},
                {"id": "cccccccc3", "title": "Long rain", "license": "cc0", "duration": 600000, "filetype": "mp3",
                 "url": "https://cdn.example/c.mp3"}]})
        return httpx.Response(200, content=b"ID3")
    monkeypatch.setattr(bruitage, "_transport", lambda: httpx.MockTransport(repondre))
    monkeypatch.setattr(bruitage.time, "sleep", lambda s: None)
    ranges = bruitage.openverse("door slam", "impact")
    assert [p.rsplit("/", 1)[1] for p in ranges] == ["door_slam_aaaaaaaa.mp3"]
    credit = json.loads((racine / "Bibliotheque/sons/openverse/credits.jsonl").read_text().splitlines()[0])
    assert credit["licence"] == "cc0" and credit["source"] == "https://s/a"


def test_une_requete_qui_porte_un_secret_ne_part_pas(racine):
    with pytest.raises(bruitage.BruitageImpossible, match="pare-feu"):
        bruitage.openverse("door sk-ant-api03-" + "A" * 40, "impact")


def test_rien_de_juste_nulle_part_earshot_fabrique(racine, monkeypatch):
    _faux_classement(monkeypatch, {"fait.wav": "strong"})
    monkeypatch.setattr(bruitage, "openverse", lambda *a, **k: [])
    monkeypatch.setattr(bruitage, "fabriquer", lambda d: str(racine / "Bibliotheque/sons/fabriques/fait.wav"))
    r = bruitage.trouver("a laser zap")
    assert r["candidats"][0]["source"] == "earshot" and r["etapes"][-1] == "fabriqué par earshot"


def test_l_operateur_peut_demander_openverse_meme_si_la_banque_semble_juste(racine, monkeypatch):
    """2026-12-13 : earshot a classé des grillons « strong » pour « a hawk screech »."""
    _faux_classement(monkeypatch, {"porte.wav": "strong"})
    appels = []
    monkeypatch.setattr(bruitage, "openverse", lambda *a, **k: appels.append(a) or [])
    bruitage.trouver("a hawk screech", toujours_en_ligne=True)
    assert appels
