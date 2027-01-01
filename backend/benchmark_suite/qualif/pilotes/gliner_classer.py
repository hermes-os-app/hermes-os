"""Pilote de classification GLiNER2 — exécuté sous l'interpréteur du
classifieur (gliner-venv), jamais sous le `.venv` de Hermes OS.

    python gliner_classer.py entree.json sortie.json

entree.json : {"modele": dossier, "profils": {nom: {"labels": {lib: desc},
               "multi_label": bool}}, "items": [{"id", "profil", "texte"}]}
sortie.json : {"predictions": {id: {"scores": {lib: p}, "ms": float}},
               "chargement_s": float, "erreurs": {id: message}}

Bibliothèque standard seule en plus de `gliner2`, comme le serveur Decide.
Les scores sont ceux du runtime natif (`classify_text`, seuil 0) : la
décision (argmax ou seuil) est prise par l'adaptateur, pas ici.
"""
from __future__ import annotations

import json
import os
import sys
import time

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def main(chemin_entree: str, chemin_sortie: str) -> int:
    entree = json.loads(open(chemin_entree, encoding="utf-8").read())
    import torch
    from gliner2 import AutoExtractor

    torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "12")))
    debut = time.perf_counter()
    modele = AutoExtractor.from_pretrained(entree["modele"])
    chargement = time.perf_counter() - debut
    predictions, erreurs = {}, {}
    for item in entree["items"]:
        profil = entree["profils"][item["profil"]]
        # Toujours multi-label au seuil 0 : le runtime rend alors un score
        # par libellé (comme le serveur Decide), et l'adaptateur décide.
        tache = {"labels": profil["labels"], "multi_label": True, "cls_threshold": 0.0}
        t0 = time.perf_counter()
        try:
            # Le nom de la tâche est lu par le modèle comme la question
            # posée ; « t » par défaut garde classification_fr comparable.
            nom = profil.get("tache") or "t"
            r = modele.classify_text(item["texte"][:4000], {nom: tache}, include_confidence=True)
            scores = {x["label"]: float(x["confidence"]) for x in r[nom]}
            predictions[item["id"]] = {"scores": scores,
                                       "ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception as exc:  # noqa: BLE001 - rapporté item par item
            erreurs[item["id"]] = f"{type(exc).__name__}: {exc}"
    with open(chemin_sortie, "w", encoding="utf-8") as f:
        json.dump({"predictions": predictions, "erreurs": erreurs,
                   "chargement_s": round(chargement, 2)}, f, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
