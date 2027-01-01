"""Les sujets gardés, leur état, et le passage de nuit."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend.candidats import catalogue, emploi, essai, fiche
from backend.core import etat
from backend.core.config import get_settings

logger = logging.getLogger("hermes_os.candidats")

#: De minuit et demi à 4 h : le briefing de 5 h a besoin de la carte, et un téléchargement ne doit pas le faire attendre.
NUIT = (0.5, 4.0)
CANDIDATS_EVENTS = {"fini": "candidats.essai.fini"}
_verrou = threading.Lock()
_un_a_la_fois = threading.Lock()


class SuiviRefuse(ValueError):
    """Dit à l'opérateur tel quel."""


def _fichier() -> Path:
    return etat.chemin("candidats", "suivi.json")


def dossier_des_modeles() -> Path:
    return etat.chemin("candidats", "modeles")


def lister() -> list[dict[str, Any]]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _ecrire(l: list[dict[str, Any]]) -> None:
    f = _fichier()
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_suffix(".tmp")
    t.write_text(json.dumps(l, ensure_ascii=False, indent=1), encoding="utf-8")
    t.replace(f)


def _changer(id_: str, **v: Any) -> dict[str, Any]:
    with _verrou:
        l = lister()
        c = next((x for x in l if x["id"] == id_), None)
        if c is None:
            raise KeyError(id_)
        c.update(v)
        _ecrire(l)
        return c


def garder(sujet: str, extrait: str = "") -> dict[str, Any]:
    sujet = " ".join(sujet.split())[:160]
    if not sujet:
        raise SuiviRefuse("donne le nom du modèle ou l'adresse de sa page")
    with _verrou:
        l = lister()
        if any(x["sujet"].lower() == sujet.lower() for x in l):
            raise SuiviRefuse("ce sujet est déjà gardé")
        c = {"id": uuid.uuid4().hex[:10], "sujet": sujet, "extrait": extrait[:600], "le": time.time(), "etat": "garde"}
        _ecrire([c, *l])
    return c


def _vram() -> Optional[int]:
    from backend.runtime.resources import materiel

    return int(materiel.detecter().place_gio() * materiel.GIO) or None


def _ram() -> Optional[int]:
    from backend.runtime.resources import materiel

    return materiel.detecter().ram_totale


def parcourir(texte: str, tri: str, genre: str, nombre: int) -> dict[str, Any]:
    """Le catalogue, chaque modèle déjà gardé portant son sujet."""
    gardes = {(c.get("fiche") or {}).get("depot"): c["id"] for c in lister() if c.get("fiche")}
    trouves = catalogue.parcourir(texte, tri, genre, nombre, vram=_vram(), ram=_ram(), binaire=get_settings().llamacpp_binary)
    return {"modeles": [{**m, "garde": gardes.get(m["depot"])} for m in trouves], "carte_gio": round((_vram() or 0) / fiche.GIO, 1)}


def ouvrir(adresse: str = "", chemin: str = "") -> dict[str, Any]:
    """D'une ligne du catalogue, d'un lien collé ou d'un fichier du disque à un sujet gardé avec sa fiche, en un geste."""
    binaire = get_settings().llamacpp_binary
    if chemin:
        f = next((x for x in catalogue.sur_le_disque() if x["chemin"] == chemin), None)
        if f is None:
            raise SuiviRefuse("ce fichier n'est plus là")
        sujet, d = f["nom"], fiche.fiche_du_disque(f, _vram(), _ram(), binaire)
    else:
        ou = fiche.depuis_une_adresse(adresse)
        if ou is None:
            raise SuiviRefuse("colle l'adresse d'une page Hugging Face ou GitHub, ou un lien direct vers un fichier .gguf")
        sujet = ou[1] if ou[0] != "lien" else ou[1].split("?")[0].rsplit("/", 1)[-1]
        d = fiche.fiche(ou[1], _vram(), binaire=binaire, ram_octets=_ram()) if ou[0] == "hub" else fiche.fiche_d_ailleurs(*ou, _vram(), _ram())
    deja = next((x for x in lister() if x["sujet"].lower() == sujet.lower()), None)
    c = deja or garder(sujet)
    if deja and deja["etat"] in ("telechargement", "essai", "nuit"):
        return deja
    return _changer(c["id"], depots=[], fiche=d)


def employer(id_: str) -> dict[str, Any]:
    c = next((x for x in lister() if x["id"] == id_), None)
    if c is None:
        raise KeyError(id_)
    if c.get("employe") in emploi.fiches():
        return c
    try:
        return _changer(id_, employe=emploi.employer(c))
    except emploi.EmploiRefuse as exc:
        raise SuiviRefuse(str(exc)) from exc


def cesser(id_: str) -> dict[str, Any]:
    c = next((x for x in lister() if x["id"] == id_), None)
    if c is None:
        raise KeyError(id_)
    try:
        emploi.cesser(c.get("employe") or "")
    except emploi.EmploiRefuse as exc:
        raise SuiviRefuse(str(exc)) from exc
    return _changer(id_, employe=None)


def etablir(id_: str, depot: str = "") -> dict[str, Any]:
    """La fiche. Sans dépôt choisi, celle du plus téléchargé ; les autres restent proposés."""
    c = next((x for x in lister() if x["id"] == id_), None)
    if c is None:
        raise KeyError(id_)
    if not depot and (c.get("fiche") or {}).get("source") not in (None, "hub"):
        return c  # un lien ou un fichier du disque : rien à chercher de plus
    trouves = c.get("depots") or fiche.chercher(c["sujet"])
    if not trouves and not depot:
        raise SuiviRefuse("aucun fichier GGUF à ce nom sur Hugging Face pour l'instant")
    return _changer(id_, depots=trouves, fiche=fiche.fiche(depot or trouves[0]["depot"], _vram(), binaire=get_settings().llamacpp_binary, ram_octets=_ram()))


def programmer(id_: str, fichier: str, images: bool = False) -> dict[str, Any]:
    c = next((x for x in lister() if x["id"] == id_), None)
    if c is None:
        raise KeyError(id_)
    f = next((x for x in (c.get("fiche") or {}).get("fichiers", []) if x["nom"] == fichier), None)
    if f is None:
        raise SuiviRefuse("choisis d'abord un fichier de la fiche")
    if c["fiche"].get("connue") is False:
        raise SuiviRefuse("ton llama.cpp ne connaît pas encore cette architecture : mets-le à jour, puis refais la fiche")
    if f["tient"] is False and f.get("place") != "partage":
        raise SuiviRefuse("ce fichier ne tient ni sur ta carte ni dans la mémoire du PC")
    if c.get("employe") in emploi.fiches():
        raise SuiviRefuse("ce modèle est employé : cesse de l'employer avant d'en essayer une autre version")
    return _changer(id_, etat="nuit", choisi=f, images=c["fiche"].get("images") if images else None, erreur=None)


def annuler(id_: str) -> dict[str, Any]:
    c = next((x for x in lister() if x["id"] == id_), None)
    if c is None:
        raise KeyError(id_)
    if c["etat"] != "nuit":
        raise SuiviRefuse("cet essai a déjà commencé ou n'est pas prévu")
    return _changer(id_, etat="garde")


def retirer(id_: str) -> None:
    """Le sujet et ses fichiers téléchargés, que rien d'autre n'utilise : un modèle retenu vit dans le dossier des modèles."""
    with _verrou:
        l = lister()
        c = next((x for x in l if x["id"] == id_), None)
        if c is None:
            raise KeyError(id_)
        if c["etat"] in ("telechargement", "essai"):
            raise SuiviRefuse("un essai est en cours : attends sa fin")
        if c.get("employe") in emploi.fiches():
            raise SuiviRefuse("ce modèle est employé : cesse de l'employer d'abord")
        _ecrire([x for x in l if x["id"] != id_])
    shutil.rmtree(dossier_des_modeles() / id_, ignore_errors=True)


def lancer(id_: str, fichier: str, images: bool = False) -> None:
    """Tout de suite. L'essai est marqué commencé avant de répondre : le 2026-12-31, l'écran lisait « prévu cette nuit » pendant
    que le modèle tournait, et ne revenait plus voir. Un deuxième essai est refusé ici, pas dans un fil que personne ne lit."""
    if not _un_a_la_fois.acquire(blocking=False):
        raise SuiviRefuse("un autre essai est en cours : attends sa fin, ou prévois celui-ci pour cette nuit")
    try:
        programmer(id_, fichier, images)
        _changer(id_, etat="telechargement", recu=0)
        threading.Thread(target=_derouler, args=(id_, False), daemon=True, name="essai-candidat").start()
    except BaseException:
        _un_a_la_fois.release()
        raise


def essayer(id_: str, nuit: bool = False) -> dict[str, Any]:
    """Télécharger puis mesurer. Bloquant : depuis un fil de fond."""
    if not _un_a_la_fois.acquire(blocking=False):
        raise SuiviRefuse("un autre essai est en cours")
    return _derouler(id_, nuit)


def _derouler(id_: str, nuit: bool) -> dict[str, Any]:
    """`_un_a_la_fois` est déjà pris par l'appelant ; il est rendu ici."""
    try:
        c = _changer(id_, etat="telechargement", recu=0, erreur=None)
        f, d = c["choisi"], dossier_des_modeles() / id_
        recu, ecrit = 0, time.monotonic()

        def progres(n: int) -> None:
            nonlocal recu, ecrit
            recu += n
            if time.monotonic() - ecrit > 3:
                ecrit = time.monotonic()
                _changer(id_, recu=recu)

        try:
            d.mkdir(parents=True, exist_ok=True)
            modele = Path(f["chemin"]) if f.get("chemin") else essai.telecharger(c["fiche"]["depot"], f["morceaux"], f["octets"], d, progres, f.get("adresses"))
            tour = c.get("images")
            vue = essai.telecharger(c["fiche"]["depot"], [tour["nom"]], tour["octets"], d) if tour else None
            _changer(id_, etat="essai", modele=str(modele))
            m = essai.mesurer(modele, d / "journal.txt", images=vue)
            c = _changer(id_, etat="fini", mesure=m, verdict=essai.verdict(m), fini_le=time.time())
        except Exception as exc:  # noqa: BLE001 - l'échec d'un essai est son résultat
            logger.warning("essai de %s", id_, exc_info=True)
            c = _changer(id_, etat="echec", erreur=str(exc)[:300] or type(exc).__name__, fini_le=time.time())
        from backend.core.event_hub import get_event_hub

        get_event_hub().publish(CANDIDATS_EVENTS["fini"], {"sujet": c["sujet"], "nuit": nuit,
                                                          "verdict": c.get("verdict") if c["etat"] == "fini" else c["erreur"]})
        return c
    finally:
        _un_a_la_fois.release()


def rattraper() -> None:
    """Un redémarrage au milieu d'un essai le laissait « en cours » pour toujours : il repart la nuit suivante."""
    for c in lister():
        if c["etat"] in ("telechargement", "essai"):
            _changer(c["id"], etat="nuit")


def carte_libre() -> bool:
    """Ni rendu, ni conversation, ni travail d'une session Claude : un essai passe après tout le reste."""
    from backend.runtime.execution_lease import get_execution_scheduler

    if Path("/tmp/hermes-carte.json").exists():
        return False
    return not get_execution_scheduler().etat()["actifs"]


async def boucle_de_nuit() -> None:
    await asyncio.to_thread(rattraper)
    while True:
        await asyncio.sleep(600)
        t = datetime.now()
        if not NUIT[0] <= t.hour + t.minute / 60 < NUIT[1]:
            continue
        try:
            prevu = next((c for c in reversed(await asyncio.to_thread(lister)) if c["etat"] == "nuit"), None)
            if prevu and carte_libre():
                await asyncio.to_thread(essayer, prevu["id"], True)
        except Exception:  # noqa: BLE001
            logger.exception("essai de nuit")
