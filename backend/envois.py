"""« Envoyer à Hermes » (2026-12-26) : ce qu'on donne depuis le bureau, le temps que la fenêtre s'ouvre pour le lire.

Le contenu arrive par ici, jamais un chemin : une route qui lirait un chemin contournerait Aegis. Gardé en mémoire dix
minutes, rendu une seule fois, jamais écrit sur le disque. Rien ne part au modèle avant que l'opérateur appuie sur Entrée.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/envois", tags=["envois"])

GARDE_S = 600.0
MAX_ENVOIS = 8
#: 25 Mo de fichier, une fois en base 64 (la limite des documents joints au chat).
TAILLE_MAX = 34_000_000
_verrou = threading.Lock()
_envois: dict[str, tuple[float, dict[str, Any]]] = {}


class Piece(BaseModel):
    nom: str = Field(max_length=255)
    donnees_b64: str


class Envoi(BaseModel):
    texte: str = Field(default="", max_length=200_000)
    source: str = Field(default="", max_length=2000)
    pieces: list[Piece] = Field(default_factory=list, max_length=5)


@router.post("")
def deposer(envoi: Envoi) -> dict[str, str]:
    if not envoi.texte.strip() and not envoi.pieces:
        raise HTTPException(400, "rien à envoyer")
    if sum(len(p.donnees_b64) for p in envoi.pieces) > TAILLE_MAX:
        raise HTTPException(413, "25 Mo au plus")
    ident = uuid.uuid4().hex
    with _verrou:
        limite = time.monotonic() - GARDE_S
        for k in [k for k, (t, _) in _envois.items() if t < limite]:
            del _envois[k]
        while len(_envois) >= MAX_ENVOIS:
            del _envois[next(iter(_envois))]
        _envois[ident] = (time.monotonic(), envoi.model_dump())
    return {"id": ident}


@router.get("/{ident}")
def reprendre(ident: str) -> dict[str, Any]:
    with _verrou:
        t, envoi = _envois.pop(ident, (0.0, None))
    if envoi is None or time.monotonic() - t > GARDE_S:
        raise HTTPException(404, "cet envoi a déjà été lu, ou il a expiré")
    return envoi
