"""F et G (Factory v4) : la Factory s'améliore seule, à l'essai, derrière un interrupteur **coupé par défaut**.

Ce qu'elle peut changer seule (F1) : conduite, pièges, consignes (leçons) et le modèle de chaque rôle. Son propre code
reste une proposition. Chaque changement automatique (F2) entre « à l'essai », est jugé sur les runs suivants et :

- **retiré** sur régression (G4) : sur les `RUNS_JUGEMENT` runs suivants, un juge plus bas sur une mission déjà réussie,
  ou des erreurs ou une durée en hausse de plus de 30 % ;
- **adopté** s'il est nettement meilleur (G2) : sur 3 runs, juge ≥ sans plus d'erreurs et durée −20 %, ou juge
  strictement meilleur ;
- sinon **retiré** au bout des 3 runs : sans gain mesuré, l'ancien réglage reste.

Le banc de nuit (F3) tourne de 23 h à 4 h 30 (le briefing de 5 h veut la carte), 2 ou 3 missions en rotation. Un
challenger (G3) est essayé sur un seul rôle une nuit sur deux, pris dans le catalogue installé : rien n'est téléchargé.
Un rôle changé ainsi se montre « choisi par la Factory » (G1) et s'annule d'un clic. Tout passe par le journal.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

RUNS_JUGEMENT = 3
HAUSSE_MAX = 0.30
GAIN_DUREE = 0.20
GENRES = ("conduite", "piege", "lecon", "modele_role")
NUIT_DEBUT = (23, 0)
NUIT_FIN = (4, 30)
MISSIONS_PAR_NUIT = 3
_verrou = threading.Lock()


def fichier() -> Path:
    from backend.core import etat

    return etat.chemin("config", "factory_ameliorations.json")


def _lire(chemin: Optional[Path] = None) -> dict[str, Any]:
    try:
        d = json.loads((chemin or fichier()).read_text(encoding="utf-8"))
    except FileNotFoundError:
        d = {}
    d.setdefault("actif", False)
    d.setdefault("essais", [])
    d.setdefault("journal", [])
    return d


def _ecrire(d: dict[str, Any], chemin: Optional[Path] = None) -> None:
    chemin = chemin or fichier()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(chemin)


def _noter(d: dict[str, Any], evenement: str, **detail: Any) -> None:
    d["journal"].append({"le": time.time(), "evenement": evenement, **detail})
    d["journal"] = d["journal"][-500:]


def etat(chemin: Optional[Path] = None) -> dict[str, Any]:
    return _lire(chemin)


def actif(chemin: Optional[Path] = None) -> bool:
    return bool(_lire(chemin)["actif"])


def basculer(valeur: bool, chemin: Optional[Path] = None) -> dict[str, Any]:
    with _verrou:
        d = _lire(chemin)
        d["actif"] = bool(valeur)
        _noter(d, "interrupteur", actif=d["actif"])
        _ecrire(d, chemin)
        return d


# ---- F2 : un changement à l'essai ---------------------------------------------------------------------------------

def essayer(genre: str, cible: str, avant: Any, apres: Any, raison: str, *,
            appliquer: Callable[[Any], None], chemin: Optional[Path] = None) -> Optional[dict[str, Any]]:
    """Pose un changement à l'essai. Rien si l'interrupteur est coupé, ou si la même cible est déjà à l'essai."""
    if genre not in GENRES:
        raise ValueError(f"genre inconnu : {genre} (le code de la Factory reste une proposition)")
    with _verrou:
        d = _lire(chemin)
        if not d["actif"]:
            return None
        if any(e["cible"] == cible and e["etat"] == "a_l_essai" for e in d["essais"]):
            return None
        appliquer(apres)
        e = {"id": uuid.uuid4().hex[:12], "genre": genre, "cible": cible, "avant": avant, "apres": apres,
             "raison": raison, "etat": "a_l_essai", "pose_le": time.time(), "runs": [], "par": "factory"}
        d["essais"].append(e)
        _noter(d, "essai_pose", essai=e["id"], genre=genre, cible=cible, avant=avant, apres=apres, raison=raison)
        _ecrire(d, chemin)
        return e


def _hausse(nouveau: float, ancien: float) -> bool:
    return ancien > 0 and (nouveau - ancien) / ancien > HAUSSE_MAX


def regression(run: dict[str, Any], reference: Optional[dict[str, Any]]) -> Optional[str]:
    """G4 : la raison d'une régression d'un run face à la référence de la même mission, ou None."""
    if not reference:
        return None
    if reference.get("juge", 0) >= 1.0 and run.get("juge", 0) < reference["juge"]:
        return f"juge {run.get('juge')} < {reference['juge']} sur une mission déjà réussie"
    if _hausse(float(run.get("erreurs", 0)), float(reference.get("erreurs", 0))):
        return f"erreurs {run.get('erreurs')} contre {reference.get('erreurs')}"
    if _hausse(float(run.get("duree_s", 0)), float(reference.get("duree_s", 0))):
        return f"durée {run.get('duree_s'):.0f} s contre {reference.get('duree_s'):.0f} s"
    return None


def nettement_meilleur(runs: list[dict[str, Any]], references: dict[str, dict[str, Any]]) -> bool:
    """G2 : sur `RUNS_JUGEMENT` runs, juge ≥ sans plus d'erreurs et durée −20 %, ou juge strictement meilleur."""
    if len(runs) < RUNS_JUGEMENT:
        return False
    juge_n = sum(r.get("juge", 0) for r in runs)
    refs = [references.get(r["mission"]) or {} for r in runs]
    juge_a = sum(x.get("juge", 0) for x in refs)
    if juge_n > juge_a:
        return True
    err_n, err_a = sum(r.get("erreurs", 0) for r in runs), sum(x.get("erreurs", 0) for x in refs)
    dur_n, dur_a = sum(r.get("duree_s", 0) for r in runs), sum(x.get("duree_s", 0) for x in refs)
    return juge_n >= juge_a and err_n <= err_a and dur_a > 0 and dur_n <= (1 - GAIN_DUREE) * dur_a


def noter_run(run: dict[str, Any], references: dict[str, dict[str, Any]], *,
              retablir: Callable[[dict[str, Any]], None], chemin: Optional[Path] = None) -> list[dict[str, Any]]:
    """Un run terminé (`mission`, `juge` 0..1, `erreurs`, `duree_s`) compte pour chaque essai en cours. Rend les essais
    tranchés (retirés ou adoptés). `retablir(essai)` remet l'ancien réglage."""
    tranches = []
    with _verrou:
        d = _lire(chemin)
        for e in d["essais"]:
            if e["etat"] != "a_l_essai":
                continue
            e["runs"].append(run)
            raison = regression(run, references.get(run["mission"]))
            if raison:
                retablir(e)
                e.update(etat="retire", tranche_le=time.time(), verdict=f"régression : {raison}")
            elif len(e["runs"]) >= RUNS_JUGEMENT:
                if nettement_meilleur(e["runs"][:RUNS_JUGEMENT], references):
                    e.update(etat="adopte", tranche_le=time.time(), verdict="nettement meilleur sur 3 runs")
                else:
                    retablir(e)
                    e.update(etat="retire", tranche_le=time.time(), verdict="pas de gain net sur 3 runs")
            else:
                continue
            _noter(d, "essai_tranche", essai=e["id"], etat=e["etat"], verdict=e["verdict"])
            tranches.append(e)
        _ecrire(d, chemin)
    return tranches


def annuler(eid: str, *, retablir: Callable[[dict[str, Any]], None], chemin: Optional[Path] = None) -> dict[str, Any]:
    """G1 : l'opérateur annule d'un clic un changement de la Factory (à l'essai ou adopté)."""
    with _verrou:
        d = _lire(chemin)
        e = next((x for x in d["essais"] if x["id"] == eid), None)
        if e is None:
            raise KeyError(eid)
        if e["etat"] in ("a_l_essai", "adopte"):
            retablir(e)
            e.update(etat="annule", tranche_le=time.time(), verdict="annulé par l'opérateur")
            _noter(d, "essai_annule", essai=eid)
            _ecrire(d, chemin)
        return e


def choisis_par_la_factory(chemin: Optional[Path] = None) -> dict[str, dict[str, Any]]:
    """G1 : les rôles dont le modèle a été changé par la Factory (à l'essai ou adopté), par rôle."""
    return {e["cible"]: e for e in _lire(chemin)["essais"]
            if e["genre"] == "modele_role" and e["etat"] in ("a_l_essai", "adopte")}


# ---- F3 / G3 : la nuit ---------------------------------------------------------------------------------------------

def dans_la_nuit(maintenant: datetime) -> bool:
    hm = (maintenant.hour, maintenant.minute)
    return hm >= NUIT_DEBUT or hm < NUIT_FIN


def fin_de_nuit(maintenant: datetime) -> datetime:
    fin = maintenant.replace(hour=NUIT_FIN[0], minute=NUIT_FIN[1], second=0, microsecond=0)
    return fin + timedelta(days=1) if maintenant.hour >= NUIT_DEBUT[0] else fin


def numero_de_nuit(maintenant: datetime) -> int:
    """La nuit commencée à 23 h compte pour son soir : 3 h du matin appartient à la nuit de la veille."""
    soir = maintenant - timedelta(days=1) if maintenant.hour < 12 else maintenant
    return soir.date().toordinal()


def missions_de_la_nuit(missions: list[str], maintenant: datetime, n: int = MISSIONS_PAR_NUIT) -> list[str]:
    """F3 : 2 ou 3 missions, en rotation d'une nuit à l'autre."""
    if not missions:
        return []
    k = numero_de_nuit(maintenant) * n % len(missions)
    tour = missions[k:] + missions[:k]
    return tour[:min(n, len(missions))]


def challenger(roles_modeles: dict[str, str], catalogue: list[str], maintenant: datetime) -> Optional[dict[str, str]]:
    """G3 : une nuit sur deux, un rôle et un modèle installé qu'il n'utilise pas encore. Jamais de téléchargement : le
    candidat vient de `catalogue` (les modèles présents sur la machine)."""
    nuit = numero_de_nuit(maintenant)
    if nuit % 2 or not roles_modeles:
        return None
    roles = sorted(roles_modeles)
    role = roles[(nuit // 2) % len(roles)]
    candidats = [m for m in catalogue if m != roles_modeles[role]]
    if not candidats:
        return None
    return {"role": role, "avant": roles_modeles[role], "apres": candidats[(nuit // 2) % len(candidats)]}


# ---- Application réelle (les rappels des fonctions ci-dessus) -------------------------------------------------------

def retablir_reel(e: dict[str, Any]) -> None:
    """Remet le réglage d'avant un essai. Seul le genre `modele_role` touche un réglage vivant ici ; les autres genres
    sont appliqués par leur propre module (conduite, pièges, leçons), qui fournit son rappel."""
    if e["genre"] == "modele_role":
        from backend.factory import modeles

        if e.get("avant"):
            modeles.store().set(e["cible"], e["avant"])
        else:
            modeles.store().clear(e["cible"])
    elif e["genre"] == "lecon" and isinstance(e.get("apres"), dict) and e["apres"].get("id"):
        from backend.factory import lecons

        lecons.changer_etat(e["apres"]["id"], "archivee", "essai de la Factory retiré")
