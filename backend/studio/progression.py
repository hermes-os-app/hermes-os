"""Où en est le rendu que ComfyUI exécute, pour la barre de progression de l'écran (demande de l'opérateur, 2026-12-12).

La file du Studio ne savait dire que « en cours depuis 12 min sur ≈ 17 ». ComfyUI diffuse sur son websocket, à tout
client, le nœud qui s'exécute et les pas de l'échantillonneur : un fil les écoute et garde le dernier état. Il ne
soumet rien et ne touche à aucun rendu ; s'il perd ComfyUI, il se reconnecte, et l'écran retombe sur le temps écoulé.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Optional

BASE_WS = "ws://127.0.0.1:8188/ws"

_VERROU = threading.Lock()
_ETAT: dict[str, Any] = {}
_FIL: Optional[threading.Thread] = None


def appliquer(message: dict[str, Any], etat: dict[str, Any], graphe: Optional[dict] = None) -> None:
    """Fait avancer l'état d'après un message du websocket. Séparé du fil pour se tester sans ComfyUI."""
    genre, data = message.get("type"), message.get("data") or {}
    pid = data.get("prompt_id")
    if genre == "execution_start":
        etat.clear()
        etat.update(prompt_id=pid, depuis=time.time(), faits=[], noeud=None, classe=None, valeur=0, max=0,
                    total=len(graphe or {}), classes={k: v.get("class_type", "") for k, v in (graphe or {}).items()})
    elif pid and pid != etat.get("prompt_id"):
        return
    elif genre == "execution_cached":
        etat.setdefault("faits", []).extend(n for n in data.get("nodes") or [] if n not in etat.get("faits", []))
    elif genre == "executing":
        precedent, noeud = etat.get("noeud"), data.get("node")
        if precedent and precedent not in etat.setdefault("faits", []):
            etat["faits"].append(precedent)
        if noeud is None:
            etat["fini"] = True
        etat.update(noeud=noeud, classe=(etat.get("classes") or {}).get(noeud), valeur=0, max=0)
    elif genre == "progress":
        etat.update(valeur=int(data.get("value") or 0), max=int(data.get("max") or 0))
        if data.get("node"):
            etat["noeud"] = data["node"]
            etat["classe"] = (etat.get("classes") or {}).get(data["node"])
    elif genre in ("execution_success", "execution_error", "execution_interrupted"):
        etat["fini"] = True


def _en_cours() -> tuple[Optional[str], Optional[dict]]:
    """L'identifiant et le graphe du rendu que ComfyUI exécute, d'après sa file."""
    from urllib import request
    try:
        with request.urlopen("http://127.0.0.1:8188/queue", timeout=5) as r:
            courant = (json.load(r).get("queue_running") or [[]])[0]
        if len(courant) > 2 and isinstance(courant[2], dict):
            return str(courant[1]), courant[2]
    except (OSError, ValueError, IndexError):
        pass
    return None, None


def _graphe_en_cours() -> Optional[dict]:
    return _en_cours()[1]


def rejoindre(etat: dict[str, Any], prompt_id: Optional[str], graphe: Optional[dict]) -> None:
    """À la connexion, un rendu déjà parti : on le suit depuis maintenant (le 2026-12-12, l'écouteur lancé par la
    première demande de l'écran avait manqué le début du rendu et restait muet jusqu'au suivant)."""
    if etat and etat.get("prompt_id") != prompt_id:
        # ComfyUI a planté pendant le rendu : aucun message de fin n'est venu, et l'écran gardait « pas 6/6 » (2026-12-13).
        etat["fini"] = True
    elif prompt_id:
        etat.pop("fini", None)  # la connexion seule avait lâché
    if prompt_id and etat.get("prompt_id") != prompt_id:
        appliquer({"type": "execution_start", "data": {"prompt_id": prompt_id}}, etat, graphe)


def _ecouter() -> None:
    from websockets.sync.client import connect

    while True:
        try:
            with connect(f"{BASE_WS}?clientId=hermes-progression-{uuid.uuid4().hex[:8]}", open_timeout=30,
                         max_size=None) as ws:
                pid, graphe = _en_cours()
                with _VERROU:
                    rejoindre(_ETAT, pid, graphe)
                while True:
                    brut = ws.recv()
                    if not isinstance(brut, str):
                        continue  # aperçus binaires
                    message = json.loads(brut)
                    graphe = _graphe_en_cours() if message.get("type") == "execution_start" else None
                    with _VERROU:
                        appliquer(message, _ETAT, graphe)
        except Exception:  # noqa: BLE001 — ComfyUI redémarre, s'arrête, se fait attendre : on réessaie
            with _VERROU:
                if _ETAT:
                    _ETAT["fini"] = True  # plus rien à montrer tant qu'on n'est pas reconnecté (voir `rejoindre`)
            time.sleep(5)


def etat() -> dict[str, Any]:
    """Le dernier état connu, sans les tables internes. Lance l'écoute au premier appel."""
    global _FIL
    with _VERROU:
        if _FIL is None or not _FIL.is_alive():
            _FIL = threading.Thread(target=_ecouter, name="studio-progression", daemon=True)
            _FIL.start()
        e = dict(_ETAT)
    if not e:
        return {}
    return {"prompt_id": e.get("prompt_id"), "depuis": e.get("depuis"), "noeud": e.get("noeud"), "classe": e.get("classe"),
            "pas": e.get("valeur", 0), "pas_total": e.get("max", 0), "noeuds_faits": len(e.get("faits") or []),
            "noeuds_total": e.get("total", 0), "fini": bool(e.get("fini"))}
