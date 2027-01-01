#!/usr/bin/env python3
"""Hermes Agent pre_tool_call hook: routes Hermes's own native risky
tools (terminal, process, patch, read_file) through Aegis before they run.

Why this exists: disabling Hermes's terminal/file toolsets (see
config/hermes_agent_mcp.example.yaml) is the primary defense — this hook
is a second layer, in case those toolsets get re-enabled later without
anyone remembering why they were off. Hermes OS's own MCP tools
(files_apply etc.) already call Aegis internally regardless of this hook,
see backend/tools/file_tools.py.

Wire this up in the agent's config.yaml:

    hooks:
      pre_tool_call:
        - matcher: "terminal|process|patch|read_file"
          command: "python3 /absolute/path/to/aegis_gate.py"
          timeout: 300
          fail_closed: true

## Ce qui a changé (2026-10-07)

Deux défauts, tous deux silencieux :

1. **La route n'existait plus.** Ce hook appelait `POST
   /security/evaluate`, retiré en §9.2. Chaque appel gardé recevait un
   404, que l'`except URLError` ci-dessous lisait « Aegis unreachable » :
   tout était refusé, pour une raison fausse, sans qu'aucune demande
   n'entre dans la file d'approbations.
2. **« Validation humaine requise » devenait un refus.** Le hook bloquait
   tout verdict autre que `allow`, si bien qu'une action que la politique
   soumettait à un humain n'était jamais présentée à un humain : il n'y
   avait rien à approuver, seulement un échec à lire après coup.

Désormais : `POST /security/gate` (même `AegisAgent.evaluate` que le
reste de Hermes OS) ; sur `require_human_validation`, la demande est dans
la file, rattachée à la mission par la session ACP, et ce hook **attend
la décision** — la vue d'exécution l'affiche en ligne avec Approuver /
Refuser. Accordée, la porte est réinterrogée et consomme l'accord, une
fois : l'outil s'exécute réellement, au même endroit du tour. Refusée,
expirée, ou sans réponse avant l'échéance : bloqué, avec la raison
exacte. Jamais d'autorisation par défaut — injoignable, illisible ou
inattendu, tout ferme.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

AEGIS_BASE_URL = os.environ.get("HERMES_OS_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"

#: Combien de temps attendre une décision humaine. Sous le `timeout` du
#: hook (plafonné à 300 s par l'agent) : passé celui-ci, l'agent tuerait le
#: hook et le `fail_closed` bloquerait sans la raison.
ATTENTE_MAX_S = float(os.environ.get("AEGIS_GATE_ATTENTE_S", "280"))
INTERVALLE_S = 2.0


def _jeton_hermes_os() -> str:
    """Jeton d'API de Hermes OS (§9.3 Lot C, item 11) : sans lui, 401.
    Même source que le backend — `HERMES_OS_API_TOKEN`, sinon le fichier
    que le backend crée au démarrage. Recopié plutôt qu'importé : ce
    fichier est déployé hors du dépôt, sans le paquet `backend`."""
    env = os.environ.get("HERMES_OS_API_TOKEN", "").strip()
    if env:
        return env
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    try:
        with open(os.path.join(base, "hermes-os", "api_token"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


# tool_name -> (aegis action_type, tool_input keys to try for a path)
_TOOL_ACTION_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "terminal": ("system_command", ()),
    "process": ("system_command", ()),
    "patch": ("file_write", ("path", "file_path")),
    "read_file": ("file_read", ("path", "file_path")),
}

_COMMAND_KEYS = ("command", "cmd")


def _first_present(data: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        if key in data:
            return data[key]
    return None


#: Jamais couvertes par un accord de projet : chacune garde sa carte. Une portée
#: dit « ce projet, pendant trente minutes », pas « n'importe quoi ». Ce filtre ne
#: prétend pas juger une commande : il garde une carte aux plus destructrices.
COMMANDES_SENSIBLES = re.compile(
    r"\b(sudo|su|doas|mkfs|dd|shutdown|reboot|systemctl|chown|crontab|passwd|ssh|scp|rsync)\b"
    r"|\brm\s+(-\w*\s+)*-\w*[rf]|\bchmod\s+-R|\bgit\s+(push|reset\s+--hard|clean)"
    r"|\b(curl|wget)\b[^|]*\|\s*(ba|z)?sh\b|\b(ba|z)?sh\s+-c|>\s*/(?!tmp|dev/null)|(^|\s)(~|\$HOME)/|\.\./")


def _racine_de_portee(commande: str | None, racine: str | None = None) -> str | None:
    """Le dossier du projet, comme cible d'une commande du terminal local : ce qui
    rend possible un accord « ce projet, 30 min » (`approvals.PORTEE_ARBORESCENCE`,
    portée de chemin). Aucune cible pour une commande sensible : elle garde sa carte."""
    if commande is None or COMMANDES_SENSIBLES.search(commande):
        return None
    return (racine or os.environ.get("HERMES_OS_WORKSPACE", "")).strip() or None


def _appel(methode: str, chemin: str, corps: dict | None = None) -> dict:
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    requete = urllib.request.Request(
        AEGIS_BASE_URL + chemin, data=donnees, method=methode,
        headers={"Content-Type": "application/json", "X-Hermes-Token": _jeton_hermes_os()})
    with urllib.request.urlopen(requete, timeout=10) as reponse:
        return json.load(reponse)


def _bloquer(raison: str) -> None:
    print(json.dumps({"decision": "block", "reason": raison}))


def _attendre_la_decision(approval_id: str) -> str:
    """`approved`, `refused`, `expired` ou `timeout`. Lit la file, rien d'autre."""
    echeance = time.monotonic() + ATTENTE_MAX_S
    while time.monotonic() < echeance:
        try:
            entree = _appel("GET", f"/security/approvals/{approval_id}")
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            time.sleep(INTERVALLE_S)
            continue
        statut = entree.get("status")
        if statut in ("approved", "used"):
            return "approved"
        if statut == "refused":
            return "refused"
        if entree.get("expired"):
            return "expired"
        time.sleep(INTERVALLE_S)
    return "timeout"


def evaluer(payload: dict, *, forcer_humain: bool = False) -> str | None:
    """`None` si l'action est autorisée, sinon la raison du blocage. Partagé par
    ce hook et par `acp_tool_guard` (terminal local d'un projet de confiance) :
    une seule porte, jamais une seconde implémentation qui pourrait diverger."""
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input") or {}

    mapping = _TOOL_ACTION_MAP.get(tool_name)
    if mapping is None:
        return None  # not one of the tools we gate -> allow, no-op

    action_type, path_keys = mapping
    target_path = _first_present(tool_input, path_keys)
    command = _first_present(tool_input, _COMMAND_KEYS)
    if forcer_humain and action_type == "system_command":
        target_path = _racine_de_portee(command)
    corps = {
        "action_type": action_type,
        "description": f"Hermes Agent native {tool_name!r} call: "
                       + (command if command else json.dumps(tool_input)),
        "target_path": target_path,
        "tool_name": tool_name,
        "session_id": str(payload.get("session_id") or ""),
    }

    try:
        decision = _appel("POST", "/security/gate", corps)
    except urllib.error.HTTPError as exc:
        return f"Aegis a répondu HTTP {exc.code} — action refusée par prudence"
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        # Fail closed: if Aegis can't be reached, block rather than let a
        # native terminal/file action through ungated.
        return f"Aegis injoignable ({exc}) — action refusée par prudence"

    verdict = decision.get("verdict")
    if verdict == "allow" and not forcer_humain:
        return None
    if verdict == "allow" and forcer_humain and decision.get("accord_humain"):
        return None  # un accord de projet encore vivant, donné par l'opérateur
    if verdict == "allow" and forcer_humain:
        # Le terminal local d'un projet de confiance ne se contente jamais d'un
        # « allow » sans humain : si la politique l'a laissé passer, c'est elle
        # qui a changé — on refuse plutôt que d'exécuter sans accord.
        return "Aegis a autorisé sans validation humaine : refusé pour le terminal local"
    if verdict != "require_human_validation" or not decision.get("approval_id"):
        return f"Refusé par Aegis : {decision.get('reason') or 'aucune raison fournie'}"

    issue = _attendre_la_decision(decision["approval_id"])
    if issue != "approved":
        raisons = {
            "refused": "accord refusé par l'opérateur : ne relance pas cette commande, réponds-lui",
            "expired": "accord expiré avant usage",
            "timeout": f"aucune décision humaine en {ATTENTE_MAX_S:.0f} s",
        }
        return f"Validation humaine requise ({decision['approval_id']}) : {raisons[issue]}"

    # Accordé : la porte est réinterrogée et **consomme** l'accord. Un
    # accord pour une autre action, ou déjà dépensé, ne passe pas.
    try:
        confirmation = _appel("POST", "/security/gate", corps)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return f"Aegis injoignable après l'accord ({exc}) — action refusée par prudence"
    if confirmation.get("verdict") == "allow":
        return None
    return f"Accord non applicable à cette action : {confirmation.get('reason', '')}"


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        _bloquer("Aegis gate: charge de hook illisible")
        return
    raison = evaluer(payload)
    if raison is None:
        print("{}")
    else:
        _bloquer(raison)


if __name__ == "__main__":
    main()
