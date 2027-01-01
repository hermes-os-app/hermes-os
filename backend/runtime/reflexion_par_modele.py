"""La réflexion d'un modèle, activée ou coupée une fois pour toutes par
l'opérateur (2026-10-01).

L'opérateur : « pouvoir activer ou désactiver le raisonnement d'un modèle
facilement, sans passer par le code ». Jusqu'ici, le réglage durable d'un
modèle vivait à deux endroits que seule une édition de fichier atteignait :
la politique par type de tâche de `config/models.yaml` (le benchmark livré,
suivi par git) et `agent.reasoning_overrides` dans `~/.hermes/config.yaml`
(posé à la main le 2026-10-01 pour Ornith, côté Hermes Agent seulement).

Ce magasin est la place unique de ce choix, réglable depuis l'interface.
Ordre de priorité, du plus fort au plus faible :

1. le bouton « Réflexion » du chat, pour un tour ;
2. ce réglage, pour le modèle, partout — chat direct, chat par Hermes
   Agent et missions (le relais d'inférence l'applique aux requêtes de
   l'agent qui n'ont pas de réglage de tour) ;
3. la politique par type de tâche du catalogue.

Seuls les modèles dont le gabarit honore l'interrupteur (`thinking_control:
switch`) l'acceptent : sur un autre, le réglage ne ferait rien, et
l'enregistrer laisserait croire le contraire.

Persisté sous la racine d'état, à côté des overrides KV
(`llamacpp_overrides.py`), jamais dans `config/models.yaml`.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.runtime.reflexion_par_modele")


class ReglageInvalideError(ValueError):
    """Un modèle sans interrupteur de réflexion, ou inconnu du catalogue."""


def controle_de(tag: str) -> str:
    """`thinking_control` du catalogue llama.cpp pour `tag` (`none` si absent)."""
    from backend.core.config import load_models_config

    entree = (load_models_config().get("llamacpp") or {}).get(tag) or {}
    return entree.get("thinking_control") or "none"


class ReflexionParModele:
    def __init__(self, chemin: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._chemin_force = chemin
        self._valeurs: dict[str, bool] = {}
        self._charge()

    def _fichier(self) -> Path:
        if self._chemin_force is not None:
            return self._chemin_force
        from backend.core import etat

        return etat.chemin("config", "reflexion_par_modele.json")

    def _charge(self) -> None:
        fichier = self._fichier()
        if not fichier.exists():
            return
        try:
            brut = json.loads(fichier.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            logger.warning("réglages de réflexion illisibles à %s — ignorés", fichier)
            return
        self._valeurs = {t: v for t, v in brut.items() if isinstance(v, bool)}

    def _sauver(self) -> None:
        fichier = self._fichier()
        fichier.parent.mkdir(parents=True, exist_ok=True)
        ecrire_texte(fichier, json.dumps(self._valeurs, indent=2, ensure_ascii=False))

    def get(self, tag: str) -> Optional[bool]:
        with self._lock:
            return self._valeurs.get(tag)

    def tous(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._valeurs)

    def poser(self, tag: str, active: Optional[bool]) -> Optional[bool]:
        """`True`/`False` fixe la réflexion du modèle ; `None` rend la main
        à la politique par type de tâche."""
        if active is not None and controle_de(tag) != "switch":
            raise ReglageInvalideError(
                f"{tag} n'a pas d'interrupteur de réflexion (thinking_control: "
                f"{controle_de(tag)}) — le réglage n'y ferait rien")
        with self._lock:
            if active is None:
                self._valeurs.pop(tag, None)
            else:
                self._valeurs[tag] = active
            self._sauver()
            return active


_magasin: Optional[ReflexionParModele] = None


def get_reflexion_par_modele() -> ReflexionParModele:
    global _magasin
    if _magasin is None:
        _magasin = ReflexionParModele()
    return _magasin


def utiliser_pour_tests(magasin: Optional[ReflexionParModele]) -> None:
    """Tests : un magasin sur `tmp_path`, jamais la racine d'état réelle."""
    global _magasin
    _magasin = magasin


def reflexion_de(tag: str) -> Optional[bool]:
    """Le réglage durable de `tag`, ou `None`. Ne lève jamais : un magasin
    illisible ne doit pas empêcher de router."""
    try:
        return get_reflexion_par_modele().get(tag)
    except Exception:  # noqa: BLE001
        logger.debug("réglage de réflexion illisible pour %r", tag, exc_info=True)
        return None
