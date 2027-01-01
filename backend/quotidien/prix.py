"""Le prix d'un article dans une enseigne : ce qu'un ticket, l'opérateur ou un relevé en magasin a dit, jamais un chiffre sans source.

Dans l'ordre : le prix corrigé à la main, le ticket de caisse, Open Prices dans cette enseigne, la même chose dans les autres enseignes,
la moyenne de FranceAgriMer pour la volaille et les œufs, et en dernier l'estimation du modèle, dite « estimé ».

Open Prices (Open Food Facts, licence ODbL) est une base ouverte de prix relevés par des clients. Les enseignes ne publient pas les leurs, et
lire leurs sites demanderait de passer leurs protections. Seul le nom d'un aliment part, jamais un magasin, une adresse ni un compte.
"""
from __future__ import annotations

import json
import logging
import math
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from backend.quotidien import quantites as Q
from backend.quotidien.rayons import rayon_de
from backend.quotidien.saisie import SaisieRefusee

logger = logging.getLogger("hermes_os.quotidien")

PRIX = "https://prices.openfoodfacts.org/api/v1/prices"
TAXONOMIE = "https://world.openfoodfacts.org/api/v3/taxonomy_canonicalize_tags"
RNM = "https://rnm.franceagrimer.fr/prix?"
AGENT = {"User-Agent": "household-price-lookup/1.0"}
FRAIS_J, ANCIEN_J = 7, 550
#: Le service refuse au-delà d'une centaine de demandes par minute (mesuré le 2026-12-30) : deux à la fois, et une pause s'il le demande.
PAUSE_S, FILS = 90.0, 2
#: Le nom d'une enseigne, et ce que portent ses magasins dans OpenStreetMap.
ENSEIGNES = {"Intermarché": r"intermarch", "Carrefour": r"carrefour", "E.Leclerc": r"leclerc", "Auchan": r"auchan", "Lidl": r"\blidl\b",
             "Aldi": r"\baldi\b", "Super U": r"\b(?:super|hyper|marche) u\b|\bu express\b", "Monoprix": r"monop", "Casino": r"casino"}
#: Aliment, catégorie d'Open Food Facts, poids d'une pièce en grammes quand on l'achète à la pièce. Le plus précis d'abord.
_TABLE: tuple[tuple[str, str, int], ...] = (
    ("pomme de terre", "en:potatoes", 150), ("patate douce", "en:sweet-potatoes", 300), ("carotte", "en:carrots", 110), ("oignon", "en:onions", 120),
    ("echalote", "en:shallots", 30), ("ail", "en:garlic", 60), ("tomate cerise", "en:cherry-tomatoes", 15), ("tomate pelee", "en:peeled-tomatoes", 0),
    ("tomate", "en:tomatoes", 120), ("courgette", "en:zucchini", 220), ("aubergine", "en:aubergines", 280), ("poivron", "en:sweet-peppers", 180),
    ("concombre", "en:cucumbers", 350), ("salade", "en:lettuces", 300), ("epinard", "en:spinachs", 0), ("brocoli", "en:broccoli", 400),
    ("chou fleur", "en:cauliflowers", 900), ("chou", "en:cabbages", 1000), ("poireau", "en:leeks", 200), ("champignon", "en:mushrooms", 0),
    ("courge", "en:pumpkins", 1200), ("potimarron", "en:red-kuri-squash", 1200), ("navet", "en:turnip", 130), ("betterave", "en:beetroot", 150),
    ("avocat", "en:avocados", 180), ("pomme", "en:apples", 160), ("poire", "en:pears", 170), ("banane", "en:bananas", 150), ("orange", "en:oranges", 200),
    ("clementine", "en:clementines", 80), ("citron", "en:lemons", 120), ("kiwi", "en:kiwis", 90), ("raisin", "en:grapes", 0), ("fraise", "en:strawberries", 0),
    ("lait demi ecreme", "en:semi-skimmed-milks", 0), ("lait entier", "en:whole-milks", 0), ("lait coco", "en:coconut-milks", 0), ("lait", "en:semi-skimmed-milks", 0),
    ("beurre", "en:butters", 0), ("creme fraiche", "en:creams", 0), ("creme", "en:creams", 0), ("yaourt", "en:plain-yogurts", 125),
    ("fromage blanc", "fr:fromages-blancs", 0), ("emmental", "en:emmentaler", 0), ("gruyere", "en:french-gruyeres", 0), ("mozzarella", "en:mozzarella", 125), ("parmesan", "en:parmigiano-reggiano", 0),
    ("feta", "en:feta", 0), ("comte", "en:comte", 0), ("chevre", "en:goat-cheeses", 0), ("oeuf", "en:chicken-eggs", 58),
    ("jambon", "en:hams", 40), ("lardon", "en:lardons", 0), ("blanc poulet", "en:chicken-breasts", 150), ("filet poulet", "en:chicken-breasts", 150),
    ("escalope poulet", "en:chicken-breasts", 150), ("cuisse poulet", "en:chicken-thighs", 250), ("escalope dinde", "en:turkey-cutlets", 130), ("poulet", "en:whole-chickens", 1400), ("boeuf hache", "en:ground-beef-meats", 125),
    ("steak hache", "en:ground-beef-steaks", 125), ("saumon", "en:salmons", 130), ("cabillaud", "en:cod-fillets", 130), ("thon", "en:canned-tunas", 0), ("tofu", "en:tofu", 0),
    ("coquillette", "en:pastas", 0), ("spaghetti", "en:spaghetti", 0), ("pate brisee", "en:shortcrust-pastry", 0), ("pate feuilletee", "en:puff-pastry-sheets", 0), ("pate", "en:pastas", 0), ("riz basmati", "en:basmati-rices", 0), ("riz", "en:rices", 0),
    ("semoule", "en:cereal-semolinas", 0), ("quinoa", "en:quinoa", 0), ("lentille corail", "en:red-lentils", 0), ("lentille", "en:lentils", 0),
    ("haricot rouge", "en:red-beans", 0), ("haricot blanc", "en:white-beans", 0), ("haricot vert", "en:green-beans", 0), ("pois chiche", "en:chickpeas", 0), ("petit pois", "en:green-peas", 0), ("mais", "en:canned-sweet-corn", 0),
    ("coulis tomate", "en:tomato-purees", 0), ("sauce tomate", "en:tomato-sauces", 0), ("farine", "en:wheat-flours", 0), ("sucre", "en:sugars", 0), ("huile olive", "en:olive-oils", 0),
    ("chocolat", "en:chocolates", 0), ("cafe", "en:ground-coffees", 0), ("the", "en:teas", 0), ("miel", "en:honeys", 0), ("confiture", "en:jams", 0), ("flocon avoine", "en:rolled-oats", 0), ("cereale", "en:breakfast-cereals", 0),
    ("compote", "en:apple-compotes", 100), ("pain mie", "en:club-sandwich-breads", 0), ("brioche", "en:brioches", 0), ("baguette", "en:baguettes", 250), ("pain", "en:breads", 400), ("galette ble noir", "en:plain-buckwheat-crepes", 0),
    ("noix", "en:walnuts", 0), ("amande", "en:almonds", 0), ("jus orange", "en:orange-juices", 0), ("jus pomme", "en:apple-juices", 0),
)
_INDEX = [(Q.cle(mots), tag, poids) for mots, tag, poids in _TABLE]
#: Seuls produits dont FranceAgriMer publie le prix au détail en grande surface : page, libellé, grammes de l'unité cotée.
_MOYENNES = {"en:whole-chickens": ("POULET", r"poulet pr[eê]t à cuire france (?!bio)", 1000), "en:chicken-eggs": ("OEUF", r"oeuf sans label", 348)}

_verrou = threading.RLock()
_etat: Optional[dict[str, Any]] = None
_fil: Optional[threading.Thread] = None
_reprise = 0.0


def _fichier() -> Path:
    from backend.core import etat

    return etat.chemin("quotidien", "prix.json")


def _d() -> dict[str, Any]:
    global _etat
    if _etat is None:
        try:
            _etat = json.loads(_fichier().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _etat = {}
        for k in ("categories", "releves", "produits"):
            _etat.setdefault(k, {})  # type: ignore[union-attr]
        _etat.setdefault("tickets", [])  # type: ignore[union-attr]
    return _etat  # type: ignore[return-value]


def _garder() -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    p = f.with_suffix(".tmp")
    p.write_text(json.dumps(_etat, ensure_ascii=False), encoding="utf-8")
    p.replace(f)


def enseignes(magasin: str) -> list[str]:
    """Le magasin habituel d'abord, puis de quoi comparer. Un magasin inconnu garde son nom : ses tickets suffisent."""
    dit = str(magasin or "").strip()
    connu = next((e for e, m in ENSEIGNES.items() if dit and re.search(m, Q.plat(dit))), dit)
    return [e for e in dict.fromkeys([connu, "Intermarché", "Carrefour", "E.Leclerc"]) if e][:3 if connu in ("", "Intermarché", "Carrefour", "E.Leclerc") else 4]


# ── Ce qu'est un article ─────────────────────────────────────────────

def categorie(nom: str) -> tuple[str, int]:
    """La catégorie et le poids d'une pièce. Vide si l'article n'est pas reconnu."""
    mots = Q.cle(nom)
    trouve = next(((t, p) for m, t, p in sorted(_INDEX, key=lambda x: -len(x[0])) if m <= mots), None)
    if trouve:
        return trouve
    with _verrou:
        return _d()["categories"].get(" ".join(sorted(mots)), ""), 0


def _poids_voulu(a: dict[str, Any], piece: int) -> Optional[float]:
    q = Q.lire(a.get("quantite") or "") or Q.dans_le_nom(a["texte"])
    if q and q[1] in ("g", "ml"):
        return q[0]
    n = q[0] if q else 1
    if q and q[1] and not re.match(r"^(?:petit|gros|belle?s?|pi[eè]ces?|tranches?|filets?|pot|oeufs?|douzaine)", Q.plat(q[1])):
        return None  # « 2 paquets » se compte en paquets
    if "gousse" in Q.plat(a.get("quantite") or ""):
        return 6 * n
    return piece * n if piece else None


def _cout(a: dict[str, Any], r: dict[str, Any], piece: int) -> float:
    """Ce qu'on paie vraiment : au poids pour le vrac, par paquet entier pour le reste."""
    q = Q.lire(a.get("quantite") or "")
    voulu = _poids_voulu(a, piece)
    if r.get("vrac") and r.get("au_kilo"):
        return r["au_kilo"] * (voulu or piece or 500) / 1000
    if voulu and r.get("contenu"):
        return r["paquet"] * max(1, math.ceil(voulu / r["contenu"] - 0.05))
    return r["paquet"] * (max(1, math.ceil(q[0])) if q and q[1] not in ("g", "ml") and not piece else 1)


def pour(a: dict[str, Any], noms: list[str]) -> dict[str, Optional[dict[str, Any]]]:
    """Le prix de cet article dans chaque enseigne, avec sa source. `None` : inconnu, dit tel quel."""
    tag, piece = categorie(a["texte"])
    code = str((a.get("produit") or {}).get("code") or "")
    with _verrou:
        d = _d()
        releves = d["releves"].get(f"code:{code}" if code else tag, {}).get("par", {}) if code or tag else {}
        if code and not releves:
            releves = d["releves"].get(tag, {}).get("par", {})
        tickets = [t for t in d["tickets"] if t["cle"] == sorted(Q.cle(a["texte"]))]
    vus: dict[str, Optional[dict[str, Any]]] = {}
    for e in noms:
        ticket = max((t for t in tickets if t["enseigne"] == e), key=lambda t: (t["le"], t["pose_le"]), default=None)
        if ticket:
            r = {"paquet": ticket["prix"], "contenu": ticket.get("contenu"), "au_kilo": ticket.get("au_kilo"), "vrac": ticket.get("vrac")}
            vus[e] = {"prix": round(_cout(a, r, piece), 2), "source": ticket["source"], "le": ticket["le"], "releves": 1}
        elif r := releves.get(e):
            vus[e] = {"prix": round(_cout(a, r, piece), 2), "source": "Open Prices", "le": r["le"], "releves": r["n"]}
        elif (r := releves.get("France")) and (r["n"] >= 5 or "moyenne" not in releves):
            vus[e] = {"prix": round(_cout(a, r, piece), 2), "source": "autre enseigne", "le": r["le"], "releves": r["n"]}
        elif r := releves.get("moyenne"):
            vus[e] = {"prix": round(_cout(a, r, piece), 2), "source": "moyenne", "le": r["le"], "releves": 1}
        else:
            vus[e] = {"prix": a["prix"], "source": "estimé", "le": "", "releves": 0} if a.get("prix") else None
    return vus


def photo_de(a: dict[str, Any]) -> str:
    """L'adresse de la photo, servie par ce PC. Le frais n'en a pas : l'écran le dessine."""
    code = str((a.get("produit") or {}).get("code") or "")
    tag, _ = categorie(a["texte"])
    with _verrou:
        r = _d()["releves"].get(tag, {})
        frais = a.get("rayon") in ("Fruits et légumes", "Boucherie et poisson")
        code = code or ("" if r.get("vrac") or frais else r.get("vedette", ""))
        return f"/quotidien/photos/{code}" if code and _d()["produits"].get(code, {}).get("image") else ""


# ── Relever ──────────────────────────────────────────────────────────

class _TropVite(Exception):
    """Le service demande de ralentir : on reprend plus tard, sans insister."""


def _lire(client: Any, url: str, **q: Any) -> Any:
    if time.time() < _reprise:
        raise _TropVite
    r = client.get(url, params=q or None)
    if r.status_code == 429:
        globals()["_reprise"] = time.time() + PAUSE_S
        raise _TropVite
    r.raise_for_status()
    return r


def _resumer(lignes: list[dict[str, Any]], vrac: bool) -> dict[str, Any]:
    """Un prix au kilo pris au milieu des relevés : une erreur ou une promotion ne fait pas le prix."""
    kilos, paquets, contenus = [], [], []
    for x in lignes:
        p, q = float(x["price"]), (x.get("product") or {}).get("product_quantity")
        if vrac:
            if x.get("price_per") == "KILOGRAM":
                kilos.append(p)
        elif q and 20 <= float(q) <= 5000:
            kilos.append(p / float(q) * 1000)
            contenus.append(float(q))
            paquets.append(p)
    if not kilos:
        return {}
    # Au paquet, le premier tiers : c'est ce qu'on prend sans choisir une marque. La médiane mélangeait bio et haut de gamme.
    k = statistics.median(kilos) if vrac else sorted(kilos)[len(kilos) // 3]
    contenu = statistics.median_low(contenus) if contenus else None
    return {"au_kilo": round(k, 3), "paquet": round(k * (contenu or 1000) / 1000, 2), "contenu": contenu, "vrac": vrac, "n": len(kilos),
            "le": max(str(x["date"]) for x in lignes)}


def _enseigne_de(x: dict[str, Any]) -> str:
    lieu = x.get("location") or {}
    nom = Q.plat(f"{lieu.get('osm_name') or ''} {lieu.get('osm_brand') or ''}")
    return next((e for e, m in ENSEIGNES.items() if re.search(m, nom)), "")


def _relever(client: Any, cle: str, noms: list[str]) -> dict[str, Any]:
    """Les relevés français d'une catégorie ou d'un produit, résumés par enseigne."""
    base = {"currency": "EUR", "location__osm_address_country_code": "FR", "order_by": "-date", "size": 100,
            "date__gte": (date.today() - timedelta(days=ANCIEN_J)).isoformat()}
    champ, vrac, lignes = ("product_code", False, []) if cle.startswith("code:") else ("category_tag", True, [])
    valeur = cle.removeprefix("code:")
    if vrac:
        lignes = _lire(client, PRIX, **base, category_tag=valeur).json().get("items") or []
        if sum(x.get("price_per") == "KILOGRAM" for x in lignes) < 3:
            champ, vrac, lignes = "product__categories_tags__contains", False, []
    if not lignes:
        lignes = _lire(client, PRIX, **base, **{champ: valeur}).json().get("items") or []
    par = {}
    for e in noms:
        siens = [x for x in lignes if _enseigne_de(x) == e]
        if len(siens) < 3 and len(lignes) >= 100 and e in ENSEIGNES:
            mot = {"Intermarché": "Intermarch", "E.Leclerc": "Leclerc"}.get(e, e)
            siens = _lire(client, PRIX, **{**base, "size": 60}, location__osm_name__like=mot, **{champ: valeur}).json().get("items") or []
            lignes += siens
        if r := _resumer(siens, vrac):
            par[e] = r
    if r := _resumer(lignes, vrac):
        par["France"] = r
    vus: dict[str, dict[str, Any]] = {}
    for x in lignes:
        p = x.get("product") or {}
        code = str(p.get("code") or "")
        if not vrac and code.isdigit() and p.get("product_name"):
            v = vus.setdefault(code, {"code": code, "nom": str(p["product_name"])[:80], "marque": str(p.get("brands") or "").split(",")[0][:40],
                                      "taille": str(p.get("quantity") or "")[:20], "image": str(p.get("image_url") or ""), "n": 0, "prix": {}})
            v["n"] += 1
            if (e := _enseigne_de(x)) in noms:
                v["prix"].setdefault(e, float(x["price"]))
    produits = sorted(vus.values(), key=lambda v: (-len(v["prix"]), -v["n"]))[:12]
    return {"fait_le": time.time(), "vrac": vrac, "par": par, "choix": [p["code"] for p in produits],
            "vedette": next((p["code"] for p in produits if p["image"]), ""), "_produits": produits}


def _moyenne(client: Any, tag: str) -> dict[str, Any]:
    import html

    page, libelle, poids = _MOYENNES[tag]
    texte = html.unescape(re.sub(r"<[^>]+>", "|", _lire(client, RNM + page).text))
    texte = re.sub(r"[\s|]*\|[\s|]*", "|", texte)
    detail = re.search(r"DETAIL GMS\|(.*?)(?:DETAIL MAG|\(\*\))", texte, re.S)
    m = detail and re.search(r"du\|(\d\d)/(\d\d)/(\d\d)", detail[1])
    p = detail and re.search(rf"\|({libelle}[^|]*)\|(\d+\.\d\d)\|", detail[1], re.I)
    if not (m and p):
        return {}
    return {"au_kilo": round(float(p[2]) / poids * 1000, 3), "paquet": float(p[2]), "contenu": poids, "vrac": poids == 1000, "n": 1, "le": f"20{m[3]}-{m[2]}-{m[1]}"}


def _a_relever(articles: list[dict[str, Any]], noms: list[str]) -> list[str]:
    limite, voulus = time.time() - FRAIS_J * 86400, []
    with _verrou:
        d = _d()
        for a in articles:
            code = str((a.get("produit") or {}).get("code") or "")
            tag, _ = categorie(a["texte"])
            mots = " ".join(sorted(Q.cle(a["texte"])))
            # Ce qui n'est pas un aliment reconnu ne part pas sur internet : « cadeau de Mamie » reste ici.
            if not tag and mots and mots not in d["categories"] and rayon_de(a["texte"]) != "Divers":
                voulus.append(f"nom:{a['texte'][:60]}")
            for cle in filter(None, (tag, f"code:{code}" if code else "")):
                r = d["releves"].get(cle)
                if r is None or r["fait_le"] < limite or not set(noms) <= set(r.get("noms", [])):
                    voulus.append(cle)
    return list(dict.fromkeys(voulus))


def _travailler(voulus: list[str], noms: list[str]) -> None:
    import httpx

    def un(cle: str) -> None:
        try:
            if cle.startswith("nom:"):
                nom = re.sub(r"\d+\s*\w*", "", cle[4:]).strip()
                tags = _lire(client, TAXONOMIE, tagtype="categories", local_tags_list=nom, lc="fr").json().get("canonical_tags_list")
                tag = tags if isinstance(tags, str) and re.match(r"(?:en|fr):", tags) and "," not in tags else ""
                with _verrou:
                    _d()["categories"][" ".join(sorted(Q.cle(cle[4:])))] = tag
                if not tag:
                    return
                cle = tag
            r = _relever(client, cle, noms)
            if cle in _MOYENNES:
                try:
                    if m := _moyenne(client, cle):
                        r["par"]["moyenne"] = m
                except (httpx.HTTPError, _TropVite):
                    logger.info("moyenne de FranceAgriMer illisible pour %s", cle)
            with _verrou:
                _d()["produits"].update({p["code"]: p for p in r.pop("_produits")})
                _d()["releves"][cle] = {**r, "noms": noms}
        except _TropVite:
            return  # rien n'est noté : la prochaine lecture de la page redemandera
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            logger.info("prix non relevé pour %s : %s", cle, exc)
            with _verrou:
                # Réessayé dans une heure, pas à chaque lecture de la page.
                ancien = _d()["releves"].get(cle) or {"par": {}, "choix": [], "vedette": "", "vrac": False}
                _d()["releves"][cle] = {**ancien, "fait_le": time.time() - FRAIS_J * 86400 + 3600, "noms": noms}
    try:
        with httpx.Client(timeout=25, headers=AGENT, follow_redirects=True) as client, ThreadPoolExecutor(FILS) as fils:
            list(fils.map(un, voulus))
        with _verrou:
            _garder()
    except Exception:  # noqa: BLE001 - un relevé raté laisse la liste avec ses prix d'avant
        logger.warning("relevé des prix interrompu", exc_info=True)


def en_cours() -> bool:
    return _fil is not None and _fil.is_alive()


def rafraichir(articles: list[dict[str, Any]], noms: list[str]) -> bool:
    """Relève en fond ce qui manque ou date de plus d'une semaine. La page s'affiche avec ce qu'elle a."""
    global _fil
    with _verrou:
        if en_cours() or time.time() < _reprise or not (voulus := _a_relever(articles, noms)):
            return False
        _fil = threading.Thread(target=_travailler, args=(voulus[:40], noms), name="quotidien-prix", daemon=True)
        _fil.start()
        return True


# ── Choisir un produit, corriger un prix ─────────────────────────────

def produits(a: dict[str, Any]) -> list[dict[str, Any]]:
    """Les vrais produits relevés pour cet article, avec leur prix dans chaque enseigne."""
    tag, _ = categorie(a["texte"])
    with _verrou:
        d = _d()
        vus = [d["produits"][c] for c in d["releves"].get(tag, {}).get("choix", []) if c in d["produits"]]
        # « Coquillettes » est rangé avec toutes les pâtes : celles qui portent ce nom d'abord.
        vus.sort(key=lambda p: -len(Q.cle(a["texte"]) & Q.cle(p["nom"])))
        return [{**{k: p[k] for k in ("code", "nom", "marque", "taille", "prix")}, "photo": f"/quotidien/photos/{p['code']}" if p["image"] else ""} for p in vus]


def noter(texte: str, enseigne: str, prix: float, *, source: str, le: str = "", contenu: Optional[float] = None, au_kilo: Optional[float] = None) -> None:
    """Un prix payé ou corrigé. Les cinquante derniers mois d'achats tiennent en quelques milliers de lignes."""
    with _verrou:
        _d()["tickets"].append({"cle": sorted(Q.cle(texte)), "texte": texte[:80], "enseigne": enseigne, "prix": round(prix, 2), "source": source,
                                "le": le or date.today().isoformat(), "pose_le": time.time(), "contenu": contenu, "au_kilo": au_kilo, "vrac": bool(au_kilo)})
        _d()["tickets"] = _d()["tickets"][-4000:]
        _garder()


def corriger(a: dict[str, Any], prix: Any, enseigne: str) -> None:
    try:
        v = float(str(prix).replace("€", "").replace(",", ".").strip())
    except ValueError as exc:
        raise SaisieRefusee("prix illisible") from exc
    if not 0 < v < 1000:
        raise SaisieRefusee("un prix entre 0,01 et 999 € est attendu")
    # Le prix écrit vaut pour la quantité affichée : le ramener au kilo ou à la pièce le garde juste si elle change.
    _, piece = categorie(a["texte"])
    voulu = _poids_voulu(a, piece)
    q = Q.lire(a.get("quantite") or "")
    if voulu:
        noter(a["texte"], enseigne, v, source="corrigé", au_kilo=v / voulu * 1000, contenu=voulu)
    else:
        noter(a["texte"], enseigne, v / (q[0] if q and q[1] not in ("g", "ml") else 1), source="corrigé")


def photo(code: str) -> Path:
    """La vignette d'un produit, gardée sur ce PC après la première demande."""
    import httpx

    if not re.fullmatch(r"\d{6,14}", code):
        raise KeyError(code)
    f = _fichier().parent / "photos" / f"{code}.jpg"
    if f.is_file():
        return f
    with _verrou:
        url = _d()["produits"].get(code, {}).get("image", "")
    if not re.match(r"https://images\.openfoodfacts\.org/[\w./-]+\.jpg$", url):
        raise KeyError(code)
    try:
        r = httpx.get(url.replace(".400.jpg", ".200.jpg"), timeout=15, headers=AGENT)
        r.raise_for_status()
    except httpx.HTTPError as exc:
        raise KeyError(code) from exc
    if len(r.content) > 400_000 or not r.content.startswith(b"\xff\xd8"):
        raise KeyError(code)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(r.content)
    return f
