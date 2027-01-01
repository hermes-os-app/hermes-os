"""La Factory propose ses propres réglages de conduite ; l'opérateur décide (proposition 12 du 2026-11-11).

`config/factory_conduite.yaml` a été écrit le 2026-11-11 d'après un seul banc lu à la main : aucune de ses valeurs n'est
jugée par un run complet. Plutôt que de les corriger encore à la main, la Factory lit ce qu'elle a consigné
(`telemetrie.py`, et les interventions de son registre) et propose un changement chiffré, comme elle le fait pour les
pièges après une réparation (`apprentissage.py`). Rien ne s'applique seul : un réglage accepté va dans une surcouche de
l'état de Hermes OS (`conduite-appliquee.yaml`, lue par `conduite._charger`), jamais dans le fichier versionné.

Trois signaux, chacun avec son seuil et son minimum d'observations, parce qu'un appel isolé ne dit rien d'un réglage :

- **Réflexion saturée** : une part des appels d'une classe sur un modèle se termine au plafond (`fin = length`) alors que
  le modèle réfléchissait encore. Le plafond de réflexion coupe une décision : il monte.
- **Écriture saturée** : même fin, en écrivant. Le livrable est tronqué, donc souvent illisible : la sortie monte.
- **Débit** : la médiane mesurée s'écarte de la valeur déclarée ; les délais se calculent sur la valeur déclarée tant
  que le backend n'a pas mesuré, donc après chaque redémarrage.

Les sorties illisibles sans saturation ne se corrigent pas par un budget : elles sont rapportées comme constat, sans
changement proposé.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import time
from pathlib import Path
from typing import Any

import yaml

from backend.factory import conduite, telemetrie

logger = logging.getLogger("hermes_os.factory.autoreglage")

FENETRE_S = 14 * 86_400
#: Une proposition demande au moins ces observations, et cette part de saturation.
APPELS_MIN = 5
PART_SATUREE = 0.2
#: Écart relatif du débit mesuré à la valeur déclarée au-delà duquel les délais se calculent faux.
ECART_DEBIT = 0.25
APPELS_MIN_DEBIT = 10
INTERVENTIONS_MIN = 4
PART_ILLISIBLE = 0.25
#: Un plafond monte de moitié, jamais au-delà des bornes que `conduite.pour` applique de toute façon.
HAUSSE = 1.5


def fichier_applique() -> Path:
    from backend.core import etat

    return etat.chemin("factory", "conduite-appliquee.yaml")


def _fichier_decisions() -> Path:
    from backend.core import etat

    return etat.chemin("factory", "conduite-decisions.json")


def _decisions() -> dict[str, dict[str, Any]]:
    try:
        return json.loads(_fichier_decisions().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ecrire_decisions(d: dict[str, dict[str, Any]]) -> None:
    f = _fichier_decisions()
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    provisoire.replace(f)


def _arrondi(v: float) -> int:
    return int(math.ceil(v / 100.0) * 100)


def _identifiant(chemin: tuple[str, ...], valeur: Any) -> str:
    return "cond_" + hashlib.sha256(json.dumps([list(chemin), valeur]).encode()).hexdigest()[:12]


def _proposition(chemin: tuple[str, ...], actuel: Any, valeur: Any, raison: str, mesure: dict[str, Any]) -> dict:
    return {"id": _identifiant(chemin, valeur), "chemin": list(chemin), "actuel": actuel, "propose": valeur,
            "raison": raison, "mesure": mesure}


def calculer(*, store: Any = None, depuis: float | None = None) -> list[dict[str, Any]]:
    """Les propositions que la télémétrie et le registre justifient aujourd'hui, avant toute décision."""
    depuis = time.time() - FENETRE_S if depuis is None else depuis
    par_classe: dict[tuple[str, str], dict[str, Any]] = {}
    for a in telemetrie.appels(depuis=depuis, limite=100_000):
        if a["nature"] or not a["modele"] or not a["role"]:
            continue
        c = conduite.pour(a["role"], a["modele"])
        # Seuls comptent les appels servis sous le réglage en place : une hausse acceptée ne se repropose pas sur les
        # saturations qui l'ont justifiée.
        if (a["plafond_raisonnement"], a["plafond_sortie"]) != (c.raisonnement, c.sortie_totale):
            continue
        g = par_classe.setdefault((c.classe, a["modele"]),
                                  {"appels": 0, "satures_reflexion": 0, "satures_ecriture": 0, "roles": []})
        g["appels"] += 1
        if a["fin"] == "length":
            g["satures_reflexion" if a["derniere_sortie"] == "reflexion" else "satures_ecriture"] += 1
        g["roles"].append(a["role"])
    sortie: list[dict[str, Any]] = []
    for (classe, modele), g in sorted(par_classe.items()):
        if g["appels"] < APPELS_MIN:
            continue
        c = conduite.pour(g["roles"][0], modele)
        mesure = {k: g[k] for k in ("appels", "satures_reflexion", "satures_ecriture")} | {"roles": sorted(set(g["roles"]))}
        if g["satures_reflexion"] / g["appels"] >= PART_SATUREE and c.raisonnement < conduite.RAISONNEMENT_MAX:
            v = min(conduite.RAISONNEMENT_MAX, _arrondi(c.raisonnement * HAUSSE))
            sortie.append(_proposition(
                ("modeles", modele, classe, "raisonnement"), c.raisonnement, v,
                f"{g['satures_reflexion']} appels sur {g['appels']} arrêtés au plafond pendant la réflexion "
                f"({classe}, {modele}) : la décision est coupée avant d'être prise.", mesure))
        if g["satures_ecriture"] / g["appels"] >= PART_SATUREE and c.sortie < conduite.SORTIE_MAX:
            v = min(conduite.SORTIE_MAX, _arrondi(c.sortie * HAUSSE))
            sortie.append(_proposition(
                ("modeles", modele, classe, "sortie"), c.sortie, v,
                f"{g['satures_ecriture']} appels sur {g['appels']} arrêtés au plafond en écrivant ({classe}, "
                f"{modele}) : le livrable est tronqué.", mesure))
    for modele in sorted({m for _, m in par_classe}):
        mesure_debit = telemetrie.debit_median(modele, minimum=APPELS_MIN_DEBIT, jetons_min=conduite.JETONS_MIN_POUR_MESURER,
                                               derniers=conduite.ECHANTILLONS)
        declare = ((conduite._charger().get("modeles") or {}).get(modele) or {}).get("debit_tok_s")
        try:
            declare = float(declare) if declare else None
        except (TypeError, ValueError):
            declare = None
        # Un débit effondré pendant la fenêtre vient de la machine (RAM, zram), pas du modèle : le déclarer ferait de la
        # famine la norme (Gyro du 2026-11-12, 7 tok/s au lieu de 33).
        affame = any(al["modele"] == modele and al["t"] >= depuis for al in conduite.alertes_debit())
        if mesure_debit and not affame and (declare is None or abs(mesure_debit - declare) / declare > ECART_DEBIT):
            v = int(round(mesure_debit))
            sortie.append(_proposition(
                ("modeles", modele, "debit_tok_s"), declare, v,
                f"Débit médian mesuré {mesure_debit:.1f} tok/s, déclaré {declare if declare else 'absent'} : les délais "
                "des rôles se calculent sur la valeur déclarée après chaque redémarrage.",
                {"debit_median": round(mesure_debit, 1)}))
    sortie.extend(_editions({m for _, m in par_classe}))
    sortie.extend(_illisibles(store, depuis, {p["chemin"][2] for p in sortie if len(p["chemin"]) == 4}))
    return sortie


def _editions(modeles: set[str]) -> list[dict[str, Any]]:
    """Le format d'édition (`edition.py`) des seuls modèles qui servent la Factory : toute l'histoire de l'agent compte,
    un échec de format est une propriété du modèle, pas du rôle."""
    if not modeles:
        return []
    from backend.factory import edition

    sortie = []
    for p in edition.propositions_d_edition():
        if p["modele"] not in modeles:
            continue
        patch = p["mesure"].get("patch") or {}
        sortie.append(_proposition(
            ("modeles", p["modele"], "edition"), p["actuel"], p["propose"],
            f"Sur {p['modele']}, patch rate sa cible {patch.get('echecs')} fois sur {patch.get('tentatives')} : le rôle "
            "qui écrit réécrirait le fichier entier par write_file.", p["mesure"]))
    return sortie


def _illisibles(store: Any, depuis: float, classes_deja_corrigees: set[str]) -> list[dict[str, Any]]:
    if store is None:
        return []
    try:
        executions = store.executions_depuis(depuis)
    except Exception:
        logger.warning("registre de la Factory illisible pour l'auto-réglage", exc_info=True)
        return []
    par_role: dict[str, list[dict]] = {}
    for e in executions:
        if e.get("statut") in ("termine", "erreur"):
            par_role.setdefault(e["role"], []).append(e)
    constats = []
    for role, lignes in sorted(par_role.items()):
        illisibles = [e for e in lignes if str(e.get("erreur") or "").startswith("sortie illisible")
                      or e.get("verdict") == "INVALIDE"]
        if len(lignes) < INTERVENTIONS_MIN or len(illisibles) / len(lignes) < PART_ILLISIBLE:
            continue
        if conduite.classe_du_role(role) in classes_deja_corrigees:
            continue
        constats.append({
            "id": _identifiant(("constat", role), len(illisibles)), "chemin": ["constat", role], "actuel": None,
            "propose": None,
            "raison": (f"{role} : {len(illisibles)} sorties illisibles sur {len(lignes)} interventions, sans appel arrêté au "
                       "plafond. Un budget n'y changera rien : lire les sorties brutes (format, consigne, modèle)."),
            "mesure": {"interventions": len(lignes), "illisibles": len(illisibles),
                       "exemple": str(illisibles[-1].get("erreur") or "")[:300]}})
    return constats


def propositions(*, store: Any = None) -> list[dict[str, Any]]:
    """Les propositions du moment avec leur décision : `en_attente`, `appliquee` ou `rejetee`."""
    decisions = _decisions()
    rendues = []
    for p in calculer(store=store):
        d = decisions.get(p["id"]) or {}
        rendues.append({**p, "etat": d.get("etat", "en_attente"), "decide_le": d.get("le")})
    return rendues


def _poser(arbre: dict[str, Any], chemin: list[str], valeur: Any) -> None:
    for cle in chemin[:-1]:
        arbre = arbre.setdefault(cle, {})
        if not isinstance(arbre, dict):
            raise ValueError(f"surcouche de conduite : {cle} n'est pas une table")
    arbre[chemin[-1]] = valeur


def appliquer(pid: str, *, store: Any = None) -> dict[str, Any]:
    """Écrit la proposition `pid` dans la surcouche (`conduite-appliquee.yaml`). `KeyError` si elle n'existe plus."""
    p = next((x for x in calculer(store=store) if x["id"] == pid), None)
    if p is None:
        raise KeyError(pid)
    if p["propose"] is None:
        raise ValueError("un constat ne s'applique pas : il se lit")
    f = fichier_applique()
    try:
        surcouche = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        surcouche = {}
    _poser(surcouche, p["chemin"], p["propose"])
    provisoire = f.with_suffix(".tmp")
    provisoire.write_text("# Réglages de conduite acceptés par l'opérateur (backend/factory/autoreglage.py).\n"
                          + yaml.safe_dump(surcouche, allow_unicode=True, sort_keys=True), encoding="utf-8")
    provisoire.replace(f)
    d = _decisions()
    d[pid] = {"etat": "appliquee", "le": time.time(), "chemin": p["chemin"], "valeur": p["propose"]}
    _ecrire_decisions(d)
    logger.info("conduite : %s = %s appliqué (%s)", ".".join(p["chemin"]), p["propose"], p["raison"])
    return {**p, "etat": "appliquee"}


def rejeter(pid: str) -> dict[str, Any]:
    d = _decisions()
    d[pid] = {**(d.get(pid) or {}), "etat": "rejetee", "le": time.time()}
    _ecrire_decisions(d)
    return {"id": pid, "etat": "rejetee"}
