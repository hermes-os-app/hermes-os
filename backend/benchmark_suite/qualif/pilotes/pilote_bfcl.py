"""Pilote BFCL : sélection d'items et notation AST avec le code officiel
de `bfcl-eval`, dans son environnement.

Actions :
  {"action": "items", "categories": [...], "par_categorie": n}
     → {"items": [{"id", "categorie", "messages", "tools"}], "version"}
     Outils compilés comme pour un modèle OpenAI « FC » (convert_to_tool,
     GORILLA_TO_OPENAPI), fonctions avec l'indication de langage officielle.
  {"action": "noter", "resultats": [{"id", "categorie", "appels": [{nom: args_json}]}]}
     → {"notes": {id: {"valide": bool, "erreur": ..., "type_erreur": ...}}}
"""
import json
import sys
from importlib.metadata import version

from bfcl_eval.constants.category_mapping import VERSION_PREFIX
from bfcl_eval.constants.enums import Language, ModelStyle
from bfcl_eval.constants.eval_config import POSSIBLE_ANSWER_PATH
from bfcl_eval.constants.type_mappings import GORILLA_TO_OPENAPI
from bfcl_eval.eval_checker.ast_eval.ast_checker import ast_checker
from bfcl_eval.model_handler.utils import convert_to_tool
from bfcl_eval.utils import (is_empty_output, is_function_calling_format_output, load_dataset_entry,
                             load_file)

#: Le checker convertit les noms à point comme pour les modèles OpenAI FC
#: (« . » → « _ ») : c'est ainsi que les outils ont été compilés.
MODELE_REFERENCE = "gpt-4.1-2025-04-14-FC"
FICHIER = {"simple": "simple_python"}

entree = json.load(open(sys.argv[1], encoding="utf-8"))


def categorie_officielle(c):
    return FICHIER.get(c, c)


if entree["action"] == "items":
    items = []
    for c in entree["categories"]:
        for e in load_dataset_entry(categorie_officielle(c))[: entree["par_categorie"]]:
            items.append({"id": e["id"], "categorie": c, "messages": e["question"][0],
                          "tools": convert_to_tool(e["function"], GORILLA_TO_OPENAPI,
                                                   ModelStyle.OPENAI_COMPLETIONS)})
    sortie = {"items": items, "version": version("bfcl-eval")}
else:
    par_cat = {}
    for r in entree["resultats"]:
        par_cat.setdefault(r["categorie"], []).append(r)
    notes = {}
    for c, resultats in par_cat.items():
        off = categorie_officielle(c)
        fonctions = {e["id"]: e["function"] for e in load_dataset_entry(off)}
        attendus = {}
        if "relevance" not in off:
            attendus = {e["id"]: e["ground_truth"] for e in
                        load_file(POSSIBLE_ANSWER_PATH / f"{VERSION_PREFIX}_{off}.json", use_lock=False)}
        for r in resultats:
            try:
                decode = [{n: json.loads(a) if isinstance(a, str) else a} for appel in r["appels"]
                          for n, a in appel.items()]
            except ValueError as exc:
                decode, erreur_decodage = None, str(exc)
            if "relevance" in off:
                appel = decode is not None and not is_empty_output(decode)
                valide = (not appel) if "irrelevance" in off else appel
                notes[r["id"]] = {"valide": valide, "type_erreur": None if valide else "relevance"}
                continue
            if decode is None or not is_function_calling_format_output(decode) or not decode:
                notes[r["id"]] = {"valide": False, "type_erreur": "ast_decoder:aucun_appel",
                                  "erreur": "aucun appel de fonction exploitable"}
                continue
            v = ast_checker(fonctions[r["id"]], decode, attendus[r["id"]], Language.PYTHON, off,
                            MODELE_REFERENCE)
            notes[r["id"]] = {"valide": bool(v["valid"]), "erreur": v.get("error"),
                              "type_erreur": v.get("error_type")}
    sortie = {"notes": notes, "version": version("bfcl-eval")}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False)
