"""Utilisation de la bande passante mémoire (MBU) — §9.3 A-2.

Repris d'OpenJarvis (`telemetry/efficiency.py`) pour la mesure seule. Le
décodage d'un LLM est limité par la mémoire : chaque jeton relit les poids
**actifs**. MBU = octets actifs par jeton × jetons/s ÷ bande passante crête.

Pourquoi ici : un repli silencieux sur le CPU ne laisse aucune erreur. Le
binaire llama.cpp sans `GGML_CUDA_FA_ALL_QUANTS` servait le 27B à 4,9
tok/s au lieu de 23,5 (CLAUDE.md) ; en MBU, c'est ~0,1 contre ~0,55 — un
chiffre qu'un seuil voit, là où un débit brut ne dit rien sans connaître
le modèle.

Les octets actifs viennent **du fichier GGUF**, pas d'une fiche : un MoE
ne relit que `expert_used_count / expert_count` de ses tenseurs d'experts
(gpt-oss : 4 sur 32). Le supposer dense diviserait son MBU par ~5 et
ferait passer un modèle sain pour un repli CPU.

Limites dites plutôt que cachées :

* le cache KV relu à chaque jeton n'est pas compté — le MBU est un
  plancher, d'autant plus bas que le contexte est long ;
* avec un décodage spéculatif (MTP), plusieurs jetons sortent d'une seule
  lecture des poids : le MBU « équivalent » peut dépasser 1. `speculatif`
  le signale, et le seuil de repli ne s'y applique pas.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO, Optional

#: RX 6800 : bus 256 bits, GDDR6 à 16 Gbit/s → 512 Go/s (fiche AMD). Aucun
#: compteur du noyau ne l'expose ; c'est la seule constante de ce module.
BANDE_PASSANTE_CRETE_GBS = 512.0

#: Sous ce MBU, un décodage non spéculatif est suspect de repli CPU. Mesuré
#: sur cette carte : Ornith Q8 dense ~0,8 ; 27B IQ3_S sans MTP ~0,57 ; le
#: binaire fautif ~0,1.
SEUIL_REPLI = 0.25

_MAGIC = b"GGUF"
_SCALAIRES = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i",
              6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}
_STRING, _ARRAY = 8, 9


class GGUFIllisible(ValueError):
    pass


def _lire(f: BinaryIO, fmt: str) -> Any:
    taille = struct.calcsize(fmt)
    brut = f.read(taille)
    if len(brut) != taille:
        raise GGUFIllisible("fichier tronqué")
    return struct.unpack(fmt, brut)[0]


def _chaine(f: BinaryIO) -> str:
    n = _lire(f, "<Q")
    return f.read(n).decode("utf-8", errors="replace")


def _valeur(f: BinaryIO, type_: int) -> Any:
    if type_ in _SCALAIRES:
        return _lire(f, _SCALAIRES[type_])
    if type_ == _STRING:
        return _chaine(f)
    if type_ == _ARRAY:
        sous_type, n = _lire(f, "<I"), _lire(f, "<Q")
        if sous_type in _SCALAIRES:
            # Les tableaux du tokenizer font 150k entrées : les sauter.
            f.seek(struct.calcsize(_SCALAIRES[sous_type]) * n, os.SEEK_CUR)
            return None
        for _ in range(n):
            _valeur(f, sous_type)
        return None
    raise GGUFIllisible(f"type de métadonnée inconnu : {type_}")


@dataclass(frozen=True)
class Poids:
    """Ce que lit un jeton de décodage, d'après le fichier."""

    octets_total: int
    octets_actifs: int
    experts: Optional[int]
    experts_actifs: Optional[int]

    @property
    def fraction_active(self) -> float:
        return self.octets_actifs / self.octets_total if self.octets_total else 0.0


def lire_poids(chemin: str | Path) -> Poids:
    """Octets des tenseurs, et ceux qu'un jeton relit réellement."""
    chemin = Path(chemin)
    taille_fichier = chemin.stat().st_size
    with chemin.open("rb") as f:
        if f.read(4) != _MAGIC:
            raise GGUFIllisible(f"{chemin.name} n'est pas un GGUF")
        version = _lire(f, "<I")
        if version < 2:
            raise GGUFIllisible(f"GGUF v{version} non géré")
        n_tenseurs, n_kv = _lire(f, "<Q"), _lire(f, "<Q")
        meta: dict[str, Any] = {}
        for _ in range(n_kv):
            cle = _chaine(f)
            meta[cle] = _valeur(f, _lire(f, "<I"))
        tenseurs: list[tuple[str, int]] = []
        for _ in range(n_tenseurs):
            nom = _chaine(f)
            n_dims = _lire(f, "<I")
            f.seek(8 * n_dims + 4, os.SEEK_CUR)  # dimensions, type
            tenseurs.append((nom, _lire(f, "<Q")))
        alignement = int(meta.get("general.alignment") or 32)
        debut = f.tell()
        debut += (-debut) % alignement

    # Taille d'un tenseur = écart au suivant : sans table des types ggml,
    # donc juste aussi pour les quantifications ajoutées après ce code.
    par_offset = sorted(tenseurs, key=lambda t: t[1])
    tailles: dict[str, int] = {}
    for (nom, off), suivant in zip(par_offset, par_offset[1:] + [(None, taille_fichier - debut)]):
        tailles[nom] = suivant[1] - off

    arch = meta.get("general.architecture", "")
    experts = meta.get(f"{arch}.expert_count")
    actifs = meta.get(f"{arch}.expert_used_count")
    total = sum(tailles.values())
    lus = 0.0
    for nom, octets in tailles.items():
        # L'embedding d'entrée ne lit qu'une ligne par jeton — sauf s'il
        # sert aussi de tête de sortie (pas de `output.weight`).
        if nom == "token_embd.weight" and "output.weight" in tailles:
            continue
        if "_exps." in nom and experts and actifs:
            lus += octets * actifs / experts
        else:
            lus += octets
    return Poids(octets_total=total, octets_actifs=int(lus),
                 experts=experts, experts_actifs=actifs)


@lru_cache(maxsize=32)
def _poids_en_cache(chemin: str, mtime: float) -> Poids:
    return lire_poids(chemin)


def poids_du_gguf(chemin: str | Path) -> Optional[Poids]:
    """`lire_poids` mis en cache par (chemin, date) ; `None` si illisible."""
    try:
        p = Path(chemin)
        return _poids_en_cache(str(p), p.stat().st_mtime)
    except (OSError, GGUFIllisible, struct.error):
        return None


def mbu(octets_actifs: int, jetons_par_s: Optional[float], *,
        crete_gbs: float = BANDE_PASSANTE_CRETE_GBS) -> Optional[float]:
    if not jetons_par_s or octets_actifs <= 0 or crete_gbs <= 0:
        return None
    return round(octets_actifs * jetons_par_s / (crete_gbs * 1e9), 3)


def repli_suspect(valeur: Optional[float], *, speculatif: bool) -> Optional[bool]:
    """`None` quand la question ne se pose pas (pas de MBU, ou MTP)."""
    if valeur is None or speculatif:
        return None
    return valeur < SEUIL_REPLI


def profil_poids(model: str) -> tuple[Optional[Poids], bool]:
    """Les poids du GGUF qu'un tag du catalogue sert, et s'il décode en
    spéculatif. `(None, False)` pour un tag hors catalogue (Ollama)."""
    try:
        from backend.runtime.llamacpp_catalog import resolve_profile

        profil = resolve_profile(model, None)
    except Exception:
        return None, False
    args = [str(a) for a in (getattr(profil, "extra_args", None) or [])]
    speculatif = any(a.startswith("--spec") or a in ("-md", "--model-draft") for a in args)
    return poids_du_gguf(profil.model_path), speculatif
