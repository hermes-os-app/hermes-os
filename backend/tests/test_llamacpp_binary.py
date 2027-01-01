"""2026-09-28 : le llama-server du paquet système, compilé sans
GGML_CUDA_FA_ALL_QUANTS, fait tourner l'attention d'une paire KV mixte sur
le CPU — 4,9 tok/s au lieu de 23,5, sans une erreur. Le binaire recompilé
n'existait que dans un `.env` : une installation neuve retombait sur le
paquet sans rien dire. Ces tests tiennent le détecteur que bootstrap.sh
appelle.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from backend.runtime import llamacpp_binary as lb


@pytest.fixture(autouse=True)
def _sans_repertoire_systeme(monkeypatch):
    # /usr/lib/ggml existe sur la machine de dev : il ne doit pas décider ici.
    monkeypatch.setattr(lb, "_REPERTOIRES_SYSTEME", ())


def _binaire(tmp_path: Path, lib: bytes | None) -> str:
    binaire = tmp_path / "llama-server"
    binaire.write_bytes(b"\x7fELF binaire factice")
    if lib is not None:
        (tmp_path / "libggml-hip.so").write_bytes(lib)
    return str(binaire)


def test_la_paire_mixte_compilee_est_reconnue(tmp_path):
    v = lb.verifier_binaire(_binaire(tmp_path, lb._MARQUEUR_FA + b"x\0" + lb._MARQUEUR_MIXTE))
    assert v.verdict == lb.COMPLET and v.kv_mixte_sur_gpu


def test_le_paquet_systeme_sans_paires_mixtes_est_incomplet(tmp_path):
    # Ce qu'exporte le paquet : des noyaux FA, tous à K == V.
    sym = b"_Z33ggml_cuda_flash_attn_ext_vec_caseILi128EL9ggml_type2ELS0_2EE"
    v = lb.verifier_binaire(_binaire(tmp_path, sym))
    assert v.verdict == lb.INCOMPLET
    assert "GGML_CUDA_FA_ALL_QUANTS" in v.raison


def test_sans_bibliotheque_hip_le_verdict_est_inconnu_jamais_complet(tmp_path):
    v = lb.verifier_binaire(_binaire(tmp_path, None))
    assert v.verdict == lb.INCONNU and not v.kv_mixte_sur_gpu


def test_un_binaire_introuvable_est_inconnu(tmp_path):
    assert lb.verifier_binaire(str(tmp_path / "absent")).verdict == lb.INCONNU


def test_une_bibliotheque_vide_ne_fait_pas_planter(tmp_path):
    assert lb.verifier_binaire(_binaire(tmp_path, b"")).verdict == lb.INCONNU
