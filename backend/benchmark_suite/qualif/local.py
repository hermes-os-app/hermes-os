"""Ce qui est propre à cette machine : où vivent les environnements et les
données des benchmarks, quelles licences l'opérateur a acceptées, quels
seuils et budgets il a surchargés.

Hors du dépôt (HOS-215) : `<racine d'état>/qualif/` pour les environnements
et les données, `<racine d'état>/config/qualif_local.json` pour les choix.
Rien ici n'est téléchargé ni créé au démarrage : la préparation est un
geste explicite (preparation.py).
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

_verrou = threading.Lock()


def racine_qualif() -> Path:
    from backend.core import etat

    return etat.racine() / "qualif"


def dossier_env(nom: str) -> Path:
    return racine_qualif() / "envs" / nom


def dossier_donnees(benchmark: str) -> Path:
    return racine_qualif() / "donnees" / benchmark


def dossier_artefacts(execution_id: str) -> Path:
    return racine_qualif() / "artefacts" / execution_id


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("config", "qualif_local.json")


def lire() -> dict[str, Any]:
    f = _fichier()
    if not f.is_file():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def _ecrire(donnees: dict[str, Any]) -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(donnees, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def licence_acceptee(benchmark: str) -> Optional[dict[str, Any]]:
    """L'acceptation de l'opérateur pour un benchmark aux droits ambigus,
    ou None. Une acceptation porte sa raison et sa date : « clarifié »
    n'est pas un booléen qu'on coche sans rien dire."""
    return (lire().get("licences_acceptees") or {}).get(benchmark)


def accepter_licence(benchmark: str, raison: str) -> dict[str, Any]:
    if not raison.strip():
        raise ValueError("une acceptation de licence exige une raison écrite")
    with _verrou:
        d = lire()
        entree = {"raison": raison.strip(), "le": time.strftime("%Y-%m-%dT%H:%M:%S")}
        d.setdefault("licences_acceptees", {})[benchmark] = entree
        _ecrire(d)
        return entree


def retirer_licence(benchmark: str) -> bool:
    with _verrou:
        d = lire()
        if benchmark not in (d.get("licences_acceptees") or {}):
            return False
        del d["licences_acceptees"][benchmark]
        _ecrire(d)
        return True


def seuils_surcharges() -> dict[str, dict[str, float]]:
    """`{role_id: {cle_exigence: seuil}}` — la clé est `Exigence.cle`."""
    return lire().get("seuils") or {}


def poser_seuil(role: str, cle: str, valeur: float, raison: str) -> None:
    if not raison.strip():
        raise ValueError("un seuil modifié exige une raison écrite")
    with _verrou:
        d = lire()
        d.setdefault("seuils", {}).setdefault(role, {})[cle] = float(valeur)
        d.setdefault("journal_seuils", []).append({
            "role": role, "cle": cle, "valeur": float(valeur), "raison": raison.strip(),
            "le": time.strftime("%Y-%m-%dT%H:%M:%S")})
        _ecrire(d)


def budgets_surcharges() -> dict[str, Any]:
    """`{"campagne_s": float, "benchmarks": {id: {"total_s", "par_item_s"}}}`."""
    return lire().get("budgets") or {}
