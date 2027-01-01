"""Mesures réelles par configuration : modèle × runtime × quantification × contexte.

## Ce que ce module remplace dans la décision

`ModelRuntimeOptimizer` estime la VRAM et le débit d'une configuration par
des coefficients (Q4_0 ≈ 0,40 × la VRAM, llama.cpp ≈ 0,9 × la vitesse). Il
reste utile pour les configurations que personne n'a jamais fait tourner,
et il le dit (`data_source: estimated_heuristic`). Mais chaque tâche
exécutée produit une **mesure** de la configuration qui l'a servie — durée,
jetons générés, pic de VRAM, énergie — et cette mesure était jetée après
avoir nourri une moyenne glissante de `tokens_per_second` par modèle seul,
sans dire à quel contexte ni sous quelle quantification.

Ici, chaque exécution s'ajoute à l'agrégat de **sa** configuration. La
décision lit ces agrégats d'abord, et ne retombe sur l'estimation que là
où rien n'a été mesuré.

## Ce qui ne s'agrège pas

* Un débit n'est compté que si les jetons de sortie ont été **rapportés**
  par le runtime — pas estimés. L'exécuteur passe 0 sinon ; 0 ici veut dire
  « non mesuré », et n'entre pas dans la moyenne.
* La VRAM et l'énergie ne sont comptées que pour un run **exclusif** (seule
  allocation Hermes sur la fenêtre, `ObservationPhysique.exclusif`). Sur une
  carte partagée, aucun compteur ne dit qui a pris quoi.
* Un échec non imputable au modèle (VRAM refusée, quota) est compté comme
  exécution mais pas comme échec du modèle — la règle HOS-231 du profileur.

## Empreinte et dérive

La clé porte l'empreinte des poids (`fingerprint`). Des poids remplacés
ouvrent une nouvelle ligne ; l'ancienne reste lisible et est marquée
`stale` par `drift.py` — jamais effacée.
"""

from __future__ import annotations

import time
from typing import Any, Optional

#: Sous ce nombre d'exécutions, un agrégat est montré mais ne prime pas sur
#: une autre source dans un classement : deux runs ne font pas un profil.
MIN_ECHANTILLONS = 3


def config_key(model: str, runtime: str, quantization: Optional[str],
               num_ctx: Optional[int], fingerprint: Optional[str]) -> str:
    return "|".join([model or "", runtime or "", quantization or "?",
                     str(num_ctx or "?"), (fingerprint or "?")[:16]])


def record_execution(store: Any, *, model: str, runtime: str,
                     quantization: Optional[str], num_ctx: Optional[int],
                     fingerprint: Optional[str], success: bool, imputable: bool,
                     duration_ms: float, completion_tokens: int = 0,
                     vram_peak_bytes: Optional[int] = None,
                     energy_j: Optional[float] = None,
                     energy_per_token_j: Optional[float] = None) -> dict[str, Any]:
    key = config_key(model, runtime, quantization, num_ctx, fingerprint)
    agg = store.config_measure(key) or {
        "key": key, "model": model, "runtime": runtime,
        "quantization": quantization, "num_ctx": num_ctx,
        "fingerprint": fingerprint, "n": 0, "successes": 0, "model_failures": 0,
        "sum_duration_ms": 0.0, "n_duration": 0,
        "sum_tps": 0.0, "n_tps": 0,
        "vram_peak_max_bytes": None,
        "sum_energy_j": 0.0, "n_energy": 0,
        "sum_energy_per_token_j": 0.0, "n_energy_per_token": 0,
        "stale": False, "first_at": time.time(),
    }
    agg["n"] += 1
    if success:
        agg["successes"] += 1
        if duration_ms > 0:
            agg["sum_duration_ms"] += float(duration_ms)
            agg["n_duration"] += 1
        if completion_tokens > 0 and duration_ms > 0:
            agg["sum_tps"] += completion_tokens / (duration_ms / 1000.0)
            agg["n_tps"] += 1
    elif imputable:
        agg["model_failures"] += 1
    if vram_peak_bytes:
        agg["vram_peak_max_bytes"] = max(int(vram_peak_bytes), agg["vram_peak_max_bytes"] or 0)
    if energy_j is not None:
        agg["sum_energy_j"] += float(energy_j)
        agg["n_energy"] += 1
    if energy_per_token_j is not None:
        agg["sum_energy_per_token_j"] += float(energy_per_token_j)
        agg["n_energy_per_token"] += 1
    agg["last_at"] = time.time()
    store.save_config_measure(key, model, agg)
    return agg


def summarize(agg: dict[str, Any]) -> dict[str, Any]:
    """Un agrégat en grandeurs lisibles — `None` pour tout ce qui n'a pas
    d'échantillon. `data_source` vaut toujours `MEASURED` : rien ici n'est
    estimé, et ce qui manque est absent, pas deviné."""
    def moyenne(somme: str, n: str) -> Optional[float]:
        return round(agg[somme] / agg[n], 3) if agg.get(n) else None

    juges = agg["successes"] + agg["model_failures"]
    return {
        "model": agg["model"], "runtime": agg["runtime"],
        "quantization": agg.get("quantization"), "num_ctx": agg.get("num_ctx"),
        "fingerprint": agg.get("fingerprint"), "stale": bool(agg.get("stale")),
        "executions": agg["n"],
        "success_rate": round(agg["successes"] / juges, 3) if juges else None,
        "avg_duration_ms": moyenne("sum_duration_ms", "n_duration"),
        "tokens_per_second": moyenne("sum_tps", "n_tps"),
        "vram_peak_bytes": agg.get("vram_peak_max_bytes"),
        "energy_j_per_task": moyenne("sum_energy_j", "n_energy"),
        "energy_j_per_token": moyenne("sum_energy_per_token_j", "n_energy_per_token"),
        "energy_j_per_1k_tokens": (round(agg["sum_energy_per_token_j"] / agg["n_energy_per_token"] * 1000, 1)
                                   if agg.get("n_energy_per_token") else None),
        "sufficient": agg["n"] >= MIN_ECHANTILLONS,
        "data_source": "MEASURED",
        "last_at": agg.get("last_at"),
    }


def measured_for(store: Any, model: str, *, include_stale: bool = False) -> list[dict[str, Any]]:
    lignes = [summarize(a) for a in store.config_measures(model)]
    if not include_stale:
        lignes = [l for l in lignes if not l["stale"]]
    return sorted(lignes, key=lambda l: -(l["executions"] or 0))


def best_measured(store: Any, model: str) -> Optional[dict[str, Any]]:
    """La configuration la plus échantillonnée et non périmée de `model`."""
    lignes = measured_for(store, model)
    return lignes[0] if lignes else None


def mark_stale(store: Any, model: str, current_fingerprint: Optional[str]) -> int:
    """Marquer périmés les agrégats mesurés sous une autre empreinte.
    Rend le nombre de lignes marquées. Rien n'est supprimé."""
    n = 0
    for agg in store.config_measures(model):
        if agg.get("fingerprint") != current_fingerprint and not agg.get("stale"):
            agg["stale"] = True
            agg["stale_since"] = time.time()
            store.save_config_measure(agg["key"], model, agg)
            n += 1
    return n


__all__ = ["MIN_ECHANTILLONS", "best_measured", "config_key", "mark_stale",
           "measured_for", "record_execution", "summarize"]
