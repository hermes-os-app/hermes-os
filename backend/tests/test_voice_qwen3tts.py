"""Worker Qwen3-TTS : protocole, bail libéré, faux succès refusé.

Ces tests utilisent un faux worker : ils prouvent le pilotage, **pas** que
Qwen3-TTS fonctionne sur cette machine.
"""
from __future__ import annotations

import sys
import textwrap

import pytest

from backend.runtime.execution_lease import BailRefuse
from backend.voice import qwen3tts as q


class Ordo:
    def __init__(self, refuse=False):
        self.refuse, self.accordes, self.liberes = refuse, [], []

    def accorder(self, **kw):
        if self.refuse:
            raise BailRefuse("carte tenue par une mission")
        self.accordes.append(kw)
        return object()

    def liberer(self, bail):
        self.liberes.append(bail)


@pytest.fixture
def pret(tmp_path, monkeypatch):
    poids = tmp_path / "poids" / "base"
    poids.mkdir(parents=True)
    monkeypatch.setattr(q, "dossier_poids", lambda jeu: poids)
    return tmp_path


def faux_worker(tmp_path, corps: str):
    s = tmp_path / "w.py"
    s.write_text(textwrap.dedent(corps))
    return s


def lancer(pret, monkeypatch, corps, ordo=None):
    monkeypatch.setattr(q, "SCRIPT", faux_worker(pret, corps))
    return q.generer("conception", jeu="base", texte="Bonjour", sortie=pret / "o.wav",
                     interpreteur=__import__("pathlib").Path(sys.executable),
                     ordonnanceur=ordo or Ordo(), description="voix grave")


def test_succes_libere_le_bail(pret, monkeypatch):
    ordo = Ordo()
    r = lancer(pret, monkeypatch, """
        import json, sys
        req = json.loads(sys.stdin.read())
        open(req["sortie"], "wb").write(b"RIFFxxxx")
        print(json.dumps({"ok": True, "sortie": req["sortie"]}))""", ordo)
    assert r["ok"] and len(ordo.accordes) == 1 and len(ordo.liberes) == 1
    assert ordo.accordes[0]["source"] == "voix"


def test_un_ok_sans_fichier_est_un_faux_succes(pret, monkeypatch):
    ordo = Ordo()
    with pytest.raises(q.GenerationEchouee, match="aucun audio"):
        lancer(pret, monkeypatch, 'import json; print(json.dumps({"ok": True}))', ordo)
    assert len(ordo.liberes) == 1


def test_une_erreur_du_worker_remonte_et_libere_le_bail(pret, monkeypatch):
    ordo = Ordo()
    with pytest.raises(q.GenerationEchouee, match="boom"):
        lancer(pret, monkeypatch, 'import json; print(json.dumps({"ok": False, "erreur": "boom"}))', ordo)
    assert len(ordo.liberes) == 1


def test_un_worker_muet_est_signale(pret, monkeypatch):
    with pytest.raises(q.GenerationEchouee, match="rien répondu"):
        lancer(pret, monkeypatch, "import sys; sys.exit(3)")


def test_un_bail_refuse_ne_lance_rien(pret, monkeypatch):
    """Pas de création « quand même » : la carte porte peut-être une mission."""
    with pytest.raises(q.GenerationRefusee, match="GPU non disponible"):
        lancer(pret, monkeypatch, "raise SystemExit(0)", Ordo(refuse=True))


def test_moteur_absent_est_refuse_sans_bail(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_DATA_DIR", str(tmp_path))
    ordo = Ordo()
    with pytest.raises(q.GenerationRefusee, match="pas prêt"):
        q.generer("conception", jeu="base", texte="x", sortie=tmp_path / "o.wav", ordonnanceur=ordo)
    assert ordo.accordes == []
    assert q.statut()[0] == "dependance_manquante"
