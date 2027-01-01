"""Les accès personnels : agenda, boîte e-mail, maison connectée.

Un fichier à part, lisible par le seul compte de l'utilisateur (`0600`), chiffré quand la session a un trousseau
(`backend/security/coffre.py`), écrit depuis l'interface et jamais rendu par une route. Aucun de
ces secrets ne va dans l'environnement du processus : chaque serveur de modèle et chaque agent lancé en hériterait.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Any
from urllib.parse import urlsplit

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.security import coffre

logger = logging.getLogger("hermes_os.connexions")
_verrou = threading.RLock()


class ConnexionRefusee(ValueError):
    """La raison, telle qu'elle s'affiche."""


def _fichier():
    return etat.chemin("config", "connexions.json")


def lire(genre: str) -> dict[str, Any]:
    try:
        d = coffre.ouvrir(_fichier().read_text(encoding="utf-8")).get(genre)
        return d if isinstance(d, dict) else {}
    except coffre.CoffreFerme as exc:
        logger.warning("connexions illisibles : %s", exc)
        return {}
    except (OSError, ValueError, AttributeError):
        return {}


def ecrire(genre: str, valeur: dict[str, Any] | None) -> None:
    with _verrou:
        f = _fichier()
        try:
            tout = coffre.ouvrir(f.read_text(encoding="utf-8"))
        except FileNotFoundError:
            tout = {}
        except coffre.CoffreFerme as exc:
            raise ConnexionRefusee(str(exc)) from exc
        except (OSError, ValueError) as exc:
            # Réécrire par-dessus effacerait les autres accès.
            raise ConnexionRefusee("le fichier des connexions est illisible : rien n'a été changé") from exc
        tout.pop(genre, None)
        if valeur is not None:
            tout[genre] = valeur
        ecrire_texte(f, coffre.sceller(tout))


def chiffrer_l_ancien() -> bool:
    """Au démarrage : un fichier d'avant le coffre est chiffré, une fois relu à l'identique. Sans trousseau, il reste tel quel."""
    with _verrou:
        f = _fichier()
        try:
            clair = f.read_text(encoding="utf-8")
            if coffre.scelle(clair):
                return False
            nouveau = coffre.sceller(json.loads(clair))
            if not coffre.scelle(nouveau) or coffre.ouvrir(nouveau) != json.loads(clair):
                return False
        except (OSError, ValueError, coffre.CoffreFerme):
            return False
        ecrire_texte(f, nouveau)
        logger.info("connexions chiffrées, clé gardée par la session")
        return True


def adresse(url: str, *, local: bool = False) -> str:
    """Une adresse web propre. En clair seulement vers la maison (`local`) : ailleurs, un mot de passe voyagerait à découvert."""
    url = url.strip()
    if url.startswith("webcal://"):
        url = "https://" + url.removeprefix("webcal://")
    morceaux = urlsplit(url)
    if morceaux.scheme not in ("http", "https") or not morceaux.hostname:
        raise ConnexionRefusee("adresse attendue : https://…")
    if morceaux.scheme == "http" and not (local or morceaux.hostname in ("localhost", "127.0.0.1")):
        raise ConnexionRefusee("cette adresse n'est pas chiffrée : il faut https://")
    if morceaux.username or morceaux.password:
        raise ConnexionRefusee("mets l'identifiant et le mot de passe dans leurs champs, pas dans l'adresse")
    return url
