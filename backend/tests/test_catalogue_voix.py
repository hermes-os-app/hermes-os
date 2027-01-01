"""Le catalogue de voix de Kyutai (2027-01-01) : des fichiers figés, une licence connue, et jamais la voix utilisée retirée."""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from backend.voice import catalogue_voix as c
from backend.voice import pocket_tts as p


@pytest.fixture
def poids(tmp_path, monkeypatch):
    modele = tmp_path / "synthese" / "languages" / "french" / "model.safetensors"
    (modele.parent / "embeddings").mkdir(parents=True)
    modele.write_bytes(b"m")
    (modele.parent / "embeddings" / "estelle.safetensors").write_bytes(b"e")
    monkeypatch.setattr(p, "dossier_poids", lambda: tmp_path)
    monkeypatch.setattr(p, "statut", lambda: ("non_verifie", ""))
    monkeypatch.setattr(p, "profils_prets", lambda: [])

    def recevoir(langue, nom, dossier):
        c._connue(langue, nom)
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / f"{nom}.safetensors").write_bytes(b"v")
        return dossier / f"{nom}.safetensors"

    monkeypatch.setattr(c, "_recevoir", recevoir)
    monkeypatch.setattr(c, "_apercus", lambda langue: tmp_path / "apercus" / langue)
    return tmp_path


def test_chaque_voix_est_figee_et_sa_licence_connue():
    for nom, v in c.VOIX.items():
        assert p._NOM.match(nom) and v.licence in ("CC0", "CC BY 4.0", "CC BY-NC 4.0")
        assert set(v.empreintes) == set(p.DOSSIER_DE_LANGUE)
        assert all(n > 1_000_000 and re.fullmatch(r"[0-9a-f]{64}", s) for n, s in v.empreintes.values())
    assert not {"juergen", "rafael", "daan"} & set(c.VOIX), "leur licence n'est dite nulle part"
    assert c.VOIX["cosette"].licence == c.VOIX["jean"].licence == "CC BY-NC 4.0"


def test_une_voix_ajoutee_se_choisit_puis_se_retire(poids, monkeypatch):
    from backend.voice import preferences

    c.ajouter("fr", "peter_yearsley")
    assert {"id": "pocket/peter_yearsley", "famille": "pocket", "nom": "Peter Yearsley", "debit_reglable": True} in p.voix_pretes()
    monkeypatch.setattr(preferences, "lire", lambda: SimpleNamespace(voix_serveur="pocket/peter_yearsley"))
    with pytest.raises(c.Refus, match="voix utilisée"):
        c.retirer("fr", "peter_yearsley")
    monkeypatch.setattr(preferences, "lire", lambda: SimpleNamespace(voix_serveur="pocket/estelle"))
    with pytest.raises(c.Refus, match="voix de base"):
        c.retirer("fr", "estelle")
    c.retirer("fr", "peter_yearsley")
    assert "pocket/peter_yearsley" not in [v["id"] for v in p.voix_pretes()]


def test_hors_catalogue_ou_sans_sa_langue_rien_ne_part(poids):
    for langue, nom in (("fr", "../../x"), ("de", "anna"), ("fr", "daan"), ("en", "anna")):
        with pytest.raises(c.Refus):
            c.ajouter(langue, nom)


def test_ecouter_n_installe_pas(poids, monkeypatch):
    """Essayer dix voix n'en laisse pas dix dans la liste, ni sur le disque."""
    def appeler(requete):
        from pathlib import Path

        Path(requete["sortie"]).write_bytes(b"RIFF")
        return {"ok": True}

    monkeypatch.setattr(p, "_worker_de", lambda langue: SimpleNamespace(appeler=appeler))
    assert c.ecouter("fr", "anna") == c.ecouter("fr", "paul") == b"RIFF"
    assert [f.stem for f in (poids / "apercus").rglob("*.safetensors")] == ["paul"]
    assert "pocket/paul" not in [v["id"] for v in p.voix_pretes()]
