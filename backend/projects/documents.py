"""Les documents d'un espace projet (lot 6, 2026-10-14).

Un projet documentaire n'a pas de dossier de travail : ses documents sont
déposés par l'opérateur et rangés par Hermes OS sous la racine d'état
(`etat.chemin("projets", <id>, "documents")`), jamais dans un dossier de
l'utilisateur. Les y ranger ne donne **aucune** permission de fichier à
l'agent : les outils de workspace ne lisent que `authorized_root`, qu'un
projet sans `root_path` validé n'a pas.

Chaque lecture revérifie le fichier : présent, pas un lien symbolique, sous
son dossier, même empreinte qu'au dépôt. Un document altéré sur le disque
n'est pas injecté — il est signalé.
"""
from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import DateTime, Integer, String, select
from sqlalchemy.orm import Mapped, mapped_column

from backend.memory.db import Base

#: Des documents de travail, pas une archive : au-delà, le contexte du
#: modèle n'en lirait de toute façon qu'une fraction.
TAILLE_MAX_OCTETS = 1_048_576
DOCUMENTS_MAX_PAR_PROJET = 50
#: Du texte seulement : seul le texte s'injecte honnêtement dans un prompt.
EXTENSIONS_TEXTE = frozenset({".md", ".txt", ".rst", ".csv", ".json", ".yaml", ".yml", ".toml",
                              ".py", ".ts", ".tsx", ".js", ".html", ".css", ".sql", ".sh", ".xml"})
_NOM_SUR = re.compile(r"[^\w.\- ]+")


class DocumentProjet(Base):
    __tablename__ = "projet_document"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(String, index=True)
    nom: Mapped[str] = mapped_column(String(200))
    fichier: Mapped[str] = mapped_column(String(80))
    taille: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    ajoute_le: Mapped[datetime] = mapped_column(DateTime)


class DocumentRefuse(ValueError):
    pass


def _dossier(project_id: str) -> Path:
    from backend.core import etat

    if not re.fullmatch(r"[\w-]{1,64}", project_id):
        raise DocumentRefuse("identifiant de projet invalide")
    d = etat.chemin("projets", project_id, "documents", "x").parent
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session():
    from backend.core.config import get_settings
    from backend.memory.db import init_db, make_engine, make_session_factory

    moteur = make_engine(get_settings().sqlite_path)
    init_db(moteur)
    return make_session_factory(moteur)()


def ajouter(project_id: str, nom: str, contenu: bytes) -> dict[str, Any]:
    nom = _NOM_SUR.sub("_", Path(nom or "").name).strip()[:200]
    if not nom:
        raise DocumentRefuse("nom de fichier vide")
    if Path(nom).suffix.lower() not in EXTENSIONS_TEXTE:
        raise DocumentRefuse(f"type non accepté ({Path(nom).suffix or 'sans extension'}) : texte seulement")
    if len(contenu) > TAILLE_MAX_OCTETS:
        raise DocumentRefuse(f"trop volumineux ({len(contenu)} o, maximum {TAILLE_MAX_OCTETS})")
    try:
        contenu.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DocumentRefuse("le fichier n'est pas du texte UTF-8") from exc
    dossier = _dossier(project_id)
    with _session() as s:
        n = len(s.execute(select(DocumentProjet.id).where(DocumentProjet.project_id == project_id)).all())
        if n >= DOCUMENTS_MAX_PAR_PROJET:
            raise DocumentRefuse(f"{DOCUMENTS_MAX_PAR_PROJET} documents au plus par projet")
        did = "doc_" + uuid.uuid4().hex[:20]
        fichier = f"{did}{Path(nom).suffix.lower()}"
        (dossier / fichier).write_bytes(contenu)
        doc = DocumentProjet(id=did, project_id=project_id, nom=nom, fichier=fichier, taille=len(contenu),
                             sha256=hashlib.sha256(contenu).hexdigest(), ajoute_le=datetime.now(UTC))
        s.add(doc)
        s.commit()
        return _vue(doc, "intact")


def _etat(project_id: str, doc: DocumentProjet) -> tuple[str, Optional[bytes]]:
    """« intact », « absent », « lien_refuse », « hors_dossier », « altere »."""
    dossier = _dossier(project_id)
    p = dossier / doc.fichier
    if p.is_symlink():
        return "lien_refuse", None
    if not p.is_file():
        return "absent", None
    try:
        p.resolve().relative_to(dossier.resolve())
    except ValueError:
        return "hors_dossier", None
    contenu = p.read_bytes()
    if hashlib.sha256(contenu).hexdigest() != doc.sha256:
        return "altere", None
    return "intact", contenu


def _vue(doc: DocumentProjet, etat: str) -> dict[str, Any]:
    return {"id": doc.id, "nom": doc.nom, "taille": doc.taille, "etat": etat,
            "ajoute_le": doc.ajoute_le.isoformat() if doc.ajoute_le else None}


def lister(project_id: str, avec_contenu: bool = False) -> list[dict[str, Any]]:
    with _session() as s:
        docs = s.execute(select(DocumentProjet).where(DocumentProjet.project_id == project_id)
                         .order_by(DocumentProjet.ajoute_le)).scalars().all()
    sortie = []
    for d in docs:
        etat, contenu = _etat(project_id, d)
        v = _vue(d, etat)
        if avec_contenu and contenu is not None:
            v["contenu"] = contenu.decode("utf-8", errors="replace")
        sortie.append(v)
    return sortie


def supprimer(project_id: str, document_id: str) -> bool:
    with _session() as s:
        doc = s.get(DocumentProjet, document_id)
        if doc is None or doc.project_id != project_id:
            return False
        p = _dossier(project_id) / doc.fichier
        if p.is_file() and not p.is_symlink():
            p.unlink()
        s.delete(doc)
        s.commit()
        return True
