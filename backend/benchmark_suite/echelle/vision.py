"""Compétence « vision » : lire, compter et comparer des images dessinées par programme.

*Lecture* (graine paire) : un tableau de plus en plus serré, puis un calcul sur trois cases. *Comparaison* (impaire) : compter des
formes parmi d'autres, puis trouver les cases qui diffèrent entre deux écrans côte à côte, le geste d'une revue d'interface.
"""
from __future__ import annotations

import base64
import io
import random
import re
from typing import Any

from backend.benchmark_suite.echelle.epreuve import Epreuve, Verdict, derniere_ligne, hasard

LIGNES = ["Lyon", "Nantes", "Lille", "Brest", "Dijon", "Pau", "Metz", "Tours", "Nice", "Caen", "Reims", "Rouen", "Toulon", "Angers", "Nancy", "Rennes"]
COLONNES = ["Ventes", "Retours", "Stock", "Visites", "Appels", "Colis", "Avis"]
COULEURS = {"rouge": (214, 59, 47), "bleu": (45, 98, 200), "vert": (38, 150, 84), "orange": (238, 150, 30)}
FORMES = ["rond", "carré", "triangle"]


def _police(taille: int) -> Any:
    from PIL import ImageFont

    return ImageFont.load_default(size=taille)  # fournie avec Pillow : même dessin sur toute machine


def _tableau(d: Any, x: int, y: int, cases: list[list[int]], taille: int) -> None:
    f, h, lc = _police(taille), int(taille * 1.9), int(taille * 5.2)
    entetes = [""] + COLONNES[: len(cases[0])]
    for i, ligne in enumerate([entetes] + [[LIGNES[k], *map(str, v)] for k, v in enumerate(cases)]):
        if i % 2:
            d.rectangle([x, y + i * h, x + lc * len(ligne), y + (i + 1) * h], fill=(236, 238, 242))
        for j, t in enumerate(ligne):
            d.text((x + j * lc + 6, y + i * h + taille * 0.4), t, font=f, fill=(25, 28, 34))


def _url(img: Any) -> str:
    b = io.BytesIO()
    img.save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def _lecture(niveau: int, r: random.Random) -> tuple[Any, str, set[str]]:
    from PIL import Image, ImageDraw

    nl, nc, taille = {1: (3, 2, 34), 2: (6, 4, 24), 3: (10, 6, 17), 4: (14, 7, 14), 5: (16, 7, 12), 6: (16, 7, 10), 7: (16, 7, 9)}[niveau]
    cases = [[r.randrange(100, 9999) for _ in range(nc)] for _ in range(nl)]
    img = Image.new("RGB", (int(taille * 5.2 * (nc + 1)) + 40, int(taille * 1.9 * (nl + 1)) + 40), "white")
    _tableau(ImageDraw.Draw(img), 20, 20, cases, taille)
    if niveau <= 3:
        i, j = r.randrange(nl), r.randrange(nc)
        return img, f"Quelle est la valeur de la colonne « {COLONNES[j]} » pour {LIGNES[i]} ?", {str(cases[i][j])}
    k = {4: 2, 5: 3, 6: 5, 7: 7}[niveau]
    j, ii = r.randrange(nc), r.sample(range(nl), k)
    return (img, f"Quelle est la somme des valeurs de la colonne « {COLONNES[j]} » pour {', '.join(LIGNES[i] for i in ii)} ?",
            {str(sum(cases[i][j] for i in ii))})


def _comparaison(niveau: int, r: random.Random) -> tuple[Any, str, set[str]]:
    from PIL import Image, ImageDraw

    if niveau <= 3:
        n = {1: 5, 2: 14, 3: 32}[niveau]
        img = Image.new("RGB", (900, 620), "white")
        d = ImageDraw.Draw(img)
        case = [(x, y) for x in range(8) for y in range(5)]
        coul, forme, compte = r.choice(list(COULEURS)), r.choice(FORMES), 0
        for k, (cx, cy) in enumerate(r.sample(case, n)):
            c = coul if r.random() < 0.5 else r.choice(list(COULEURS))
            f = forme if r.random() < 0.5 or niveau == 1 else r.choice(FORMES)
            compte += (c, f) == (coul, forme)
            x, y, t = 30 + cx * 108 + r.randrange(20), 25 + cy * 116 + r.randrange(20), r.randrange(38, 66)
            if f == "rond":
                d.ellipse([x, y, x + t, y + t], fill=COULEURS[c])
            elif f == "carré":
                d.rectangle([x, y, x + t, y + t], fill=COULEURS[c])
            else:
                d.polygon([(x, y + t), (x + t, y + t), (x + t // 2, y)], fill=COULEURS[c])
        return img, f"Combien y a-t-il de formes « {forme} » de couleur « {coul} » ?", {str(compte)}
    nl, nc, taille, ecarts = {4: (8, 4, 17, 1), 5: (12, 5, 14, 3), 6: (16, 6, 12, 5), 7: (16, 7, 10, 8)}[niveau]
    gauche = [[r.randrange(100, 9999) for _ in range(nc)] for _ in range(nl)]
    droite = [list(v) for v in gauche]
    vus = r.sample([(i, j) for i in range(nl) for j in range(nc)], ecarts)
    for i, j in vus:
        # Un seul chiffre change : la différence se lit, elle ne saute pas aux yeux.
        t = list(str(droite[i][j]))
        k = r.randrange(1, len(t))
        t[k] = r.choice([c for c in "0123456789" if c != t[k]])
        droite[i][j] = int("".join(t))
    large = int(taille * 5.2 * (nc + 1)) + 40
    img = Image.new("RGB", (large * 2, int(taille * 1.9 * (nl + 1)) + 40), "white")
    d = ImageDraw.Draw(img)
    _tableau(d, 20, 20, gauche, taille)
    _tableau(d, large + 20, 20, droite, taille)
    d.line([(large, 0), (large, img.height)], fill=(120, 120, 120), width=2)
    return (img, f"Les deux tableaux sont identiques sauf {'une case' if ecarts == 1 else f'{ecarts} cases'}. Donne chaque case qui "
                 "diffère sous la forme « ligne/colonne », séparées par des virgules, par exemple « Lyon/Stock ».",
            {f"{LIGNES[i]}/{COLONNES[j]}".lower() for i, j in vus})


def _reponse(texte: str) -> str:
    """La réponse, ou celle d'un modèle de repérage. WeVisone ignore la dernière ligne demandée et répond dans son propre format :
    « <ref>…</ref><point>…</point> Total number: 7 ». Ses comptes justes étaient notés faux (2026-12-27). Une position sans la valeur
    demandée reste un échec."""
    brut = derniere_ligne(texte, "Réponse")
    if brut or not re.search(r"<(?:ref|point|box)>", texte):
        return brut
    total = re.findall(r"Total number:\s*(\d+)", texte)
    if total:
        return total[-1]
    dit = re.findall(r"<ref>(.*?)</ref>", texte, re.S)
    return dit[-1].rsplit(" est ", 1)[-1] if dit and " est " in dit[-1] else ""


def engendrer(niveau: int, graine: int) -> Epreuve:
    r = hasard("vision", niveau, graine)
    img, question, attendu = (_lecture if graine % 2 == 0 else _comparaison)(niveau, r)

    def juger(texte: str, _monde: Any) -> Verdict:
        brut = _reponse(texte)
        if "/" in next(iter(attendu)):
            lu = {re.sub(r"\s*/\s*", "/", c).strip(" .«»`*").lower() for c in brut.split(",") if c.strip()}
        else:
            lu = set(re.findall(r"\d+", re.sub(r"(?<=\d)[ \u202f\u00a0](?=\d{3})", "", brut))[:1])
        return Verdict(lu == attendu, "" if lu == attendu else f"attendu {sorted(attendu)}, lu {sorted(lu)[:4]}")

    return Epreuve("vision", niveau, graine, [{"role": "user", "content": [
        {"type": "text", "text": question + " Termine par une ligne « Réponse : … »."},
        {"type": "image_url", "image_url": {"url": _url(img)}}]}], juger, max_jetons=8192, fenetre=16384, images=True,
        detail={"taille": list(img.size)})
