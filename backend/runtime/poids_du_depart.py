"""Ce que pèse le départ d'une conversation, morceau par morceau (2026-12-27).

Le modèle lit 22 000 jetons avant le premier mot de l'opérateur, et rien ne disait de quoi ils étaient faits : on retirait des
consignes au jugé. Mesuré sur la requête qui part vraiment, au premier appel d'une conversation. Des tailles et des titres seulement,
jamais le texte : la consigne système contient ce que l'agent sait de l'opérateur."""
from __future__ import annotations

import copy
import json
import re
import threading
import time
from typing import Any

# Une estimation, avec le diviseur dont l'aiguilleur se sert déjà pour choisir une fenêtre.
from backend.core.ecriture_atomique import ecrire_texte
from backend.core.router import CARACTERES_PAR_JETON

PART_MIN = 40
_TITRE = re.compile(r"^(?:#{1,4} +(.+)|<([a-z_]{3,40})>|\*\*([^*\n]{3,80})\*\*.*|\[([^\]\n]{5,90})\].*)$", re.M)
_COMPETENCE = re.compile(r"^\s*- ([\w:.-]{2,60}): (.+)$", re.M)
_verrou = threading.Lock()
_dernier: dict[str, Any] = {}


def _fichier():
    from backend.core import etat

    return etat.chemin("conversation", "poids_du_depart.json")


def _jetons(texte: str) -> int:
    return round(len(texte) / CARACTERES_PAR_JETON)


def _texte(contenu: Any) -> str:
    if isinstance(contenu, str):
        return contenu
    return "\n".join(str(p.get("text") or "") for p in contenu if isinstance(p, dict)) if isinstance(contenu, list) else ""


def decouper(texte: str) -> list[dict[str, Any]]:
    """Les blocs d'une consigne par leurs titres."""
    reperes = [(m.start(), next(g for g in m.groups() if g).strip()[:80]) for m in _TITRE.finditer(texte)]
    bornes = [(0, "Début"), *reperes, (len(texte), "")]
    blocs = [{"titre": titre, "jetons": _jetons(texte[a:b])} for (a, titre), (b, _) in zip(bornes, bornes[1:])]
    return sorted((b for b in blocs if b["jetons"] >= PART_MIN), key=lambda b: -b["jetons"])


def mesurer(corps: dict[str, Any]) -> dict[str, Any]:
    messages = [m for m in corps.get("messages") or [] if isinstance(m, dict)]
    systeme = "\n".join(_texte(m.get("content")) for m in messages if m.get("role") == "system")
    outils = [{"nom": str((o.get("function") or {}).get("name") or "?"), "jetons": _jetons(json.dumps(o, ensure_ascii=False))}
              for o in corps.get("tools") or [] if isinstance(o, dict)]
    premier = _texte(next((m.get("content") for m in messages if m.get("role") == "user"), ""))
    competences = [{"nom": n, "jetons": _jetons(f"- {n}: {d}")} for n, d in _COMPETENCE.findall(systeme)]
    total_outils, total_systeme, total_premier = (sum(o["jetons"] for o in outils), _jetons(systeme), _jetons(premier))
    return {"total": total_outils + total_systeme + total_premier, "outils": sorted(outils, key=lambda o: -o["jetons"]), "jetons_outils": total_outils,
            "consigne_agent": decouper(systeme), "jetons_consigne_agent": total_systeme, "consigne_hermes_os": decouper(premier),
            "jetons_consigne_hermes_os": total_premier, "competences": sorted(competences, key=lambda c: -c["jetons"]),
            "jetons_competences": sum(c["jetons"] for c in competences), "a": time.time()}


def noter(corps: dict[str, Any], modele: str) -> None:
    """Au premier appel d'une conversation seulement : les suivants portent son historique."""
    if any(isinstance(m, dict) and m.get("role") in ("assistant", "tool") for m in corps.get("messages") or []):
        return
    mesure = {**mesurer(corps), "modele": modele}
    with _verrou:
        _dernier.clear()
        _dernier.update(mesure)
    ecrire_texte(_fichier(), json.dumps(mesure, ensure_ascii=False))


def dernier() -> dict[str, Any]:
    with _verrou:
        if _dernier:
            return copy.deepcopy(_dernier)
    try:  # après un redémarrage, la dernière pesée reste vraie
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
