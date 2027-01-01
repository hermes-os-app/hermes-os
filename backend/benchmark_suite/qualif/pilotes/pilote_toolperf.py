"""Pilote ToolPerf : lit les tâches, le bac et les contrôles de réussite
**dans l'installation de Hermes Agent** (evals/toolperf_abeval/ab_eval.py,
MIT), sous l'interpréteur de l'agent. Rien n'est recopié dans Hermes OS.

Actions :
  {"action": "taches", "racine": dossier ab_eval}         → {"taches": {nom: gabarit}}
  {"action": "bac", "racine": ..., "work": dossier}        → {"proj": chemin}
  {"action": "verifier", "racine": ..., "tache", "texte", "work"} → {"succes": bool}
"""
import json
import sys
from pathlib import Path

entree = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, entree["racine"])
import ab_eval  # noqa: E402

action = entree["action"]
if action == "taches":
    sortie = {"taches": dict(ab_eval.TASKS)}
elif action == "bac":
    sortie = {"proj": str(ab_eval.make_sandbox(Path(entree["work"])))}
else:
    try:
        ok = bool(ab_eval.SUCCESS[entree["tache"]](entree["texte"], Path(entree["work"])))
        sortie = {"succes": ok}
    except Exception as exc:  # contrôle levé = tâche non réussie, comme l'officiel
        sortie = {"succes": False, "erreur": f"{type(exc).__name__}: {exc}"}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"))
