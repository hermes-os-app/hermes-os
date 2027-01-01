"""Pilote MMMU-Pro (standard, 10 options) : prompt et analyse de réponse
du dépôt officiel (`mmmu-pro/prompts.yaml`, `evaluate.py`).

Actions :
  {"action": "items", "depot", "donnees", "n", "images_dir"}
     → {"items": [{"id", "sujet", "texte", "images": [chemins PNG]}]}
  {"action": "noter", "depot", "donnees", "sorties": {id: texte}}
     → {"notes": {id: {"prediction", "attendu", "lisible"}}}

Écart assumé : quand rien n'est lisible, `parse_multi_choice_response`
tire une lettre **au hasard** (10 % de bonnes réponses gratuites) ; ici
une réponse illisible vaut 0 et est comptée à part.
"""
import ast
import io
import json
import re
import sys
from pathlib import Path

import pandas as pd
import yaml

entree = json.load(open(sys.argv[1], encoding="utf-8"))
racine = Path(entree["depot"]) / "mmmu-pro"
sys.path.insert(0, str(racine))
from evaluate import get_multi_choice_info, parse_multi_choice_response  # noqa: E402

CONSIGNE = yaml.safe_load(open(racine / "prompts.yaml", encoding="utf-8"))["cot"]["standard"]


def charger():
    fichiers = sorted(Path(entree["donnees"]).glob("*.parquet"))
    return pd.concat([pd.read_parquet(f) for f in fichiers], ignore_index=True)


def lisible(reponse, choix, index2ans):
    """Rejoue les branches déterministes du parseur officiel ; False quand
    il tomberait sur le tirage au hasard."""
    pos = reponse.rfind("Answer:")
    if pos != -1 and len([c for c in choix if c in reponse[pos + 7:].strip()]) == 1:
        return True
    r = " " + reponse.strip(",.!?;:'") + " "
    if any(f"({c})" in r or f"{c} " in r or f"{c}." in r for c in choix):
        return True
    return len(r.split()) > 5 and any(a.lower() in r.lower() for a in index2ans.values())


if entree["action"] == "items":
    df = charger().sort_values("id")
    par_sujet = {}
    for _, ligne in df.iterrows():
        par_sujet.setdefault(ligne["subject"], []).append(ligne)
    sujets = sorted(par_sujet)
    choisies, i = [], 0
    while len(choisies) < entree["n"] and any(par_sujet[s] for s in sujets):
        s = sujets[i % len(sujets)]
        if par_sujet[s]:
            choisies.append(par_sujet[s].pop(0))
        i += 1
    sortie_img = Path(entree["images_dir"])
    sortie_img.mkdir(parents=True, exist_ok=True)
    items = []
    for ligne in choisies:
        options = ast.literal_eval(str(ligne["options"]))
        lettres = "\n".join(f"{chr(65 + k)}. {o}" for k, o in enumerate(options))
        texte = f"{ligne['question']}\n{lettres}\n{CONSIGNE}"
        ordre = [int(n) for n in re.findall(r"<image\s+(\d+)>", texte)]
        texte = re.sub(r"<image\s+\d+>", "<image>", texte)
        images = []
        for n in ordre:
            img = ligne.get(f"image_{n}")
            if img is None or not isinstance(img, dict) or not img.get("bytes"):
                continue
            from PIL import Image

            chemin = sortie_img / f"{ligne['id']}_{n}.png"
            Image.open(io.BytesIO(img["bytes"])).convert("RGB").save(chemin, "PNG")
            images.append(str(chemin))
        items.append({"id": ligne["id"], "sujet": ligne["subject"], "texte": texte, "images": images})
    sortie = {"items": items}
else:
    df = charger().set_index("id")
    notes = {}
    for i, reponse in entree["sorties"].items():
        ligne = df.loc[i]
        index2ans, choix = get_multi_choice_info(ast.literal_eval(str(ligne["options"])))
        ok = lisible(reponse or "", choix, index2ans)
        pred = parse_multi_choice_response(reponse or "", choix, index2ans) if ok else None
        notes[i] = {"prediction": pred, "attendu": ligne["answer"], "lisible": ok}
    sortie = {"notes": notes}
json.dump(sortie, open(sys.argv[2], "w", encoding="utf-8"))
