"""La politique de score : une seule source pour les poids qui classent les modèles.

## Le défaut que ce module ferme

Avant lui, trois endroits possédaient des poids de score de modèle :

* `PerformanceAnalyzer.compute_model_score` — 30/20/25/15/10 écrits en dur,
  la seule formule qui décidait vraiment du routage ;
* `ModelProfile.overall_score` — les mêmes poids recopiés, mais appliqués à
  d'autres données (courbe de vitesse linéaire, pas d'historique), si bien
  que le Cockpit et `ModelEvolutionAdapter` pouvaient classer autrement que
  le routeur ;
* `ModelEvolutionAdapter.update_weights` — des poids « appris » rangés dans
  un dictionnaire privé **que rien ne lisait** : l'Évolution modifiait des
  poids qui ne servaient à rien.

Désormais les poids vivent dans une `ScoringPolicy` versionnée. Il n'y en a
qu'une **active** à la fois ; `PerformanceAnalyzer` la lit à chaque calcul,
et c'est elle que le Cockpit, le routeur, le classement et l'Évolution
partagent.

## Le chemin d'un changement de poids

    proposition (PROPOSED)
      → preuve (rejeu sur les décisions réellement journalisées)
      → validation (Aegis + bornes)
      → approbation humaine
      → politique active (ACTIVE) ; la précédente passe RETIRED

Aucun poids ne change sans laisser une version, une provenance et une
raison. Revenir en arrière, c'est réactiver une version antérieure — jamais
réécrire l'historique.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

logger = logging.getLogger("hermes_os.model_intelligence.scoring_policy")

#: Les cinq facteurs du score général. L'ordre n'a pas de sens ; la liste
#: fermée en a un : une politique qui nommerait un sixième facteur serait
#: lue par personne.
FACTEURS: tuple[str, ...] = ("quality", "speed", "reliability",
                             "resource_efficiency", "benchmark")

#: Les poids historiques (HOS-065), seule définition du dépôt.
DEFAULT_WEIGHTS: dict[str, float] = {
    "quality": 0.30,
    "speed": 0.20,
    "reliability": 0.25,
    "resource_efficiency": 0.15,
    "benchmark": 0.10,
}

#: Bornes d'un poids proposé. Un facteur ramené à zéro disparaîtrait du
#: classement sans que personne ne l'ait décidé explicitement ; un facteur
#: au-delà de 0,60 ferait d'un seul signal le routeur entier.
POIDS_MIN = 0.05
POIDS_MAX = 0.60

#: Ce que vaut un facteur **non mesuré** dans la somme pondérée. 0,5 dit
#: « je ne sais pas » ; 0 dirait « mauvais ». La règle NOT_MEASURED ≠ 0
#: appliquée au score : un modèle jamais chronométré n'est pas lent.
NEUTRE = 0.5


class PolitiqueInvalide(ValueError):
    """Des poids qui ne peuvent pas devenir une politique."""


def valider_poids(poids: dict[str, float]) -> dict[str, float]:
    """Rend les poids normalisés (somme 1), ou lève `PolitiqueInvalide`.

    Les bornes s'appliquent **avant** normalisation et ne sont pas
    silencieusement corrigées : un poids hors bornes est une proposition
    à refuser, pas à arrondir — l'ancien `update_weights` clampait sans le
    dire, et la proposition enregistrée n'était plus celle appliquée.
    """
    inconnus = set(poids) - set(FACTEURS)
    manquants = set(FACTEURS) - set(poids)
    if inconnus or manquants:
        raise PolitiqueInvalide(
            f"facteurs attendus {FACTEURS} — inconnus {sorted(inconnus)}, "
            f"manquants {sorted(manquants)}")
    for nom, valeur in poids.items():
        if not isinstance(valeur, (int, float)) or not (POIDS_MIN <= float(valeur) <= POIDS_MAX):
            raise PolitiqueInvalide(
                f"poids {nom}={valeur!r} hors bornes [{POIDS_MIN}, {POIDS_MAX}]")
    total = sum(float(v) for v in poids.values())
    return {nom: round(float(poids[nom]) / total, 6) for nom in FACTEURS}


@dataclass
class ScoringPolicy:
    """Une version de poids, avec ce qui l'a fait naître."""

    version: int
    weights: dict[str, float]
    status: str = "active"           # proposed | active | retired | rejected
    provenance: str = "builtin"      # builtin | evolution | operator
    reason: str = ""
    created_at: float = field(default_factory=time.time)
    activated_at: Optional[float] = None
    approved_by: str = ""
    parent_version: Optional[int] = None
    #: La preuve attachée à la proposition : rejeu, échantillon, verdict.
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


#: La politique intégrée : version 0, jamais persistée, toujours connue.
POLITIQUE_INTEGREE = ScoringPolicy(
    version=0, weights=dict(DEFAULT_WEIGHTS), status="active",
    provenance="builtin",
    reason="poids historiques HOS-065 (qualité 30, fiabilité 25, vitesse 20, "
           "efficacité 15, banc 10)")


# ── Le fournisseur de politique active ────────────────────────────────
#
# Un seul point d'entrée, que `PerformanceAnalyzer` consulte quand on ne lui
# en a pas donné d'autre. Par défaut : la politique intégrée. Le démarrage
# (`routes._get_analyzer`) y branche le magasin persistant. Les tests qui
# construisent un analyseur nu restent donc hermétiques.

_fournisseur_lock = threading.Lock()
_fournisseur: Callable[[], ScoringPolicy] = lambda: POLITIQUE_INTEGREE


def installer_fournisseur(fournisseur: Optional[Callable[[], ScoringPolicy]]) -> None:
    """Brancher (ou débrancher avec `None`) la source de la politique active."""
    global _fournisseur
    with _fournisseur_lock:
        _fournisseur = fournisseur or (lambda: POLITIQUE_INTEGREE)


def politique_active() -> ScoringPolicy:
    """La politique en vigueur. Ne lève jamais : une base illisible rend
    la politique intégrée et le journalise, plutôt que de faire tomber un
    routage sur une question de poids."""
    try:
        return _fournisseur()
    except Exception:
        logger.warning("politique de score illisible — poids intégrés utilisés",
                       exc_info=True)
        return POLITIQUE_INTEGREE


class ScoringPolicyStore:
    """Les versions de politique, persistées dans le magasin d'intelligence.

    Le cache de la politique active est relu au plus une fois par
    `_TTL_S` : le routage interroge la politique à chaque score, et une
    requête SQLite par candidat et par tâche coûterait plus que le score.
    """

    _TTL_S = 5.0

    def __init__(self, store: Any) -> None:
        self._store = store
        self._lock = threading.RLock()
        self._cache: Optional[ScoringPolicy] = None
        self._cache_at = 0.0

    # ── lecture ────────────────────────────────────────────────────
    def active(self) -> ScoringPolicy:
        with self._lock:
            if self._cache is not None and time.monotonic() - self._cache_at < self._TTL_S:
                return self._cache
            rows = [p for p in self._store.policies() if p["status"] == "active"]
            policy = _depuis_ligne(rows[-1]) if rows else POLITIQUE_INTEGREE
            self._cache, self._cache_at = policy, time.monotonic()
            return policy

    def get(self, version: int) -> Optional[ScoringPolicy]:
        if version == 0:
            return POLITIQUE_INTEGREE
        ligne = self._store.policy(version)
        return _depuis_ligne(ligne) if ligne else None

    def history(self) -> list[ScoringPolicy]:
        return [POLITIQUE_INTEGREE] + [_depuis_ligne(p) for p in self._store.policies()]

    # ── écriture ───────────────────────────────────────────────────
    def propose(self, weights: dict[str, float], *, provenance: str, reason: str,
                evidence: Optional[dict[str, Any]] = None) -> ScoringPolicy:
        """Enregistrer une proposition. Elle ne change **rien** au routage
        tant qu'elle n'est pas activée."""
        normalises = valider_poids(weights)
        parent = self.active().version
        with self._lock:
            version = self._store.next_policy_version()
            policy = ScoringPolicy(
                version=version, weights=normalises, status="proposed",
                provenance=provenance, reason=reason, parent_version=parent,
                evidence=dict(evidence or {}))
            self._store.save_policy(policy.to_dict())
        return policy

    def attach_evidence(self, version: int, evidence: dict[str, Any]) -> None:
        ligne = self._store.policy(version)
        if ligne is None:
            raise KeyError(version)
        ligne["evidence"] = {**(ligne.get("evidence") or {}), **evidence}
        self._store.save_policy(ligne)

    def activate(self, version: int, *, approved_by: str) -> ScoringPolicy:
        """Rendre une version active ; la précédente passe `retired`.

        `approved_by` est obligatoire et non vide : une activation sans
        approbateur nommé est exactement ce que ce module existe à empêcher.
        La version 0 (intégrée) peut être « réactivée » : cela retire toute
        version persistée active, ce qui est le retour aux poids d'origine.
        """
        if not (approved_by or "").strip():
            raise PolitiqueInvalide("une activation exige un approbateur nommé")
        with self._lock:
            for ligne in self._store.policies():
                if ligne["status"] == "active":
                    ligne["status"] = "retired"
                    self._store.save_policy(ligne)
            if version != 0:
                ligne = self._store.policy(version)
                if ligne is None:
                    raise KeyError(version)
                if ligne["status"] == "rejected":
                    raise PolitiqueInvalide(f"version {version} rejetée — non activable")
                ligne["status"] = "active"
                ligne["activated_at"] = time.time()
                ligne["approved_by"] = approved_by
                self._store.save_policy(ligne)
            self._cache = None
        return self.active()

    def reject(self, version: int, *, reason: str) -> None:
        ligne = self._store.policy(version)
        if ligne is None:
            raise KeyError(version)
        if ligne["status"] == "active":
            raise PolitiqueInvalide("la politique active ne se rejette pas — en activer une autre")
        ligne["status"] = "rejected"
        ligne["evidence"] = {**(ligne.get("evidence") or {}), "rejet": reason}
        self._store.save_policy(ligne)


def _depuis_ligne(ligne: dict[str, Any]) -> ScoringPolicy:
    return ScoringPolicy(
        version=int(ligne["version"]), weights=dict(ligne["weights"]),
        status=ligne.get("status", "proposed"), provenance=ligne.get("provenance", ""),
        reason=ligne.get("reason", ""), created_at=float(ligne.get("created_at") or 0.0),
        activated_at=ligne.get("activated_at"), approved_by=ligne.get("approved_by", ""),
        parent_version=ligne.get("parent_version"), evidence=dict(ligne.get("evidence") or {}),
    )


__all__ = [
    "DEFAULT_WEIGHTS", "FACTEURS", "NEUTRE", "POIDS_MAX", "POIDS_MIN",
    "POLITIQUE_INTEGREE", "PolitiqueInvalide", "ScoringPolicy", "ScoringPolicyStore",
    "installer_fournisseur", "politique_active", "valider_poids",
]
