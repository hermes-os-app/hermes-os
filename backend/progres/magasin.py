"""Un fichier JSON par sujet, écrit d'un bloc, et les bases lues sans jamais les ouvrir en écriture."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from backend.core import etat

logger = logging.getLogger("hermes_os.progres")
verrou = threading.RLock()


def fichier(nom: str) -> Path:
    return etat.chemin("progres", f"{nom}.json")


def lire(nom: str, defaut: Any) -> Any:
    try:
        d = json.loads(fichier(nom).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defaut
    except (OSError, ValueError):
        logger.warning("progrès : %s illisible, repris à vide", nom, exc_info=True)
        return defaut
    return d if isinstance(d, type(defaut)) else defaut


def ecrire(nom: str, valeur: Any) -> None:
    f = fichier(nom)
    f.parent.mkdir(parents=True, exist_ok=True)
    tampon = f.with_suffix(".tmp")
    tampon.write_text(json.dumps(valeur, ensure_ascii=False, indent=1), encoding="utf-8")
    tampon.replace(f)


def requete(base: str, sql: str, valeurs: tuple = ()) -> list[sqlite3.Row]:
    """Rien si la base ou la table n'existe pas encore : un PC neuf n'a pas d'échecs à montrer."""
    f = etat.racine() / "db" / base
    if not f.exists():
        return []
    with closing(sqlite3.connect(f"{f.as_uri()}?mode=ro", uri=True, timeout=5)) as c:
        c.row_factory = sqlite3.Row
        try:
            return c.execute(sql, valeurs).fetchall()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                return []
            raise
