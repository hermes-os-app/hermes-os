"""Document ingestion endpoints — cahier des charges §13, §9.

REST counterpart of the documents_index MCP tool. Mirrors /memory/index's
shape, with one deliberate difference: this takes a *path* and does the
extraction itself, where /memory/index takes text the caller already
extracted.

The Aegis gate is the same `file_read` check every other file operation
goes through (backend/tools/file_tools.read_bytes) — a path outside
ALLOWED_PATHS is refused here exactly as it would be from MCP, so this
route adds an entry point, not a bypass.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.agents.aegis import AegisAgent
from backend.core.agent_registry import get_agent_registry
from backend.documents.extractor import (
    MissingExtractorDependencyError,
    UnsupportedDocumentError,
    extract_text,
    supported_suffixes,
)
from backend.embeddings.client import EmbeddingServiceError
from backend.tools import file_tools

router = APIRouter()


def _aegis() -> AegisAgent:
    return get_agent_registry().get("aegis")


def _echo():
    return get_agent_registry().get("echo")


class IndexFileRequest(BaseModel):
    path: str
    doc_id: str | None = None
    metadata: dict = {}
    project_id: str | None = None


class IndexFileResponse(BaseModel):
    indexed: bool
    chunks: int
    format: str
    units: int
    warnings: list[str] = []
    characters: int = 0
    reason: str | None = None
    #: Dossier seulement (Lot B, item 9) : fichiers déjà à jour, non
    #: ré-embarqués, et fichiers disparus, retirés de l'index.
    unchanged: int = 0
    removed: int = 0




#: Jamais parcourus : secrets (`.env` est un format texte accepté),
#: dépendances et caches — des milliers de fichiers qui noieraient les vrais
#: documents dans l'index.
_DOSSIERS_IGNORES = frozenset({"node_modules", "__pycache__", "venv", "site-packages"})
_MAX_FICHIERS_DOSSIER = 500


def _fichiers_du_dossier(racine: Path) -> list[Path]:
    """Documents d'un dossier, triés, sans fichier ni dossier caché."""
    formats = supported_suffixes()
    trouves: list[Path] = []
    for chemin in sorted(racine.rglob("*")):
        relatif = chemin.relative_to(racine).parts
        if any(p.startswith(".") or p in _DOSSIERS_IGNORES for p in relatif):
            continue
        if chemin.is_file() and chemin.suffix.lower() in formats:
            trouves.append(chemin)
    return trouves


def _indexer_dossier(request: IndexFileRequest) -> IndexFileResponse:
    """2026-09-28 : « Question aux documents » était vide faute de moyen
    d'y mettre quoi que ce soit depuis le cockpit — Obsidian non configuré,
    un seul fichier à la fois par cette route. Un dossier passe par la même
    porte Aegis, fichier par fichier : lister le dossier, puis lire chaque
    fichier, exactement comme un appel par fichier."""
    try:
        file_tools.list_directory(_aegis(), request.path, project_id=request.project_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    racine = Path(request.path)
    fichiers = _fichiers_du_dossier(racine)
    if len(fichiers) > _MAX_FICHIERS_DOSSIER:
        raise HTTPException(
            status_code=413,
            detail=f"{len(fichiers)} fichiers — plus de {_MAX_FICHIERS_DOSSIER} : "
                   "choisir un sous-dossier",
        )
    # Synchronisation incrémentale (§9.3 Lot B, item 9) : ré-indexer un
    # dossier ne ré-embarque que ce qui a changé — l'embedding CPU coûte
    # ~20 s par page de 500 mots, et un dossier de trente notes se
    # refaisait en entier pour une seule note modifiée. Les fichiers
    # disparus du dossier sont retirés de l'index.
    from backend.memory.synchro import ArretSynchro, element_de_fichier

    echo = _echo()
    prefixe = request.doc_id or racine.name
    caracteres = 0

    def lecteur(fichier: Path):
        def lire() -> str:
            data = file_tools.read_bytes(_aegis(), str(fichier), project_id=request.project_id)
            return extract_text(str(fichier), data=data).text
        return lire

    def indexer(element_id: str, texte: str, meta: dict) -> int:
        nonlocal caracteres
        try:
            n = echo.index_document(element_id, texte, meta, project_id=request.project_id)
        except EmbeddingServiceError as exc:
            # Mesuré : un 500 perdait le compte de ce qui était déjà
            # indexé. Service tombé = chaque fichier suivant attendrait son
            # propre délai ; on s'arrête et on dit où.
            raise ArretSynchro(f"{exc} — indexation arrêtée ici") from exc
        caracteres += len(texte)
        return n

    elements = []
    for fichier in fichiers:
        relatif = fichier.relative_to(racine).as_posix()
        elements.append(element_de_fichier(
            fichier, f"{prefixe}/{relatif}",
            {**request.metadata, "source": f"{racine.name}/{relatif}",
             "source_path": str(fichier), "format": fichier.suffix.lstrip(".").lower()},
            lecteur(fichier)))
    bilan = echo.synchro.synchroniser(
        f"dossier:{request.project_id or ''}:{prefixe}:{racine.resolve()}", elements,
        indexer=indexer, supprimer=echo.supprimer_document)
    avertissements = [e.removeprefix(f"{prefixe}/") for e in bilan.echecs]
    if bilan.vides:
        avertissements.append(f"{bilan.vides} fichier(s) sans texte extractible")
    indexes = bilan.ajoutes + bilan.modifies
    return IndexFileResponse(
        indexed=indexes + bilan.inchanges > 0, chunks=bilan.morceaux, format="dossier",
        units=indexes, warnings=avertissements, characters=caracteres,
        unchanged=bilan.inchanges, removed=bilan.supprimes,
        reason=None if indexes + bilan.inchanges else "aucun document indexable dans ce dossier",
    )


@router.post("/documents/index")
async def index_file(request: IndexFileRequest) -> IndexFileResponse:
    if Path(request.path).is_dir():
        # Des centaines d'appels d'embedding : hors de la boucle d'événements.
        return await asyncio.to_thread(_indexer_dossier, request)

    try:
        data = file_tools.read_bytes(_aegis(), request.path, project_id=request.project_id)
    except PermissionError as exc:
        # Aegis refused — 403, not 500: the request was understood and
        # deliberately denied.
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        extracted = extract_text(request.path, data=data)
    except UnsupportedDocumentError as exc:
        # 415: the format will never work here, retrying won't help.
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except MissingExtractorDependencyError as exc:
        # 501: the format is supported, this install just lacks the
        # library — a different problem, needing a different reaction.
        raise HTTPException(status_code=501, detail=str(exc)) from exc

    if not extracted.text.strip():
        return IndexFileResponse(
            indexed=False,
            chunks=0,
            format=extracted.format,
            units=extracted.units,
            warnings=list(extracted.warnings),
            reason="no extractable text",
        )

    # Hors de la boucle d'événements (2026-09-28) : ~20 s d'embedding CPU
    # par passage, et MODELES.md en compte douze — appelée ici en
    # direct, cette ligne rendait tout le backend muet pendant des minutes.
    try:
        chunks = await asyncio.to_thread(
            _echo().index_document,
            request.doc_id or Path(request.path).name,
            extracted.text,
            # `source` : ce que /research affiche et cite. Sans lui, un
            # fichier indexé seul s'affichait « source inconnue ».
            {"source": Path(request.path).name, **request.metadata,
             "source_path": request.path, "format": extracted.format},
            project_id=request.project_id,
        )
    except EmbeddingServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return IndexFileResponse(
        indexed=True,
        chunks=chunks,
        format=extracted.format,
        units=extracted.units,
        warnings=list(extracted.warnings),
        characters=len(extracted.text),
    )
