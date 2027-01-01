"""Quels outils l'agent rate, avec quel modèle (2026-12-27).

Lu dans la base de Hermes Agent, en lecture seule : Hermes OS n'y écrit rien. Ces chiffres manquaient : un défaut réparé restait
invisible (sept appels de suite refusés pour un agenda) et un défaut déjà réparé passait pour vivant (les échecs de novembre
comptés avec ceux de la semaine). D'où une période courte, et la date du dernier échec à côté de chaque compte."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

JOURS_MAX = 60
#: Refusé avant d'atteindre un outil : le modèle a mal écrit son appel.
_MAL_ECRIT = re.compile(r"requires a 'name'|is not valid JSON|is not a known tool name|not available in this session|directly-listed tool|"
                        r"missing required argument|Invalid arguments|validation error", re.I)
#: Une règle ou l'opérateur a dit non : l'outil n'est pas en cause.
_REFUSE = re.compile(r"attend (?:ton|un|l'|son) ?accord|n'a pas (?:encore )?répondu|refusé|denied|BLOCKED|require_human_validation|interdit", re.I)
#: `"error": null` n'est pas une erreur, et `exit_code: 1` d'un `grep` sans résultat non plus.
_ERREUR = re.compile(r'"fait\\?": ?false|"success\\?": ?false|"error\\?": ?"(?!")|^Error\b|Traceback \(most recent|MCP error', re.M)


def base() -> Path:
    from backend.services.routines_agent import _hermes_home

    return Path(_hermes_home()) / "state.db"


def _outil(fonction: dict[str, Any]) -> str:
    nom = str(fonction.get("name") or "")
    try:
        args = json.loads(fonction.get("arguments") or "{}", strict=False)
        if nom == "tool_call":
            appels = args.get("calls")
            appels = json.loads(appels, strict=False) if isinstance(appels, str) else appels
            premier = appels[0] if isinstance(appels, list) and appels else {}
            nom, args = str(premier.get("name") or args.get("name") or nom), premier.get("arguments") or {}
            args = json.loads(args, strict=False) if isinstance(args, str) and args.strip() else args
    except (ValueError, AttributeError, TypeError):
        return nom or "?"
    nom = nom.removeprefix("mcp__hermes_ollama__")
    if nom == "cockpit_do" and isinstance(args, dict) and isinstance(args.get("action"), str):
        return args["action"][:60]
    return nom[:60] or "?"


def _verdict(texte: str) -> str:
    """`""`, `mal_ecrit`, `refuse` ou `erreur`. Le début suffit : au-delà, c'est le contenu d'un fichier qui parle d'erreurs."""
    tete = texte[:1200]
    if _MAL_ECRIT.search(tete) and ("error" in tete.lower() or "requires" in tete):
        return "mal_ecrit"
    if not _ERREUR.search(tete):
        return ""
    return "refuse" if _REFUSE.search(tete) else "erreur"


def _raison(texte: str) -> str:
    """La phrase qui dit pourquoi, sans les données lues."""
    texte = texte.replace("\\n", "\n")
    if boucle := re.search(r"Tool loop steer:.{0,60}?count=(\d+)", texte[:300], re.S):
        return f"le même appel refait {boucle[1]} fois : Hermes Agent ne l'a plus exécuté"
    if "<untrusted_tool_result" in texte[:200]:
        texte = texte.split("\n\n", 1)[-1]
    if panne := re.search(r"\b\w*(?:Error|Exception): [^\\\"\n]{3,150}", texte):
        return panne[0].strip()
    m = re.search(r'"(?:raison|error|erreur|message)\\?": ?\\?"((?:[^"\\]|\\.){3,200})', texte[:1500])
    return re.sub(r"\s+", " ", (m[1] if m else texte[:160]).replace("\\n", " ").replace('\\"', '"')).strip()[:180]


def tableau(jours: int = 7, *, chemin: Path | None = None) -> dict[str, Any]:
    jours = max(1, min(int(jours), JOURS_MAX))
    f = chemin or base()
    if not f.is_file():
        return {"jours": jours, "appels": 0, "rates": 0, "lignes": [], "absent": True}
    lignes: dict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {"appels": 0, "mal_ecrit": 0, "erreur": 0, "refuse": 0, "dernier": None, "raison": ""})
    with sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=5) as c:
        appels: dict[tuple[str, str], tuple[str, str]] = {}
        for sid, modele, role, tc, ident, contenu, quand in c.execute(
                "SELECT m.session_id, s.model, m.role, m.tool_calls, m.tool_call_id, substr(m.content, 1, 1500), m.timestamp FROM messages m "
                "JOIN sessions s ON s.id = m.session_id WHERE m.timestamp > ? AND (m.role = 'tool' OR m.tool_calls IS NOT NULL) ORDER BY m.id",
                (time.time() - jours * 86400,)):
            if role != "tool":
                try:
                    for k in json.loads(tc):
                        appels[(sid, k.get("id") or "")] = (_outil(k.get("function") or {}), str(modele or "?"))
                except (ValueError, AttributeError, TypeError):
                    pass
                continue
            cle = appels.pop((sid, ident or ""), None)
            if cle is None:
                continue
            ligne = lignes[cle]
            ligne["appels"] += 1
            if v := _verdict(str(contenu or "")):
                ligne[v] += 1
                if v != "refuse":
                    ligne["dernier"], ligne["raison"] = quand, _raison(str(contenu or ""))
    rendu = [{"outil": o, "modele": m, **ligne} for (o, m), ligne in lignes.items()]
    rendu.sort(key=lambda x: (-(x["mal_ecrit"] + x["erreur"]), -x["appels"]))
    return {"jours": jours, "appels": sum(x["appels"] for x in rendu), "rates": sum(x["mal_ecrit"] + x["erreur"] for x in rendu),
            "mal_ecrits": sum(x["mal_ecrit"] for x in rendu), "refuses": sum(x["refuse"] for x in rendu),
            "lignes": [x for x in rendu if x["mal_ecrit"] or x["erreur"] or x["refuse"]][:40]}
