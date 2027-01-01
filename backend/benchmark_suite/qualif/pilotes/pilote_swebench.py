"""Pilote SWE-bench Verified : sélection du sous-ensemble figé.

Règle de gel (pas une liste tirée à la main) : instances « <15 min fix »,
triées par instance_id, prises à tour de rôle par dépôt — les 20 premières.
La règle et les ids retenus sont enregistrés avec chaque exécution.

  {"action": "items", "donnees": dossier parquet, "n": 20}
     → {"items": [{"id", "repo", "base_commit", "probleme"}]}
"""
import json
import sys
from pathlib import Path

import pandas as pd

entree = json.load(open(sys.argv[1], encoding="utf-8"))
df = pd.concat([pd.read_parquet(f) for f in sorted(Path(entree["donnees"]).rglob("*.parquet"))])
df = df[df["difficulty"] == "<15 min fix"].sort_values("instance_id")
par_depot = {}
for _, l in df.iterrows():
    par_depot.setdefault(l["repo"], []).append(l)
depots = sorted(par_depot)
choisis, i = [], 0
while len(choisis) < entree["n"] and any(par_depot[d] for d in depots):
    d = depots[i % len(depots)]
    if par_depot[d]:
        choisis.append(par_depot[d].pop(0))
    i += 1
json.dump({"items": [{"id": l["instance_id"], "repo": l["repo"], "base_commit": l["base_commit"],
                      "probleme": l["problem_statement"]} for l in choisis]},
          open(sys.argv[2], "w", encoding="utf-8"))
