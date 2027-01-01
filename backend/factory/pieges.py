"""Les pièges connus (`config/factory_pieges.yaml`) : le conseil d'un défaut reconnu dans un problème confié à la réparation."""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from pathlib import Path

import yaml

logger = logging.getLogger(__name__)
FICHIER = Path(__file__).resolve().parents[2] / "config" / "factory_pieges.yaml"
MAX_CONSEILS = 3


def _charger(fichier: Path) -> list[tuple[str, re.Pattern[str], str]]:
    try:
        brut = yaml.safe_load(fichier.read_text(encoding="utf-8")) or {}
        return [(p["id"], re.compile(p["motif"], re.I), " ".join(str(p["conseil"]).split()))
                for p in brut.get("pieges") or []]
    except FileNotFoundError:
        return []
    except (OSError, KeyError, re.error, yaml.YAMLError):
        logger.warning("pièges connus illisibles (%s) : ignorés", fichier, exc_info=True)
        return []


@lru_cache(maxsize=1)
def _pieges() -> tuple[tuple[str, re.Pattern[str], str], ...]:
    """Les pièges du dépôt, puis ceux que l'opérateur a activés après une réparation (`apprentissage`)."""
    try:
        from backend.factory import apprentissage

        appris = _charger(apprentissage.fichier_appris())
    except Exception:  # noqa: BLE001 — l'apprentissage ne doit jamais empêcher la réparation
        appris = []
    return tuple(_charger(FICHIER) + appris)


def recharger() -> None:
    _pieges.cache_clear()


def conseils(texte: str) -> list[tuple[str, str]]:
    """`(id, conseil)` des pièges dont le motif apparaît dans `texte`, au plus `MAX_CONSEILS`."""
    return [(i, c) for i, motif, c in _pieges() if texte and motif.search(texte)][:MAX_CONSEILS]


def enrichir(probleme: str) -> str:
    """Le problème, suivi des conseils des pièges reconnus."""
    trouves = conseils(probleme)
    if not trouves:
        return probleme
    return probleme + "\nPièges connus reconnus par Hermes OS :\n" + "\n".join(f"- {c}" for _, c in trouves)
