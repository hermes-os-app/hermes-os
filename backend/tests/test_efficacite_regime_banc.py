"""§9.3 A-2 (MBU) et A-3 (débit en régime).

Incidents que ces tests empêchent :

* **un repli CPU silencieux** — le binaire llama.cpp sans
  `GGML_CUDA_FA_ALL_QUANTS` servait le 27B à 4,9 tok/s au lieu de 23,5,
  sans une ligne d'erreur (CLAUDE.md). Le MBU (~0,1 contre ~0,55) le rend
  visible ; encore faut-il que les octets actifs soient justes ;
* **un MoE compté dense** — gpt-oss ne relit que 4 experts sur 32 ; le
  compter dense diviserait son MBU par ~5 et le ferait passer pour un
  repli ;
* **un débit noté sur une série qui bouge encore**, ou sur toute la série
  plutôt que sur sa fenêtre stable ;
* **une sonde qui retient un run** quand le serveur ne répond plus.
"""
from __future__ import annotations

import asyncio
import struct
from pathlib import Path

import pytest

from backend.benchmark_suite import regime
from backend.benchmark_suite.efficacite import (
    SEUIL_REPLI, lire_poids, mbu, poids_du_gguf, repli_suspect,
)
from backend.benchmark_suite.schema import TelemetrySample


def _chaine(s: str) -> bytes:
    b = s.encode()
    return struct.pack("<Q", len(b)) + b


def _gguf(chemin: Path, tenseurs: list[tuple[str, int]], meta: dict[str, int | str],
          *, tokens: int = 1000) -> Path:
    """Un GGUF v3 minimal : métadonnées u32 ou chaîne, deux tableaux du
    tokenizer (pour vérifier qu'ils sont sautés), des tenseurs de tailles
    données."""
    kv = b""
    for cle, valeur in meta.items():
        if isinstance(valeur, str):
            kv += _chaine(cle) + struct.pack("<I", 8) + _chaine(valeur)
        else:
            kv += _chaine(cle) + struct.pack("<I", 4) + struct.pack("<I", valeur)
    kv += _chaine("tokenizer.ggml.tokens") + struct.pack("<I", 9)
    kv += struct.pack("<I", 8) + struct.pack("<Q", tokens)
    kv += b"".join(_chaine(f"t{i}") for i in range(tokens))
    kv += _chaine("tokenizer.ggml.scores") + struct.pack("<I", 9)
    kv += struct.pack("<I", 6) + struct.pack("<Q", tokens) + b"\0" * 4 * tokens
    infos, offset = b"", 0
    for nom, taille in tenseurs:
        infos += _chaine(nom) + struct.pack("<I", 1) + struct.pack("<Q", taille)
        infos += struct.pack("<I", 0) + struct.pack("<Q", offset)
        offset += taille
    entete = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", len(tenseurs))
    entete += struct.pack("<Q", len(meta) + 2) + kv + infos
    entete += b"\0" * ((-len(entete)) % 32)
    chemin.write_bytes(entete + b"\1" * offset)
    return chemin


def test_un_dense_relit_tout_sauf_l_embedding_d_entree(tmp_path: Path) -> None:
    p = lire_poids(_gguf(tmp_path / "d.gguf", [
        ("token_embd.weight", 1000), ("blk.0.attn_q.weight", 3000),
        ("blk.0.ffn_up.weight", 4000), ("output.weight", 2000),
    ], {"general.architecture": "llama"}))

    assert p.octets_total == 10000
    assert p.octets_actifs == 9000
    assert p.experts is None


def test_un_embedding_partage_avec_la_sortie_est_relu(tmp_path: Path) -> None:
    p = lire_poids(_gguf(tmp_path / "t.gguf", [
        ("token_embd.weight", 1000), ("blk.0.attn_q.weight", 3000),
    ], {}))
    assert p.octets_actifs == 4000


def test_un_moe_ne_relit_que_ses_experts_actifs(tmp_path: Path) -> None:
    chemin = _gguf(tmp_path / "moe.gguf", [
        ("blk.0.attn_q.weight", 1000),
        ("blk.0.ffn_up_exps.weight", 32000),
        ("blk.0.ffn_up_shexp.weight", 500),
        ("output.weight", 500),
    ], {"general.architecture": "gptoss",
        "gptoss.expert_count": 32, "gptoss.expert_used_count": 4})

    p = lire_poids(chemin)
    assert (p.experts, p.experts_actifs) == (32, 4)
    assert p.octets_total == 34000
    assert p.octets_actifs == 1000 + 32000 * 4 // 32 + 500 + 500


def test_un_fichier_qui_n_est_pas_un_gguf_rend_none(tmp_path: Path) -> None:
    f = tmp_path / "x.gguf"
    f.write_bytes(b"NOPE" + b"\0" * 64)
    assert poids_du_gguf(f) is None
    assert poids_du_gguf(tmp_path / "absent.gguf") is None


def test_le_mbu_voit_le_repli_cpu_du_binaire_sans_fa_all_quants() -> None:
    octets_27b = int(11.7e9)
    sain = mbu(octets_27b, 23.5)
    replie = mbu(octets_27b, 4.9)
    assert sain is not None and replie is not None
    assert sain > SEUIL_REPLI > replie
    assert repli_suspect(replie, speculatif=False) is True
    assert repli_suspect(sain, speculatif=False) is False
    # Spéculatif : plusieurs jetons par lecture, le seuil ne s'applique pas.
    assert repli_suspect(replie, speculatif=True) is None
    assert mbu(octets_27b, None) is None


def test_le_regime_se_juge_sur_la_fenetre_pas_sur_toute_la_serie() -> None:
    assert regime.regime_atteint([10.0, 30.0, 40.0, 40.2, 39.9]) is True
    assert regime.regime_atteint([40.0, 40.1]) is False  # fenêtre incomplète
    assert regime.regime_atteint([40.0, 30.0, 45.0]) is False


def _serie(debits: list[float], jpt: float = 0.5):
    it = iter(debits)

    async def appel() -> TelemetrySample:
        return TelemetrySample(generation_tokens_per_s=next(it),
                               joules_per_output_token=jpt, power_avg_w=180.0)
    return appel


def test_la_sonde_s_arrete_au_regime_et_note_la_fenetre_stable() -> None:
    r = asyncio.run(regime.mesurer_regime(_serie([20.0, 35.0, 40.0, 40.4, 39.8, 99.0])))
    assert r["stable"] is True
    assert r["essais"] == 5
    assert r["generation_tps"] == pytest.approx((40.0 + 40.4 + 39.8) / 3, abs=0.01)
    assert r["joules_per_output_token"] == 0.5


def test_sans_regime_la_sonde_le_dit() -> None:
    r = asyncio.run(regime.mesurer_regime(
        _serie([10.0, 30.0, 10.0, 30.0, 10.0, 30.0, 10.0, 30.0])))
    assert r["stable"] is False
    assert r["essais"] == regime.ESSAIS_MAX


def test_sans_debit_rapporte_la_sonde_n_insiste_pas() -> None:
    appels = []

    async def appel() -> TelemetrySample:
        appels.append(1)
        return TelemetrySample()

    r = asyncio.run(regime.mesurer_regime(appel))
    assert len(appels) == 1
    assert r["generation_tps"] is None and r["stable"] is False


def test_le_runner_range_l_efficacite_et_le_mbu_par_tache(monkeypatch, tmp_path: Path) -> None:
    from backend.benchmark_suite import runner
    from backend.benchmark_suite.efficacite import Poids

    poids = Poids(octets_total=10_000_000_000, octets_actifs=8_000_000_000,
                  experts=None, experts_actifs=None)
    monkeypatch.setattr(runner, "profil_poids", lambda m: (poids, False))

    class _Client:
        async def chat_events(self, model, messages, **_k):
            from backend.connectors.ollama_client import StreamChunk
            yield StreamChunk(kind="content", text="un, deux")
            yield StreamChunk(kind="usage", text="", data={
                "completion_tokens": 128, "timings": {"predicted_per_second": 40.0}})

    r = asyncio.run(runner._efficacite(_Client(), _profil(), poids, False))
    assert r["stable"] is True
    assert r["generation_tps"] == 40.0
    assert r["mbu"] == pytest.approx(8e9 * 40 / 512e9, abs=1e-3)
    assert r["repli_suspect"] is False
    assert r["octets_actifs"] == 8_000_000_000


def test_une_sonde_bloquee_ne_retient_pas_le_run(monkeypatch) -> None:
    from backend.benchmark_suite import runner

    monkeypatch.setattr(runner, "_REGIME_TOTAL_S", 0.05)

    class _Bloque:
        async def chat_events(self, model, messages, **_k):
            await asyncio.sleep(5)
            yield None

    r = asyncio.run(runner._efficacite(_Bloque(), _profil(), None, False))
    assert r["stable"] is None
    assert "délai" in r["erreur"]


def _profil():
    from backend.benchmark_suite.schema import InferenceProfile, Role

    return InferenceProfile(model="m", role=list(Role)[0], num_ctx=4096)
