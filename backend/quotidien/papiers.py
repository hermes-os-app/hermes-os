"""Une facture, un avis d'échéance : le montant, la date limite, et un rappel proposé.

Le texte vient du document lui-même, ou de l'OCR local pour une photo ou un scan. Le montant et la date se lisent par des règles, pas par
un modèle : un chiffre inventé coûterait une pénalité. Ce qui n'est pas trouvé reste vide, et tout se corrige avant d'être gardé.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from backend.core import etat
from backend.core.ecriture_atomique import ecrire_texte
from backend.quotidien.semaine import SaisieRefusee

OCTETS_MAX = 25_000_000
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
ACCEPTES = IMAGES | {".pdf"}
_verrou = threading.RLock()

_MOIS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre", "novembre", "decembre")
_DATE = re.compile(rf"\b(\d{{1,2}})(?:er)?\s*[/.\-]\s*(\d{{1,2}})\s*[/.\-]\s*(\d{{4}}|\d{{2}})\b|\b(\d{{1,2}})(?:er)?\s+({'|'.join(_MOIS)})\s+(\d{{4}})\b")
_SOMME = r"(\d{1,3}(?:[ .\u00a0\u202f]\d{3})+(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)"
_MONTANT = re.compile(rf"(?:€|eur\b)\s*{_SOMME}|{_SOMME}\s*(?:€|eur(?:os?)?\b)")
#: Du plus sûr au moins sûr : ce qu'il reste à payer passe avant un total, qui peut être déjà réglé.
_A_PAYER = (r"net a payer|reste a payer|montant a payer|solde a payer|a regler|montant du|total a payer|a payer|montant preleve", r"total ttc|montant ttc|total general", r"\btotal\b|\bmontant\b")
_ECHEANCE = r"date limite|a payer avant|a regler avant|avant le|echeance|au plus tard|date de prelevement|preleve le|payable le|jusqu au"
_DEJA = re.compile(r"\b(?:facture acquittee|deja regle|deja paye|solde\s*:?\s*0[.,]00|paye le)\b")


def _dossier() -> Path:
    d = etat.chemin("papiers", "liste.json").parent
    d.mkdir(parents=True, exist_ok=True)
    return d


def _lire() -> list[dict[str, Any]]:
    try:
        return json.loads((_dossier() / "liste.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _ecrire(lignes: list[dict[str, Any]]) -> None:
    ecrire_texte(_dossier() / "liste.json", json.dumps(lignes, ensure_ascii=False, indent=1))


def _plat(texte: str) -> str:
    import unicodedata

    sans = "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")
    return re.sub(r"[’']", " ", sans)


def _nombre(brut: str) -> float:
    propre = re.sub(r"[ \u00a0\u202f]", "", brut)
    if re.search(r"[.,]\d{2}$", propre):
        propre = re.sub(r"[.,]", "", propre[:-3]) + "." + propre[-2:]
    else:
        propre = re.sub(r"[.,]", "", propre)
    return float(propre)


def _date(m: re.Match[str]) -> Optional[datetime]:
    try:
        if m[1]:
            annee = int(m[3])
            return datetime(annee + 2000 if annee < 100 else annee, int(m[2]), int(m[1]))
        return datetime(int(m[6]), _MOIS.index(m[5]) + 1, int(m[4]))
    except ValueError:
        return None


def _pres_de(motif: str, lignes: list[str], cherche: re.Pattern[str]) -> Optional[re.Match[str]]:
    """Sur la ligne qui porte le mot, après lui ; sinon sur les deux suivantes : un tableau met souvent la valeur dessous."""
    for n, ligne in enumerate(lignes):
        if mot := re.search(motif, ligne):
            trouve = cherche.search(ligne, mot.end()) or next((t for l in lignes[n + 1:n + 3] if (t := cherche.search(l))), None)
            if trouve:
                return trouve
    return None


def comprendre(texte: str) -> dict[str, Any]:
    lignes = [l for l in (_plat(x).strip() for x in texte.splitlines()) if l]
    montant = next((t for motif in _A_PAYER if (t := _pres_de(motif, lignes, _MONTANT))), None)
    limite = _pres_de(_ECHEANCE, lignes, _DATE)
    jour = _date(limite) if limite else None
    nom = next((l.strip(" \t#*_|>-")[:60] for l in texte.splitlines() if len(re.sub(r"[^A-Za-zÀ-ÿ]", "", l)) >= 3 and not re.search(r"facture|page|date", l, re.I)), "")
    return {"nom": nom, "montant": _nombre(montant[1] or montant[2]) if montant else None, "echeance": jour.strftime("%Y-%m-%d") if jour else "",
            "regle": bool(_DEJA.search(" ".join(lignes)))}


async def _texte_de(suffixe: str, contenu: bytes) -> str:
    async def ocr(images: list[bytes]) -> str:
        from backend.core.agent_registry import get_agent_registry

        _, flux = await get_agent_registry().get("hermes_ocr").extract([base64.b64encode(i).decode() for i in images])
        return "".join([m async for m in flux])

    if suffixe in IMAGES:
        return await ocr([contenu])
    from backend.documents.extractor import extract_text

    texte = (await asyncio.to_thread(extract_text, Path("papier.pdf"), data=contenu)).text
    if len(texte.strip()) >= 40:
        return texte
    import subprocess
    import tempfile

    # Un scan : pas de texte dans le PDF. Ses deux premières pages passent à l'OCR.
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "p.pdf").write_bytes(contenu)
        if os.name == "nt":  # poppler n'existe pas ici : le lecteur PDF de Windows dessine les pages (2026-12-28)
            from backend.core import bureau_windows

            pages = await asyncio.to_thread(bureau_windows.pages_en_images, Path(d) / "p.pdf", Path(d), 2, 1540)
            return await ocr([p.read_bytes() for p in pages])
        await asyncio.to_thread(subprocess.run, ["pdftoppm", "-r", "130", "-l", "2", "-png", f"{d}/p.pdf", f"{d}/p"], check=True, capture_output=True, timeout=60)
        return await ocr([p.read_bytes() for p in sorted(Path(d).glob("p*.png"))])


async def deposer(nom: str, donnees_b64: str) -> dict[str, Any]:
    suffixe = Path(nom).suffix.lower()
    if suffixe not in ACCEPTES:
        raise SaisieRefusee("un PDF ou une photo (PNG, JPEG, WebP)")
    if len(donnees_b64) > OCTETS_MAX * 4 // 3 + 4:
        raise SaisieRefusee("ce fichier dépasse 25 Mo")
    try:
        contenu = base64.b64decode(donnees_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SaisieRefusee("fichier illisible") from exc
    lu, erreur = "", ""
    try:
        lu = await _texte_de(suffixe, contenu)
    except Exception as exc:  # noqa: BLE001 — carte occupée, scan illisible : le papier est gardé, à remplir à la main
        erreur = f"lecture impossible ({type(exc).__name__}) : remplis les champs à la main"
    return ranger(nom, contenu, lu, erreur)


def connu(contenu: bytes) -> bool:
    """Le même fichier, déjà rangé : une facture relevée deux fois dans la boîte ne fait pas deux papiers."""
    empreinte = hashlib.sha256(contenu).hexdigest()
    for p in _lire():
        try:
            if (p.get("empreinte") or hashlib.sha256((_dossier() / p["fichier"]).read_bytes()).hexdigest()) == empreinte:
                return True
        except OSError:
            continue
    return False


def ranger(nom: str, contenu: bytes, lu: str, erreur: str = "") -> dict[str, Any]:
    """Un papier déjà lu, gardé avec sa copie."""
    suffixe = Path(nom).suffix.lower()
    trouve = comprendre(lu)
    ident = uuid.uuid4().hex[:12]
    papier = {"id": ident, "fichier": f"{ident}{suffixe}", "origine": Path(nom).name[:120], "le": time.time(), "erreur": erreur, "rappel": "", "texte": lu[:20_000],
              "empreinte": hashlib.sha256(contenu).hexdigest(),
              **trouve, "nom": trouve["nom"] or Path(nom).stem[:60]}
    with _verrou:
        (_dossier() / papier["fichier"]).write_bytes(contenu)
        _ecrire([*_lire(), papier])
    return _public(papier)


def _public(p: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in p.items() if k not in ("texte", "fichier", "empreinte")}


def lister(cherche: str = "") -> list[dict[str, Any]]:
    mots = _plat(cherche).split()
    trouves = [p for p in _lire() if all(m in _plat(f"{p['nom']} {p['origine']} {p['texte']}") for m in mots)]
    return [_public(p) for p in sorted(trouves, key=lambda p: (p["regle"], p["echeance"] or "9", -p["le"]))]


def trouver(phrase: str, combien: int = 3) -> list[dict[str, Any]]:
    """Les papiers qui partagent le plus de mots avec une phrase dite, texte compris : `lister` exige tous les mots, et personne ne parle ainsi."""
    vides = {"mon", "mes", "les", "des", "une", "est", "que", "qui", "quand", "pour", "dans", "sur", "combien", "quel", "quelle", "date", "expire", "papier"}
    mots = {m.rstrip("s") for m in re.findall(r"[a-z0-9]+", _plat(phrase)) if len(m) > 2 and m not in vides}

    def note(p: dict[str, Any]) -> int:
        nom, reste = f" {_plat(p['nom'] + ' ' + p['origine'])}", f" {_plat(p['texte'])}"
        return sum(3 * (f" {m}" in nom) + (f" {m}" in reste) for m in mots)

    return [p for n, p in sorted(((note(p), p) for p in _lire()), key=lambda x: -x[0]) if n][:combien]


def fichier(ident: str) -> Path:
    p = next((x for x in _lire() if x["id"] == ident), None)
    if p is None:
        raise KeyError(ident)
    return _dossier() / p["fichier"]


def corriger(ident: str, valeurs: dict[str, Any]) -> dict[str, Any]:
    propres: dict[str, Any] = {}
    if "nom" in valeurs:
        propres["nom"] = str(valeurs["nom"]).strip()[:60]
    if "montant" in valeurs:
        try:
            propres["montant"] = None if valeurs["montant"] in (None, "") else round(float(valeurs["montant"]), 2)
        except (TypeError, ValueError) as exc:
            raise SaisieRefusee("montant illisible") from exc
    if "echeance" in valeurs:
        jour = str(valeurs["echeance"] or "")
        if jour:
            try:
                datetime.strptime(jour, "%Y-%m-%d")
            except ValueError as exc:
                raise SaisieRefusee("date illisible") from exc
        propres["echeance"] = jour
    if "regle" in valeurs:
        propres["regle"] = bool(valeurs["regle"])
    with _verrou:
        lignes = _lire()
        p = next((x for x in lignes if x["id"] == ident), None)
        if p is None:
            raise KeyError(ident)
        p.update(propres)
        if p["rappel"] and (propres.keys() & {"echeance", "montant", "nom"} or p["regle"]):
            _retirer_le_rappel(p)
        _ecrire(lignes)
    return _public(p)


def _retirer_le_rappel(p: dict[str, Any]) -> None:
    from backend.jarvis.carnet import carnet

    carnet().retirer(p["rappel"])
    p["rappel"] = ""


def rappeler(ident: str, jours_avant: int = 2) -> dict[str, Any]:
    """Un rappel à 9 h, quelques jours avant la date limite ; le lendemain matin si elle est déjà proche."""
    from backend.jarvis.carnet import carnet

    with _verrou:
        lignes = _lire()
        p = next((x for x in lignes if x["id"] == ident), None)
        if p is None:
            raise KeyError(ident)
        if not p["echeance"]:
            raise SaisieRefusee("indique d'abord la date limite")
        limite, maintenant = datetime.strptime(p["echeance"], "%Y-%m-%d").replace(hour=9), datetime.now()
        if limite.date() < maintenant.date():
            raise SaisieRefusee("cette date est déjà passée")
        moment = limite - timedelta(days=max(0, min(30, jours_avant)))
        if moment <= maintenant:
            moment = min(limite, (maintenant + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0))
        if moment <= maintenant:
            moment = maintenant + timedelta(minutes=30)
        somme = f" ({p['montant']:.2f} €)".replace(".", ",") if p["montant"] else ""
        if p["rappel"]:
            _retirer_le_rappel(p)
        p["rappel"] = carnet().ajouter_rappel(f"Payer {p['nom']}{somme}, avant le {limite:%d/%m}", moment.timestamp())["id"]
        _ecrire(lignes)
    return _public(p)


def retirer(ident: str) -> None:
    with _verrou:
        lignes = _lire()
        p = next((x for x in lignes if x["id"] == ident), None)
        if p is None:
            raise KeyError(ident)
        if p["rappel"]:
            _retirer_le_rappel(p)
        _ecrire([x for x in lignes if x["id"] != ident])
        (_dossier() / p["fichier"]).unlink(missing_ok=True)
