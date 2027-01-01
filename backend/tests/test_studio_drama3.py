"""Le moteur Drama 3 du Studio (2026-12-17) : il prend toute la carte, il doit donc se refuser proprement."""
from __future__ import annotations

import json
import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend.studio import drama3
from backend.studio.arbitrage import Occupation


@pytest.fixture
def poste(tmp_path, monkeypatch):
    v = tmp_path / "drama" / "myrine"
    v.mkdir(parents=True)
    (v / "reference.wav").write_bytes(b"RIFF")
    (v / "reference.txt").write_text("J'avais neuf ans.\n", encoding="utf-8")
    (v / "voix.json").write_text('{"nom": "Myrine", "langue": "fr"}', encoding="utf-8")
    (tmp_path / "drama" / "incomplete").mkdir()
    for nom in ("cli", "poids.gguf"):
        (tmp_path / nom).write_bytes(b"x")
    monkeypatch.setenv("HERMES_STUDIO_VOIX_DRAMA", str(tmp_path / "drama"))
    monkeypatch.setattr(drama3, "BINAIRE", tmp_path / "cli")
    monkeypatch.setattr(drama3, "POIDS", tmp_path / "poids.gguf")
    return tmp_path


def carte(**champs):
    @contextmanager
    def reserver():
        yield Occupation(**champs)
    return reserver


def ligne(dossier, graine=1):
    return {"texte": "[moved] Il est revenu.", "graine": graine, "jetons": 150, "sortie": str(dossier / f"g{graine}.wav")}


def test_seules_les_voix_completes_sont_proposees(poste):
    assert drama3.voix_connues() == [{"id": "drama/myrine", "nom": "Myrine", "langue": "fr"}]


@pytest.mark.parametrize("etat", [{"obtenu": False, "detail": "la carte est déjà réservée"},
                                  {"obtenu": True, "liberation_douteuse": True, "detail": "3,00 Gio libres"}])
def test_rien_n_est_lance_sans_la_place(poste, monkeypatch, etat):
    """`carte_reservee` rend la main même quand la mémoire manque : lancé là, le modèle déborderait sans erreur."""
    monkeypatch.setattr(drama3, "executer_groupe", lambda *a, **k: pytest.fail("lancé sans carte"))
    with pytest.raises(drama3.Drama3Refuse, match=etat["detail"]):
        drama3.generer([ligne(poste)], voix="drama/myrine", reserver=carte(**etat))


def test_une_prise_absente_du_disque_n_est_pas_annoncee(poste, monkeypatch):
    vues = {}

    def faux(cmd, **k):
        sortie = Path(cmd[cmd.index("--out-dir") + 1])
        vues["demandes"] = json.loads(Path(cmd[cmd.index("--request-sequence") + 1]).read_text())["requests"]
        (sortie / f"{vues['demandes'][0]['id']}.wav").write_bytes(b"R" * 100)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(drama3, "executer_groupe", faux)
    r = drama3.generer([ligne(poste, 1), ligne(poste, 2)], voix="drama/myrine", reserver=carte(obtenu=True))
    assert r["prises"] == [{"sortie": str(poste / "g1.wav")}] and (poste / "g1.wav").is_file()
    d = vues["demandes"][1]
    assert (d["seed"], d["max_tokens"], d["reference_text"]) == (2, 150, "J'avais neuf ans.")


def test_un_moteur_muet_dit_pourquoi(poste, monkeypatch):
    monkeypatch.setattr(drama3, "executer_groupe", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "out of memory"))
    with pytest.raises(drama3.Drama3Refuse, match="out of memory"):
        drama3.generer([ligne(poste)], voix="drama/myrine", reserver=carte(obtenu=True))


def test_un_moteur_absent_est_nomme(poste, monkeypatch):
    monkeypatch.setattr(drama3, "POIDS", poste / "absent.gguf")
    with pytest.raises(drama3.Drama3Refuse, match="absent.gguf"):
        drama3.generer([ligne(poste)], voix="drama/myrine", reserver=carte(obtenu=True))
