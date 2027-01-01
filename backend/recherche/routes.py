"""`GET /recherche` : la recherche dans les contenus, pour la palette `Ctrl+K`."""
from __future__ import annotations

from fastapi import APIRouter, Query

from backend.recherche import partout

router = APIRouter(tags=["recherche"])


@router.get("/recherche")
def recherche(q: str = Query("", max_length=200)) -> dict:
    return partout.chercher(q)
