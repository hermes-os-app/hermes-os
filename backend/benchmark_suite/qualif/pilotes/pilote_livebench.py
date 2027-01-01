"""Pilote LiveBench : questions filtrées et notation par le code officiel
(`load_questions`, `play_a_match_gt`), données locales.

Actions :
  {"action": "items", "depot", "donnees": {categorie: dossier}, "release", "par_categorie"}
     → {"items": [{"id", "categorie", "tache", "messages"}]}
  {"action": "noter", ..., "sorties": {id: texte}}
     → {"notes": {id: {"score": float|None, "erreur": str|None, "categorie", "tache"}}}

Un `eval_status == "eval_error"` du juge officiel est rendu comme une
erreur de notation, pas comme un 0 : c'est précisément pour séparer les
deux que LiveBench l'enregistre.
"""
import json
import sys

entree = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, entree["depot"])
from datasets import load_dataset  # noqa: E402

from livebench.common import LIVE_BENCH_RELEASES, MatchSingle, load_questions  # noqa: E402

release = entree["release"]
releases = {r for r in LIVE_BENCH_RELEASES if r <= release}


def questions():
    sortie = []
    for categorie, dossier in sorted(entree["donnees"].items()):
        ds = load_dataset(dossier, split="test")
        qs = load_questions(ds, releases, release)
        for q in sorted(qs, key=lambda q: q["question_id"]):
            q["_categorie"] = categorie
            sortie.append(q)
    return sortie


if entree["action"] == "items":
    par_cat = {}
    for q in questions():
        par_cat.setdefault(q["_categorie"], {}).setdefault(q["task"], []).append(q)
    items = []
    for categorie, taches in sorted(par_cat.items()):
        # Tour de rôle entre tâches : « 3 par catégorie » ne doit pas être
        # trois questions de la même tâche.
        files = [taches[t] for t in sorted(taches)]
        choisis, i = [], 0
        while len(choisis) < entree["par_categorie"] and any(files):
            f = files[i % len(files)]
            if f:
                choisis.append(f.pop(0))
            i += 1
        for q in choisis:
            messages = ([{"role": "system", "content": q["system_prompt"]}] if q.get("system_prompt") else [])
            messages.append({"role": "user", "content": q["turns"][0]})
            items.append({"id": q["question_id"], "categorie": categorie, "tache": q["task"],
                          "messages": messages})
    sortie = {"items": items}
else:
    from livebench.gen_ground_truth_judgment import play_a_match_gt

    import os
    import re
    import tempfile

    from livebench.process_results.instruction_following.utils import (
        instruction_following_process_results)

    voulus = entree["sorties"]
    notes = {}
    anciens_if = {}
    for q in questions():
        if q["question_id"] not in voulus:
            continue
        # Les questions IF antérieures au 2025-11-25 sont au format IFEval :
        # le juge officiel les note par lot (`gen_judgments`), jamais par
        # `play_a_match_gt` — qui lève sur elles.
        if q["_categorie"] == "instruction_following" and q.get("livebench_release_date", "") < "2025-11-25":
            anciens_if.setdefault(q["task"], []).append(q)
            continue
        reponse = {"choices": [{"turns": [voulus[q["question_id"]]]}]}
        try:
            r = play_a_match_gt(MatchSingle(question=q, model="candidat", answer=reponse))
            erreur = r.get("error_msg") if r.get("eval_status") == "eval_error" else None
            notes[q["question_id"]] = {"score": None if erreur else float(r["score"]),
                                       "erreur": erreur, "categorie": r.get("category"),
                                       "tache": q["task"]}
        except Exception as exc:
            notes[q["question_id"]] = {"score": None, "erreur": f"{type(exc).__name__}: {exc}",
                                       "categorie": q["_categorie"], "tache": q["task"]}
    for tache, qs in anciens_if.items():
        reponses = {"candidat": {q["question_id"]: {"question_id": q["question_id"], "choices": [{"turns": [re.sub(
            r"<think>.*?</think>", "", voulus[q["question_id"]], flags=re.DOTALL).strip()]}]}
            for q in qs}}
        ici = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)  # le juge écrit ses journaux en relatif, sans créer le dossier
            os.makedirs(f"data/live_bench/instruction_following/{tache}/model_judgment", exist_ok=True)
            try:
                for r in instruction_following_process_results(qs, reponses, tache, "candidat"):
                    notes[r["question_id"]] = {"score": float(r["score"]), "erreur": None,
                                               "categorie": "instruction_following", "tache": tache}
            except Exception as exc:
                for q in qs:
                    notes[q["question_id"]] = {"score": None, "erreur": f"{type(exc).__name__}: {exc}",
                                               "categorie": "instruction_following", "tache": tache}
            finally:
                os.chdir(ici)
    sortie = {"notes": notes}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"))
