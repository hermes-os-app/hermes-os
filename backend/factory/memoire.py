"""Apprentissage de la Factory — la boucle mémoire du mode autonome, reprise.

À la clôture d'un travail, un épisode entre dans la mémoire épisodique
(`MemoryManager.record_episode`) ; à l'ouverture du suivant, ce que la
mémoire a retenu revient en segment facultatif `connaissances`.

Deux règles viennent du mode autonome et de ses défauts passés :

- **`succes` vient de la vérification, pas du récit.** L'épisode est marqué
  réussi seulement si le rapport l'est (`COMPLETED` et `qualite !=
  "contredite"`). Le mode autonome avait écrit des épisodes « réussis » sur
  des workspaces que le disque contredisait.
- **Écrire ne doit jamais faire échouer un travail**, et lire non plus :
  sans mémoire (tests, démarrage partiel), le segment est vide et le travail
  tourne. Un vide est honnête sur un déploiement neuf.

Les leçons sont des faits (voir `rapport.lecons`) : un modèle ne les
résume pas, donc rien ne s'invente en mémoire.
"""
from __future__ import annotations

import logging
from typing import Any

from backend.factory import rapport as rapport_factory
from backend.factory.store import StoreFactory

logger = logging.getLogger(__name__)

TYPE_EPISODE = "software_factory"
#: Éléments de mémoire rendus au prompt : un segment facultatif, borné.
MAX_ELEMENTS = 3

_memoire: Any = None


def poser(gestionnaire: Any) -> None:
    global _memoire
    _memoire = gestionnaire


def enregistrer(store: StoreFactory, tid: str) -> bool:
    """Écrire l'épisode d'un travail clos. `False` si rien n'a été écrit."""
    if _memoire is None:
        return False
    try:
        from backend.memory.memory_models import EpisodicMemory

        r = rapport_factory.construire(store, tid)
        t = store.lire(tid)
        succes = bool(r["succes"])
        incidents = [] if succes else [{"description": le} for le in r["lecons"]]
        _memoire.record_episode(EpisodicMemory(
            episode_id=f"factory_{tid}", mission_id=tid, mission_title=r["titre"][:100],
            mission_type=TYPE_EPISODE, success=succes,
            total_nodes=len(r["interventions"]),
            completed_nodes=sum(1 for i in r["interventions"] if i["statut"] == "termine"),
            failed_nodes=sum(1 for i in r["interventions"] if i["statut"] == "erreur"),
            duration_seconds=r["duree_totale_s"],
            models_used=sorted(r["modeles"]), incidents=incidents,
            decisions=[{"vers": d["vers"], "raison": d["raison"]} for d in r["decisions"]],
            lessons_learned=r["lecons"] if succes else [],
            improvements=list(r.get("suggestions") or [])[:10] if succes else [],
            tags=["factory", t["projet_id"]] if t["projet_id"] else ["factory"]))
        return True
    except Exception:  # noqa: BLE001 — une écriture d'apprentissage n'échoue pas un travail
        logger.warning("épisode factory %s non écrit", tid, exc_info=True)
        return False


#: Combien de travaux récents sont relus pour y chercher ce que les revues ont déjà reproché.
TRAVAUX_RELUS = 12
MAX_REPROCHES = 6


def reproches_recurrents(store: StoreFactory, travail: dict[str, Any]) -> list[str]:
    """Ce que les revues ont reproché, avec un verdict CHANGES, aux travaux récents du même projet — dédupliqué, le plus
    souvent répété d'abord. Lu dans les interventions persistées, jamais résumé par un modèle : c'est la liste des fautes
    que ce constructeur a déjà commises ici, donnée au suivant avant qu'il n'écrive (au lieu de la découvrir en revue,
    un cycle de GPU plus tard)."""
    projet = travail.get("projet_id") or ""
    if not projet:
        return []
    compte: dict[str, list] = {}
    for t in store.lister(limite=200)[:80]:
        if t["id"] == travail["id"] or t["projet_id"] != projet:
            continue
        if len(compte.get("__travaux__", [])) >= TRAVAUX_RELUS:
            break
        compte.setdefault("__travaux__", []).append(t["id"])
        for e in store.executions(t["id"]):
            if e["verdict"] != "CHANGES":
                continue
            for f in e["findings"]:
                texte = " ".join(str(f.get("texte", "")).split())
                if texte:
                    cle = texte.lower()[:80]
                    compte.setdefault(cle, [texte, 0])[1] += 1
    compte.pop("__travaux__", None)
    classes = sorted(compte.values(), key=lambda x: -x[1])
    return [f"{texte[:200]}" + (f" (×{n})" if n > 1 else "") for texte, n in classes[:MAX_REPROCHES]]


def _fichier_retours():
    import os
    from pathlib import Path

    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "hermes-os" / "factory_retours.json"


#: Retours rendus au prompt, les plus récents d'abord.
MAX_RETOURS = 5


def noter_retour(projet_id: str, tid: str, titre: str, motif: str) -> None:
    """Un refus de l'opérateur, avec son motif (F4) : il prime sur tout ce que la Factory déduit seule."""
    import json
    import time

    f = _fichier_retours()
    try:
        retours = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
    except (OSError, ValueError):
        retours = []
    retours.append({"projet_id": projet_id, "travail": tid, "titre": titre[:200], "motif": " ".join(motif.split())[:1000],
                    "quand": time.time()})
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(retours[-500:], ensure_ascii=False, indent=1), encoding="utf-8")


def retours(projet_id: str) -> list[dict[str, Any]]:
    import json

    f = _fichier_retours()
    try:
        tous = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else []
    except (OSError, ValueError):
        return []
    return [r for r in reversed(tous) if r.get("projet_id") == projet_id][:MAX_RETOURS]


def _segment_retours(projet_id: str) -> str:
    rs = retours(projet_id) if projet_id else []
    if not rs:
        return ""
    return ("Retours de l'opérateur sur ce projet (ils priment sur toute autre leçon) :\n"
            + "\n".join(f"- travail refusé « {r['titre']} » : {r['motif']}" for r in rs))


def connaissances(travail: dict[str, Any]) -> str:
    """Les retours de l'opérateur d'abord (F4), puis ce que la mémoire a retenu."""
    segment = _segment_retours(travail.get("projet_id") or "")
    reste = _connaissances_memoire(travail)
    return "\n\n".join(x for x in (segment, reste) if x)


def _connaissances_memoire(travail: dict[str, Any]) -> str:
    """Ce que la mémoire sait des travaux précédents de ce projet, ou ``""``.

    Le projet seul : banc du 2026-11-06, un travail sans lien recevait « `app/depot.py:2` — `timedelta` importé » d'une
    autre mission, et les erreurs fréquentes venaient de toute la mémoire, missions hors Factory comprises. Une leçon
    cite des fichiers et des lignes : hors de son projet, elle envoie le modèle chercher ce qui n'existe pas."""
    projet = travail.get("projet_id")
    if _memoire is None or not projet:
        return ""
    try:
        rec = _memoire.recommend_for_mission(mission_type=TYPE_EPISODE, tags=[projet])
    except Exception:  # noqa: BLE001
        logger.warning("mémoire factory illisible", exc_info=True)
        return ""
    if not rec or not rec.get("similar_missions"):
        return ""
    lignes = [f"{rec['similar_missions']} travail(aux) comparable(s) en mémoire, "
              f"{rec['similar_success_rate']} % réussi(s)."]
    if rec.get("similar_lessons"):
        lignes.append("Déjà relevé par les revues et corrigé : "
                      + " ; ".join(rec["similar_lessons"][:MAX_ELEMENTS]))
    if rec.get("similar_incidents"):
        lignes.append("À éviter (échecs passés) : " + " ; ".join(rec["similar_incidents"][:MAX_ELEMENTS]))
    return "\n".join(lignes)
