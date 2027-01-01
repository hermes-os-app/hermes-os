"""Les mots de passe d'agenda, de boîte mail et de maison, chiffrés sur le disque (2026-12-31).

Le fichier des connexions était en clair, lisible de son seul propriétaire : une sauvegarde, une copie du dossier ou un disque
sorti de la machine les donnait. Il est maintenant chiffré, et la clé vit ailleurs : le trousseau de la session sous Linux
(`secret-tool`), la protection de Windows (DPAPI) sous Windows.

Ce que ça ne protège pas : un programme lancé sous le même compte peut demander la clé au trousseau, comme Hermes OS. Sans
trousseau (serveur sans bureau), le fichier reste en clair, en `0600` : ranger la clé à côté du coffre ne protégerait de rien.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

from backend.core import etat as etat_disque
from backend.core.ecriture_atomique import ecrire_octets

logger = logging.getLogger("hermes_os.coffre")
#: Un trousseau verrouillé ouvre une fenêtre et attend : au-delà, on fait sans.
DELAI_S = 5
_ATTRIBUTS = ("application", "hermes-os", "usage", "coffre")
_verrou = threading.Lock()
_cle: Optional[bytes] = None
#: Après un refus, on ne redemande pas à chaque lecture : un trousseau muet coûterait cinq secondes à chaque fois.
_pas_avant = 0.0


class CoffreFerme(RuntimeError):
    """Le contenu est chiffré et sa clé n'est pas disponible."""


def _secret_tool(*args: str, entree: str = "") -> Optional[str]:
    try:
        r = subprocess.run(["secret-tool", *args], input=entree, capture_output=True, text=True, encoding="utf-8", timeout=DELAI_S)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _cle_du_trousseau(creer: bool) -> Optional[bytes]:
    if lue := _secret_tool("lookup", *_ATTRIBUTS):
        return base64.b64decode(lue)
    if not creer:
        return None
    neuve = os.urandom(32)
    texte = base64.b64encode(neuve).decode()
    _secret_tool("store", "--label=Hermes OS, clé des connexions", *_ATTRIBUTS, entree=texte)
    # Relue avant de servir : un trousseau qui dit oui sans garder perdrait tous les mots de passe.
    return neuve if _secret_tool("lookup", *_ATTRIBUTS) == texte else None


def _dpapi(contenu: bytes, *, proteger: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Bloc(ctypes.Structure):
        _fields_ = [("taille", wintypes.DWORD), ("donnees", ctypes.POINTER(ctypes.c_char))]

    tampon = ctypes.create_string_buffer(contenu, len(contenu))
    entree, sortie = Bloc(len(contenu), ctypes.cast(tampon, ctypes.POINTER(ctypes.c_char))), Bloc()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    faire = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    if not faire(ctypes.byref(entree), None, None, None, None, 1, ctypes.byref(sortie)):  # 1 : jamais de fenêtre
        raise OSError("la protection de Windows a refusé")
    try:
        return ctypes.string_at(sortie.donnees, sortie.taille)
    finally:
        kernel32.LocalFree(ctypes.cast(sortie.donnees, ctypes.c_void_p))


def _cle_de_windows(creer: bool) -> Optional[bytes]:
    f: Path = etat_disque.chemin("config", "coffre.cle")
    try:
        if f.is_file():
            return _dpapi(f.read_bytes(), proteger=False)
        if not creer:
            return None
        neuve = os.urandom(32)
        ecrire_octets(f, _dpapi(neuve, proteger=True))
        return neuve
    except (OSError, AttributeError):
        logger.warning("clé du coffre indisponible", exc_info=True)
        return None


def cle(*, creer: bool = False) -> Optional[bytes]:
    global _cle, _pas_avant
    with _verrou:
        if _cle is None and time.monotonic() >= _pas_avant:
            _cle = _cle_de_windows(creer) if os.name == "nt" else _cle_du_trousseau(creer)
            _pas_avant = 0.0 if _cle else time.monotonic() + 30
        return _cle


def sceller(valeur: Any) -> str:
    """Le contenu du fichier à écrire : chiffré si une clé existe, en clair sinon."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    texte = json.dumps(valeur, ensure_ascii=False)
    k = cle(creer=True)
    if k is None:
        return texte
    sel = os.urandom(12)
    return json.dumps({"coffre": 1, "donnees": base64.b64encode(sel + AESGCM(k).encrypt(sel, texte.encode(), b"hermes-os")).decode()})


def scelle(contenu: str) -> bool:
    d = json.loads(contenu)
    return isinstance(d, dict) and d.get("coffre") == 1 and isinstance(d.get("donnees"), str)


def ouvrir(contenu: str) -> Any:
    """La valeur d'un fichier scellé, ou d'un fichier d'avant, encore en clair."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not scelle(contenu):
        return json.loads(contenu)
    k = cle()
    if k is None:
        raise CoffreFerme("le trousseau de la session est fermé ou absent : ouvre ta session de bureau, puis réessaie")
    brut = base64.b64decode(json.loads(contenu)["donnees"])
    try:
        return json.loads(AESGCM(k).decrypt(brut[:12], brut[12:], b"hermes-os"))
    except InvalidTag as exc:
        raise CoffreFerme("ces mots de passe ont été chiffrés sur une autre machine : relie de nouveau tes comptes") from exc
