"""Les réglages appris : ce qu'une proposition approuvée a changé (§9.3 Lot D,
item 21).

Une surcouche, jamais une réécriture de `config/models.yaml` ni d'une
constante : le catalogue livré et les seuils mesurés restent la référence
suivie par git, et rétablir revient à retirer une clé. Persistée sous la
racine d'état, à côté de la réflexion par modèle.

Fermée sur une liste de cibles : un réglage que rien ne lit ne doit pas
pouvoir s'enregistrer — il laisserait croire à un changement qui n'a pas
lieu (« le code existe » n'est pas « quelque chose l'appelle »).

- `laya.seuil_oui`, `laya.seuil_exigeant` : lus par
  `backend/integrations/laya/client.seuils()` à chaque classement ;
- `routage.<type de tâche>` : l'ordre des rôles candidats, lu par
  `ModelRouter` à chaque décision — seulement des rôles et des types déjà
  déclarés au catalogue.

Une valeur hors bornes ou inconnue du catalogue est ignorée à la lecture :
le routage ne doit jamais tomber parce qu'un fichier d'état a mal vieilli.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("hermes_os.learning.reglages")

#: Bornes des seuils de Laya. Sous 0,5, un « oui » est moins probable que
#: son contraire ; au-dessus de 0,99, Laya ne décide plus jamais rien.
SEUIL_MIN, SEUIL_MAX = 0.5, 0.99
#: Par moteur du classifieur (`integrations/laya/client.MOTEURS`) : leurs
#: échelles diffèrent, un seuil appris sur l'un ne vaut rien pour l'autre.
SEUILS = ("laya.seuil_oui", "laya.seuil_exigeant", "decide.seuil_oui", "decide.seuil_exigeant")
PREFIXE_ROUTAGE = "routage."


class ReglageInvalide(ValueError):
    pass


def valider(cle: str, valeur: Any, *, routing: Optional[dict] = None,
            roles: Optional[set[str]] = None) -> Any:
    """La valeur normalisée, ou `ReglageInvalide`."""
    if cle in SEUILS:
        try:
            v = round(float(valeur), 3)
        except (TypeError, ValueError) as exc:
            raise ReglageInvalide(f"{cle} : un nombre") from exc
        if not SEUIL_MIN <= v <= SEUIL_MAX:
            raise ReglageInvalide(f"{cle} : entre {SEUIL_MIN} et {SEUIL_MAX}")
        return v
    if cle.startswith(PREFIXE_ROUTAGE):
        if routing is None or roles is None:
            from backend.core.config import load_models_config

            cfg = load_models_config()
            routing, roles = cfg.get("routing") or {}, set(cfg.get("roles") or {})
        tache = cle[len(PREFIXE_ROUTAGE):]
        if tache not in routing:
            raise ReglageInvalide(f"type de tâche inconnu du catalogue : {tache}")
        if not isinstance(valeur, list) or not valeur or not all(isinstance(r, str) for r in valeur):
            raise ReglageInvalide(f"{cle} : une liste non vide de rôles")
        inconnus = [r for r in valeur if r not in roles]
        if inconnus:
            raise ReglageInvalide(f"rôles inconnus du catalogue : {inconnus}")
        if len(set(valeur)) != len(valeur):
            raise ReglageInvalide(f"{cle} : un rôle en double")
        return list(valeur)
    raise ReglageInvalide(f"cible inconnue : {cle}")


class ReglagesAppris:
    def __init__(self, chemin: Optional[Path] = None) -> None:
        self._lock = threading.Lock()
        self._chemin_force = chemin
        self._valeurs: dict[str, dict] = {}
        self._charge()

    def _fichier(self) -> Path:
        if self._chemin_force is not None:
            return self._chemin_force
        from backend.core import etat

        return etat.chemin("config", "reglages_appris.json")

    def _charge(self) -> None:
        fichier = self._fichier()
        if not fichier.exists():
            return
        try:
            brut = json.loads(fichier.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            logger.warning("réglages appris illisibles à %s — ignorés", fichier)
            return
        self._valeurs = {k: v for k, v in brut.items() if isinstance(v, dict) and "valeur" in v}

    def _sauver(self) -> None:
        fichier = self._fichier()
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps(self._valeurs, indent=2, ensure_ascii=False),
                              encoding="utf-8")
        temporaire.replace(fichier)

    def get(self, cle: str) -> Any:
        with self._lock:
            entree = self._valeurs.get(cle)
            return None if entree is None else entree["valeur"]

    def tous(self) -> dict[str, dict]:
        with self._lock:
            return json.loads(json.dumps(self._valeurs))

    def poser(self, cle: str, valeur: Any, *, proposition: str) -> None:
        """Valeur déjà validée par l'appelant (`valider`). `proposition` dit
        d'où elle vient : un réglage sans origine ne se rétablit pas en
        connaissance de cause."""
        with self._lock:
            self._valeurs[cle] = {"valeur": valeur, "proposition": proposition}
            self._sauver()

    def retirer(self, cle: str) -> bool:
        with self._lock:
            present = self._valeurs.pop(cle, None) is not None
            if present:
                self._sauver()
            return present


_magasin: Optional[ReglagesAppris] = None


def get_reglages() -> ReglagesAppris:
    global _magasin
    if _magasin is None:
        _magasin = ReglagesAppris()
    return _magasin


def utiliser_pour_tests(magasin: Optional[ReglagesAppris]) -> None:
    """Tests : un magasin sur `tmp_path`, jamais la racine d'état réelle."""
    global _magasin
    _magasin = magasin


def seuil(cle: str, defaut: float) -> float:
    """Le seuil appris, ou `defaut`. Ne lève jamais."""
    try:
        valeur = get_reglages().get(cle)
        return defaut if valeur is None else valider(cle, valeur)
    except Exception:  # noqa: BLE001 — un fichier d'état abîmé ne coupe pas Laya
        logger.debug("seuil appris illisible pour %s", cle, exc_info=True)
        return defaut


def routage(tache: str, defaut: list[str], roles: set[str], routing: dict) -> list[str]:
    """L'ordre appris des rôles pour `tache`, ou `defaut`. Ne lève jamais."""
    try:
        valeur = get_reglages().get(PREFIXE_ROUTAGE + tache)
        if valeur is None:
            return defaut
        return valider(PREFIXE_ROUTAGE + tache, valeur, routing=routing, roles=roles)
    except Exception:  # noqa: BLE001 — le routage ne tombe pas pour un réglage
        logger.debug("routage appris illisible pour %s", tache, exc_info=True)
        return defaut
