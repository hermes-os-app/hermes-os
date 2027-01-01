"""Dérive des modèles : quand les preuves d'hier ne décrivent plus le modèle d'aujourd'hui.

## Le problème

Une note de banc, un verdict agentique, un débit mesuré décrivent un
modèle **dans une configuration** : ces poids-là, cette quantification,
cette fenêtre servie, ce runtime. `agentic_probe` le savait déjà pour son
propre verdict (G-15, l'empreinte GGUF/digest) ; rien d'autre ne le savait.
Un GGUF remplacé gardait toutes ses mesures, et le routeur classait le
nouveau modèle avec les preuves de l'ancien.

## Ce que fait ce module

À chaque décision, l'empreinte courante de chaque candidat
(`served_config.served_configuration`) est comparée à la dernière connue.
Un changement de poids, de quantification, de KV, de fenêtre servie ou de
runtime ouvre un événement `DRIFT_DETECTED` qui :

1. marque **périmés** les agrégats mesurés sous l'ancienne empreinte
   (`config_measures.mark_stale`) — sans rien supprimer ;
2. recommande un nouveau banc (`rebenchmark_recommended`) ;
3. reste ouvert jusqu'à ce qu'un opérateur l'acquitte.

La dérive **comportementale** — même empreinte, taux de réussite qui
s'effondre — se détecte sur le journal : `detect_behavioral` compare la
fenêtre récente d'un modèle à son passé.
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Optional

#: Les champs dont le changement invalide des preuves.
CHAMPS = ("fingerprint", "weights_quantization", "kv_cache", "served_context",
          "supported_context", "runtime")

FENETRE_RECENTE = 10
MIN_PASSE = 10
CHUTE_SIGNIFICATIVE = 0.25


def observe(store: Any, model: str, configuration: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Comparer `configuration` à la dernière empreinte connue de `model`.

    Rend l'événement de dérive s'il y en a un, `None` sinon. La toute
    première observation n'est pas une dérive : c'est une référence.
    Un champ inconnu (`None`) des deux côtés, ou qui *devient* inconnu
    (Ollama injoignable), n'est pas un changement — l'absence de lecture
    n'est pas une lecture différente.
    """
    actuel = {c: configuration.get(c) for c in CHAMPS}
    precedent = store.fingerprint(model)
    if precedent is None:
        if any(v is not None for v in actuel.values()):
            store.save_fingerprint(model, {**actuel, "observed_at": time.time()})
        return None
    changements = {c: {"before": precedent.get(c), "after": actuel[c]}
                   for c in CHAMPS
                   if actuel[c] is not None and precedent.get(c) is not None
                   and actuel[c] != precedent.get(c)}
    if not changements:
        return None
    from .config_measures import mark_stale

    perimes = mark_stale(store, model, actuel.get("fingerprint")) if "fingerprint" in changements else 0
    evenement = {
        "drift_id": uuid.uuid4().hex[:16], "model": model, "kind": "configuration",
        "status": "open", "detected_at": time.time(), "changes": changements,
        "stale_measures": perimes, "rebenchmark_recommended": True,
        "message": "DRIFT_DETECTED — " + ", ".join(
            f"{c} {v['before']!r} → {v['after']!r}" for c, v in changements.items()),
    }
    store.save_drift(evenement)
    store.save_fingerprint(model, {**precedent, **{k: v for k, v in actuel.items() if v is not None},
                                   "observed_at": time.time(),
                                   "previous": {c: precedent.get(c) for c in CHAMPS}})
    return evenement


def detect_behavioral(store: Any, model: str, decisions: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Chute du taux de réussite récent face au passé, à empreinte égale.

    `decisions` : jugées, les plus récentes d'abord, où `model` a servi.
    Rien sous `FENETRE_RECENTE + MIN_PASSE` décisions : deux échecs de
    suite ne sont pas une dérive.
    """
    from .model_profiler import _imputable_au_modele

    jugees = []
    for d in decisions:
        sortie = d.get("outcome") or {}
        if sortie.get("executed_model") != model or sortie.get("success") is None:
            continue
        if sortie["success"] or _imputable_au_modele(sortie.get("cause") or ""):
            jugees.append(bool(sortie["success"]))
    if len(jugees) < FENETRE_RECENTE + MIN_PASSE:
        return None
    recent = jugees[:FENETRE_RECENTE]
    passe = jugees[FENETRE_RECENTE:]
    taux_recent = sum(recent) / len(recent)
    taux_passe = sum(passe) / len(passe)
    if taux_passe - taux_recent < CHUTE_SIGNIFICATIVE:
        return None
    ouverts = [d for d in store.drifts(status="open", model=model) if d.get("kind") == "behavior"]
    if ouverts:
        return None
    evenement = {
        "drift_id": uuid.uuid4().hex[:16], "model": model, "kind": "behavior",
        "status": "open", "detected_at": time.time(),
        "changes": {"success_rate": {"before": round(taux_passe, 3), "after": round(taux_recent, 3)}},
        "samples": {"recent": len(recent), "past": len(passe)},
        "stale_measures": 0, "rebenchmark_recommended": True,
        "message": (f"DRIFT_DETECTED — réussite {taux_passe:.0%} → {taux_recent:.0%} "
                    f"sur les {len(recent)} dernières tâches"),
    }
    store.save_drift(evenement)
    return evenement


def acknowledge(store: Any, drift_id: str, *, by: str, note: str = "") -> Optional[dict[str, Any]]:
    for d in store.drifts(limit=1000):
        if d["drift_id"] == drift_id:
            d["status"] = "acknowledged"
            d["acknowledged_by"] = by
            d["acknowledged_at"] = time.time()
            if note:
                d["note"] = note
            store.save_drift(d)
            return d
    return None


__all__ = ["CHAMPS", "acknowledge", "detect_behavioral", "observe"]
