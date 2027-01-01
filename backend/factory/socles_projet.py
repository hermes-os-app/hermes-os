"""Les socles de projet : un squelette testé que Hermes OS pose sur un projet neuf, au lieu de le faire écrire (proposition 8).

m4 (API FastAPI de notes avec comptes) a échoué trois fois sur sa tâche de fondation au banc du 2026-11-07 (v3p, v3q, v3r :
`create_app`, base SQLite, dépendances, authentification), « aucun fichier modifié » après des dizaines de minutes. Ce qui
est commun à toute API de ce genre n'a pas à se réinventer à 25 tok/s : il se pose, déjà vert, et le constructeur l'adapte.

Ce n'est pas Hermes OS qui choisit l'architecture : le planificateur voit le catalogue (`catalogue`) sur un projet neuf et
nomme un socle s'il convient (`"socle"` à côté de `"taches"`), ou aucun. Hermes OS pose ce qui est nommé, après le contrôle
« tests rouges d'abord » (un socle ferait passer des tests sur un projet censé vide), sans jamais écraser un fichier.

Chaque socle est **vérifié** : ses propres tests passent dans la suite de Hermes OS (`test_factory_socles_projet.py`), et
ils deviennent des tests du projet, que la porte de fin rejoue après chaque incrément.
"""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("hermes_os.factory.socles_projet")

DOSSIER = Path(__file__).resolve().parents[2] / "config" / "factory_socles"
#: Ce qui reste dans le dépôt de Hermes OS quand ses tests tournent dans le dossier d'un socle.
_JAMAIS_COPIES = {"__pycache__", ".pytest_cache", "node_modules"}


@dataclass(frozen=True)
class Socle:
    id: str
    libelle: str
    #: Ce que le planificateur lit : ce que le socle fournit, et ce qui reste à adapter.
    description: str
    recettes: tuple[str, ...]


SOCLES: dict[str, Socle] = {s.id: s for s in (
    Socle("api_fastapi", "API FastAPI, SQLite, comptes",
          "`app/main.py` (`create_app(chemin_base)` et `app`, chemin de la base lu dans la variable `APP_DB` à renommer), "
          "`app/db.py` (connexion SQLite par requête, schéma), `app/securite.py` (mots de passe PBKDF2, jetons opaques), "
          "routes POST /auth/register (201, 409, 422), POST /auth/login (bearer, 401), GET /auth/me (401 sans jeton), "
          "`requirements.txt`, `tests/test_socle_api.py` (5 tests verts). Les routes métier s'ajoutent dans `create_app` "
          "avec `Depends(utilisateur)`",
          ("application_web", "script")),
    Socle("module_node", "Module Node.js ESM sans dépendance",
          "`package.json` (`\"type\": \"module\"`, script test = `node --test`), `src/index.js`, `test/socle.test.js` "
          "(à remplacer par les tests de la demande)",
          ("script", "application_web")),
    Socle("site_statique", "Page statique accessible",
          "`index.html` (lang, viewport, lien d'évitement, header/main/footer) et `styles.css` (mobile d'abord, variables "
          "de couleur, focus visible, rien ne déborde à 390 px)",
          ("site_statique",)),
)}


def catalogue() -> str:
    """La consigne du planificateur d'un projet neuf : les socles qu'il peut nommer."""
    lignes = "\n".join(f"- `{s.id}` ({s.libelle}) : {s.description}." for s in SOCLES.values())
    return ("Socles vérifiés que Hermes OS peut poser avant la première tâche, tests verts compris :\n" + lignes + "\n"
            "Si l'un correspond à la demande, ajoute `\"socle\": \"<id>\"` à côté de `\"taches\"` ; la première tâche part alors "
            "de ses fichiers (adapte les noms à la demande) au lieu de les écrire. Aucun ne convient : n'en nomme aucun.\n\n")


def fichiers(socle_id: str) -> list[str]:
    racine = DOSSIER / socle_id
    return sorted(p.relative_to(racine).as_posix() for p in racine.rglob("*")
                  if p.is_file() and not _JAMAIS_COPIES & set(p.relative_to(racine).parts) and p.suffix != ".db")


def poser(socle_id: str, workspace: str) -> list[str]:
    """Copie le socle dans `workspace`, sans écraser un fichier existant. Rend les chemins créés. `KeyError` si inconnu."""
    socle = SOCLES[socle_id]
    racine, cible = DOSSIER / socle.id, Path(workspace)
    crees = []
    for rel in fichiers(socle.id):
        destination = cible / rel
        if destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(racine / rel, destination)
        crees.append(rel)
    logger.info("socle %s posé dans %s : %d fichier(s)", socle.id, workspace, len(crees))
    return crees
