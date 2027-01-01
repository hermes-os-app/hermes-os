"""Les courses et le placard. Un article sait pour quels repas il est là : le repas change, l'article suit."""
from __future__ import annotations

import re
import time
import uuid
from datetime import date, timedelta
from typing import Any, Iterable, Optional

from backend.jarvis.carnet import Carnet, carnet
from backend.quotidien import quantites as Q
from backend.quotidien.rayons import RAYONS, rayon_de
from backend.quotidien.saisie import SaisieRefusee

#: Acheté au moins ce nombre de fois, un article se propose de lui-même quand il manque à la liste.
HABITUEL = 2
#: Un reste sans date tient trois jours au frigo ; au-delà de ce délai avant sa date, rien ne presse.
VITE_J = 3
_ARTICLE = re.compile(r"^(?:(?:du|de la|des|les?|la)\s+|(?:de l|d|l)['’]\s*)", re.I)


def _ident() -> str:
    return uuid.uuid4().hex[:12]


def separer(texte: str) -> tuple[str, str]:
    """« 500 g de farine » : la farine, et combien. « 7 céréales » garde son nom : rien ne le suit."""
    t = _ARTICLE.sub("", texte.strip(" ,.;:!?\"'«»"))
    m = re.match(r"^(\d+(?:[.,]\d+)?\s*(?:kg|kilos?|g|grammes?|cl|ml|l|litres?)?|une?|deux|trois|quatre|cinq|six|dix|douze)\s+(.+)$", t, re.I)
    if not m:
        return t[:80], ""
    q, reste = m[1].strip(), m[2]
    if u := re.match(r"^((?:petites? |grosses? )?(?:bo[iî]tes?|paquets?|briques?|bouteilles?|sachets?|packs?|pots?|barquettes?|plaquettes?|tranches?|filets?|bottes?|t[eê]tes?|gousses?))\s+(?:de |d['’])(.+)$", reste, re.I):
        q, reste = f"{q} {u[1]}", u[2]
    lue = Q.lire(q)
    return _ARTICLE.sub("", re.sub(r"^(?:de |d['’])", "", reste))[:80], Q.ecrire(lue) if lue else q


def _proche(entrees: Iterable[dict[str, Any]], qui: str) -> Optional[dict[str, Any]]:
    """Par identifiant, sinon par le nom dit : « les oignons » trouve « Oignons jaunes », le plus court d'abord."""
    entrees = list(entrees)
    if (exact := next((e for e in entrees if e["id"] == qui), None)) is not None:
        return exact
    voulu = Q.cle(qui)
    if not voulu:
        return None
    pareils = [e for e in entrees if voulu <= Q.cle(e["texte"])] or [e for e in entrees if Q.cle(e["texte"]) and Q.cle(e["texte"]) <= voulu]
    return min(pareils, key=lambda e: (bool(e.get("fait")), len(e["texte"]))) if pareils else None


def _liste(c: Carnet) -> list[dict[str, Any]]:
    return c.d["listes"].setdefault("courses", [])


def _article(c: Carnet, qui: str) -> dict[str, Any]:
    a = _proche(_liste(c), str(qui or ""))
    if a is None:
        raise SaisieRefusee(f"« {str(qui)[:40]} » n'est pas dans la liste de courses")
    return a


def _compter(a: dict[str, Any]) -> None:
    """La quantité suit les repas tant que l'opérateur ne l'a pas fixée lui-même."""
    if not a.get("fixe"):
        a["quantite"] = Q.additionner([a.get("main", ""), *(a.get("pour") or {}).values()])


# ── Lire ─────────────────────────────────────────────────────────────

def vue(c: Carnet) -> dict[str, Any]:
    from backend.quotidien import prix

    foyer = {"magasin": "", "prix_en_ligne": True, **c.d.get("foyer", {})}
    # Un article dit à Jarvis avant la v2 n'a ni rayon ni quantité à part : ils se déduisent à la lecture.
    lignes = [{**a, "rayon": a["rayon"] if a.get("rayon") in RAYONS else rayon_de(a["texte"])} for a in _liste(c)]
    repas = {r["id"]: r for r in c.d["repas"]}
    enseignes = prix.enseignes(foyer["magasin"])
    par: dict[str, list[dict[str, Any]]] = {r: [] for r in RAYONS}
    totaux = {e: {"nom": e, "total": 0.0, "releves": 0, "estimes": 0, "sans_prix": 0} for e in enseignes}
    for a in lignes:
        prix_a = prix.pour(a, enseignes)
        for e, p in prix_a.items():
            if not a.get("fait"):
                t = totaux[e]
                t["total"] = round(t["total"] + (p["prix"] if p else 0), 2)
                t["sans_prix" if p is None else "estimes" if p["source"] in ("estimé", "autre enseigne", "moyenne") else "releves"] += 1
        par[a["rayon"]].append({
            "id": a["id"], "texte": a["texte"][:1].upper() + a["texte"][1:], "quantite": a.get("quantite", ""), "rayon": a["rayon"], "fait": bool(a.get("fait")),
            "produit": a.get("produit"), "photo": prix.photo_de(a), "prix": prix_a,
            "pour": [{"id": i, "plat": repas[i]["plat"], "jour": repas[i]["jour"], "moment": repas[i]["moment"]}
                     for i in a.get("pour") or {} if i in repas]})
    prix.rafraichir(lignes, enseignes) if foyer["prix_en_ligne"] else None
    return {"rayons": [{"nom": r, "articles": sorted(l, key=lambda x: x["fait"])} for r, l in par.items() if l],
            "enseignes": list(totaux.values()), "habituels": habituels(c), "prix_en_cours": prix.en_cours()}


def habituels(c: Carnet, combien: int = 6) -> list[str]:
    la = {Q.cle(a["texte"]) for a in _liste(c)} | {Q.cle(p["texte"]) for p in c.d["placard"]}
    vus = sorted((x for x in c.d["achats"].values() if x["fois"] >= HABITUEL and Q.cle(x["texte"]) not in la),
                 key=lambda x: (-x["fois"], -x["dernier"]))
    return [x["texte"] for x in vus[:combien]]


# ── Changer la liste ─────────────────────────────────────────────────

def ajouter(textes: list[str]) -> list[dict[str, Any]]:
    propres = [separer(t) for t in textes if isinstance(t, str) and t.strip(" ,.;:!?")]
    propres = [(n, q) for n, q in propres if n]
    if not propres:
        raise SaisieRefusee("rien à ajouter")
    c = carnet()
    with c._verrou:
        faits = [_ajouter(c, n, q) for n, q in propres]
        c._ecrire()
    return [a for a in faits if a]


def _ajouter(c: Carnet, nom: str, quantite: str) -> Optional[dict[str, Any]]:
    liste = _liste(c)
    a = next((x for x in liste if Q.cle(x["texte"]) == Q.cle(nom) and Q.cle(nom)), None) or next((x for x in liste if x["texte"].lower() == nom.lower()), None)
    if a is None:
        a = {"id": _ident(), "cree_a": time.time(), "texte": nom, "main": quantite, "a_la_main": True, "rayon": rayon_de(nom)}
        liste.append(a)
    elif a.get("fait"):
        # Coché, puis redemandé : il manque de nouveau. L'ignorer le laissait barré dans la liste.
        a.update(fait=False, main=quantite, a_la_main=True, pour={}, fixe=False)
    elif quantite:
        if a.get("fixe"):
            a["quantite"] = Q.additionner([a.get("quantite", ""), quantite])
        else:
            a["main"] = Q.additionner([a.get("main", ""), quantite])
        a["a_la_main"] = True
    else:
        a["a_la_main"] = True
        return None
    _compter(a)
    return a


def article(qui: str) -> dict[str, Any]:
    c = carnet()
    with c._verrou:
        return dict(_article(c, qui))


def changer(qui: str, valeurs: dict[str, Any]) -> dict[str, Any]:
    """`fait`, `rayon`, `quantite`, `cran` (+1 ou -1), `texte` (le remplacer), `produit` (la référence choisie), `prix` (corrigé à la main)."""
    from backend.quotidien import prix

    c = carnet()
    with c._verrou:
        a = _article(c, qui)
        if "fait" in valeurs:
            a["fait"] = bool(valeurs["fait"])
        if valeurs.get("rayon") in RAYONS:
            a["rayon"] = valeurs["rayon"]
        if valeurs.get("quantite") is not None:
            lue = Q.lire(str(valeurs["quantite"]))
            a.update(quantite=Q.ecrire(lue) if lue else str(valeurs["quantite"]).strip()[:30], fixe=True)
        if valeurs.get("cran") in (1, -1):
            a.update(quantite=Q.ajuster(a.get("quantite") or "1", valeurs["cran"]), fixe=True)
        if str(valeurs.get("texte") or "").strip():
            nom, q = separer(str(valeurs["texte"]))
            a.update(texte=nom, rayon=rayon_de(nom), produit=None, prix=None)
            if q:
                a.update(quantite=q, fixe=True)
        if "produit" in valeurs:
            p = valeurs["produit"]
            a["produit"] = {k: str(p.get(k) or "")[:120] for k in ("code", "nom", "marque", "taille")} if isinstance(p, dict) and str(p.get("code") or "").isdigit() else None
        c._ecrire()
        a = dict(a)
    if valeurs.get("prix") is not None:
        prix.corriger(a, valeurs["prix"], str(valeurs.get("enseigne") or reglages_magasin(c)))
    return a


def reglages_magasin(c: Carnet) -> str:
    from backend.quotidien import prix

    return prix.enseignes(c.d.get("foyer", {}).get("magasin", ""))[0]


def retirer(quoi: list[str]) -> list[str]:
    c = carnet()
    with c._verrou:
        trouves = [_article(c, q) for q in quoi]
        if not trouves:
            raise SaisieRefusee("quel article retirer ?")
        c.d["listes"]["courses"] = [a for a in _liste(c) if a not in trouves]
        c._ecrire()
    return [a["texte"] for a in trouves]


def deja_la(qui: str) -> dict[str, Any]:
    """« J'en ai déjà » : l'article quitte la liste, et le prochain menu saura qu'il est au placard."""
    c = carnet()
    with c._verrou:
        a = _article(c, qui)
        c.d["listes"]["courses"] = [x for x in _liste(c) if x is not a]
        p = _au_placard(c, a["texte"], a.get("quantite", ""), "")
        c._ecrire()
        return p


def ranger() -> int:
    """Courses finies : ce qui est coché part, et compte dans les habitudes."""
    c = carnet()
    with c._verrou:
        pris = [a for a in _liste(c) if a.get("fait")]
        for a in pris:
            cle = " ".join(sorted(Q.cle(a["texte"]))) or a["texte"].lower()
            x = c.d["achats"].setdefault(cle, {"texte": a["texte"], "fois": 0, "dernier": 0.0})
            x.update(texte=a["texte"], fois=x["fois"] + 1, dernier=time.time())
        c.d["listes"]["courses"] = [a for a in _liste(c) if not a.get("fait")]
        c._ecrire()
        return len(pris)


# ── Ce que les repas demandent ───────────────────────────────────────

def lier(c: Carnet, repas_id: str, ingredients: list[dict[str, Any]]) -> list[str]:
    """Met les ingrédients d'un repas sur la liste, sauf ce que le placard a déjà. Rend ce qui y était. Sous le verrou, sans écrire."""
    la = [Q.cle(p["texte"]) for p in c.d["placard"]]
    gardes = []
    for i in ingredients:
        nom, cle = str(i["nom"]).strip()[:80], Q.cle(str(i["nom"]))
        if not nom:
            continue
        if cle and any(cle == p or (len(p) < len(cle) and p and p <= cle) for p in la):
            gardes.append(nom)
            continue
        a = next((x for x in _liste(c) if cle and Q.cle(x["texte"]) == cle), None)
        if a is None or a.get("fait"):
            if a is not None:
                _liste(c).remove(a)
            a = {"id": _ident(), "cree_a": time.time(), "texte": nom[:1].upper() + nom[1:],
                 "rayon": i["rayon"] if i.get("rayon") in RAYONS else rayon_de(nom), "pour": {}}
            _liste(c).append(a)
        a.setdefault("pour", {})[repas_id] = str(i.get("quantite") or "")[:30]
        if i.get("prix"):
            a["prix"] = round((a.get("prix") or 0) + float(i["prix"]), 2)
        _compter(a)
    return gardes


def delier(c: Carnet, repas_id: str) -> None:
    """Le repas s'en va : ce qui n'était là que pour lui aussi. Un article ajouté à la main, ou déjà pris, reste."""
    for a in list(_liste(c)):
        if repas_id not in (a.get("pour") or {}):
            continue
        a["pour"] = {k: v for k, v in a["pour"].items() if k != repas_id}
        if not a["pour"] and not a.get("a_la_main") and not a.get("fait"):
            _liste(c).remove(a)
        else:
            _compter(a)


# ── Le placard et le frigo ───────────────────────────────────────────

def placard(c: Carnet) -> list[dict[str, Any]]:
    presse = (date.today() + timedelta(days=VITE_J)).isoformat()
    vus = [{**p, "vite": bool(p.get("limite")) and p["limite"] <= presse} for p in c.d["placard"]]
    return sorted(vus, key=lambda p: (p.get("limite") or "9999", p["texte"].lower()))


def _au_placard(c: Carnet, texte: str, quantite: str, limite: str) -> dict[str, Any]:
    p = next((x for x in c.d["placard"] if Q.cle(x["texte"]) == Q.cle(texte) and Q.cle(texte)), None)
    if p is None:
        p = {"id": _ident(), "cree_a": time.time(), "texte": texte[:1].upper() + texte[1:]}
        c.d["placard"].append(p)
    p.update(quantite=quantite or p.get("quantite", ""), limite=limite or p.get("limite", ""))
    return p


def au_placard(texte: str, limite: str = "", reste: bool = False) -> dict[str, Any]:
    nom, q = separer(texte)
    if not nom:
        raise SaisieRefusee("qu'est-ce qu'il y a au placard ?")
    if limite:
        try:
            date.fromisoformat(limite)
        except ValueError as exc:
            raise SaisieRefusee("date limite illisible") from exc
    elif reste:
        limite = (date.today() + timedelta(days=VITE_J)).isoformat()
    c = carnet()
    with c._verrou:
        p = _au_placard(c, nom, q, limite)
        c._ecrire()
        return p


def plus_au_placard(qui: str, racheter: bool = False) -> str:
    c = carnet()
    with c._verrou:
        p = _proche(c.d["placard"], qui)
        if p is None:
            raise SaisieRefusee(f"« {qui[:40]} » n'est pas au placard")
        c.d["placard"].remove(p)
        if racheter:
            _ajouter(c, p["texte"], "")
        c._ecrire()
        return p["texte"]
