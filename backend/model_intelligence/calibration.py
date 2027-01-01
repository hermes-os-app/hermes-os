"""Calibration de la confiance du routeur : ce qu'il annonçait, ce qui est arrivé.

`ModelDecision.confidence` est une probabilité de réussite prédite
(`ModelPredictor.predict_success_probability`). Rien ne vérifiait jamais
qu'un 0,8 réussissait vraiment quatre fois sur cinq. Ce module confronte
les décisions du journal à leurs résultats :

* **ECE** (erreur de calibration attendue) : l'écart moyen, pondéré par
  effectif, entre confiance annoncée et taux de réussite observé, par
  tranche de confiance ;
* **Brier** : l'erreur quadratique moyenne de la prédiction.

Le verdict reste `insufficient_data` sous `MIN_DECISIONS` décisions
jugées : quelques dizaines de runs ne calibrent rien, et le dire est la
seule réponse honnête.

Seuls les échecs **imputables au modèle** comptent comme échecs (la règle
HOS-231 du profileur) : une admission VRAM refusée ne dit rien de la
justesse d'une prédiction de compétence.

La confiance **calibrée** d'une nouvelle décision est le taux observé de sa
tranche, quand cette tranche a assez d'échantillons ; `None` sinon. La
confiance brute n'est jamais réécrite.
"""

from __future__ import annotations

from typing import Any, Iterable, Optional

MIN_DECISIONS = 20
MIN_PAR_TRANCHE = 5
TRANCHES = 5
SEUIL_ECART = 0.10


def _tranche(confiance: float) -> int:
    return min(TRANCHES - 1, max(0, int(confiance * TRANCHES)))


def paires(decisions: Iterable[dict[str, Any]]) -> list[tuple[float, bool]]:
    """(confiance annoncée, réussite) pour chaque décision jugée."""
    from .model_profiler import _imputable_au_modele

    resultat = []
    for d in decisions:
        sortie = d.get("outcome") or {}
        succes = sortie.get("success")
        if succes is None:
            continue
        if not succes and not _imputable_au_modele(sortie.get("cause") or ""):
            continue
        confiance = d.get("confidence")
        if confiance is None:
            continue
        resultat.append((float(confiance), bool(succes)))
    return resultat


def calibrer(paires_: list[tuple[float, bool]]) -> dict[str, Any]:
    n = len(paires_)
    tranches: list[dict[str, Any]] = []
    for i in range(TRANCHES):
        dedans = [(c, s) for c, s in paires_ if _tranche(c) == i]
        tranches.append({
            "range": [round(i / TRANCHES, 2), round((i + 1) / TRANCHES, 2)],
            "count": len(dedans),
            "mean_confidence": round(sum(c for c, _ in dedans) / len(dedans), 3) if dedans else None,
            "observed_success": round(sum(1 for _, s in dedans if s) / len(dedans), 3) if dedans else None,
        })
    if n == 0:
        return {"verdict": "insufficient_data", "decisions": 0, "ece": None,
                "brier": None, "mean_confidence": None, "observed_success": None,
                "bins": tranches, "min_decisions": MIN_DECISIONS}
    moyenne = sum(c for c, _ in paires_) / n
    observe = sum(1 for _, s in paires_ if s) / n
    ece = sum(t["count"] / n * abs(t["mean_confidence"] - t["observed_success"])
              for t in tranches if t["count"])
    brier = sum((c - (1.0 if s else 0.0)) ** 2 for c, s in paires_) / n
    if n < MIN_DECISIONS:
        verdict = "insufficient_data"
    elif moyenne - observe > SEUIL_ECART:
        verdict = "over_confident"
    elif observe - moyenne > SEUIL_ECART:
        verdict = "under_confident"
    elif ece <= SEUIL_ECART:
        verdict = "well_calibrated"
    else:
        # Moyennes proches mais tranches dispersées : bien en moyenne, faux
        # par endroits. Ni sur- ni sous-confiant — mal calibré.
        verdict = "miscalibrated"
    return {"verdict": verdict, "decisions": n, "ece": round(ece, 4),
            "brier": round(brier, 4), "mean_confidence": round(moyenne, 3),
            "observed_success": round(observe, 3), "bins": tranches,
            "min_decisions": MIN_DECISIONS}


def confiance_calibree(rapport: dict[str, Any], confiance: float) -> Optional[float]:
    """Le taux observé de la tranche de `confiance`, ou `None` si le rapport
    est insuffisant ou la tranche trop maigre."""
    if rapport.get("verdict") == "insufficient_data":
        return None
    tranche = rapport["bins"][_tranche(confiance)]
    if tranche["count"] < MIN_PAR_TRANCHE:
        return None
    return tranche["observed_success"]


__all__ = ["MIN_DECISIONS", "calibrer", "confiance_calibree", "paires"]
