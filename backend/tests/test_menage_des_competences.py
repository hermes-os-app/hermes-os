"""Les copies de compétences laissées par des terminaux arrêtés s'en vont, l'original et ce qui est monté jamais (2026-12-27)."""
import os
import time

from backend.runtime import terminaux_docker as T


def _copie(racine, nom, age_h):
    d = racine / nom
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("x")
    os.utime(d, (time.time() - age_h * 3600,) * 2)
    return d


def test_seules_les_vieilles_copies_non_montees_partent(tmp_path, monkeypatch):
    vieille, montee = _copie(tmp_path, "scratch/hermes-skills-safe-a", 9), _copie(tmp_path, "scratch/hermes-skills-safe-b", 9)
    neuve, autre = _copie(tmp_path, "hermes-os-competences/c", 1), _copie(tmp_path, "scratch/a-lui", 99)
    monkeypatch.setattr(T, "_montes", lambda: {str(montee)})
    assert T.retirer_les_copies_de_competences(tmp_path) == 1
    assert not vieille.exists() and montee.exists() and neuve.exists() and autre.exists()


def test_docker_muet_on_ne_retire_rien(tmp_path, monkeypatch):
    vieille = _copie(tmp_path, "scratch/hermes-skills-safe-a", 9)
    monkeypatch.setattr(T, "_docker", lambda *a: None)
    assert T.retirer_les_copies_de_competences(tmp_path) == 0 and vieille.exists()
