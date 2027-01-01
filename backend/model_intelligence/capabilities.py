"""Skills et outils vus comme des **capacités** : ce qu'ils coûtent au contexte, ce qu'on en sait.

## Ce que le routeur ne voyait pas

Une tâche missionnelle part avec des Skills assignés et l'agent avec
soixante-dix outils MCP. Leur coût en contexte s'ajoute au prompt — les
schémas d'outils sont la raison même du plancher de 64k (CLAUDE.md, « en
dessous de ~64k servis, les schémas d'outils sont tronqués ») — mais le
budget de contexte n'en savait rien.

## Ce que ce module rend

Une fiche par capacité, avec la provenance de chaque champ :

* **identité, fournisseur, disponibilité** — lues aux sources qui existent :
  `skills/registre.lire` (les `SKILL.md` que l'agent sert),
  `tools/registre_agent.outils_de_lagent` (les outils réellement
  enregistrés auprès du serveur MCP) ;
* **coût en contexte** — **estimé** (4 caractères par jeton) depuis la
  taille du `SKILL.md` ou de la docstring/signature de l'outil, qui est ce
  que le schéma MCP transporte ;
* **taux de réussite, latence** — `None`. Hermes OS n'observe pas ce que
  Hermes Agent fait de ses outils (G-11 : ce serait espionner la boucle du
  cerveau) ; seules les *mutations* de Skills sont observées
  (`skills/observations.py`), comptées comme preuve d'usage, pas comme
  réussite ;
* **risque** — la catégorie Aegis quand le nom de l'outil la désigne sans
  ambiguïté (table explicite ci-dessous), `None` sinon.

Lecture disque : mise en cache dix minutes. La décision de routage n'en lit
que le total, jamais le disque.
"""

from __future__ import annotations

import inspect
import logging
import threading
import time
from typing import Any, Optional

logger = logging.getLogger("hermes_os.model_intelligence.capabilities")

CHARS_PAR_JETON = 4
TTL_S = 600.0

#: Famille d'outil → catégorie Aegis, seulement quand le verbe ne laisse
#: aucun doute. Absent : risque inconnu, jamais deviné.
RISQUE_PAR_VERBE: dict[str, str] = {
    "read": "file_read", "list": "file_read", "search": "file_read", "stat": "file_read",
    "write": "file_write", "create": "file_write", "edit": "file_write", "patch": "file_write",
    "delete": "file_delete", "remove": "file_delete", "move": "file_move", "rename": "file_move",
    "copy": "file_copy", "commit": "git_operation", "push": "git_critical",
    "run": "verification_run", "exec": "system_command",
    "fetch": "acquisition_dependances",
}

_cache: dict[str, Any] = {}
_cache_lock = threading.Lock()


def _jetons(texte: str) -> int:
    return (len(texte or "") + CHARS_PAR_JETON - 1) // CHARS_PAR_JETON


def _risque(nom: str) -> Optional[str]:
    for morceau in nom.lower().split("_"):
        if morceau in RISQUE_PAR_VERBE:
            return RISQUE_PAR_VERBE[morceau]
    return None


def _skills() -> list[dict[str, Any]]:
    try:
        from backend.skills.registre import (_entete, _fichiers_skill_md,
                                             racine_des_competences)
    except Exception:
        return []
    base = racine_des_competences()
    if not base.is_dir():
        return []
    usages: dict[str, int] = {}
    try:
        from backend.skills.observations import faits_bruts

        for fait in faits_bruts():
            nom = str(fait.get("skill_name") or "")
            if nom:
                usages[nom] = usages.get(nom, 0) + 1
    except Exception:
        logger.debug("observations de skills illisibles", exc_info=True)
    fiches = []
    for fichier in _fichiers_skill_md(base):
        try:
            source = fichier.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        champs = _entete(source)
        nom = champs.get("name") or fichier.parent.name
        fiches.append({
            "id": f"skill:{nom}", "kind": "skill", "name": nom,
            "provider": "hermes-agent", "available": True,
            "description": (champs.get("description") or "")[:200],
            "context_cost_tokens": _jetons(source), "context_cost_basis": "ESTIMATED (chars/4 du SKILL.md)",
            "memory_cost_bytes": len(source.encode("utf-8")),
            "risk": None, "risk_basis": "NOT_MEASURED",
            "success_rate": None, "latency_ms": None,
            "evidence": {"observed_mutations": usages.get(nom, 0),
                         "basis": "skills/observations.py (mutations seulement)"},
        })
    return fiches


def _outils() -> list[dict[str, Any]]:
    try:
        from backend.mcp_server.server import _ALL_TOOLS
    except Exception:
        return []
    fiches = []
    for fn in _ALL_TOOLS:
        nom = getattr(fn, "__name__", "")
        if not nom:
            continue
        try:
            schema = f"{nom}{inspect.signature(fn)}\n{inspect.getdoc(fn) or ''}"
        except (TypeError, ValueError):
            schema = nom + (inspect.getdoc(fn) or "")
        risque = _risque(nom)
        fiches.append({
            "id": f"tool:{nom}", "kind": "tool", "name": nom,
            "provider": "hermes-os MCP", "available": True,
            "family": nom.split("_", 1)[0] or nom,
            "context_cost_tokens": _jetons(schema),
            "context_cost_basis": "ESTIMATED (chars/4 signature + docstring)",
            "memory_cost_bytes": None,
            "risk": risque, "risk_basis": "aegis category by verb" if risque else "NOT_MEASURED",
            "success_rate": None, "latency_ms": None,
            "evidence": {"basis": "non observé — la boucle d'outils appartient à Hermes Agent (G-11)"},
        })
    return fiches


def catalogue(*, rafraichir: bool = False) -> dict[str, Any]:
    with _cache_lock:
        if not rafraichir and _cache and time.monotonic() - _cache["at"] < TTL_S:
            return _cache["data"]
    skills, outils = _skills(), _outils()
    data = {
        "skills": skills, "tools": tools_sorted(outils),
        "totals": {
            "skills": len(skills), "tools": len(outils),
            "tools_context_tokens": sum(o["context_cost_tokens"] for o in outils),
            "skills_context_tokens": sum(s["context_cost_tokens"] for s in skills),
        },
        "measured_fields": ["context_cost_tokens (estimé)", "observed_mutations"],
        "not_measured": ["success_rate", "latency_ms"],
    }
    with _cache_lock:
        _cache.clear()
        _cache.update({"at": time.monotonic(), "data": data})
    return data


def tools_sorted(outils: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(outils, key=lambda o: (o.get("family", ""), o["name"]))


def cout_des_skills(noms: list[str]) -> Optional[int]:
    """Le coût estimé en contexte de ces Skills, ou `None` si aucun n'est
    connu — le budget retombe alors sur son forfait par Skill."""
    if not noms:
        return 0
    index = {s["name"]: s["context_cost_tokens"] for s in catalogue()["skills"]}
    connus = [index[n] for n in noms if n in index]
    return sum(connus) if connus else None


def cout_des_outils() -> Optional[int]:
    total = catalogue()["totals"]["tools_context_tokens"]
    return total or None


__all__ = ["catalogue", "cout_des_outils", "cout_des_skills"]
