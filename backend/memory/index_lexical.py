"""Index plein texte des morceaux documentaires (§9.3 Lot B, item 7).

Repris de `connectors/hybrid_search.py` d'OpenJarvis (commit `52659ca`) :
BM25 par SQLite FTS5 à côté des vecteurs, filtre de métadonnées appliqué
aux deux jambes.

Pourquoi une seconde jambe : un embedding rapproche des sens, pas des
chaînes. Mesuré sur 16 questions qui nomment un identifiant exact
(`find_by_any_capability`, `ci.task.failed`…) : les vecteurs ne mettaient
le bon document dans leurs 20 premiers que 13 fois ; BM25, 16.

**La fusion par rangs réciproques d'OpenJarvis n'est pas reprise** : elle
a été mesurée et perd (voir `DocumentStore.candidats`). Les deux jambes
se combinent par union, pour le reranker qui seul juge.

Le magasin de vérité reste la collection Chroma : cet index en est un
miroir, reconstruit depuis elle quand ils divergent (`DocumentStore`),
jamais l'inverse. Il vit dans son propre fichier SQLite, à côté de
Chroma, parce qu'aucun des deux n'a à connaître le schéma de l'autre.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from contextlib import contextmanager
from pathlib import Path

#: Mots vides retirés de la requête. Une requête FTS5 en `OR` sur « le »,
#: « de », « the » ramène tout le corpus : BM25 les pèse faiblement, mais
#: ils font entrer dans le classement lexical des morceaux qui n'ont rien
#: en commun avec la question, et RRF leur donne alors un rang.
_MOTS_VIDES = frozenset("""
a à au aux avec ce ces cet cette comment dans de des du elle en est et être
il ils je la le les leur lui ma mais me même mes mon ne ni nos notre nous on
ou où par pas pour qu que quel quelle quelles quels qui sa sans se ses son
sont sur ta te tes ton tu un une vos votre vous y c d j l m n s t qu est-ce
an and are as at be by do does for from how in is it of on or that the this
to was what when where which who why with
""".split())

_JETON = re.compile(r"[\w][\w.\-]*[\w]|\w", re.UNICODE)
_CLE = re.compile(r"^\w+$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS morceaux (
    rowid   INTEGER PRIMARY KEY,
    id      TEXT NOT NULL UNIQUE,
    meta    TEXT NOT NULL DEFAULT '{}',
    contenu TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS morceaux_fts USING fts5(
    contenu, content='morceaux', content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS morceaux_ai AFTER INSERT ON morceaux BEGIN
    INSERT INTO morceaux_fts(rowid, contenu) VALUES (new.rowid, new.contenu);
END;
CREATE TRIGGER IF NOT EXISTS morceaux_ad AFTER DELETE ON morceaux BEGIN
    INSERT INTO morceaux_fts(morceaux_fts, rowid, contenu)
    VALUES ('delete', old.rowid, old.contenu);
END;
CREATE TRIGGER IF NOT EXISTS morceaux_au AFTER UPDATE ON morceaux BEGIN
    INSERT INTO morceaux_fts(morceaux_fts, rowid, contenu)
    VALUES ('delete', old.rowid, old.contenu);
    INSERT INTO morceaux_fts(rowid, contenu) VALUES (new.rowid, new.contenu);
END;
"""


def requete_fts(texte: str) -> str:
    """Une question en langue naturelle → une requête FTS5 sûre.

    Chaque jeton est cité (FTS5 lit `-`, `:`, `"` comme des opérateurs) et
    les jetons sont joints par `OR` : une question n'a pas à contenir tous
    ses mots dans le même passage. Un identifiant composé
    (`Qwen3-VL`, `vram_gb_max`) reste un seul jeton cité, que FTS5 cherche
    comme une phrase."""
    vus: list[str] = []
    for jeton in _JETON.findall(texte.lower()):
        jeton = jeton.strip(".-")
        if len(jeton) < 2 or jeton in _MOTS_VIDES or jeton in vus:
            continue
        vus.append(jeton)
    return " OR ".join(f'"{j.replace(chr(34), "")}"' for j in vus)


class IndexLexical:
    """FTS5 sur les morceaux de la collection documentaire.

    Une connexion par opération : l'indexation tourne dans un fil
    (`asyncio.to_thread`), la recherche dans un autre, et SQLite en WAL
    sert les deux sans verrou partagé côté Python."""

    def __init__(self, chemin: str | Path) -> None:
        self._chemin = str(chemin)
        Path(self._chemin).parent.mkdir(parents=True, exist_ok=True)
        with self._connexion() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _connexion(self):
        c = sqlite3.connect(self._chemin, timeout=30.0)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            yield c
            c.commit()
        finally:
            c.close()

    def ajouter(self, morceaux: Iterable[tuple[str, str, dict]]) -> None:
        with self._connexion() as c:
            c.executemany(
                "INSERT INTO morceaux(id, meta, contenu) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET meta = excluded.meta, contenu = excluded.contenu",
                [(i, json.dumps(m or {}, ensure_ascii=False), t) for i, t, m in morceaux],
            )

    def supprimer(self, ids: Iterable[str]) -> None:
        with self._connexion() as c:
            c.executemany("DELETE FROM morceaux WHERE id = ?", [(i,) for i in ids])

    def documents_sous(self, dossier: str) -> set[str]:
        """Les documents importés d'un fichier de ce dossier, par leur identifiant sans numéro de morceau."""
        with self._connexion() as c:
            return {r[0].rsplit("-", 1)[0] for r in c.execute(
                "SELECT id FROM morceaux WHERE substr(json_extract(meta, '$.source_path'), 1, ?) = ?",
                (len(dossier) + 1, dossier.rstrip("/\\") + "/"))}

    def ids(self) -> set[str]:
        with self._connexion() as c:
            return {r[0] for r in c.execute("SELECT id FROM morceaux")}

    def raretes(self, racines: Iterable[str]) -> dict[str, float]:
        """Pour chaque début de mot, sa rareté dans l'index : proche de 0 s'il est partout."""
        from backend.knowledge.pertinence import rarete

        with self._connexion() as c:
            total = c.execute("SELECT count(*) FROM morceaux").fetchone()[0]
            compte = "SELECT count(*) FROM morceaux_fts WHERE morceaux_fts MATCH ?"
            return {r: rarete(total, c.execute(compte, (f'"{r}"*',)).fetchone()[0]) for r in racines if '"' not in r}

    def chercher(self, requete: str, n: int = 40, where: dict | None = None
                 ) -> list[tuple[str, float]]:
        """`[(id, score BM25)]`, meilleur d'abord (score positif, plus grand
        = plus pertinent). `where` : égalités sur les métadonnées, la seule
        forme de filtre Chroma que Hermes OS emploie (`project_id`)."""
        fts = requete_fts(requete)
        clauses, params = ["morceaux_fts MATCH ?"], [fts]
        # Validé avant tout : un filtre ignoré (`$or`…) laisserait passer
        # les morceaux d'un autre projet.
        for cle, valeur in (where or {}).items():
            if not _CLE.match(cle):
                raise ValueError(f"filtre non pris en charge : {cle!r}")
            # `{"$in": [...]}` : la portée d'une recherche (ce projet ou le
            # niveau global) — la même forme que le filtre Chroma, pour que
            # les deux jambes filtrent **pendant** la récupération, jamais
            # après (2026-10-16).
            if isinstance(valeur, dict) and set(valeur) == {"$in"} and isinstance(
                    valeur["$in"], list) and valeur["$in"] and all(
                    isinstance(v, (str, int, float)) for v in valeur["$in"]):
                clauses.append(f"json_extract(m.meta, '$.{cle}') IN "
                               f"({','.join('?' * len(valeur['$in']))})")
                params.extend(valeur["$in"])
                continue
            if isinstance(valeur, (dict, list)):
                raise ValueError(f"filtre non pris en charge : {cle!r}")
            clauses.append(f"json_extract(m.meta, '$.{cle}') = ?")
            params.append(valeur)
        if not fts:
            return []
        sql = (
            "SELECT m.id, -bm25(morceaux_fts) AS score FROM morceaux_fts "
            "JOIN morceaux m ON m.rowid = morceaux_fts.rowid "
            f"WHERE {' AND '.join(clauses)} ORDER BY score DESC LIMIT ?"
        )
        with self._connexion() as c:
            return [(r[0], float(r[1])) for r in c.execute(sql, [*params, n])]

    def chercher_tous(self, requete: str, n: int = 20) -> list[tuple[dict, str, float]]:
        """`[(métadonnées, extrait, score)]` : tous les mots, le dernier pouvant être en cours de frappe.

        `chercher` accepte un seul mot sur cinq, ce qui convient à une question ; dans la palette, taper un mot de plus
        doit resserrer la liste, pas l'élargir."""
        mots = [m for m in re.findall(r"\w+", requete.lower()) if m]
        if not mots:
            return []
        fts = " AND ".join(f'"{m}"' for m in mots[:-1] + [""] if m)
        fts = f'{fts} AND "{mots[-1]}"*' if fts else f'"{mots[-1]}"*'
        with self._connexion() as c:
            return [(json.loads(r[0]), r[1], float(r[2])) for r in c.execute(
                "SELECT m.meta, snippet(morceaux_fts, 0, '', '', '…', 14), -bm25(morceaux_fts) AS score "
                "FROM morceaux_fts JOIN morceaux m ON m.rowid = morceaux_fts.rowid "
                "WHERE morceaux_fts MATCH ? ORDER BY score DESC LIMIT ?", (fts, n))]


__all__ = ["IndexLexical", "requete_fts"]
