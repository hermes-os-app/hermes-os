"""Compter les visages d'une vidéo avant de la corriger, sur le processeur (2026-12-16).

Lancé par `visages.reperer` avec le Python de ComfyUI : le détecteur (`ultralytics`) n'est installé que là. Seul, sans
rien importer de Hermes OS. C'est le détecteur du graphe `h3_visages` ; il ne touche pas à la carte, pour répondre
pendant qu'un rendu tourne.

    python detection_visages.py <vidéo> <modèle.pt> <confiance> <première image> <nombre d'images, 0 = tout> <pas>

Écrit une ligne JSON : {"hauteur": px, "images": lues, "visages": [[image, hauteur du plus grand visage en px], …]}.
"""
import json
import os
import sys

os.environ["HIP_VISIBLE_DEVICES"] = os.environ["CUDA_VISIBLE_DEVICES"] = "-1"


def principal(video: str, modele: str, confiance: float, debut: int, nombre: int, pas: int) -> dict:
    import cv2
    from ultralytics import YOLO

    detecteur = YOLO(modele)
    lecteur = cv2.VideoCapture(video)
    hauteur = int(lecteur.get(cv2.CAP_PROP_FRAME_HEIGHT))
    visages, lues, i = [], 0, 0
    while True:
        # `grab` avance sans décoder en image : sauter coûte peu, et `set(POS_FRAMES)` tombe à côté sur du H.264.
        if not lecteur.grab() or (nombre and i >= debut + nombre):
            break
        if i >= debut and (i - debut) % pas == 0:
            ok, image = lecteur.retrieve()
            if not ok:
                break
            lues += 1
            boites = detecteur.predict(image, conf=confiance, device="cpu", verbose=False)[0].boxes
            if boites is not None and len(boites):
                visages.append([i, round(max(float(b[3] - b[1]) for b in boites.xyxy))])
        i += 1
    lecteur.release()
    return {"hauteur": hauteur, "images": lues, "visages": visages}


if __name__ == "__main__":
    v, m, c, d, n, p = sys.argv[1:7]
    print(json.dumps(principal(v, m, float(c), int(d), int(n), max(1, int(p)))))
