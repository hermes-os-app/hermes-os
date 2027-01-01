"""Synchronisation incrémentale (§9.3 Lot B, item 9). Chaque test nomme
le défaut qu'il empêche : avant, chaque import ré-embarquait tout le
vault — plusieurs secondes de CPU par note — pour une note modifiée."""
from __future__ import annotations

import os

import pytest

from backend.memory import synchro as mod
from backend.memory.synchro import ArretSynchro, EtatSynchro, element_de_fichier


class _Index:
    def __init__(self, tomber_sur: str | None = None) -> None:
        self.appels: list[str] = []
        self.supprimes: list[str] = []
        self.tomber_sur = tomber_sur

    def indexer(self, element_id: str, texte: str, meta: dict) -> int:
        if element_id == self.tomber_sur:
            raise ArretSynchro("service d'embedding injoignable")
        self.appels.append(element_id)
        return 2

    def supprimer(self, element_id: str) -> None:
        self.supprimes.append(element_id)


def _elements(dossier):
    return [element_de_fichier(f, f.name, {}) for f in sorted(dossier.glob("*.md"))]


@pytest.fixture
def vault(tmp_path):
    d = tmp_path / "vault"
    d.mkdir()
    for n in "abc":
        (d / f"{n}.md").write_text(f"note {n}", encoding="utf-8")
    return d


@pytest.fixture
def etat(tmp_path):
    return EtatSynchro(tmp_path / "connaissance.db")


def test_une_seconde_passe_sans_changement_n_embarque_rien(vault, etat):
    idx = _Index()
    etat.synchroniser("v", _elements(vault), indexer=idx.indexer, supprimer=idx.supprimer)
    idx2 = _Index()
    bilan = etat.synchroniser("v", _elements(vault), indexer=idx2.indexer,
                              supprimer=idx2.supprimer)
    assert idx2.appels == [] and bilan.inchanges == 3


def test_seule_la_note_modifiee_est_reindexee(vault, etat):
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    (vault / "b.md").write_text("note b, modifiée", encoding="utf-8")
    idx = _Index()
    bilan = etat.synchroniser("v", _elements(vault), indexer=idx.indexer,
                              supprimer=idx.supprimer)
    assert idx.appels == ["b.md"] and bilan.modifies == 1 and bilan.inchanges == 2


def test_un_mtime_dans_le_passe_ne_cache_pas_une_modification(vault, etat):
    """Un filtre « modifié depuis la dernière passe » manquait les fichiers
    qu'un checkout ou une copie posent avec une date ancienne."""
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    cible = vault / "a.md"
    st = cible.stat()
    cible.write_text("contenu tout autre, même date ou presque", encoding="utf-8")
    os.utime(cible, ns=(st.st_atime_ns, st.st_mtime_ns - 10**12))
    idx = _Index()
    etat.synchroniser("v", _elements(vault), indexer=idx.indexer, supprimer=idx.supprimer)
    assert idx.appels == ["a.md"]


def test_un_fichier_touche_sans_changement_n_est_pas_reembarque(vault, etat):
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    os.utime(vault / "c.md")
    idx = _Index()
    etat.synchroniser("v", _elements(vault), indexer=idx.indexer, supprimer=idx.supprimer)
    assert idx.appels == []


def test_une_note_disparue_est_retiree_de_l_index(vault, etat):
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    (vault / "c.md").unlink()
    idx = _Index()
    bilan = etat.synchroniser("v", _elements(vault), indexer=idx.indexer,
                              supprimer=idx.supprimer)
    assert idx.supprimes == ["c.md"] and bilan.supprimes == 1
    assert "c.md" not in etat.elements("v")


def test_une_passe_interrompue_reprend_et_ne_supprime_rien(vault, etat):
    """Interrompue, une passe n'a pas vu tous les éléments : en déduire des
    absences effacerait des documents présents (OpenJarvis #782)."""
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    (vault / "a.md").write_text("a changé", encoding="utf-8")
    (vault / "b.md").write_text("b changé", encoding="utf-8")
    (vault / "c.md").unlink()
    tombe = _Index(tomber_sur="b.md")
    bilan = etat.synchroniser("v", _elements(vault), indexer=tombe.indexer,
                              supprimer=tombe.supprimer)
    assert bilan.interrompue and tombe.supprimes == [] and tombe.appels == ["a.md"]
    assert etat.etat("v")["erreur"]
    # Reprise : a est déjà fait, seul b reste ; la suppression a lieu.
    idx = _Index()
    bilan = etat.synchroniser("v", _elements(vault), indexer=idx.indexer,
                              supprimer=idx.supprimer)
    assert idx.appels == ["b.md"] and idx.supprimes == ["c.md"] and not bilan.interrompue
    assert etat.etat("v")["erreur"] is None


def test_la_date_de_synchro_n_avance_qu_apres_une_passe_complete(vault, etat):
    tombe = _Index(tomber_sur="a.md")
    etat.synchroniser("v", _elements(vault), indexer=tombe.indexer, supprimer=print)
    assert etat.etat("v")["derniere_synchro"] is None
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    assert etat.etat("v")["derniere_synchro"] is not None


def test_un_changement_de_decoupage_reindexe_tout(vault, etat, monkeypatch):
    """Contenu inchangé, découpage changé : les morceaux en place sont ceux
    de l'ancienne version et doivent être refaits."""
    etat.synchroniser("v", _elements(vault), indexer=_Index().indexer, supprimer=print)
    monkeypatch.setattr(mod, "VERSION_DECOUPAGE", "structure-2")
    idx = _Index()
    etat.synchroniser("v", _elements(vault), indexer=idx.indexer, supprimer=idx.supprimer)
    assert sorted(idx.appels) == ["a.md", "b.md", "c.md"]


def test_un_echec_isole_est_dit_et_repris_a_la_passe_suivante(vault, etat):
    def indexer(element_id, texte, meta):
        if element_id == "b.md":
            raise ValueError("document illisible")
        return 1
    bilan = etat.synchroniser("v", _elements(vault), indexer=indexer, supprimer=print)
    assert bilan.echecs and "b.md" in bilan.echecs[0] and not bilan.interrompue
    idx = _Index()
    etat.synchroniser("v", _elements(vault), indexer=idx.indexer, supprimer=idx.supprimer)
    assert idx.appels == ["b.md"]
