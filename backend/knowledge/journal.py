"""Journal durable de l'export : ce qui a été écrit, où, et jusqu'où.

Aucun journal existant ne pouvait servir de file : le bus durable est
purgé à 7 jours et ne compte qu'une centaine d'événements (audit du
2026-10-16), et `execution_journal` ne voit que les exécutions. L'export
lit donc les sources directement, et ce journal tient pour chacune un
curseur, plus une ligne par note.

L'empreinte de ce qui a été **écrit** est ce qui détecte une note
modifiée à la main : un fichier dont l'empreinte diffère de la dernière
écriture n'est plus à Hermes OS, il n'est jamais écrasé (`ecriture.py`).

Une base à part (`db/knowledge.db`), pas une table de `hermes.db` : le
journal se reconstruit d'un vault et des sources, et le perdre ne doit
rien coûter d'autre.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS curseurs (
    famille TEXT PRIMARY KEY,
    curseur TEXT NOT NULL,
    maj_le TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    hos_id TEXT PRIMARY KEY,
    famille TEXT NOT NULL,
    nature TEXT NOT NULL,
    source_id TEXT NOT NULL,
    titre TEXT NOT NULL,
    chemin TEXT NOT NULL,
    projet TEXT NOT NULL DEFAULT '',
    jour TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL,
    empreinte_ecrite TEXT,
    statut TEXT NOT NULL,
    erreur TEXT NOT NULL DEFAULT '',
    maj_source TEXT NOT NULL DEFAULT '',
    maj_le TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notes_statut ON notes(statut);
CREATE INDEX IF NOT EXISTS notes_jour ON notes(jour);
CREATE INDEX IF NOT EXISTS notes_projet ON notes(projet);
CREATE INDEX IF NOT EXISTS notes_maj ON notes(maj_le);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    genre TEXT NOT NULL,
    simulation INTEGER NOT NULL,
    statut TEXT NOT NULL,
    compteurs TEXT NOT NULL DEFAULT '{}',
    debut TEXT NOT NULL,
    fin TEXT,
    erreur TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS jobs_debut ON jobs(debut);
"""

STATUTS_NOTE = ("a_jour", "conflit", "ignoree", "erreur")
STATUTS_JOB = ("en_cours", "termine", "echoue", "interrompu", "annule")


def maintenant() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class JournalExport:
    def __init__(self, chemin: Path | None = None) -> None:
        if chemin is None:
            from backend.core.etat import racine

            chemin = racine() / "db" / "knowledge.db"
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self._verrou = threading.RLock()
        self._conn = sqlite3.connect(str(self.chemin), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._verrou:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def fermer(self) -> None:
        with self._verrou:
            self._conn.close()

    # -- curseurs ------------------------------------------------------------
    def curseur(self, famille: str) -> str:
        with self._verrou:
            r = self._conn.execute(
                "SELECT curseur FROM curseurs WHERE famille=?", (famille,)).fetchone()
        return r["curseur"] if r else ""

    def poser_curseur(self, famille: str, curseur: str) -> None:
        with self._verrou:
            self._conn.execute(
                "INSERT INTO curseurs(famille, curseur, maj_le) VALUES(?,?,?) "
                "ON CONFLICT(famille) DO UPDATE SET curseur=excluded.curseur, maj_le=excluded.maj_le",
                (famille, curseur, maintenant()))
            self._conn.commit()

    def curseurs(self) -> dict[str, dict]:
        with self._verrou:
            rows = self._conn.execute("SELECT * FROM curseurs").fetchall()
        return {r["famille"]: {"curseur": r["curseur"], "maj_le": r["maj_le"]} for r in rows}

    # -- notes ---------------------------------------------------------------
    def note(self, hos_id: str) -> dict | None:
        with self._verrou:
            r = self._conn.execute("SELECT * FROM notes WHERE hos_id=?", (hos_id,)).fetchone()
        return dict(r) if r else None

    def enregistrer_note(self, *, hos_id: str, famille: str, nature: str, source_id: str,
                         titre: str, chemin: str, projet: str, jour: str, version: int,
                         empreinte_ecrite: str | None, statut: str, erreur: str = "",
                         maj_source: str = "") -> None:
        assert statut in STATUTS_NOTE, statut
        with self._verrou:
            self._conn.execute(
                "INSERT INTO notes(hos_id, famille, nature, source_id, titre, chemin, projet, jour,"
                " version, empreinte_ecrite, statut, erreur, maj_source, maj_le)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(hos_id) DO UPDATE SET famille=excluded.famille,"
                " nature=excluded.nature, source_id=excluded.source_id, titre=excluded.titre,"
                " chemin=excluded.chemin, projet=excluded.projet, jour=excluded.jour,"
                " version=excluded.version, empreinte_ecrite=excluded.empreinte_ecrite,"
                " statut=excluded.statut, erreur=excluded.erreur,"
                " maj_source=excluded.maj_source, maj_le=excluded.maj_le",
                (hos_id, famille, nature, source_id, titre, chemin, projet, jour, version,
                 empreinte_ecrite, statut, erreur, maj_source, maintenant()))
            self._conn.commit()

    def notes(self, *, jour: str | None = None, projet: str | None = None,
              statut: str | None = None, familles: tuple[str, ...] | None = None,
              limite: int = 200, decalage: int = 0) -> list[dict]:
        clauses, params = [], []
        if jour is not None:
            clauses.append("jour=?"); params.append(jour)
        if projet is not None:
            clauses.append("projet=?"); params.append(projet)
        if statut is not None:
            clauses.append("statut=?"); params.append(statut)
        if familles:
            clauses.append(f"famille IN ({','.join('?' * len(familles))})"); params += familles
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._verrou:
            rows = self._conn.execute(
                f"SELECT * FROM notes {where} ORDER BY maj_source DESC, hos_id LIMIT ? OFFSET ?",
                (*params, limite, decalage)).fetchall()
        return [dict(r) for r in rows]

    def compter(self) -> dict:
        with self._verrou:
            par_statut = {r[0]: r[1] for r in self._conn.execute(
                "SELECT statut, count(*) FROM notes GROUP BY statut")}
            par_famille = {r[0]: r[1] for r in self._conn.execute(
                "SELECT famille, count(*) FROM notes GROUP BY famille")}
        return {"par_statut": par_statut, "par_famille": par_famille,
                "total": sum(par_statut.values())}

    def chemin_pris(self, chemin: str, sauf: str) -> bool:
        with self._verrou:
            r = self._conn.execute(
                "SELECT 1 FROM notes WHERE chemin=? AND hos_id<>?", (chemin, sauf)).fetchone()
        return r is not None

    # -- jobs ----------------------------------------------------------------
    def ouvrir_job(self, genre: str, simulation: bool) -> str:
        job = "kjob_" + uuid.uuid4().hex[:12]
        with self._verrou:
            self._conn.execute(
                "INSERT INTO jobs(id, genre, simulation, statut, debut) VALUES(?,?,?,?,?)",
                (job, genre, int(simulation), "en_cours", maintenant()))
            self._conn.commit()
        return job

    def compter_job(self, job: str, compteurs: dict) -> None:
        with self._verrou:
            self._conn.execute("UPDATE jobs SET compteurs=? WHERE id=?",
                               (json.dumps(compteurs, ensure_ascii=False), job))
            self._conn.commit()

    def fermer_job(self, job: str, statut: str, compteurs: dict, erreur: str = "") -> None:
        assert statut in STATUTS_JOB, statut
        with self._verrou:
            self._conn.execute(
                "UPDATE jobs SET statut=?, compteurs=?, fin=?, erreur=? WHERE id=?",
                (statut, json.dumps(compteurs, ensure_ascii=False), maintenant(), erreur, job))
            self._conn.commit()

    def job(self, job: str) -> dict | None:
        with self._verrou:
            r = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
        return _job(r) if r else None

    def jobs(self, limite: int = 20) -> list[dict]:
        with self._verrou:
            rows = self._conn.execute(
                "SELECT * FROM jobs ORDER BY debut DESC, rowid DESC LIMIT ?", (limite,)).fetchall()
        return [_job(r) for r in rows]

    def reconcilier(self) -> int:
        """Un job `en_cours` au démarrage n'a plus de porteur : il est
        `interrompu`, jamais laissé « en cours » pour toujours. La reprise
        vient des curseurs, pas du job."""
        with self._verrou:
            n = self._conn.execute(
                "UPDATE jobs SET statut='interrompu', fin=?, "
                "erreur='processus arrêté pendant le job' WHERE statut='en_cours'",
                (maintenant(),)).rowcount
            self._conn.commit()
        return n


def _job(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["simulation"] = bool(d["simulation"])
    try:
        d["compteurs"] = json.loads(d["compteurs"] or "{}")
    except ValueError:
        d["compteurs"] = {}
    return d
