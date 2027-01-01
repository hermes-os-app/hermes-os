"""SQLite engine/session plumbing shared by every table under
backend/memory/. Nothing outside this module should call
sqlalchemy.create_engine directly.

`init_db` does two things: create missing tables, then add missing
*columns* to tables that already exist. The second half exists because
`create_all` only ever creates whole tables — it silently leaves an
existing table alone even when the model has since grown a column. That
is not a hypothetical: `memory_long` was created before `project_id` was
added to MemoryEntry, so every project-scoped memory query raised
"no such column: memory_long.project_id" on any database predating that
change, while passing every test (tests build a fresh database, where
create_all does produce the current schema).

The reconciliation is deliberately additive-only: it adds nullable
columns, and NOT NULL ones whose model declares a constant default (the
default is then the backfill, already decided in the model), and nothing else. It never drops, renames, retypes, or reorders,
so it cannot lose data — which is what makes it safe to run
unconditionally at startup without a migration tool. Anything beyond
adding a nullable column (a NOT NULL addition, a type change, a
backfill) is a real migration and must stay a deliberate, reviewed step,
not something that happens silently on boot.
"""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger(__name__)

ATTENTE_VERROU_S = 20


class Base(DeclarativeBase):
    pass


def make_engine(sqlite_path: str) -> Engine:
    Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{sqlite_path}", future=True, connect_args={"timeout": ATTENTE_VERROU_S})
    event.listen(engine, "connect", _ouvrir_en_wal)
    return engine


def _ouvrir_en_wal(connexion, _enregistrement) -> None:
    """Lecteurs et écrivain ne s'attendent plus. 2026-12-24 : 40 « database is locked » en une heure, sur des lectures
    d'approbations et de travaux, la base étant la seule des trois restée en journal « delete »."""
    curseur = connexion.cursor()
    try:
        curseur.execute("PRAGMA journal_mode=WAL")
        curseur.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.OperationalError as erreur:
        # Le passage demande un instant sans autre lecteur ; la prochaine connexion le retentera.
        logger.info("base laissée dans son journal actuel : %s", erreur)
    finally:
        curseur.close()


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _load_all_models() -> None:
    """Import every module that maps a table, so Base.metadata is complete.

    Imported here rather than at module scope because each of these
    imports `Base` from this very module — a top-level import would be
    circular. By the time anything calls init_db, this module has
    finished loading, so the cycle doesn't exist any more.

    Without this, both create_all and the reconciliation below see only
    whatever models the *caller* happened to import first, which makes
    the resulting schema depend on import order — exactly the kind of
    invisible coupling that let memory_long drift in the first place.
    """
    from backend.memory import contradictions, episodic, skill_library, trace_service  # noqa: F401
    from backend.model_intelligence import bench_store  # noqa: F401
    from backend.model_intelligence import intelligence_store  # noqa: F401
    from backend.benchmark_suite import store as benchmark_suite_store  # noqa: F401
    from backend.benchmark_suite.reconnues import store as suites_reconnues_store  # noqa: F401
    from backend.benchmark_suite.qualif import store as qualification_store  # noqa: F401
    from backend.benchmark_suite.echelle import memoire as banc_memoire  # noqa: F401
    from backend.factory import store as factory_store  # noqa: F401
    from backend.memory import unified_sqlite_backend  # noqa: F401
    from backend.core import audit_log  # noqa: F401
    from backend.security import approvals  # noqa: F401
    from backend.tasks import task_manager  # noqa: F401
    from backend.workflows import run_store  # noqa: F401
    from backend.skills import decouverte  # noqa: F401

    try:
        from backend.conversation import conversation_store  # noqa: F401
        from backend.conversation import avis  # noqa: F401
        from backend.conversation import tours  # noqa: F401
        from backend.core import message_bus  # noqa: F401
        from backend.projects import project_manager  # noqa: F401
        from backend.projects import documents  # noqa: F401
    except ImportError:  # pragma: no cover - defensive, keeps init_db usable
        logger.debug("Optional model module unavailable during schema init", exc_info=True)


def _defaut_constant(column) -> str | None:
    """Le défaut d'une colonne NOT NULL, en SQL, s'il est une constante du modèle ; `None` sinon (fonction, clé, absent)."""
    if column.nullable or column.primary_key or column.default is None or not column.default.is_scalar:
        return None
    valeur = column.default.arg
    if isinstance(valeur, bool):
        return str(int(valeur))
    if isinstance(valeur, (int, float)):
        return repr(valeur)
    return "'" + valeur.replace("'", "''") + "'" if isinstance(valeur, str) else None


def _ajouter_colonne(engine: Engine, table: str, column, suffixe: str = "") -> None:
    type_sql = column.type.compile(engine.dialect)
    with engine.begin() as connection:
        connection.execute(text(f'ALTER TABLE "{table}" ADD COLUMN "{column.name}" {type_sql}{suffixe}'))
    logger.info("Added missing column %s.%s", table, column.name)


def _add_missing_columns(engine: Engine) -> list[str]:
    """Add nullable columns the models declare but the database lacks.

    Returns the "table.column" names it added, so a caller (or a test)
    can assert on what happened rather than inferring it.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    added: list[str] = []

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue  # create_all already made it, with every column
        present = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue
            defaut = _defaut_constant(column)
            if defaut is not None:
                # `memory_servie.canal` (2026-11-14) : NOT NULL avec `default="mcp"`, refusé ici, donc aucune trace
                # écrite pendant 39 jours et une erreur 500 sur « Pourquoi s'en souvient-il ». Le modèle avait décidé.
                _ajouter_colonne(engine, table.name, column, f" NOT NULL DEFAULT {defaut}")
                added.append(f"{table.name}.{column.name}")
                continue
            if not column.nullable or column.primary_key:
                # Adding a NOT NULL column to a populated table needs a
                # default and a backfill decision — a real migration, not
                # something to improvise at startup. Flag it loudly and
                # leave the schema untouched.
                logger.warning(
                    "Schema drift needs a real migration: %s.%s is missing and is "
                    "NOT NULL/primary key — not added automatically.",
                    table.name,
                    column.name,
                )
                continue
            _ajouter_colonne(engine, table.name, column)
            added.append(f"{table.name}.{column.name}")

    return added


def _projets_par_racine(connection) -> dict[str, str]:
    """`root_path` → `projects.id`, pour les projets reellement connus.

    Lu en SQL plutot qu'a travers `ProjectStore` : ce module est importe
    par tout ce qui touche a la memoire, et lui donner une dependance vers
    la couche projets creerait un cycle pour une lecture de deux colonnes.
    """
    try:
        lignes = connection.execute(
            text("SELECT id, root_path FROM projects WHERE root_path IS NOT NULL"))
    except Exception:          # table absente : rien a resoudre
        return {}
    return {racine: identifiant for identifiant, racine in lignes if racine}


def _migrer_les_projets_de_memoire(engine: Engine) -> list[str]:
    """Convertir `memory_long.project_id` d'un chemin vers `projects.id`.

    ## Pourquoi

    Un chemin de fichiers n'est pas une identite metier : il casse au
    premier deplacement, il est herite a tort par un projet recree au meme
    endroit, et il expose l'arborescence de l'utilisateur dans une base
    qui peut etre exportee. `projects.id` est un UUID, c'est deja ce que
    `MissionContext.project_id` porte et ce qu'Aegis resout.

    ## Ce qu'elle ne fait pas

    **Elle ne devine rien.** Une ligne n'est convertie que si son
    `project_id` est exactement le `root_path` d'un projet connu. Une
    ligne qui ne resout pas est laissee telle quelle et **signalee** —
    c'est le contrat d'Aegis sur le meme parametre, « don't fail open on
    the unexpected », applique a une migration.

    Elle ne touche ni au contenu, ni a la date, ni a `confidence`, ni a
    la provenance. Une migration qui transformerait une provenance
    inconnue en provenance connue serait une falsification.

    ## Idempotence

    Une ligne deja convertie porte un UUID, qui n'est le `root_path`
    d'aucun projet : elle ne correspond plus a aucune cle et n'est donc
    pas retouchee. Un second passage ne fait rien.
    """
    convertis: list[str] = []
    with engine.begin() as connection:
        try:
            connection.execute(text("SELECT 1 FROM memory_long LIMIT 1"))
        except Exception:      # table absente : rien a migrer
            return convertis
        par_racine = _projets_par_racine(connection)
        if not par_racine:
            return convertis

        lignes = list(connection.execute(text(
            "SELECT id, project_id FROM memory_long WHERE project_id IS NOT NULL")))
        inconnus: list[str] = []
        for identifiant, projet in lignes:
            cible = par_racine.get(projet)
            if cible is None:
                if projet not in par_racine.values():
                    inconnus.append(projet)
                continue        # deja un UUID connu, ou non resolu
            connection.execute(
                text("UPDATE memory_long SET project_id = :cible WHERE id = :id"),
                {"cible": cible, "id": identifiant})
            convertis.append(identifiant)

    if convertis:
        logger.info("memory_long : %d entree(s) converties du chemin vers "
                    "projects.id", len(convertis))
    for projet in sorted(set(inconnus)) if lignes else []:
        logger.warning(
            "memory_long : project_id %r ne resout vers aucun projet connu — "
            "laisse tel quel, jamais devine", projet)
    return convertis


#: Bases déjà mises à niveau par ce processus. `init_db` a vingt appelants, dont certains à chaque requête : le relevé
#: complet du schéma repassait plusieurs fois par seconde, et son avertissement a rempli le journal (64 556 lignes en
#: trois jours, 2026-12-23). `schema_version` change à toute modification du schéma : un écart relance le relevé.
_A_JOUR: set[tuple] = set()


def _etat_du_schema(engine: Engine) -> tuple | None:
    chemin = engine.url.database
    if not chemin or chemin == ":memory:":
        return None
    try:
        inode = Path(chemin).stat().st_ino
    except OSError:
        return None
    with engine.connect() as connection:
        version = connection.execute(text("PRAGMA schema_version")).scalar()
    return (chemin, inode, version, len(Base.metadata.tables))


def init_db(engine: Engine) -> None:
    _load_all_models()
    if (etat := _etat_du_schema(engine)) is not None and etat in _A_JOUR:
        return
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    # HOS-249 : apres les colonnes, les donnees. L'ordre compte — la
    # migration lit `project_id`, qui doit exister.
    _migrer_les_projets_de_memoire(engine)
    if (etat := _etat_du_schema(engine)) is not None:
        _A_JOUR.add(etat)
