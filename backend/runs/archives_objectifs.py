"""Les objectifs de l'ancien moteur autonome, en lecture seule.

Le moteur autonome est retiré (audit F13, 2026-12-23) : confier un but passe
par la Factory. Les objectifs qu'il avait enregistrés restent dans la table
`objectifs` de la base de Hermes, et la vue d'exécution doit continuer à les
montrer — une exécution connue ne disparaît pas parce que son moteur n'existe
plus. Ce module est tout ce qui reste de lui : il lit le document que le
moteur écrivait, ne reprend rien, et ne sait plus rien écrire. Un objectif
archivé ne se reprend ni ne s'annule ; il se lit, et se retire de la liste.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

#: La table existe déjà chez l'opérateur ; sur une installation neuve elle est
#: vide, et `IF NOT EXISTS` évite qu'une lecture échoue faute de table.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS objectifs (
    goal_id TEXT PRIMARY KEY,
    mission_id TEXT NOT NULL DEFAULT '',
    statut TEXT NOT NULL DEFAULT '',
    cree_le TEXT NOT NULL,
    maj_le TEXT NOT NULL,
    document TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS objectifs_mission ON objectifs(mission_id);
CREATE INDEX IF NOT EXISTS objectifs_cree ON objectifs(cree_le);
"""


def _date(brut: Any) -> Optional[datetime]:
    if not brut:
        return None
    try:
        return datetime.fromisoformat(str(brut))
    except ValueError:
        return None


@dataclass(frozen=True)
class ObjectifArchive:
    """Ce que la vue d'exécution lit d'un objectif : des faits écrits, jamais
    un état vivant. `statut` garde le vocabulaire de l'ancien moteur
    (`executing`, `paused`, `completed`…) : l'objectif s'est arrêté là."""

    goal_id: str
    demande: str = ""
    interprete: str = ""
    contraintes: dict = field(default_factory=dict)
    statut: str = "received"
    langue: str = ""
    domaine: str = ""
    complexite: float = 0.5
    chemin_local: str = ""
    depot: str = ""
    branche: str = ""
    memoire: str = ""
    cree_le: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    fini_le: Optional[datetime] = None
    approbation: str = ""
    raison: str = ""
    mission_id: str = ""
    rapport: Optional[dict] = None


def _depuis(ligne: dict) -> Optional[ObjectifArchive]:
    document = ligne.get("document") or {}
    g = document.get("goal") or {}
    goal_id = str(g.get("goal_id") or ligne.get("goal_id") or "")
    if not goal_id:
        return None
    rapport = document.get("rapport")
    return ObjectifArchive(
        goal_id=goal_id,
        demande=str(g.get("user_request") or ""),
        interprete=str(g.get("interpreted_goal") or ""),
        contraintes=dict(g.get("contraints") or {}),
        statut=str(g.get("status") or ligne.get("statut") or "received"),
        langue=str(g.get("language") or ""),
        domaine=str(g.get("domain") or ""),
        complexite=float(g.get("complexity") or 0.5),
        chemin_local=str(g.get("local_path") or ""),
        depot=str(g.get("repository") or ""),
        branche=str(g.get("branch") or ""),
        memoire=str(g.get("knowledge_context") or ""),
        cree_le=_date(g.get("created_at")) or _date(ligne.get("cree_le")) or datetime.now(timezone.utc),
        fini_le=_date(g.get("completed_at")),
        approbation=str(g.get("approbation") or ""),
        raison=str(g.get("raison") or ""),
        mission_id=str(ligne.get("mission_id") or ""),
        rapport=rapport if isinstance(rapport, dict) else None,
    )


class ArchiveObjectifs:
    def __init__(self, db: Any = None) -> None:
        from backend.storage.database_manager import DatabaseManager

        self._db = db or DatabaseManager()
        self._db.initialize()
        self._verrou = threading.RLock()
        conn = self._db.get_connection()
        conn.executescript(_SCHEMA)
        conn.commit()

    @staticmethod
    def _decoder(ligne: dict) -> dict:
        d = dict(ligne)
        try:
            d["document"] = json.loads(d.get("document") or "{}")
        except (TypeError, ValueError):
            d["document"] = {}
        return d

    def lire(self, goal_id: str) -> Optional[ObjectifArchive]:
        ligne = self._db.fetch_one("SELECT * FROM objectifs WHERE goal_id = ?", (goal_id,))
        return _depuis(self._decoder(ligne)) if ligne else None

    def tous(self, limite: int = 200) -> list[ObjectifArchive]:
        lignes = self._db.fetch_all(
            "SELECT * FROM objectifs ORDER BY cree_le DESC LIMIT ?", (int(limite),))
        return [o for o in (_depuis(self._decoder(l)) for l in lignes) if o is not None]

    def objectif_de_mission(self, mission_id: str) -> str:
        if not mission_id:
            return ""
        ligne = self._db.fetch_one(
            "SELECT goal_id FROM objectifs WHERE mission_id = ?", (mission_id,))
        return str((ligne or {}).get("goal_id") or "")

    def supprimer(self, goal_id: str) -> bool:
        """Retirer une ligne de la liste. Ce que l'objectif a produit dans le
        workspace, ses runs et l'audit restent."""
        with self._verrou:
            existait = self._db.fetch_one(
                "SELECT goal_id FROM objectifs WHERE goal_id = ?", (goal_id,)) is not None
            self._db.execute("DELETE FROM objectifs WHERE goal_id = ?", (goal_id,))
        return existait


_instance: Optional[ArchiveObjectifs] = None
_verrou_instance = threading.Lock()


def archive() -> ArchiveObjectifs:
    global _instance
    with _verrou_instance:
        if _instance is None:
            _instance = ArchiveObjectifs()
        return _instance


def remplacer(nouvelle: Optional[ArchiveObjectifs]) -> None:
    """Injecter une archive (tests) ou revenir à celle de la base réelle."""
    global _instance
    with _verrou_instance:
        _instance = nouvelle


__all__ = ["ArchiveObjectifs", "ObjectifArchive", "archive", "remplacer"]
