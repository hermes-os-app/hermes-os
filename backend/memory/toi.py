"""L'étoile « Toi » : ce que l'agent sait de l'opérateur (refonte Mémoire, étape 4).

La matière est `USER.md`, que Hermes Agent tient lui-même. Hermes OS la **lit** sans rien
réécrire à sa place ; quand l'opérateur corrige ou retire une ligne, l'écriture passe par le
`MemoryStore` de l'agent (son verrou `USER.md.lock`, son plafond de caractères, sa détection de
dérive, sa sauvegarde), jamais par un second écrivain. L'interpréteur de l'agent est pointé en
absolu : `.venv` n'a pas ses dépendances (CLAUDE.md, « deux environnements »).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from backend.core.venvs import python_de_l_agent
from backend.memory import memoire_agent

AGENT_RACINE = Path.home() / ".hermes" / "hermes-agent"
AGENT_PYTHON = python_de_l_agent(AGENT_RACINE)

_SCRIPT = """
import json, sys
sys.path.insert(0, sys.argv[1])
from tools.memory_tool import load_on_disk_store
op = json.loads(sys.stdin.read())
store = load_on_disk_store()
if op["action"] == "replace":
    r = store.replace("user", op["old"], op["new"])
else:
    r = store.remove("user", op["old"])
print(json.dumps(r, default=str))
"""


class ToiRefuse(ValueError):
    pass


def lire(racine: Path | None = None) -> list[dict]:
    """Une ligne par entrée de USER.md, avec sa source : le fichier, jamais une inférence."""
    cible = memoire_agent.lire(racine)["cibles"]["utilisateur"]
    return [{"index": e["index"], "texte": e["texte"], "source": f"{cible['fichier']} · entrée {e['index'] + 1}"}
            for e in cible["entrees"]]


def _ecrire(action: str, ancien: str, nouveau: str | None, racine: Path | None) -> dict:
    env = {**os.environ, "HERMES_HOME": str(racine.parent) if racine else
           os.environ.get("HERMES_HOME") or str(Path.home() / ".hermes")}
    p = subprocess.run([str(AGENT_PYTHON), "-c", _SCRIPT, str(AGENT_RACINE)], capture_output=True,
                       text=True, timeout=60, cwd=str(AGENT_RACINE), env=env,
                       input=json.dumps({"action": action, "old": ancien, "new": nouveau}), encoding="utf-8", errors="replace")
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        raise ToiRefuse(f"l'agent n'a pas répondu : {p.stderr.strip()[-200:] or 'sortie vide'}") from exc
    if not r.get("success", False):
        raise ToiRefuse(str(r.get("error") or r.get("message") or "refusé par l'agent"))
    return r


def modifier(index: int, attendu: str, nouveau: str, racine: Path | None = None) -> list[dict]:
    """Remplacer une ligne. `attendu` est le texte que l'opérateur a vu : si le fichier a changé
    depuis (l'agent l'écrit en parallèle), on refuse plutôt que d'écraser la mauvaise ligne."""
    _verifier(index, attendu, racine)
    if not nouveau.strip():
        raise ToiRefuse("une ligne vide se retire, elle ne se corrige pas")
    _ecrire("replace", attendu, nouveau.strip(), racine)
    return lire(racine)


def retirer(index: int, attendu: str, racine: Path | None = None) -> list[dict]:
    _verifier(index, attendu, racine)
    _ecrire("remove", attendu, None, racine)
    return lire(racine)


def _verifier(index: int, attendu: str, racine: Path | None) -> None:
    lignes = lire(racine)
    if index >= len(lignes) or lignes[index]["texte"] != attendu.strip():
        raise ToiRefuse("cette ligne a changé depuis que tu l'as lue : recharge avant de corriger")


def deductions(session, limite: int = 12) -> list[dict]:
    """Ce que les souvenirs de l'opérateur disent de lui, **à part** de USER.md : des préférences en
    vigueur, d'origine humaine ou promues. Étiquetées déduites (la source est le souvenir) : une
    inférence ne se présente pas comme un fait écrit par l'agent dans son profil."""
    from backend.memory import episodic
    from backend.memory.confiance import filtrer

    prefs = [m for m in episodic.list_memories(session, type_="preference") if m.en_vigueur]
    return [{"id": m.id, "texte": m.content, "source": f"souvenir {m.id[:8]}", "deduit": True}
            for m in filtrer(prefs)[:limite]]
