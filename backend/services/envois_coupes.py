"""Un message parti ne repart pas, un message coupé en plein envoi se montre (2026-12-31).

Le briefing notait son envoi à la toute fin de sa préparation : Hermes OS coupé entre Telegram et cette note, et le
redémarrage renvoyait le briefing entier. Rien ne permet de savoir si un message interrompu est arrivé ; le renvoyer
seul, c'est parier. Il attend donc au Foyer, où l'opérateur choisit de le renvoyer ou de l'oublier.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException

from backend.core import etat

logger = logging.getLogger("hermes_os.envois")
router = APIRouter(prefix="/envois-coupes", tags=["envois"])

#: Les envois réussis dont on garde la clé : de quoi couvrir plusieurs jours de briefings et d'automatismes.
PARTIS_GARDES = 200
_verrou = threading.Lock()
#: Ce que ce processus est en train d'envoyer. Une fiche « en vol » qui n'y est pas vient d'un processus disparu.
_a_nous: set[str] = set()


def _fichier() -> Path:
    return etat.chemin("config", "envois.json")


def _lire() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads(_fichier().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ecrire(d: dict[str, dict[str, Any]]) -> None:
    partis = [k for k, v in d.items() if v.get("etat") == "parti"]
    for k in partis[:-PARTIS_GARDES]:
        del d[k]
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    tampon = f.with_suffix(".tmp")
    tampon.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tampon.chmod(0o600)  # le texte d'un message y reste tant que son sort est inconnu
    tampon.replace(f)


def une_fois(cle: str, contenu: dict[str, Any], envoyer: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """`envoyer()`, sauf si ce message est déjà parti, ou s'il a été coupé et attend une décision.

    Sans `cle`, le message n'est pas reconnu d'une fois à l'autre, mais une coupure en plein envoi se verra quand même."""
    ident = cle or uuid.uuid4().hex
    with _verrou:
        d = _lire()
        connu = d.get(ident)
        if connu and connu["etat"] == "parti":
            return {"envoye": True, "deja_parti": True}
        if connu:
            return {"envoye": False, "raison": "déjà en cours d'envoi" if ident in _a_nous
                    else "coupé pendant l'envoi : peut-être déjà arrivé, à trancher depuis le Foyer"}
        d[ident] = {"etat": "en_vol", "le": time.time(), **contenu}
        _a_nous.add(ident)
        _ecrire(d)
    r: dict[str, Any] = {}
    try:
        r = envoyer()
        return r
    finally:
        # Un refus ou une erreur se lit chez l'appelant : ici, seul compte le message dont personne ne sait le sort.
        with _verrou:
            d = _lire()
            d.pop(ident, None)
            if cle and r.get("envoye"):
                d[ident] = {"etat": "parti", "le": time.time()}
            _a_nous.discard(ident)
            _ecrire(d)


def coupes() -> list[dict[str, Any]]:
    with _verrou:
        return [{"id": k, "le": v["le"], "titre": str(v.get("titre") or "Message Telegram")}
                for k, v in _lire().items() if v.get("etat") == "en_vol" and k not in _a_nous]


def _retirer(ident: str, *, parti: bool) -> dict[str, Any]:
    with _verrou:
        d = _lire()
        fiche = d.get(ident)
        if fiche is None or fiche.get("etat") != "en_vol" or ident in _a_nous:
            raise HTTPException(404, "cet envoi n'attend plus rien")
        del d[ident]
        if parti:
            d[ident] = {"etat": "parti", "le": time.time()}
        _ecrire(d)
    return fiche


@router.get("")
def lister() -> dict[str, Any]:
    return {"envois": coupes()}


@router.post("/{ident:path}/oublier")
def oublier(ident: str) -> dict[str, bool]:
    _retirer(ident, parti=True)
    return {"ok": True}


@router.post("/{ident:path}/renvoyer")
def renvoyer(ident: str) -> dict[str, Any]:
    from backend.services import telegram

    fiche = _retirer(ident, parti=False)
    fichier: Optional[Path] = Path(fiche["fichier"]) if fiche.get("fichier") else None
    if fichier is not None and not fichier.is_file():
        fichier = None
        if fiche.get("genre") == "document":
            raise HTTPException(410, "le fichier n'est plus sur le disque")
    r = telegram.envoyer_fichier(fichier, fiche.get("texte") or "", cle=ident) if fiche.get("genre") == "document" \
        else telegram.envoyer(fiche.get("texte") or "", fichier, cle=ident, titre=str(fiche.get("titre") or ""))
    if not r.get("envoye"):
        with _verrou:  # rien n'est parti : la demande revient au Foyer au lieu de se perdre
            _ecrire({**_lire(), ident: fiche})
        raise HTTPException(502, str(r.get("raison") or "envoi refusé"))
    return r
