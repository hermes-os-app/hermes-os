"""Does this llama-server have Flash Attention kernels for a mixed KV pair?

Measured on 2026-09-28: the system `llama-cpp` package (build 10809) is
compiled without ``GGML_CUDA_FA_ALL_QUANTS``. For any mixed KV pair
(q4_0/f16, the 27B's), no HIP Flash Attention kernel exists and attention
falls back to the CPU without a single error line — 4.9 tok/s instead of
23.5 on the same commit rebuilt with the option. The rebuilt binary lived
only in one machine's ``.env``: a fresh install would fall back to the
package and say nothing.

The option is visible in the HIP backend's dynamic symbol table: one
``ggml_cuda_flash_attn_ext_vec_case<D, K, V>`` instance per compiled pair.
The package exports 12, all with K == V; the rebuilt library exports 147,
including ``<128, Q4_0, F16>``. Reading the file answers the question
before any model is loaded — no GPU, no process, no benchmark.

The verdict is three-valued on purpose: a library we cannot find, or one
whose symbols were renamed upstream, is "unknown", never "complete".
"""
from __future__ import annotations

import mmap
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# Any Flash Attention vector kernel: tells us we are reading the right library.
_MARQUEUR_FA = b"_Z33ggml_cuda_flash_attn_ext_vec_caseILi"
# <128, GGML_TYPE_Q4_0 (2), GGML_TYPE_F16 (1)>: only compiled with FA_ALL_QUANTS.
_MARQUEUR_MIXTE = b"_Z33ggml_cuda_flash_attn_ext_vec_caseILi128EL9ggml_type2ELS0_1EE"

# Where ggml's backend loader looks when the binary does not link the HIP
# backend itself: the executable's directory first, then the package's.
_REPERTOIRES_SYSTEME = (Path("/usr/lib/ggml"), Path("/usr/local/lib/ggml"))

# HIP compile les sources CUDA : mêmes noyaux, mêmes symboles attendus. Lu sur HIP (2026-09-28) ; pour CUDA c'est une
# déduction, non vérifiée faute de carte (2026-12-23). Si elle est fausse, le verdict est « inconnu », jamais « complet ».
_BIBLIOTHEQUES = ("libggml-hip.so*", "libggml-cuda.so*")

COMPLET = "complet"
INCOMPLET = "incomplet"
INCONNU = "inconnu"


@dataclass(frozen=True)
class VerdictBinaire:
    binaire: str
    verdict: str
    bibliotheque: Optional[str] = None
    raison: str = ""

    @property
    def kv_mixte_sur_gpu(self) -> bool:
        return self.verdict == COMPLET


def _candidats(binaire: Path) -> list[Path]:
    candidats = [binaire]  # static build: the kernels live in the binary
    for rep in (binaire.parent, *_REPERTOIRES_SYSTEME):
        for nom in _BIBLIOTHEQUES:
            candidats += sorted(rep.glob(nom))
    return candidats


def _contient(chemin: Path, *motifs: bytes) -> tuple[bool, ...]:
    try:
        with chemin.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return tuple(m.find(motif) != -1 for motif in motifs)
    except (OSError, ValueError):  # unreadable, or empty (mmap refuses size 0)
        return tuple(False for _ in motifs)


def verifier_binaire(binaire: str) -> VerdictBinaire:
    resolu = shutil.which(binaire) or binaire
    chemin = Path(resolu).expanduser()
    if not chemin.is_file():
        return VerdictBinaire(binaire, INCONNU, raison="binaire introuvable")
    chemin = chemin.resolve()
    for candidat in _candidats(chemin):
        fa, mixte = _contient(candidat, _MARQUEUR_FA, _MARQUEUR_MIXTE)
        if not fa:
            continue
        if mixte:
            return VerdictBinaire(str(chemin), COMPLET, str(candidat))
        return VerdictBinaire(
            str(chemin), INCOMPLET, str(candidat),
            "compilé sans GGML_CUDA_FA_ALL_QUANTS : une paire KV mixte "
            "(q4_0/f16) fait tourner l'attention sur le CPU, 5x plus lente",
        )
    return VerdictBinaire(
        str(chemin), INCONNU,
        raison="aucun noyau Flash Attention HIP ou CUDA trouvé (backend absent, ou symboles renommés en amont)",
    )


def main() -> int:
    """Used by packaging/omarchy/bootstrap.sh. Exit 0 whatever the verdict:
    the cockpit runs without local inference; the operator decides."""
    from backend.core.config import get_settings

    v = verifier_binaire(get_settings().llamacpp_binary)
    if v.verdict == COMPLET:
        print(f"llama-server : {v.binaire} — KV mixte sur GPU ({v.bibliotheque})")
    else:
        print(
            f"Avertissement : llama-server {v.binaire} — {v.verdict} : {v.raison}.\n"
            "  Recompiler : packaging/omarchy/build-llama-fa.sh, puis LLAMACPP_BINARY dans .env.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
