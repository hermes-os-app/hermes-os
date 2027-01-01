"""« Mauvaise réponse » : l'opérateur dit ce qu'il attendait, et la phrase devient une épreuve permanente.

Elle sert tout de suite : les dernières corrections partent dans la consigne de l'aiguilleur. Elle sert ensuite de test, relue par
`experiments/jarvis-ecoute/aiguillage.py`. Sur ce PC seulement, dans les données de Jarvis.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any

from backend.core import etat
from backend.core.proprietaire import nommer

#: Ce que l'opérateur choisit à l'écran → ce que l'aiguilleur aurait dû rendre. « entendu » : l'oreille s'est trompée, pas l'aiguilleur.
ATTENDUS = {"discuter": "une réponse de conversation", "foyer": "mes affaires", "maison": "l'état de Hermes OS", "agir": "une action dans Hermes OS",
            "web": "une recherche internet", "carnet": "mon carnet", "travail": "un travail long", "rien": "rien, je ne lui parlais pas",
            "entendu": "il a mal entendu", "faux": "une réponse juste"}
GARDEES = 300
EXEMPLES = 12
_verrou = threading.Lock()


def _fichier() -> Any:
    return etat.chemin("jarvis", "erreurs.json")


def lire() -> list[dict[str, Any]]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def noter(question: str, reponse: str, attendu: str, precision: str = "") -> dict[str, Any]:
    question = " ".join(question.split())[:300]
    if not question or attendu not in ATTENDUS:
        raise ValueError("il faut la phrase, et ce qui était attendu")
    e = {"id": f"err_{uuid.uuid4().hex[:8]}", "le": time.time(), "question": question, "reponse": reponse.strip()[:600], "attendu": attendu,
         "precision": precision.strip()[:300]}
    with _verrou:
        # La même phrase corrigée deux fois : la dernière correction l'emporte.
        toutes = [x for x in lire() if x.get("question") != question] + [e]
        f = _fichier()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(toutes[-GARDEES:], ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)
    return e


def epreuves() -> list[tuple[str, str]]:
    """(phrase, intention attendue), pour l'aiguilleur."""
    return [(x["question"], x["attendu"]) for x in lire() if x.get("attendu") not in ("entendu", "faux")]


def consigne() -> str:
    """Les dernières corrections, en exemples. Vide tant qu'il n'y en a pas : le début du prompt ne change pas."""
    ex = epreuves()[-EXEMPLES:]
    return "\n\n" + nommer("Corrigé par l'utilisateur : ") + " ; ".join(f"« {q} » {a}" for q, a in ex) + "." if ex else ""
