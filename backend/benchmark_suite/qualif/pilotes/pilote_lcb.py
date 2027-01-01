"""Pilote LiveCodeBench (code_generation_lite) : prompts, extraction et
évaluation **officiels** (`lcb_runner`), sous bwrap sans réseau — les
tests privés du jeu sont un pickle (exécuter le chargement est déjà
exécuter du code tiers), et l'évaluation exécute le code du modèle.

Actions :
  {"action": "items", "depot", "donnees", "n"}  → {"items": [{"id", "difficulte", "date", "messages"}]}
  {"action": "noter", "depot", "donnees", "sorties": {id: texte}, "delai_test": s}
     → {"notes": {id: {"passe": bool, "code_extrait": bool, "resultats": [...]}}}
"""
import json
import sys
import types

entree = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, entree["depot"])
# `lcb_runner.benchmarks` importe `datasets` au chargement du module pour
# un téléchargement qu'on ne fait pas : les données sont déjà locales.
sys.modules.setdefault("datasets", types.SimpleNamespace(load_dataset=None))
# Idem pour `anthropic`, importé par les gabarits d'autres scénarios
# (test_output_prediction) pour deux constantes du style Claude, inutilisées
# par le style OpenAIChat joué ici.
sys.modules.setdefault("anthropic", types.SimpleNamespace(HUMAN_PROMPT="\n\nHuman:",
                                                          AI_PROMPT="\n\nAssistant:"))

from lcb_runner.benchmarks.code_generation import CodeGenerationProblem  # noqa: E402
from lcb_runner.lm_styles import LMStyle  # noqa: E402
from lcb_runner.prompts.code_generation import format_prompt_generation  # noqa: E402
from lcb_runner.utils.extraction_utils import extract_code  # noqa: E402


def charger():
    with open(entree["donnees"], encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


if entree["action"] == "items":
    lignes = sorted(charger(), key=lambda r: (r["contest_date"], r["question_id"]), reverse=True)
    par_diff = {}
    for r in lignes:
        par_diff.setdefault(r["difficulty"], []).append(r)
    ordre = [d for d in ("easy", "medium", "hard") if d in par_diff]
    choisis, i = [], 0
    while len(choisis) < entree["n"] and any(par_diff[d] for d in ordre):
        d = ordre[i % len(ordre)]
        if par_diff[d]:
            choisis.append(par_diff[d].pop(0))
        i += 1
    items = []
    for r in choisis:
        p = CodeGenerationProblem(**r)
        items.append({"id": p.question_id, "difficulte": p.difficulty.value,
                      "date": p.contest_date.isoformat(),
                      "messages": format_prompt_generation(p, LMStyle.OpenAIChat)})
    sortie = {"items": items}
else:
    from lcb_runner.evaluation.compute_code_generation_metrics import evaluate_generations

    voulus = entree["sorties"]
    problemes = {r["question_id"]: CodeGenerationProblem(**r) for r in charger()
                 if r["question_id"] in voulus}
    ids = [i for i in voulus if i in problemes]
    codes = {i: extract_code(voulus[i], LMStyle.OpenAIChat) for i in ids}
    resultats, _ = evaluate_generations(
        [problemes[i].get_evaluation_sample() for i in ids], [[codes[i]] for i in ids],
        num_process_evaluate=int(entree.get("processus", 4)), timeout=int(entree.get("delai_test", 6)))
    notes = {}
    for k, i in enumerate(ids):
        r = [int(x) if isinstance(x, (bool, int)) else -1 for x in resultats[k][0]]
        notes[i] = {"passe": bool(r) and all(x > 0 for x in r), "code_extrait": bool(codes[i]),
                    "resultats": r[:50]}
    sortie = {"notes": notes}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"))
