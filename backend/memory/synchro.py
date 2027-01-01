"""Synchronisation incrémentale d'une source de documents (§9.3 Lot B, item 9).

Repris de `connectors/sync_engine.py` d'OpenJarvis (commit `52659ca`),
adapté à ce que Hermes OS synchronise : des fichiers (un vault Obsidian,
un dossier indexé depuis le cockpit), pas une API paginée.

**Le curseur est par élément, pas par source.** OpenJarvis garde un
curseur de pagination et une date `since` par connecteur. Pour un système
de fichiers, une date ne suffit pas : un `git checkout`, une copie ou une
synchronisation Obsidian posent des mtimes dans le passé, et un filtre
« modifié depuis » les manquerait. Chaque élément garde donc son
empreinte (SHA-256 du texte), sa taille, son mtime et la version du
découpage qui l'a produit. mtime et taille servent de pré-filtre — un
élément dont ni l'un ni l'autre n'a bougé n'est pas relu ; l'empreinte
tranche quand ils ont bougé.

**Reprise.** Chaque élément indexé est enregistré aussitôt, pas en fin de
passe : une passe interrompue (service d'embedding tombé, arrêt du
backend) reprend là où elle s'est arrêtée, sans refaire ce qui est fait.
Sur ce CPU, un document de douze morceaux coûte plusieurs secondes
d'embedding ; réindexer un vault entier pour une note changée, c'était le
comportement d'avant.

**Suppressions — seulement après une passe complète.** Un élément absent
de la source est retiré de l'index, mais uniquement si la passe a tout
parcouru. La leçon d'OpenJarvis #782, transposée : une passe interrompue
n'a pas vu tous les éléments, et en déduire des absences effacerait des
documents bien présents.
"""
from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from backend.memory.decoupage import VERSION_DECOUPAGE

_SCHEMA = """
CREATE TABLE IF NOT EXISTS synchro_sources (
    source_id        TEXT PRIMARY KEY,
    derniere_synchro TEXT,
    elements         INTEGER NOT NULL DEFAULT 0,
    erreur           TEXT
);
CREATE TABLE IF NOT EXISTS synchro_elements (
    source_id  TEXT NOT NULL,
    element_id TEXT NOT NULL,
    empreinte  TEXT NOT NULL,
    taille     INTEGER,
    mtime_ns   INTEGER,
    version    TEXT NOT NULL,
    morceaux   INTEGER NOT NULL DEFAULT 0,
    indexe_le  TEXT NOT NULL,
    PRIMARY KEY (source_id, element_id)
);
"""


class ArretSynchro(Exception):
    """Levée par l'indexeur pour arrêter la passe (service tombé) : la
    passe s'arrête là, ce qui est fait reste fait, rien n'est supprimé."""


@dataclass(frozen=True)
class Element:
    """Un élément d'une source. `lire()` n'est appelé que si l'élément a
    pu changer."""

    element_id: str
    lire: Callable[[], str]
    meta: dict = field(default_factory=dict)
    taille: int | None = None
    mtime_ns: int | None = None


@dataclass
class Bilan:
    ajoutes: int = 0
    modifies: int = 0
    inchanges: int = 0
    supprimes: int = 0
    vides: int = 0
    morceaux: int = 0
    echecs: list[str] = field(default_factory=list)
    #: La passe s'est arrêtée avant la fin : rien n'a été supprimé.
    interrompue: bool = False

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in (
            "ajoutes", "modifies", "inchanges", "supprimes", "vides",
            "morceaux", "echecs", "interrompue")}


def empreinte(texte: str) -> str:
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()


def element_de_fichier(chemin: Path, element_id: str, meta: dict,
                       lire: Callable[[], str] | None = None) -> Element:
    st = chemin.stat()
    return Element(element_id, lire or (lambda: chemin.read_text(encoding="utf-8",
                                                                 errors="replace")),
                   meta, st.st_size, st.st_mtime_ns)


class EtatSynchro:
    """L'état persistant des synchronisations, un fichier SQLite."""

    def __init__(self, chemin: str | Path) -> None:
        self._chemin = str(chemin)
        Path(self._chemin).parent.mkdir(parents=True, exist_ok=True)
        with self._connexion() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _connexion(self):
        c = sqlite3.connect(self._chemin, timeout=30.0)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA journal_mode=WAL")
            yield c
            c.commit()
        finally:
            c.close()

    def etat(self, source_id: str) -> dict | None:
        with self._connexion() as c:
            r = c.execute("SELECT * FROM synchro_sources WHERE source_id = ?",
                          (source_id,)).fetchone()
            return dict(r) if r else None

    def sources(self) -> list[str]:
        with self._connexion() as c:
            return [r["source_id"] for r in c.execute("SELECT source_id FROM synchro_sources ORDER BY source_id")]

    def elements(self, source_id: str) -> dict[str, dict]:
        with self._connexion() as c:
            return {r["element_id"]: dict(r) for r in c.execute(
                "SELECT * FROM synchro_elements WHERE source_id = ?", (source_id,))}

    def oublier(self, source_id: str) -> None:
        """À appeler quand une source change de cible (autre vault) : sans
        ça, ses anciens éléments seraient comparés à la nouvelle."""
        with self._connexion() as c:
            c.execute("DELETE FROM synchro_elements WHERE source_id = ?", (source_id,))
            c.execute("DELETE FROM synchro_sources WHERE source_id = ?", (source_id,))

    def _noter(self, source_id: str, e: Element, emp: str, morceaux: int) -> None:
        with self._connexion() as c:
            c.execute(
                "INSERT INTO synchro_elements VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source_id, element_id) DO UPDATE SET empreinte = excluded.empreinte, "
                "taille = excluded.taille, mtime_ns = excluded.mtime_ns, "
                "version = excluded.version, morceaux = excluded.morceaux, "
                "indexe_le = excluded.indexe_le",
                (source_id, e.element_id, emp, e.taille, e.mtime_ns, VERSION_DECOUPAGE,
                 morceaux, datetime.now(UTC).isoformat()))

    def _retirer(self, source_id: str, element_id: str) -> None:
        with self._connexion() as c:
            c.execute("DELETE FROM synchro_elements WHERE source_id = ? AND element_id = ?",
                      (source_id, element_id))

    def _clore(self, source_id: str, *, complete: bool, erreur: str | None) -> None:
        with self._connexion() as c:
            n = c.execute("SELECT COUNT(*) FROM synchro_elements WHERE source_id = ?",
                          (source_id,)).fetchone()[0]
            # La date n'avance qu'à la fin d'une passe complète : elle dit
            # « tout était à jour à ce moment-là », rien de moins.
            c.execute(
                "INSERT INTO synchro_sources VALUES (?, ?, ?, ?) "
                "ON CONFLICT(source_id) DO UPDATE SET elements = excluded.elements, "
                "erreur = excluded.erreur, derniere_synchro = "
                "COALESCE(excluded.derniere_synchro, synchro_sources.derniere_synchro)",
                (source_id, datetime.now(UTC).isoformat() if complete else None, n, erreur))

    def synchroniser(
        self,
        source_id: str,
        elements: Iterable[Element],
        *,
        indexer: Callable[[str, str, dict], int],
        supprimer: Callable[[str], object],
    ) -> Bilan:
        """Une passe. `indexer(element_id, texte, meta)` rend le nombre de
        morceaux écrits ; il lève `ArretSynchro` pour arrêter la passe, toute
        autre exception ne compte que pour l'élément en cause.
        `supprimer(element_id)` retire un élément disparu de l'index."""
        connus = self.elements(source_id)
        vus: set[str] = set()
        bilan = Bilan()
        erreur: str | None = None
        for e in elements:
            vus.add(e.element_id)
            avant = connus.get(e.element_id)
            a_jour = avant is not None and avant["version"] == VERSION_DECOUPAGE
            if (a_jour and e.taille is not None and e.mtime_ns is not None
                    and avant["taille"] == e.taille and avant["mtime_ns"] == e.mtime_ns):
                bilan.inchanges += 1
                continue
            try:
                texte = e.lire()
            # Toute erreur de lecture — refus d'Aegis, format sans
            # extracteur, fichier disparu entre-temps — ne concerne que
            # cet élément.
            except Exception as exc:  # noqa: BLE001 - dit dans le bilan
                bilan.echecs.append(f"{e.element_id} : {exc}")
                continue
            # L'en-tête n'est pas dans le texte : marquer « confidentielle » une note déjà indexée ne changeait rien à l'index.
            emp = empreinte(texte + ("\0confidentiel" if e.meta.get("confidentiel") else ""))
            if a_jour and avant["empreinte"] == emp:
                # Touché sans être modifié : on retient le nouveau mtime pour
                # ne plus le relire.
                self._noter(source_id, e, emp, avant["morceaux"])
                bilan.inchanges += 1
                continue
            if not texte.strip():
                if avant is not None:
                    supprimer(e.element_id)
                    self._retirer(source_id, e.element_id)
                bilan.vides += 1
                continue
            try:
                n = indexer(e.element_id, texte, e.meta)
            except ArretSynchro as exc:
                bilan.echecs.append(f"{e.element_id} : {exc}")
                bilan.interrompue = True
                erreur = str(exc)
                break
            except Exception as exc:  # noqa: BLE001 - dit dans le bilan, jamais avalé
                bilan.echecs.append(f"{e.element_id} : {exc}")
                continue
            self._noter(source_id, e, emp, n)
            bilan.morceaux += n
            if avant is None:
                bilan.ajoutes += 1
            else:
                bilan.modifies += 1
        if not bilan.interrompue:
            for disparu in set(connus) - vus:
                supprimer(disparu)
                self._retirer(source_id, disparu)
                bilan.supprimes += 1
        # Complète = rien d'interrompu ni d'échoué : un élément en échec
        # n'est pas enregistré et sera repris à la prochaine passe.
        self._clore(source_id, complete=not (bilan.interrompue or bilan.echecs),
                    erreur=erreur or ("; ".join(bilan.echecs[:3]) or None))
        return bilan


__all__ = ["ArretSynchro", "Bilan", "Element", "EtatSynchro", "element_de_fichier",
           "empreinte"]
