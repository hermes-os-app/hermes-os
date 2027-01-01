"""Lire un ticket de caisse : les prix réellement payés, et ce qui était sur la liste. La lecture se fait sur ce PC, rien ne part.

Le ticket est relu avant d'être retenu : la lecture d'image se trompe, et un prix faux resterait des mois."""
from __future__ import annotations

import base64
import binascii
import html
import re
from datetime import date
from pathlib import Path
from typing import Any

from backend.jarvis.carnet import carnet
from backend.quotidien import prix, quantites as Q
from backend.quotidien.saisie import SaisieRefusee

_PRIX = re.compile(r"(-?\d{1,3}\s?[.,]\s?\d{2})\s*(?:€|EUR)?\s*[A-D]?\s*$")
_PAS_UN_ARTICLE = re.compile(r"\b(?:total|sous[- ]total|a payer|payer|carte|cb|especes|rendu|tva|ttc|ht|remise|reduction|avantage|cagnotte|fidelite|solde|"
                             r"monnaie|ticket|articles?|montant|dont|bon d|merci|caisse|visa|mastercard|economie|taux)\b")
_DATE = re.compile(r"\b(\d{2})[/.-](\d{2})[/.-](\d{4}|\d{2})\b")
_AU_KILO = re.compile(r"(\d+[.,]\d{1,3})\s*kg\s*(?:x|à|a|\*)\s*(\d+[.,]\d{2})", re.I)
_LOT = re.compile(r"^\s*(\d{1,2})\s*[xX*]\s*(\d+[.,]\d{2})\b")
#: Ce qu'une caisse écrit, et ce que ça veut dire.
_ABREGES = {"pdt": "pommes de terre", "crt": "carottes", "tom": "tomates", "yrt": "yaourts", "yt": "yaourts", "frge": "fromage", "from": "fromage", "blc": "blanc", "plt": "poulet",
            "choc": "chocolat", "lt": "lait", "1/2": "demi", "ecr": "écrémé", "dx": "doux", "bf": "boeuf", "hach": "haché", "saum": "saumon", "jbn": "jambon", "oign": "oignons"}


def _nombre(t: str) -> float:
    return float(re.sub(r"\s", "", t).replace(",", "."))


def _nom(libelle: str) -> str:
    mots = [_ABREGES.get(Q.plat(m).strip("."), m) for m in re.sub(r"[^\w\s/',.%-]", " ", libelle).split()]
    t = re.sub(r"\s{2,}", " ", " ".join(mots)).strip(" .,-*")
    return t[:1].upper() + t[1:].lower()


def _a_plat(texte: str) -> str:
    """Le lecteur d'images rend un ticket en tableau HTML : une rangée redevient une ligne (vu sur le vrai modèle le 2026-12-30)."""
    debut = texte.find("<table")
    if debut < 0:
        return texte
    # Les retours à la ligne ne comptent plus à partir du premier tableau : seule la fin d'une rangée sépare.
    t = re.sub(r"\s*\n\s*", " ", texte[debut:])
    t = re.sub(r"</tr\s*>|</?table[^>]*>|<br\s*/?>", "\n", t, flags=re.I)
    return html.unescape(texte[:debut] + re.sub(r"<[^>]+>", " ", t))


def comprendre(texte: str) -> dict[str, Any]:
    """L'enseigne, la date et les lignes d'un ticket. Une ligne sans prix ou qui parle du total n'est pas un article."""
    texte = _a_plat(texte)
    lignes = [x.strip(" |\t") for x in texte.replace("|", " ").splitlines() if x.strip(" |\t-")]
    tete = Q.plat(" ".join(lignes[:15]) + " " + " ".join(lignes[-6:]))
    enseigne = next((e for e, m in prix.ENSEIGNES.items() if re.search(m, tete)), "")
    le = ""
    for m in _DATE.finditer(texte):
        try:
            d = date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), int(m[2]), int(m[1]))
        except ValueError:
            continue
        if date(2020, 1, 1) <= d <= date.today():
            le = d.isoformat()
            break
    vus: list[dict[str, Any]] = []
    for ligne in lignes:
        kilo, lot = _AU_KILO.search(ligne), _LOT.match(ligne)
        if vus and kilo and not re.search(r"[a-zà-ÿ]{4}", ligne[: kilo.start()], re.I):
            vus[-1]["au_kilo"] = _nombre(kilo[2])  # la ligne sous l'article dit son poids
            continue
        if vus and lot:
            vus[-1]["prix"], vus[-1]["nombre"] = _nombre(lot[2]), int(lot[1])
            continue
        m = _PRIX.search(ligne)
        if not m or _PAS_UN_ARTICLE.search(Q.plat(ligne)):
            continue
        libelle, p = ligne[: m.start()].strip(" .*€"), _nombre(m[1])
        if not 0 < p < 500 or len(re.findall(r"[^\W\d_]", libelle)) < 3:
            continue
        vus.append({"libelle": libelle[:80], "nom": _nom(libelle), "prix": p, "nombre": 1, **({"au_kilo": _nombre(kilo[2])} if kilo else {})})
    return {"enseigne": enseigne, "le": le, "lignes": vus[:120]}


def _article_de(nom: str, articles: list[dict[str, Any]]) -> str:
    """L'article de la liste que cette ligne achète : un mot entier en commun, ou son début quand la caisse l'a coupé."""
    mots = Q.cle(nom)

    def note(a: dict[str, Any]) -> float:
        siens = Q.cle(a["texte"])
        vus = sum(1 for s in siens if any(s == m or (len(m) >= 4 and s.startswith(m)) for m in mots))
        return vus / len(siens) if siens else 0
    meilleur = max(articles, key=note, default=None)
    return meilleur["id"] if meilleur and note(meilleur) >= 0.5 else ""


async def lire(nom: str, donnees_b64: str) -> dict[str, Any]:
    from backend.quotidien import papiers

    suffixe = Path(nom).suffix.lower()
    if suffixe not in papiers.ACCEPTES:
        raise SaisieRefusee("un PDF ou une photo (PNG, JPEG, WebP) est attendu")
    if len(donnees_b64) > papiers.OCTETS_MAX * 4 // 3 + 4:
        raise SaisieRefusee("ce fichier dépasse 25 Mo")
    try:
        contenu = base64.b64decode(donnees_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SaisieRefusee("fichier illisible") from exc
    try:
        lu = comprendre(await papiers._texte_de(suffixe, contenu))
    except Exception as exc:  # noqa: BLE001 - modèle absent, carte occupée, PDF abîmé : dit avec sa raison
        raise SaisieRefusee(f"lecture impossible ({type(exc).__name__}) : réessaie quand la carte est libre") from exc
    if not lu["lignes"]:
        raise SaisieRefusee("aucun prix lisible sur ce ticket : reprends la photo à plat, bien éclairée")
    c = carnet()
    lu["enseigne"] = lu["enseigne"] or prix.enseignes(c.d.get("foyer", {}).get("magasin", ""))[0]
    for x in lu["lignes"]:
        x["article"] = _article_de(x["nom"], c.articles())
    return lu


def retenir(enseigne: str, le: str, lignes: list[dict[str, Any]]) -> dict[str, int]:
    """Les lignes relues deviennent des prix, et cochent ce qu'elles achètent."""
    enseigne = enseigne.strip()[:40]
    if not enseigne:
        raise SaisieRefusee("de quel magasin vient ce ticket ?")
    c, gardes, coches = carnet(), 0, 0
    with c._verrou:
        par = {a["id"]: a for a in c.articles()}
        for x in lignes[:120]:
            p, nom = x.get("prix"), str(x.get("nom") or "").strip()
            if isinstance(p, bool) or not isinstance(p, (int, float)) or not 0 < p < 500 or not nom:
                continue
            a = par.get(str(x.get("article") or ""))
            contenu = Q.dans_le_nom(nom)
            kilo = x.get("au_kilo") if isinstance(x.get("au_kilo"), (int, float)) else None
            for texte in dict.fromkeys(filter(None, (a and a["texte"], nom))):
                prix.noter(texte, enseigne, float(p), source="ticket", le=le, contenu=contenu[0] if contenu else None, au_kilo=kilo)
            gardes += 1
            if a and not a.get("fait"):
                a["fait"] = True
                coches += 1
        if coches:
            c._ecrire()
    if not gardes:
        raise SaisieRefusee("aucune ligne à retenir")
    return {"prix": gardes, "coches": coches}


