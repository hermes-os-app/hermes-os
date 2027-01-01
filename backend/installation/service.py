"""La file d'installation : un élément à la fois, reçu puis essayé, reprise après un arrêt.

L'état vit dans `config/installation.json`. Le `.exe` y pose le choix de l'utilisateur (`installer/paquet.py`) ; le backend le lit à
son démarrage, si bien que le cockpit s'ouvre tout de suite et que les gros téléchargements se font pendant qu'on s'en sert.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.core.ecriture_atomique import ecrire_texte
from backend.installation import registre
from backend.installation.commandes import AttenteRedemarrage, AttenteUtilisateur

logger = logging.getLogger("hermes_os.installation")

ESSAI_MAX_S = 45 * 60
JOURNAL_MAX = 80
_verrou = threading.RLock()
_fil: Optional[threading.Thread] = None
_arret = threading.Event()
#: En mémoire seulement : un avancement périmé après un redémarrage serait un mensonge.
_courant: dict[str, Any] = {}
_vitesse: list[tuple[float, int]] = []


def fichier() -> Path:
    from backend.core import etat

    return etat.chemin("config", "installation.json")


def lire() -> dict[str, Any]:
    try:
        d = json.loads(fichier().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


@contextmanager
def _modifier() -> Iterator[dict[str, Any]]:
    with _verrou:
        d = lire()
        yield d
        ecrire_texte(fichier(), json.dumps(d, ensure_ascii=False, indent=1))


def _noter(message: str) -> None:
    with _verrou:
        _courant.setdefault("journal", []).append(message)
        del _courant["journal"][:-JOURNAL_MAX]
    logger.info("installation : %s", message)


def _avancer(fait: int, total: int) -> None:
    maintenant = time.monotonic()
    with _verrou:
        _courant.update(fait=fait, total=total)
        _vitesse.append((maintenant, fait))
        while len(_vitesse) > 2 and maintenant - _vitesse[0][0] > 30:
            _vitesse.pop(0)
    if _arret.is_set():
        raise InterruptedError("arrêté à ta demande : le téléchargement reprendra où il en était")


def _debit() -> tuple[float, Optional[int]]:
    """Octets par seconde sur les trente dernières secondes, et secondes restantes."""
    if len(_vitesse) < 2 or _vitesse[-1][0] <= _vitesse[0][0]:
        return 0.0, None
    debit = max(0.0, (_vitesse[-1][1] - _vitesse[0][1]) / (_vitesse[-1][0] - _vitesse[0][0]))
    reste = max(0, int(_courant.get("total") or 0) - int(_courant.get("fait") or 0))
    return debit, int(reste / debit) if debit > 1000 else None


def demander(ids: list[str], *, lot: str = "", conditions: tuple[str, ...] = ()) -> dict[str, Any]:
    """Met des éléments en file. Une licence à condition exige que l'utilisateur l'ait confirmée pour cet élément."""
    connus = {e.id: e for e in registre.elements()}
    voulus = [i for i in (registre.LOTS[lot] if lot else ids)]
    for i in voulus:
        e = connus.get(i)
        if e is None:
            raise KeyError(f"élément inconnu : {i}")
        if e.condition and i not in conditions:
            raise ValueError(e.condition)
        if not lot and e.impossible:
            raise ValueError(f"{e.nom} : {e.impossible}")
    with _modifier() as d:
        for i in voulus:
            if connus[i].condition:  # ce qui a été lu, quand, et le pays déclaré ce jour-là
                d.setdefault("accords", {})[i] = {"texte": connus[i].condition, "pays": str((d.get("client") or {}).get("pays") or ""), "le": time.time()}
        file = d.setdefault("file", [])
        file += [i for i in voulus if i not in file and i != _courant.get("id") and not connus[i].impossible]
        if lot:
            d["lot"] = lot
    _arret.clear()
    _lancer()
    return vue()


def arreter() -> dict[str, Any]:
    with _modifier() as d:
        d["file"] = []
    _arret.set()
    return vue()


def _a_reprendre_apres_redemarrage(d: dict[str, Any], allume_le: Optional[float] = None) -> list[str]:
    """Ce qui n'attendait qu'un redémarrage du PC. Celui de Hermes OS ne compte pas : Windows redemanderait son accord à chaque fois."""
    if allume_le is None:
        import psutil

        allume_le = psutil.boot_time()
    return [i for i, r in (d.get("resultats") or {}).items() if r.get("apres_redemarrage") and r.get("ok") is None and float(r.get("le") or 0) < allume_le]


def demarrer() -> None:
    if reprises := _a_reprendre_apres_redemarrage(lire()):
        with _modifier() as d:
            d["file"] = list(dict.fromkeys([*(d.get("file") or []), *reprises]))
    d = lire()
    if d.get("file") or d.get("lot_demande"):
        _lancer()


def en_cours() -> str:
    return str(_courant.get("nom") or "") if _fil is not None and _fil.is_alive() else ""


def _lancer() -> None:
    global _fil
    with _verrou:
        if _fil is None or not _fil.is_alive():
            _fil = threading.Thread(target=_travailler, name="installation", daemon=True)
            _fil.start()


def _resultat(id_: str, ok: Optional[bool], message: str, *, apres_redemarrage: bool = False) -> None:
    """`ok` : vrai, l'essai a réussi ; faux, en échec ; `None`, la suite est un geste de l'utilisateur."""
    with _modifier() as d:
        d.setdefault("resultats", {})[id_] = {"ok": ok, "message": message[:600], "le": time.time(), **({"apres_redemarrage": True} if apres_redemarrage else {})}


def _travailler() -> None:
    while True:
        with _modifier() as d:
            demande = d.pop("lot_demande", "")
            if demande in registre.LOTS:  # posé par la fenêtre d'installation, licences affichées
                d["lot"] = demande
                d["file"] = list(dict.fromkeys([*(d.get("file") or []), *registre.LOTS[demande]]))
            file = d.get("file") or []
            if not file:
                _courant.clear()
                return
            id_ = file[0]
        try:
            element = next((e for e in registre.elements() if e.id == id_), None)
            if element is not None and not (element.impossible and not element.present()):
                from installer.eveil import eveille

                with eveille():  # un modèle de 28 Go dure plus longtemps que le délai de veille d'un portable
                    _un(element)
        except Exception:  # noqa: BLE001 — un élément cassé ne bloque pas les suivants
            logger.exception("installation de %s", id_)
        finally:
            # Retiré après coup seulement : coupé par un arrêt du PC, il est repris au démarrage.
            with _modifier() as d:
                if (d.get("file") or [None])[0] == id_:
                    d["file"].pop(0)


#: L'une dit, l'autre écrit ce qu'elle entend (`essais.voix`).
VOIX = frozenset({"ecoute", "parole"})


def _un(e: registre.Element) -> None:
    with _verrou:
        _courant.clear()
        _vitesse.clear()
        _courant.update(id=e.id, nom=e.nom, etape="installation", debut=time.time(), journal=[])
    try:
        if e.moteur:
            registre.assurer_le_moteur(_noter, avec_carte=e.id == "principal")
        # Ces deux-là repassent même présents : c'est là que les rôles sans modèle reçoivent le leur. Le modèle de base partage son fichier
        # avec « Résumé » : installé après lui, il se disait prêt et le chat réclamait encore Bonsai (Linux neuf, 2026-12-31).
        if e.installer and (e.id in ("principal", "base") or not e.present()):
            e.installer(_noter, _avancer)
        if not e.present():
            raise RuntimeError("installé, mais introuvable ensuite sur le disque")
        if e.essai is None:
            _resultat(e.id, True, "installé")
            return
        with _verrou:
            _courant.update(etape="essai", fait=0, total=0)
        _noter(f"Essai de {e.nom}")
        preuve = asyncio.run(asyncio.wait_for(e.essai(_noter), ESSAI_MAX_S))
        _resultat(e.id, True, preuve)
        if e.id in VOIX:  # le même aller-retour prouve les deux
            for autre in VOIX - {e.id}:
                _resultat(autre, True, preuve)
    except AttenteUtilisateur as exc:
        _resultat(e.id, None, str(exc), apres_redemarrage=isinstance(exc, AttenteRedemarrage))
    except InterruptedError as exc:
        _resultat(e.id, None, str(exc))
    except asyncio.TimeoutError:
        _resultat(e.id, False, "l'essai n'a pas répondu à temps")
    except Exception as exc:  # noqa: BLE001 — la raison va à l'écran, sur la ligne de l'élément
        logger.warning("installation de %s en échec", e.id, exc_info=True)
        _resultat(e.id, False, str(exc) or type(exc).__name__)


def retirer(id_: str) -> dict[str, Any]:
    e = next((x for x in registre.elements() if x.id == id_), None)
    if e is None or e.retirer is None:
        raise ValueError("cet élément ne se retire pas d'ici")
    if _courant.get("id") == id_:
        raise ValueError("il est en cours d'installation")
    e.retirer()
    with _modifier() as d:
        d.get("resultats", {}).pop(id_, None)
    return vue()


def vue() -> dict[str, Any]:
    """Ce que montre l'écran. `etat` : pret, a_essayer, absent, echec, attente, en_file, en_cours, impossible."""
    d = lire()
    file, resultats = d.get("file") or [], d.get("resultats") or {}
    vivant = _fil is not None and _fil.is_alive()
    lignes, elements = [], registre.elements()
    for e in elements:
        try:
            present = e.present()
        except Exception:  # noqa: BLE001 — une ligne illisible n'éteint pas la page
            logger.debug("présence de %s illisible", e.id, exc_info=True)
            present = False
        r = resultats.get(e.id) or {}
        if vivant and _courant.get("id") == e.id:
            etat = "en_cours"
        elif e.id in file:
            etat = "en_file"
        elif e.impossible and not present:
            etat = "impossible"
        elif r and r["ok"] is None:
            etat = "attente"
        elif r and r["ok"] is False:
            etat = "echec"
        elif not present:
            etat = "absent"
        else:
            etat = "pret" if r.get("ok") or e.essai is None else "a_essayer"
        lignes.append({
            "id": e.id, "nom": e.nom, "sert_a": e.sert_a, "groupe": e.groupe, "etat": etat,
            "detail": e.impossible if etat == "impossible" else str(r.get("message") or ""), "essaye_le": r.get("le"),
            "octets": e.octets, "licence": e.licence, "lien": e.lien, "memoire": e.memoire, "condition": e.condition,
            "page": list(e.page) if e.page[0] else None, "present": present, "installable": e.installer is not None, "essayable": e.essai is not None,
            "retirable": e.retirer is not None and present})
    par_id = {l["id"]: l for l in lignes}
    with _verrou:
        courant = {k: _courant.get(k) for k in ("id", "nom", "etape", "debut", "fait", "total", "journal")} if vivant and _courant.get("id") else None
        if courant:
            courant["debit"], courant["reste_s"] = _debit()
    from backend.maj.exe import fiche_installee

    return {
        "paquet": fiche_installee() is not None, "accueil": bool(d.get("accueil")) or fiche_installee() is not None, "identite": identite(),
        "elements": lignes, "file": file, "courant": courant, "lot": d.get("lot") or "", "accueil_vu": bool(d.get("accueil_vu")),
        "pret": all(par_id.get(i, {}).get("etat") == "pret" for i in registre.PREUVES),
        "lots": {nom: {"octets": sum(par_id[i]["octets"] for i in ids if i in par_id and par_id[i]["etat"] in ("absent", "attente", "echec")), "elements": list(ids)}
                 for nom, ids in registre.LOTS.items()},
        "proposition": _proposition(elements, d),
    }


def _proposition(elements: list[registre.Element], d: dict[str, Any]) -> Optional[dict[str, Any]]:
    from backend.installation import proposition

    try:
        return proposition.proposer(elements, d.get("client") or {})
    except Exception:  # noqa: BLE001 — sans conseil, la page reste utilisable
        logger.warning("proposition de modèles illisible", exc_info=True)
        return None


def retenir_le_client(pays: str, usage: str) -> dict[str, Any]:
    from backend.installation import proposition
    from backend.installation.pays import valide

    if pays and not valide(pays):
        raise ValueError("pays : deux lettres, comme FR")
    if usage not in proposition.USAGES:
        raise ValueError("usage : personnel ou professionnel")
    with _modifier() as d:
        d["client"] = {"pays": pays, "usage": usage}
    return vue()


def identite() -> dict[str, str]:
    from backend.jarvis.carnet import carnet

    o = carnet().options()
    return {"prenom": o["prenom"], "ville": o["ville_meteo"]}


def se_presenter(prenom: str, ville: str) -> dict[str, Any]:
    """Le prénom des consignes et la ville de la météo : ils ne se réglaient que depuis le téléphone (2026-12-31)."""
    from backend.jarvis.carnet import carnet

    carnet().regler({"prenom": prenom.strip(), "ville_meteo": ville.strip()})
    return vue()


def accueil_vu() -> dict[str, Any]:
    with _modifier() as d:
        d["accueil_vu"] = True
    return {"accueil_vu": True}
