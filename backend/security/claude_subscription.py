"""Diagnostic non génératif de Claude Subscription DirectSDK."""
from __future__ import annotations

import importlib
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

IDENTIFIANT = "claude-subscription-directsdk-experimental"
TTL_ETAT_S = 30.0

_verrou_modules = threading.RLock()
_modules: tuple[Any, Any] | None = None
_verrou_etat = threading.Lock()
_cache_etat: dict[str, Any] = {"quand": 0.0, "valeur": None}


def _dossier_plugin() -> Path | None:
    """Trouve le plugin dans le foyer actif, puis dans le foyer utilisateur."""
    candidats: list[Path] = []
    foyer = os.environ.get("HERMES_HOME", "").strip()
    if foyer:
        candidats.append(Path(foyer).expanduser())
    candidats.append(Path.home() / ".hermes")

    vus: set[str] = set()
    for racine in candidats:
        cle = str(racine.resolve())
        if cle in vus:
            continue
        vus.add(cle)
        dossier = racine / "plugins" / IDENTIFIANT
        if (dossier / "directsdk_setup.py").is_file() and (
            dossier / "model_catalog.py"
        ).is_file():
            return dossier
    return None


def _charger_modules() -> tuple[Any, Any] | None:
    """Charge les helpers officiels installés, sans lancer de génération."""
    global _modules

    with _verrou_modules:
        if _modules is not None:
            return _modules

        dossier = _dossier_plugin()
        if dossier is None:
            return None

        chemin = str(dossier)
        deja_present = chemin in sys.path
        if not deja_present:
            sys.path.insert(0, chemin)

        try:
            # Le plugin utilise ces imports de premier niveau dans son mode
            # autonome. Le chemin est ajouté temporairement, pas globalement.
            setup = importlib.import_module("directsdk_setup")
            catalogue = importlib.import_module("model_catalog")

            # Refuser un module homonyme qui ne viendrait pas du plugin attendu.
            for module in (setup, catalogue):
                origine = Path(str(getattr(module, "__file__", ""))).resolve()
                if origine.parent != dossier.resolve():
                    return None

            _modules = (setup, catalogue)
            return _modules
        except Exception:
            return None
        finally:
            if not deja_present:
                try:
                    sys.path.remove(chemin)
                except ValueError:
                    pass


def etat(*, rafraichir: bool = False) -> dict[str, Any]:
    """Vérifie `claude auth status` via le helper du plugin.

    Une connexion valide n'implique pas que le quota de génération soit
    disponible. Aucun jeton ni sortie brute du CLI n'est conservé.
    """
    maintenant = time.monotonic()
    with _verrou_etat:
        valeur = _cache_etat.get("valeur")
        if (
            not rafraichir
            and isinstance(valeur, dict)
            and maintenant - float(_cache_etat["quand"]) < TTL_ETAT_S
        ):
            return dict(valeur)

    modules = _charger_modules()
    if modules is None:
        resultat = {
            "disponible": False,
            "connecte": False,
            "plan": "",
            "raison": (
                "Plugin Claude Subscription DirectSDK introuvable ou "
                "catalogue officiel impossible à charger."
            ),
        }
    else:
        setup, _ = modules
        try:
            brut = setup.setup_status(timeout=5)
            disponible = brut.get("available") is True
            connecte = brut.get("logged_in") is True
            plan = str(brut.get("plan") or "")
            if not disponible:
                raison = str(
                    brut.get("detail")
                    or "Claude Code CLI indisponible dans l'environnement Hermes OS."
                )
            elif not connecte:
                raison = (
                    "Compte Claude non connecté dans l'environnement du service. "
                    "Vérifie `claude auth status` avec le même utilisateur."
                )
            else:
                raison = (
                    f"{plan} connecté via Claude Code."
                    if plan
                    else "Compte Claude connecté via Claude Code."
                )
            resultat = {
                "disponible": disponible,
                "connecte": connecte,
                "plan": plan,
                "raison": raison,
            }
        except Exception as exc:
            resultat = {
                "disponible": False,
                "connecte": False,
                "plan": "",
                "raison": (
                    "Vérification Claude impossible : "
                    f"{type(exc).__name__}."
                ),
            }

    with _verrou_etat:
        _cache_etat.update(quand=time.monotonic(), valeur=dict(resultat))
    return dict(resultat)


def modeles() -> list[dict[str, Any]]:
    """Renvoie les routes épinglées par le catalogue officiel installé."""
    modules = _charger_modules()
    if modules is None:
        return []

    setup, catalogue = modules
    resultat: list[dict[str, Any]] = []
    for identifiant, metadata in catalogue.MODEL_METADATA.items():
        if not isinstance(metadata, dict):
            continue
        canonique = str(metadata.get("canonical_model") or identifiant)
        try:
            nom = str(setup._catalog_label(canonique))
        except Exception:
            nom = canonique

        resultat.append({
            "id": str(identifiant),
            "nom": nom,
            "contexte": int(metadata.get("context_window") or 0),
        })

    resultat.sort(key=lambda modele: (modele["nom"].lower(), modele["id"]))
    return resultat


def service_catalogue() -> dict[str, Any]:
    """DTO compatible avec le sélecteur cloud existant."""
    connexion = etat()
    modeles_disponibles = modeles() if connexion["connecte"] else []
    ouvert = bool(connexion["connecte"] and modeles_disponibles)

    raison = ""
    if not connexion["connecte"]:
        raison = str(connexion["raison"])
    elif not modeles_disponibles:
        raison = "Compte connecté, mais catalogue des modèles DirectSDK indisponible."

    return {
        "service": IDENTIFIANT,
        "nom": "Claude Pro · DirectSDK",
        # Pas de facturation à la clé API : le quota reste celui de l'abonnement.
        "payant": False,
        "mode_authentification": "abonnement",
        "configuree": bool(connexion["connecte"]),
        "ouvert": ouvert,
        "raison": raison,
        "modeles": ([
            {**modele, "id": f"{IDENTIFIANT}:{modele['id']}"}
            for modele in modeles_disponibles
        ] if ouvert else []),
    }
