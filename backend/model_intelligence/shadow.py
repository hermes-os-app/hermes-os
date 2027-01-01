"""Routage *shadow* : faire tourner une alternative à côté, sans toucher la production.

## Ce que c'est

Après une exécution de production, une alternative du même classement
reçoit **le même prompt de tâche** en complétion simple, hors outils, et sa
durée, ses jetons et son débit sont journalisés à côté de la décision
(`intel_shadow`). C'est la seule façon d'obtenir un contrefactuel
**mesuré** : le regret s'en sert quand il existe (`regret.py`,
`shadow_measured`).

## Ce que ce n'est pas

* **Pas une décision.** Le résultat d'un shadow n'est jamais rendu à la
  mission, n'écrit aucun fichier, ne change aucun statut. Il n'a aucun
  chemin vers la production : il ne reçoit ni workspace, ni outils.
* **Pas systématique.** Désactivé par défaut. Activé, il ne part que si :
  l'ordonnanceur de baux n'a **aucun** bail actif (llama-server ne bascule
  pas sous un bail, §9.1 — un shadow ne coupe jamais une mission), le
  plafond horaire et journalier n'est pas atteint, l'échantillonnage le
  retient, et `ResourceManager` admet le modèle (le bail est demandé sans
  attente ; un refus annule le shadow).
* **Pas comparable à un tour d'agent.** La production missionnelle passe
  par Hermes Agent, avec outils ; le shadow est une complétion nue. Sa
  durée n'est donc comparée à celle de la production (`comparable`) que
  quand la production n'était pas un tour d'agent. Sinon il documente le
  débit de l'alternative, sans prétendre qu'elle aurait fait la tâche.
"""

from __future__ import annotations

import logging
import random
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger("hermes_os.model_intelligence.shadow")


@dataclass
class ShadowPolicy:
    enabled: bool = False
    sample_rate: float = 0.2
    max_per_hour: int = 2
    max_per_day: int = 10
    timeout_s: float = 120.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ShadowController:
    def __init__(self, store: Any, *, policy: Optional[ShadowPolicy] = None,
                 machine_idle: Optional[Callable[[], bool]] = None,
                 runner: Optional[Callable[[str, str, float], dict[str, Any]]] = None,
                 rng: Optional[random.Random] = None) -> None:
        self._store = store
        self.policy = policy or ShadowPolicy()
        self._machine_idle = machine_idle or _aucun_bail_actif
        self._runner = runner or _completion_sous_bail
        self._rng = rng or random.Random()
        self._lancements: deque[float] = deque(maxlen=1000)
        self._lock = threading.Lock()
        self._en_cours = False

    def configure(self, **champs: Any) -> ShadowPolicy:
        for nom, valeur in champs.items():
            if hasattr(self.policy, nom) and valeur is not None:
                setattr(self.policy, nom, type(getattr(self.policy, nom))(valeur))
        return self.policy

    def _sous_plafond(self) -> bool:
        maintenant = time.time()
        heure = sum(1 for t in self._lancements if maintenant - t < 3600)
        jour = sum(1 for t in self._lancements if maintenant - t < 86400)
        return heure < self.policy.max_per_hour and jour < self.policy.max_per_day

    def eligibility(self) -> dict[str, Any]:
        return {"enabled": self.policy.enabled, "under_budget": self._sous_plafond(),
                "machine_idle": bool(self._machine_idle()), "busy": self._en_cours}

    def consider(self, decision: Any, donnees: dict[str, Any], sortie: dict[str, Any]) -> Optional[str]:
        """Planifier un shadow pour cette décision, si toutes les conditions
        tiennent. Rend l'identifiant du shadow, ou `None`."""
        if not self.policy.enabled or donnees.get("kind") not in ("primary", "retry"):
            return None
        with self._lock:
            if self._en_cours or not self._sous_plafond():
                return None
            if self._rng.random() > self.policy.sample_rate:
                return None
            alternative = _choisir_alternative(donnees, sortie.get("executed_model"))
            if alternative is None or not self._machine_idle():
                return None
            self._en_cours = True
            self._lancements.append(time.time())
        shadow_id = uuid.uuid4().hex[:16]
        prompt = ((donnees.get("task") or {}).get("title") or "")[:2000]
        comparable = (sortie.get("executed_runtime") or "") not in ("hermes-agent", "")
        enregistrement = {"shadow_id": shadow_id, "decision_id": donnees["decision_id"],
                          "created_at": time.time(), "model": alternative, "status": "scheduled",
                          "experimental": True, "comparable": comparable,
                          "production_model": sortie.get("executed_model"),
                          "production_duration_ms": sortie.get("duration_ms")}
        self._store.save_shadow(enregistrement)
        threading.Thread(target=self._executer, args=(enregistrement, prompt),
                         name=f"shadow-{shadow_id}", daemon=True).start()
        return shadow_id

    def run_now(self, decision_id: str, model: str) -> dict[str, Any]:
        """Déclenchement explicite par l'opérateur, mêmes gardes sauf
        l'échantillonnage. Synchrone : l'appelant attend le résultat."""
        if not self.policy.enabled:
            return {"status": "refused", "reason": "shadow désactivé"}
        if not self._machine_idle():
            return {"status": "refused", "reason": "un bail est actif — la production passe d'abord"}
        donnees = self._store.decision(decision_id)
        if donnees is None:
            return {"status": "refused", "reason": "décision inconnue"}
        with self._lock:
            if self._en_cours or not self._sous_plafond():
                return {"status": "refused", "reason": "plafond atteint ou shadow en cours"}
            self._en_cours = True
            self._lancements.append(time.time())
        sortie = donnees.get("outcome") or {}
        enregistrement = {"shadow_id": uuid.uuid4().hex[:16], "decision_id": decision_id,
                          "created_at": time.time(), "model": model, "status": "scheduled",
                          "experimental": True,
                          "comparable": (sortie.get("executed_runtime") or "") not in ("hermes-agent", ""),
                          "production_model": sortie.get("executed_model"),
                          "production_duration_ms": sortie.get("duration_ms")}
        self._store.save_shadow(enregistrement)
        return self._executer(enregistrement, ((donnees.get("task") or {}).get("title") or "")[:2000])

    def _executer(self, enregistrement: dict[str, Any], prompt: str) -> dict[str, Any]:
        try:
            enregistrement["status"] = "running"
            self._store.save_shadow(enregistrement)
            resultat = self._runner(enregistrement["model"], prompt, self.policy.timeout_s)
            enregistrement.update(resultat)
            enregistrement["status"] = resultat.get("status", "completed")
        except Exception as exc:
            enregistrement.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}"})
        finally:
            with self._lock:
                self._en_cours = False
            enregistrement["finished_at"] = time.time()
            self._store.save_shadow(enregistrement)
        return enregistrement


def _choisir_alternative(donnees: dict[str, Any], execute: Optional[str]) -> Optional[str]:
    """La meilleure alternative **sur la frontière de Pareto** qui n'a pas
    servi ; à défaut, la mieux classée."""
    candidats = [c for c in donnees.get("candidates") or [] if c.get("model_id") != execute]
    if not candidats:
        return None
    front = set((donnees.get("pareto") or {}).get("frontier") or [])
    sur_front = [c for c in candidats if c["model_id"] in front]
    return max(sur_front or candidats, key=lambda c: c.get("score", 0.0))["model_id"]


def _aucun_bail_actif() -> bool:
    try:
        from backend.runtime.execution_lease import get_execution_scheduler

        return not get_execution_scheduler().etat()["actifs"]
    except Exception:
        return False


def _completion_sous_bail(model: str, prompt: str, timeout_s: float) -> dict[str, Any]:
    """Une complétion nue, sous un bail **sans attente** : si l'admission
    refuse, le shadow n'a pas lieu."""
    import asyncio

    from backend.connectors.inference_client import build_inference_client, resolved_backend_for
    from backend.core.config import get_settings
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler, porter

    settings = get_settings()
    ordo = get_execution_scheduler()
    try:
        bail = ordo.accorder(source="shadow", model=model, num_ctx=8192,
                             runtime_id=resolved_backend_for(settings, model),
                             attente_s=0, si_refus="refuser",
                             raison="shadow expérimental — hors production")
    except BailRefuse as exc:
        return {"status": "refused", "reason": f"admission refusée : {exc}"}
    try:
        async def _appel() -> Any:
            client = build_inference_client(settings, timeout=timeout_s, default_num_ctx=8192)
            try:
                return await client.chat([{"role": "user", "content": prompt}], model=model)
            finally:
                await client.aclose()

        debut = time.perf_counter()
        reponse = asyncio.run(porter(bail, _appel()))
        duree = (time.perf_counter() - debut) * 1000.0
        contenu = getattr(reponse, "content", "") or ""
        meta = getattr(reponse, "metadata", {}) or {}
        jetons = int(meta.get("completion_tokens") or 0)
        return {"status": "completed", "duration_ms": round(duree, 1),
                "completion_tokens": jetons or None,
                "tokens_per_second": round(jetons / (duree / 1000.0), 2) if jetons and duree else None,
                "success": bool(contenu.strip()), "success_basis": "complétion non vide (hors outils)",
                "result_chars": len(contenu)}
    finally:
        ordo.liberer(bail)


__all__ = ["ShadowController", "ShadowPolicy"]
