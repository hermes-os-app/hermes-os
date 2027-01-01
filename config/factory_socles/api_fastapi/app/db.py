"""Accès SQLite : une connexion par requête, schéma créé à la création de l'application."""
from __future__ import annotations

import sqlite3

SCHEMA = """
create table if not exists utilisateurs (
    id integer primary key autoincrement,
    email text not null unique,
    mot_de_passe text not null
);
create table if not exists jetons (
    jeton text primary key,
    utilisateur_id integer not null references utilisateurs (id) on delete cascade,
    cree_le real not null
);
"""


def connecter(chemin: str) -> sqlite3.Connection:
    connexion = sqlite3.connect(chemin, check_same_thread=False)
    connexion.row_factory = sqlite3.Row
    connexion.execute("pragma foreign_keys = on")
    return connexion


def initialiser(chemin: str) -> None:
    connexion = connecter(chemin)
    try:
        connexion.executescript(SCHEMA)
        connexion.commit()
    finally:
        connexion.close()
