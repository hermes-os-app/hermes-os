"""Pilote IFBench : note des réponses déjà générées avec `evaluation_lib`
du dépôt officiel (strict et loose). Tourne sous l'interpréteur de
l'environnement ifbench, répertoire courant = le dépôt.

Entrée : {"donnees": chemin du jsonl, "reponses": {key: texte}}
Sortie : {"items": {key: {"strict": [bool...], "loose": [bool...],
          "instructions": [id...]}}, "version": commit}
"""
import json
import sys

sys.path.insert(0, ".")
import evaluation_lib  # noqa: E402

entree = json.load(open(sys.argv[1], encoding="utf-8"))
reponses = entree["reponses"]
sortie = {}
for inp in evaluation_lib.read_prompt_list(entree["donnees"]):
    cle = str(inp.key)
    if cle not in reponses:
        continue
    p2r = {inp.prompt: reponses[cle]}
    strict = evaluation_lib.test_instruction_following_strict(inp, p2r)
    loose = evaluation_lib.test_instruction_following_loose(inp, p2r)
    sortie[cle] = {"strict": list(strict.follow_instruction_list),
                   "loose": list(loose.follow_instruction_list),
                   "instructions": list(inp.instruction_id_list)}
json.dump({"items": sortie}, open(sys.argv[2], "w", encoding="utf-8"))
