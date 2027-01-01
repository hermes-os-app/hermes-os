"""Les changements d'un travail, mesurés contre le point de restauration.

**Défaut corrigé (2026-10-16).** La vérification d'une mission compare le
workspace avant et après **cette** mission. Après une réparation, la Factory
gardait donc les seuls fichiers de la réparation : un fichier d'authentification
créé au premier cycle sortait de la liste, et avec lui de l'escalade Aegis, de
l'applicabilité des revues et du Quality Gate. La vérité cumulée est l'écart
entre le disque et le point de restauration pris **avant** la construction ;
à défaut de point, on fusionne les vérifications successives.

Le diff textuel est donné aux relecteurs : ils lisent les changements exacts au
lieu de les rechercher dans le dossier. Un fichier trop gros ou binaire n'est
jamais coupé en silence — il est nommé, et le relecteur le lit sur le disque.
"""
from __future__ import annotations

import difflib
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: Au-delà, le diff d'un fichier n'est pas inclus (il est nommé).
MAX_FICHIER = 40_000
#: Au-delà, les fichiers suivants ne sont plus détaillés (ils sont nommés).
MAX_TOTAL = 60_000


#: Ce que les outils sèment sans que ce soit un changement du travail.
_BRUIT = ("__pycache__/", ".pytest_cache/", ".mypy_cache/", ".ruff_cache/", ".hermes/")


def _sans_bruit(chemins) -> list[str]:
    """Le rapport du premier travail réel (2026-10-21) listait quatre `.pyc` parmi
    les « fichiers créés » : le bytecode que pytest laisse en vérifiant. Ils
    gonflent le rapport et les revues, et peuvent déclencher une escalade."""
    return sorted(c for c in chemins
                  if not any(b in (c.replace("\\", "/") + "/") for b in _BRUIT)
                  and not c.endswith(".pyc"))


def cumul(checkpoint: str) -> Optional[dict[str, list[str]]]:
    """`{created, modified, deleted}` depuis le point de restauration, ou
    `None` s'il n'y en a pas ou qu'il est illisible."""
    if not checkpoint:
        return None
    try:
        from backend.checkpoints import checkpoint as cp

        e = cp.apercu(checkpoint)
    except Exception as exc:  # noqa: BLE001 — sans point lisible, on retombe sur la fusion
        logger.warning("point de restauration %s illisible (%r) : cumul par fusion", checkpoint, exc)
        return None
    # Sens de l'écart : ce qu'une restauration ferait. « À supprimer » =
    # apparu depuis, « à recréer » = disparu depuis.
    return {"created": _sans_bruit(e.a_supprimer), "modified": _sans_bruit(e.a_restaurer),
            "deleted": _sans_bruit(e.a_recreer)}


def fusionner(precedent: Optional[dict], nouveau: Optional[dict]) -> dict[str, list[str]]:
    """Cumul de deux vérifications successives, sans point de restauration."""
    p = {k: set((precedent or {}).get(k, [])) for k in ("created", "modified", "deleted")}
    n = {k: set((nouveau or {}).get(k, [])) for k in ("created", "modified", "deleted")}
    created = (p["created"] | n["created"]) - n["deleted"]
    deleted = (p["deleted"] | n["deleted"]) - p["created"] - n["created"]
    modified = (p["modified"] | n["modified"]) - created - deleted
    return {"created": sorted(created), "modified": sorted(modified), "deleted": sorted(deleted)}


def avec_cumul(verification: Optional[dict], cumule: dict[str, list[str]]) -> dict[str, Any]:
    """La vérification du dernier cycle (tests, verdict) portant les chemins cumulés."""
    return {**(verification or {}), **cumule}


def _taille(racine: Path, chemin: str) -> int:
    try:
        return (racine / chemin).stat().st_size
    except OSError:
        return 0


def diff_unifie(checkpoint: str, workspace: str, changements: dict[str, list[str]],
                seulement: Optional[set[str]] = None) -> str:
    """Le diff texte des changements, borné et explicite sur ce qu'il omet.

    `seulement` restreint le diff aux fichiers de la réparation du cycle : un relecteur de suivi n'a pas à relire
    ce qu'il a déjà jugé (rejeu fact_5fc1b42e3c38 : 39 708 caractères relus à chaque cycle). Les plus petits
    fichiers passent d'abord : un gros fichier qui épuise le budget ne fait plus disparaître les autres."""
    if not checkpoint:
        return ""
    try:
        from backend.checkpoints import checkpoint as cp
    except Exception:  # noqa: BLE001
        return ""
    racine = Path(workspace)
    morceaux: list[str] = []
    omis: list[str] = []
    total = 0
    chemins = [(c, "created") for c in changements.get("created", [])] + \
              [(c, "modified") for c in changements.get("modified", [])] + \
              [(c, "deleted") for c in changements.get("deleted", [])]
    if seulement is not None:
        chemins = [(c, n) for c, n in chemins if c in seulement]
    chemins.sort(key=lambda cn: _taille(racine, cn[0]))
    for chemin, nature in chemins:
        if total >= MAX_TOTAL:
            omis.append(f"{chemin} (budget du diff atteint)")
            continue
        try:
            avant = "" if nature == "created" else (cp.contenu_avant(checkpoint, chemin) or "")
            fichier = (racine / chemin).resolve()
            if nature == "deleted":
                apres = ""
            elif not fichier.is_relative_to(racine.resolve()) or not fichier.is_file():
                omis.append(f"{chemin} (illisible)")
                continue
            else:
                apres = fichier.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            omis.append(f"{chemin} (binaire)")
            continue
        except Exception as exc:  # noqa: BLE001
            omis.append(f"{chemin} ({type(exc).__name__})")
            continue
        if len(avant) + len(apres) > MAX_FICHIER:
            omis.append(f"{chemin} ({len(apres)} caractères — à lire dans le workspace)")
            continue
        bloc = "".join(difflib.unified_diff(
            avant.splitlines(keepends=True), apres.splitlines(keepends=True),
            fromfile=f"a/{chemin}" if nature != "created" else "/dev/null",
            tofile=f"b/{chemin}" if nature != "deleted" else "/dev/null"))
        morceaux.append(bloc)
        total += len(bloc)
    if omis:
        morceaux.append("\n# Non détaillés ici (à lire dans le workspace) :\n" + "\n".join(f"# - {o}" for o in omis))
    return "\n".join(m for m in morceaux if m).strip()
