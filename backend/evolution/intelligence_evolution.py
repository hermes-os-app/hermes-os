"""Le journal d'évolution : proposition → preuve → Aegis → humain → application → vérification → retour.

## Pourquoi un second objet à côté d'`EvolutionEngine`

`EvolutionEngine` détecte : il lit des métriques et propose. Aucune de ses
propositions n'a d'applicateur — « optimiser le runtime », « améliorer les
agents » ne se traduisent en aucun changement que le code saurait faire —
et depuis le 2026-09-26 il ne prétend plus en appliquer aucune.

Ce module porte les propositions qui **ont** un applicateur réel, et le
cycle complet qui va avec. Aujourd'hui il y en a un : la **politique de
score** (`model_intelligence/scoring_policy.py`). Changer ses poids change
réellement le routage, se mesure réellement après coup, et se défait
réellement en réactivant la version précédente.

Les propositions d'`EvolutionEngine` sont journalisées ici aussi
(`kind="system_detection"`, `applicable=False`) : elles survivent au
redémarrage, peuvent être approuvées ou rejetées, et ne peuvent **jamais**
atteindre APPLIED.

## La chaîne

    DETECTED   proposition enregistrée, risque évalué
    SIMULATED  rejeu sur les décisions journalisées (REPLAY_ON_JOURNAL)
    APPROVED   Aegis consulté (catégorie `system_config`, validation
               humaine obligatoire) et un humain nommé a approuvé
    APPLIED    l'applicateur a réellement changé la politique active
    VERIFIED   les décisions prises *sous* la nouvelle politique ont été
               mesurées, et ne régressent pas — c'est la fenêtre canari
    ROLLED_BACK la version précédente a été réactivée (régression mesurée
               pendant le canari, ou décision humaine)
    REJECTED / FAILED

Aucune transition ne se saute. Un gain attendu n'est jamais écrit dans
`realized` ; `realized` n'est écrit que par `verify`, depuis des mesures.

## Aegis

Le moteur d'évolution n'est pas son propre système de sécurité. La
catégorie Aegis existante `system_config` (`mandatory_validation: true`)
répond pour toute modification de politique : à tout niveau d'autonomie,
un humain approuve. Aucune permission nouvelle n'est créée.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any, Callable, Optional

logger = logging.getLogger("hermes_os.evolution.intelligence")

#: Sous ce nombre de décisions jugées, un rejeu ne conclut rien.
MIN_REJEU = 10
#: La fenêtre canari : décisions jugées sous la nouvelle politique avant de
#: pouvoir déclarer VERIFIED.
MIN_CANARI = 10
#: Une baisse de réussite au-delà de ce seuil pendant le canari défait le
#: changement automatiquement — revenir en arrière est toujours permis.
SEUIL_REGRESSION = 0.10

AEGIS_CATEGORIE = "system_config"

TRANSITIONS = {
    "detected": {"simulated", "rejected", "failed"},
    "simulated": {"simulated", "approved", "rejected", "failed"},
    "approved": {"applied", "rejected", "failed"},
    "applied": {"verified", "rolled_back", "failed"},
    "verified": {"rolled_back"},
    "rolled_back": set(),
    "rejected": set(),
    "failed": set(),
}


class TransitionInterdite(ValueError):
    pass


def aegis_gate_reel() -> Callable[[str], tuple[str, str]]:
    """La porte Aegis réelle : `(verdict, raison)` pour une description."""
    def _gate(description: str) -> tuple[str, str]:
        from backend.core.config import get_settings, load_security_config
        from backend.security.aegis_engine import ActionRequest, AegisEngine
        from backend.security.permission_matrix import PermissionMatrix

        engine = AegisEngine(PermissionMatrix(load_security_config()),
                             get_settings().allowed_paths_list)
        decision = engine.evaluate(ActionRequest(
            action_type=AEGIS_CATEGORIE, description=description,
            requesting_agent="evolution"))
        return getattr(decision.verdict, "value", str(decision.verdict)), decision.reason
    return _gate


def _risque_des_poids(avant: dict[str, float], apres: dict[str, float]) -> dict[str, Any]:
    ecart = max(abs(apres.get(k, 0.0) - avant.get(k, 0.0)) for k in set(avant) | set(apres))
    niveau = "low" if ecart <= 0.05 else "medium" if ecart <= 0.15 else "high"
    return {"level": niveau, "max_weight_delta": round(ecart, 4),
            "reasons": [f"plus grand écart de poids {ecart:.3f}"]}


def rejouer_politique(decisions: list[dict[str, Any]], poids: dict[str, float]) -> dict[str, Any]:
    """Rejouer les décisions journalisées sous `poids`.

    Pour chaque décision jugée : on recalcule le score de chaque candidat à
    partir de **sa décomposition enregistrée** (valeurs de facteurs, non
    recalculées), avec les nouveaux poids et la même composition que le
    prédicteur (75 % score général, 25 % adéquation au type). Si le gagnant
    ne change pas, le résultat est **connu** (mesuré). S'il change, le
    résultat de l'alternative n'est pas connu : il est **estimé** par son
    historique sur ce type de tâche, et compté à part.
    """
    from backend.model_intelligence.regret import historique
    from backend.model_intelligence.scoring_policy import NEUTRE

    jugees = [d for d in decisions
              if (d.get("outcome") or {}).get("success") is not None and d.get("candidates")]
    inchanges, changes = [], []
    estimations: list[float] = []
    reels_des_changes: list[bool] = []
    for d in jugees:
        def score(c: dict[str, Any]) -> float:
            general = sum(float(poids.get(nom, 0.0)) * (f.get("effective") if f.get("effective") is not None else NEUTRE)
                          for nom, f in (c.get("factors") or {}).items())
            ts = c.get("task_score")
            return general * 0.75 + (ts if ts is not None else NEUTRE) * 0.25
        candidats = d["candidates"]
        selectionne = (d.get("selected") or {}).get("model_id")
        argmax_enregistre = max(candidats, key=lambda c: c.get("score", 0.0))["model_id"]
        if argmax_enregistre != selectionne:
            # Choisi par la préférence du plan, pas par le score : le rejeu
            # des poids ne le change pas.
            inchanges.append(d)
            continue
        nouveau = max(candidats, key=score)["model_id"]
        if nouveau == selectionne:
            inchanges.append(d)
            continue
        changes.append({"decision_id": d["decision_id"], "from": selectionne, "to": nouveau})
        reels_des_changes.append(bool(d["outcome"]["success"]))
        h = historique(jugees, nouveau, (d.get("task") or {}).get("task_type") or "")
        if h["n"] >= 3 and h["success_rate"] is not None:
            estimations.append(h["success_rate"])

    def taux(lot: list[bool]) -> Optional[float]:
        return round(sum(lot) / len(lot), 3) if lot else None

    resultat = {
        "basis": "REPLAY_ON_JOURNAL",
        "decisions_replayed": len(jugees),
        "unchanged": len(inchanges),
        "changed": len(changes),
        "changes": changes[:50],
        "unchanged_measured_success": taux([bool(d["outcome"]["success"]) for d in inchanges]),
        "changed_actual_success": taux(reels_des_changes),
        "changed_estimated_success": round(sum(estimations) / len(estimations), 3) if estimations else None,
        "changed_estimable": len(estimations),
        "note": ("les décisions inchangées ont un résultat mesuré ; celles qui changent sont "
                 "ESTIMÉES depuis l'historique de l'alternative sur le même type de tâche"),
    }
    if len(jugees) < MIN_REJEU:
        resultat["verdict"] = "insufficient_data"
    elif not changes:
        resultat["verdict"] = "no_change"
    elif len(estimations) < 3:
        resultat["verdict"] = "insufficient_data"
    else:
        delta = resultat["changed_estimated_success"] - (resultat["changed_actual_success"] or 0.0)
        resultat["estimated_delta"] = round(delta, 3)
        resultat["verdict"] = ("estimated_regression" if delta < -0.05
                               else "estimated_improvement" if delta > 0.05 else "no_regression")
    return resultat


class IntelligenceEvolution:
    """Le cycle de vie des propositions applicables, persisté."""

    def __init__(self, store: Any, policy_store: Any, *,
                 aegis_gate: Optional[Callable[[str], tuple[str, str]]] = None,
                 on_event: Optional[Callable[..., None]] = None) -> None:
        self._store = store
        self._policies = policy_store
        self._aegis = aegis_gate
        self._on_event = on_event

    # ── écriture du journal ──────────────────────────────────────────

    def _transition(self, rec: dict[str, Any], vers: str, *, by: str = "system",
                    note: str = "") -> dict[str, Any]:
        depuis = rec["status"]
        if vers not in TRANSITIONS.get(depuis, set()):
            raise TransitionInterdite(f"{depuis} → {vers} interdit pour {rec['proposal_id']}")
        rec["status"] = vers
        rec.setdefault("history", []).append({"at": time.time(), "from": depuis, "to": vers,
                                              "by": by, "note": note})
        self._store.save_evolution(rec)
        self._emit(f"evolution.{vers}", {"proposal_id": rec["proposal_id"], "kind": rec["kind"],
                                         "by": by})
        return rec

    def get(self, proposal_id: str) -> dict[str, Any]:
        rec = self._store.evolution(proposal_id)
        if rec is None:
            raise KeyError(proposal_id)
        return rec

    def list(self, status: str = "") -> list[dict[str, Any]]:
        return self._store.evolutions(status=status)

    # ── propositions ─────────────────────────────────────────────────

    def propose_scoring_policy(self, weights: dict[str, float], *, reason: str,
                               provenance: str = "operator",
                               evidence: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        from backend.model_intelligence.scoring_policy import politique_active

        actuelle = politique_active()
        politique = self._policies.propose(weights, provenance=provenance, reason=reason,
                                           evidence=evidence)
        rec = {
            "proposal_id": f"policy-{politique.version}-{uuid.uuid4().hex[:6]}",
            "created_at": time.time(), "kind": "scoring_policy", "applicable": True,
            "status": "detected", "title": f"Politique de score v{politique.version}",
            "description": reason, "target": "model_intelligence.scoring_policy",
            "provenance": provenance,
            "payload": {"policy_version": politique.version, "weights": politique.weights,
                        "previous_version": actuelle.version,
                        "previous_weights": actuelle.weights},
            "risk": _risque_des_poids(actuelle.weights, politique.weights),
            "expected": {"basis": "none", "note": "aucun gain annoncé : seul le rejeu en estime un"},
            "evidence": evidence or {},
            "history": [{"at": time.time(), "from": None, "to": "detected", "by": provenance,
                         "note": reason}],
        }
        self._store.save_evolution(rec)
        self._emit("evolution.proposal.created", {"proposal_id": rec["proposal_id"],
                                                  "kind": "scoring_policy"})
        return rec

    def record_detection(self, proposal: Any, *, regrouper: bool = False) -> dict[str, Any]:
        """Journaliser une proposition d'`EvolutionEngine` — sans applicateur.

        `regrouper` : le même constat, sur la même cible, met à jour celui qui attend déjà. Sans cela, une moyenne lente
        relue à chaque passage avait écrit 1 788 propositions, aucune traitée (2026-12-26)."""
        existant = self._store.evolution(proposal.proposal_id)
        if existant is not None:
            return existant
        d = proposal.to_dict()
        if regrouper:
            deja = self._store.detection_ouverte(d["evolution_type"], d["target_component"])
            if deja is not None:
                deja.update(title=d["description"][:120], description=d["description"], vu_le=time.time(),
                            occurrences=int(deja.get("occurrences") or 1) + 1)
                self._store.save_evolution(deja)
                return deja
        rec = {
            "proposal_id": proposal.proposal_id, "created_at": time.time(),
            "kind": "system_detection", "applicable": False, "status": "detected",
            "title": d["description"][:120], "description": d["description"],
            "target": d["target_component"], "provenance": "evolution_engine",
            "payload": {"evolution_type": d["evolution_type"], "tags": d["tags"]},
            "risk": {"level": d["risk_level"], "reasons": ["niveau déclaré par le détecteur"]},
            "expected": {"basis": "heuristic_estimate", "gain_percent": d["expected_gain"],
                         "confidence": d["confidence"]},
            "history": [{"at": time.time(), "from": None, "to": "detected",
                         "by": "evolution_engine", "note": ""}],
        }
        self._store.save_evolution(rec)
        return rec

    def propose_from_regret(self, decisions: list[dict[str, Any]], *,
                            min_evaluable: int = 20) -> Optional[dict[str, Any]]:
        """Une proposition de poids tirée du regret mesuré : si les décisions
        jugées montrent surtout des opportunités de **vitesse**, on propose
        +0,05 sur `speed` ; de **fiabilité**, +0,05 sur `reliability` —
        pris au facteur le plus lourd des autres. Rien sous `min_evaluable`
        décisions évaluables : le bruit ne fait pas une tendance."""
        from backend.model_intelligence.regret import sante_du_routage
        from backend.model_intelligence.scoring_policy import POIDS_MAX, politique_active

        sante = sante_du_routage(decisions)
        if sante["evaluable"] < min_evaluable or not sante["by_kind"]:
            return None
        dominant, compte = max(sante["by_kind"].items(), key=lambda kv: kv[1])
        if compte < max(3, sante["evaluable"] // 5):
            return None
        facteur = {"speed": "speed", "reliability": "reliability"}.get(dominant)
        if facteur is None:
            return None
        poids = dict(politique_active().weights)
        if poids[facteur] + 0.05 > POIDS_MAX:
            return None
        donneur = max((k for k in poids if k != facteur), key=lambda k: poids[k])
        poids[facteur] += 0.05
        poids[donneur] -= 0.05
        return self.propose_scoring_policy(
            poids, provenance="evolution",
            reason=(f"{compte} décision(s) sur {sante['evaluable']} évaluables montrent une "
                    f"opportunité de {dominant} : +0,05 sur {facteur}, -0,05 sur {donneur}"),
            evidence={"routing_health": sante})

    # ── cycle de vie ─────────────────────────────────────────────────

    def simulate(self, proposal_id: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
        rec = self.get(proposal_id)
        if rec["kind"] != "scoring_policy":
            raise TransitionInterdite("seule une proposition applicable se rejoue ; "
                                      "une détection n'a qu'une projection ESTIMATE_ONLY")
        rec["simulation"] = {**rejouer_politique(decisions, rec["payload"]["weights"]),
                             "at": time.time()}
        self._policies.attach_evidence(rec["payload"]["policy_version"],
                                       {"replay": rec["simulation"]})
        return self._transition(rec, "simulated", note=rec["simulation"]["verdict"])

    def validate(self, proposal_id: str) -> dict[str, Any]:
        """Consulter Aegis. Ne change pas le statut : la validation est une
        condition de l'approbation, pas une étape qu'on peut sauter."""
        rec = self.get(proposal_id)
        verdict, raison = ("require_human_validation", "porte Aegis non branchée — un humain approuve")
        if self._aegis is not None:
            try:
                verdict, raison = self._aegis(f"évolution {rec['proposal_id']} : {rec['description']}")
            except Exception as exc:  # une porte en panne ne vaut jamais un « oui »
                verdict, raison = "require_human_validation", f"Aegis injoignable ({exc})"
        sim = rec.get("simulation") or {}
        rec["validation"] = {
            "at": time.time(), "aegis_category": AEGIS_CATEGORIE, "aegis_verdict": verdict,
            "aegis_reason": raison, "risk": (rec.get("risk") or {}).get("level"),
            "replay_verdict": sim.get("verdict"),
            "human_required": verdict != "allow" or (rec.get("risk") or {}).get("level") != "low"
            or sim.get("verdict") not in ("no_regression", "estimated_improvement", "no_change"),
        }
        self._store.save_evolution(rec)
        return rec

    def approve(self, proposal_id: str, *, by: str, note: str = "") -> dict[str, Any]:
        if not (by or "").strip():
            raise TransitionInterdite("une approbation exige un approbateur nommé")
        rec = self.get(proposal_id)
        if rec.get("validation") is None:
            rec = self.validate(proposal_id)
        if (rec["validation"] or {}).get("aegis_verdict") == "deny":
            raise TransitionInterdite(f"Aegis refuse : {rec['validation']['aegis_reason']}")
        if rec["kind"] == "scoring_policy" and rec["status"] != "simulated":
            raise TransitionInterdite("une politique de score se rejoue avant d'être approuvée")
        if rec["status"] == "detected":
            # Une détection n'a pas de rejeu : elle passe par SIMULATED avec
            # sa projection ESTIMATE_ONLY, dite comme telle.
            rec["simulation"] = {"basis": "ESTIMATE_ONLY", "verdict": "not_evidence",
                                 "at": time.time()}
            rec = self._transition(rec, "simulated", by="system", note="projection seulement")
        rec["approval"] = {"by": by, "at": time.time(), "note": note}
        return self._transition(rec, "approved", by=by, note=note)

    def reject(self, proposal_id: str, *, by: str, reason: str) -> dict[str, Any]:
        rec = self.get(proposal_id)
        rec["rejection"] = {"by": by, "at": time.time(), "reason": reason}
        rec = self._transition(rec, "rejected", by=by, note=reason)
        if rec["kind"] == "scoring_policy":
            try:
                self._policies.reject(rec["payload"]["policy_version"], reason=reason)
            except Exception:
                logger.debug("politique déjà active ou absente", exc_info=True)
        return rec

    def apply(self, proposal_id: str, *, by: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
        rec = self.get(proposal_id)
        if not rec.get("applicable"):
            raise TransitionInterdite(
                "aucun applicateur pour cette proposition : elle reste APPROVED, rien n'est changé")
        if rec["status"] != "approved":
            raise TransitionInterdite(f"{rec['status']} → applied interdit : approbation requise")
        precedente = rec["payload"]["previous_version"]
        avant = _mesure_sous(decisions, precedente)
        try:
            active = self._policies.activate(rec["payload"]["policy_version"], approved_by=by)
        except Exception as exc:
            rec["application"] = {"at": time.time(), "by": by, "error": str(exc)}
            return self._transition(rec, "failed", by=by, note=str(exc))
        rec["application"] = {"at": time.time(), "by": by, "previous_version": precedente,
                              "applied_version": active.version, "baseline": avant,
                              "canary": {"min_decisions": MIN_CANARI,
                                         "rollback_if_success_drops_by": SEUIL_REGRESSION}}
        return self._transition(rec, "applied", by=by,
                                note=f"politique v{active.version} active (v{precedente} avant)")

    def verify(self, proposal_id: str, decisions: list[dict[str, Any]]) -> dict[str, Any]:
        """Mesurer la fenêtre canari. VERIFIED, ROLLED_BACK automatique sur
        régression mesurée, ou rien (`pending`) tant que la fenêtre est
        incomplète."""
        rec = self.get(proposal_id)
        if rec["status"] != "applied":
            raise TransitionInterdite(f"seule une proposition APPLIED se vérifie ({rec['status']})")
        apres = _mesure_sous(decisions, rec["application"]["applied_version"])
        avant = rec["application"].get("baseline") or {}
        rec["verification"] = {"at": time.time(), "after": apres, "before": avant,
                               "min_decisions": MIN_CANARI}
        if apres["decisions"] < MIN_CANARI:
            rec["verification"]["status"] = "pending"
            self._store.save_evolution(rec)
            return rec
        delta = (None if avant.get("success_rate") is None or apres["success_rate"] is None
                 else round(apres["success_rate"] - avant["success_rate"], 3))
        rec["realized"] = {"basis": "MEASURED", "success_rate_delta": delta,
                           "mean_regret_before": avant.get("mean_regret"),
                           "mean_regret_after": apres.get("mean_regret"),
                           "decisions_after": apres["decisions"],
                           "decisions_before": avant.get("decisions")}
        if delta is not None and delta < -SEUIL_REGRESSION:
            rec["verification"]["status"] = "regression"
            return self.rollback(proposal_id, by="canary",
                                 reason=f"réussite {delta:+.0%} pendant la fenêtre canari", _rec=rec)
        rec["verification"]["status"] = "ok"
        return self._transition(rec, "verified", by="system",
                                note="mesuré" if delta is not None else "mesuré, sans base de comparaison")

    def rollback(self, proposal_id: str, *, by: str, reason: str,
                 _rec: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        rec = _rec or self.get(proposal_id)
        if rec["status"] not in ("applied", "verified"):
            raise TransitionInterdite("seul un changement appliqué se défait")
        precedente = rec["application"]["previous_version"]
        self._policies.activate(precedente, approved_by=f"rollback:{by}")
        rec["rollback"] = {"at": time.time(), "by": by, "reason": reason,
                           "restored_version": precedente}
        return self._transition(rec, "rolled_back", by=by, note=reason)

    def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(topic, payload, severity="info")
        except Exception:
            logger.debug("événement d'évolution non émis", exc_info=True)


def _mesure_sous(decisions: list[dict[str, Any]], version: int, *, fenetre: int = 50) -> dict[str, Any]:
    """Réussite et regret moyen des décisions jugées prises sous `version`."""
    sous = [d for d in decisions
            if d.get("policy_version") == version and (d.get("outcome") or {}).get("success") is not None
            and d.get("kind") in ("primary", "retry", "cloud_fallback")][:fenetre]
    regrets = [d["outcome"]["regret"]["regret"] for d in sous
               if (d["outcome"].get("regret") or {}).get("regret") is not None]
    return {"policy_version": version, "decisions": len(sous),
            "success_rate": round(sum(1 for d in sous if d["outcome"]["success"]) / len(sous), 3) if sous else None,
            "mean_regret": round(sum(regrets) / len(regrets), 3) if regrets else None}


__all__ = ["IntelligenceEvolution", "MIN_CANARI", "MIN_REJEU", "TransitionInterdite",
           "aegis_gate_reel", "rejouer_politique"]
