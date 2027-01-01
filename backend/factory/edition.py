"""Le format d'édition d'un modèle : `patch` ou `write_file`, d'après ses échecs mesurés (proposition 10 du 2026-11-11).

Aider et SWE-Edit choisissent le format d'édition selon le modèle. Mesuré le 2026-11-12 dans `~/.hermes/state.db` (sessions
ACP, échecs de **format** seulement ; les refus de la gouvernance ne disent rien du modèle) :

    modèle                        patch           write_file
    gpt-oss-20b-128k              58/91  (64 %)   18/92  (20 %)
    ornith-1.5-9b-mtp-192k        31/61  (51 %)    1/87  ( 1 %)
    saluki-27b-iq2-mtp-128k        7/44  (16 %)    2/46  ( 4 %)
    qwen3.8-27b-iq3s-mtp-64k      72/686 (10 %)    9/359 ( 3 %)
    tiel-coder-35b-a3b-mtp         9/163 ( 6 %)    4/140 ( 3 %)

Un `patch` raté coûte un appel et une relecture ; un `write_file` coûte le fichier entier en sortie, cher à 25 tok/s. Sous
`SEUIL_PATCH`, `patch` reste permis (les constructeurs de la Factory y sont tous) ; au-dessus, la consigne du rôle qui écrit
impose `write_file`. Le réglage vit dans `config/factory_conduite.yaml` (`modeles.<tag>.edition`), et l'auto-réglage le
propose d'après cette même mesure : la Factory ne décide pas seule de la façon dont l'agent écrit.
"""
from __future__ import annotations

import logging
import re
import sqlite3
from typing import Any

logger = logging.getLogger("hermes_os.factory.edition")

EDITIONS = ("patch", "write_file")
#: Part d'échecs de format de `patch` au-delà de laquelle `write_file` s'impose, et tentatives pour en juger.
SEUIL_PATCH = 0.25
TENTATIVES_MIN = 20

_ECHEC_DE_FORMAT = {
    "patch": re.compile(r"Could not find|Found \d+ match|old_string is|No edit was ap|Escape-drift|Failed to read", re.IGNORECASE),
    "write_file": re.compile(r"Refusing to overwrite|syntax", re.IGNORECASE),
}
#: Un refus de Hermes OS ou de l'approbation n'est pas un échec du modèle.
_REFUS = re.compile(r"approval denied by ACP|Refusé par Hermes OS|Write denied|BLOCKED|daemon", re.IGNORECASE)


def mesurer(depuis: float = 0.0) -> dict[str, dict[str, dict[str, int]]]:
    """`{modèle: {outil: {"tentatives", "echecs"}}}` lu dans les sessions ACP de l'agent (lecture seule)."""
    from backend.factory.socle import _state_db

    mesure: dict[str, dict[str, dict[str, int]]] = {}
    try:
        base = sqlite3.connect(f"file:{_state_db()}?mode=ro", uri=True, timeout=2)
        try:
            lignes = base.execute(
                "select s.model, m.tool_name, substr(m.content, 1, 600) from messages m join sessions s on s.id = m.session_id "
                "where s.source = 'acp' and m.role = 'tool' and m.tool_name in ('patch', 'write_file') and s.started_at >= ?",
                (depuis,)).fetchall()
        finally:
            base.close()
    except Exception:
        logger.debug("sessions de l'agent non lues", exc_info=True)
        return {}
    for modele, outil, contenu in lignes:
        texte = contenu or ""
        if not modele or _REFUS.search(texte):
            continue
        tag = str(modele).rsplit("/", 1)[-1]
        m = mesure.setdefault(tag, {}).setdefault(outil, {"tentatives": 0, "echecs": 0})
        m["tentatives"] += 1
        m["echecs"] += bool(_ECHEC_DE_FORMAT[outil].search(texte))
    return mesure


def recommandation(par_outil: dict[str, dict[str, int]]) -> str | None:
    """`write_file` si `patch` échoue trop souvent sur assez de tentatives, `None` sinon (rien à imposer)."""
    p = par_outil.get("patch") or {}
    if p.get("tentatives", 0) >= TENTATIVES_MIN and p["echecs"] / p["tentatives"] >= SEUIL_PATCH:
        return "write_file"
    return None


def format_du_modele(modele: str) -> str | None:
    from backend.factory import conduite

    valeur = ((conduite._charger().get("modeles") or {}).get(modele or "") or {}).get("edition")
    return valeur if valeur in EDITIONS else None


def consigne(modele: str) -> str:
    """La ligne de consigne du rôle qui écrit, quand son modèle a un format imposé ; vide sinon."""
    f = format_du_modele(modele)
    if f == "write_file":
        return ("Format d'édition imposé pour ton modèle : modifie un fichier en le réécrivant en entier par write_file, "
                "jamais par patch (mesuré par Hermes OS : sur ce modèle, patch rate trop souvent sa cible).\n\n")
    if f == "patch":
        return ("Format d'édition pour ton modèle : modifie un fichier existant par patch, ciblé ; write_file seulement pour "
                "créer un fichier ou le réécrire presque entièrement.\n\n")
    return ""


def propositions_d_edition(depuis: float = 0.0) -> list[dict[str, Any]]:
    """Pour l'auto-réglage : `[{modele, propose, mesure}]` là où la mesure contredit le réglage en place."""
    sortie = []
    for modele, par_outil in sorted(mesurer(depuis).items()):
        r = recommandation(par_outil)
        if r and format_du_modele(modele) != r:
            sortie.append({"modele": modele, "actuel": format_du_modele(modele), "propose": r, "mesure": par_outil})
    return sortie
