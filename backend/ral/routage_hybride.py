"""Routage hybride local/cloud des missions et des objectifs (2026-10-16).

## Le constat

Missions et objectifs (Autonomous) passent par le même exécuteur de tâches
(`RealTaskExecutor`), et le cloud y était câblé (§9.4) : Hermes Agent,
OpenRouter `:free`, accord Aegis par envoi, repli cloud → local. Mais la
seule règle de montée était **figée** dans le routeur : le cloud seulement
quand aucun modèle local ne convient. Aucun réglage ne permettait de
préférer le cloud pour une tâche de raisonnement, de l'interdire pour une
mission sensible, ni de refuser un repli local que l'opérateur aurait
écarté — et l'interface n'avait aucun moyen de nommer un modèle cloud pour
une exécution.

## Ce que ce module est, et n'est pas

Une **politique** : des réglages lus (défauts `config/routage_hybride.yaml`,
réglages de l'opérateur dans la racine d'état) et une fonction pure,
`choisir`, qui dit au routeur existant s'il **peut** et s'il **doit
préférer** le cloud pour une tâche. Ce n'est pas un décideur de plus : le
classement des modèles reste au routeur, l'arbitrage à `ral/arbitrage.py`,
le consentement à Aegis, l'ouverture d'un fournisseur à `cloud_par_agent`.
Aucune stratégie ne contourne ces portes ; « cloud d'abord » sans clé, sans
quota ou sans accord retombe sur le local, ou échoue en le disant si le
repli est désactivé.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml

logger = logging.getLogger("hermes_os.ral.routage_hybride")

FICHIER_DEFAUTS = Path(__file__).resolve().parents[2] / "config" / "routage_hybride.yaml"
NOM_REGLAGES = "routage_hybride.json"

STRATEGIES = ("local_uniquement", "local_d_abord", "hybride", "cloud_d_abord")
#: Les types de tâche du routeur (`model_intelligence_models.TaskType`).
TYPES_TACHE = ("code_generation", "code_review", "debug", "refactor", "analysis", "chat",
               "documentation", "optimization", "reasoning", "general")


class PolitiqueInvalide(ValueError):
    """Un réglage refusé, avec la raison."""


@dataclass(frozen=True)
class Politique:
    strategie: str = "local_d_abord"
    repli_local: bool = True
    types_cloud: tuple[str, ...] = ("reasoning", "analysis")
    complexite_min: float = 0.8
    contexte_min: int = 0
    modele_cloud: str = ""

    def en_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["types_cloud"] = list(self.types_cloud)
        return d


@dataclass(frozen=True)
class Preference:
    """Ce qu'une exécution demande pour elle-même (`metadata["routage"]`)."""
    strategie: str = ""
    modele: str = ""

    @property
    def vide(self) -> bool:
        return not (self.strategie or self.modele)


@dataclass(frozen=True)
class Choix:
    autoriser_cloud: bool
    preferer_cloud: bool
    modele_cloud: str = ""
    strategie: str = ""
    raisons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def raison(self) -> str:
        return " ; ".join(self.raisons)


def valider(brut: dict[str, Any]) -> Politique:
    """Une `Politique` depuis un dict, ou `PolitiqueInvalide` dit."""
    if not isinstance(brut, dict):
        raise PolitiqueInvalide("la politique doit être un objet")
    regles = brut.get("regles_hybride") or {}
    strategie = str(brut.get("strategie", "local_d_abord"))
    if strategie not in STRATEGIES:
        raise PolitiqueInvalide(f"stratégie inconnue {strategie!r} ({', '.join(STRATEGIES)})")
    types = brut.get("types_cloud", regles.get("types", ["reasoning", "analysis"]))
    if not isinstance(types, (list, tuple)) or any(str(t) not in TYPES_TACHE for t in types):
        raise PolitiqueInvalide(f"types de tâche inconnus : {types!r}")
    try:
        complexite = float(brut.get("complexite_min", regles.get("complexite_min", 0.8)))
        contexte = int(brut.get("contexte_min", regles.get("contexte_min", 0)))
    except (TypeError, ValueError):
        raise PolitiqueInvalide("complexité et contexte doivent être des nombres") from None
    if not 0.0 <= complexite <= 1.0:
        raise PolitiqueInvalide("complexite_min doit être entre 0 et 1")
    if not 0 <= contexte <= 2_000_000:
        raise PolitiqueInvalide("contexte_min doit être entre 0 et 2 000 000 jetons")
    repli = brut.get("repli_local", True)
    if not isinstance(repli, bool):
        raise PolitiqueInvalide("repli_local doit être vrai ou faux")
    modele = str(brut.get("modele_cloud") or "").strip()
    if modele and not _est_un_modele_cloud(modele):
        raise PolitiqueInvalide(f"{modele!r} ne nomme pas un modèle cloud (« openrouter:<id>:free »)")
    return Politique(strategie=strategie, repli_local=repli, types_cloud=tuple(str(t) for t in types),
                     complexite_min=complexite, contexte_min=contexte, modele_cloud=modele)


def _est_un_modele_cloud(modele: str) -> bool:
    from backend.ral import cloud_par_agent

    return cloud_par_agent.est_cloud(modele)


def _fichier_reglages() -> Path:
    from backend.core.etat import racine

    return racine() / "config" / NOM_REGLAGES


_verrou = threading.Lock()


def politique() -> Politique:
    """La politique en vigueur : réglages de l'opérateur, sinon défauts.

    Un fichier de réglages illisible ne fait pas tomber les exécutions : il
    est signalé et les défauts livrés servent — ceux-ci n'ouvrent jamais
    plus que le comportement d'avant (`local_d_abord`).
    """
    try:
        chemin = _fichier_reglages()
        if chemin.is_file():
            return valider(json.loads(chemin.read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001 — dit, puis défauts
        logger.warning("réglages de routage illisibles (%s) : défauts livrés", exc)
    return defauts()


def defauts() -> Politique:
    try:
        return valider(yaml.safe_load(FICHIER_DEFAUTS.read_text(encoding="utf-8")) or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("défauts de routage illisibles (%s) : local d'abord", exc)
        return Politique()


def enregistrer(brut: dict[str, Any]) -> Politique:
    """Valider puis écrire les réglages de l'opérateur (écriture atomique)."""
    nouvelle = valider(brut)
    from backend.core.ecriture_atomique import ecrire_texte

    with _verrou:
        chemin = _fichier_reglages()
        chemin.parent.mkdir(parents=True, exist_ok=True)
        ecrire_texte(chemin, json.dumps(nouvelle.en_dict(), ensure_ascii=False, indent=2))
    return nouvelle


def reinitialiser() -> Politique:
    with _verrou:
        _fichier_reglages().unlink(missing_ok=True)
    return defauts()


def preference(brute: Any) -> Preference:
    """La préférence d'une exécution, validée. Lève `PolitiqueInvalide`."""
    if not brute:
        return Preference()
    if not isinstance(brute, dict):
        raise PolitiqueInvalide("routage : un objet {strategie, modele} est attendu")
    strategie = str(brute.get("strategie") or "").strip()
    if strategie and strategie not in STRATEGIES:
        raise PolitiqueInvalide(f"stratégie inconnue {strategie!r}")
    modele = str(brute.get("modele") or "").strip()
    if len(modele) > 200:
        raise PolitiqueInvalide("nom de modèle trop long")
    return Preference(strategie=strategie, modele=modele)


def modele_explicite_cloud(pref: Preference) -> bool:
    return bool(pref.modele) and _est_un_modele_cloud(pref.modele)


def choisir(pol: Politique, *, task_type: str, complexite: float,
            contexte_requis: Optional[int] = None,
            pref: Optional[Preference] = None) -> Choix:
    """Le cloud est-il permis, et préféré, pour cette tâche ?

    Fonction pure : aucun appel réseau, aucune lecture de clé. Que le cloud
    puisse réellement servir (clé, quota, accord) se décide plus loin, par
    les portes qui existent déjà.
    """
    pref = pref or Preference()
    strategie = pref.strategie or pol.strategie
    raisons = [f"stratégie {strategie}" + (" (choisie pour cette exécution)" if pref.strategie else "")]
    if pref.modele:
        if modele_explicite_cloud(pref):
            return Choix(True, True, pref.modele, strategie,
                         tuple(raisons + [f"modèle cloud choisi : {pref.modele}"]))
        # Un modèle local nommé : pas de cloud, sauf repli explicite ailleurs.
        return Choix(False, False, "", strategie,
                     tuple(raisons + [f"modèle local choisi : {pref.modele}"]))
    if strategie == "local_uniquement":
        return Choix(False, False, "", strategie, tuple(raisons))
    if strategie == "cloud_d_abord":
        return Choix(True, True, pol.modele_cloud, strategie, tuple(raisons))
    if strategie == "hybride":
        if task_type in pol.types_cloud:
            raisons.append(f"type {task_type} envoyé au cloud")
        elif complexite >= pol.complexite_min:
            raisons.append(f"complexité {complexite:.2f} ≥ {pol.complexite_min:.2f}")
        elif pol.contexte_min and (contexte_requis or 0) >= pol.contexte_min:
            raisons.append(f"contexte {contexte_requis} ≥ {pol.contexte_min} jetons")
        else:
            raisons.append("aucune règle hybride ne s'applique : local d'abord")
            return Choix(True, False, pol.modele_cloud, strategie, tuple(raisons))
        return Choix(True, True, pol.modele_cloud, strategie, tuple(raisons))
    # local_d_abord : le cloud seulement si aucun modèle local ne convient.
    return Choix(True, False, pol.modele_cloud, strategie, tuple(raisons))


__all__ = ["Choix", "Politique", "PolitiqueInvalide", "Preference", "STRATEGIES", "TYPES_TACHE",
           "choisir", "defauts", "enregistrer", "modele_explicite_cloud", "politique",
           "preference", "reinitialiser", "valider"]
