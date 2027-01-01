"""La carte graphique sous Windows, lue aux compteurs du système sans lancer un seul programme (2027-01-01).

La barre du haut se rafraîchit toutes les 0,5 s. Sous Linux, chaque relevé lit quelques fichiers ; sous Windows, il ouvrait quatre
PowerShell de 3 à 4 s chacun, l'un après l'autre : les barres avançaient vingt fois moins vite, et le PC lançait un PowerShell toutes
les 2,5 s tant que Hermes OS restait ouvert (mesuré le 2027-01-01 sur une RX 6800).

Ce sont **les mêmes compteurs** que `Get-Counter` lisait (`GPU Adapter Memory`, `GPU Engine`), pris à `pdh.dll`, la bibliothèque dont
PowerShell se sert lui-même. Le compteur d'occupation reste choisi par `vram_physique.py`, seul à poser cette question : ce module ne
fait que la transporter, et l'admission garde exactement la grandeur qu'elle avait.

`None` veut dire « non mesuré », jamais « zéro » : l'appelant reprend alors l'ancien chemin.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from ctypes import byref, c_double, c_ulong, c_void_p, c_wchar_p
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger("hermes_os.runtime.compteurs_windows")

_CHARGE = r"\GPU Engine(*engtype_3D)\Utilization Percentage"
#: Trois lecteurs se suivent dans la même trame du cockpit. Un relevé leur sert à tous : la charge est un écart entre deux
#: lectures, et deux lectures collées ne mesurent rien.
_FRAICHEUR_S = 0.25

_PDH_FMT_DOUBLE = 0x00000200
_PDH_FMT_NOCAP100 = 0x00008000
_PDH_MORE_DATA = 0x800007D2
#: Un relevé valide, ou valide et nouveau.
_DONNEE_BONNE = (0, 1)


@dataclass(frozen=True)
class ReleveCarte:
    vram_occupee: int
    #: `None` au tout premier relevé : une charge est l'écart entre deux lectures.
    charge_pct: Optional[float]


class _Valeur(ctypes.Structure):
    _fields_ = [("CStatus", c_ulong), ("doubleValue", c_double)]


class _Element(ctypes.Structure):
    _fields_ = [("szName", c_wchar_p), ("FmtValue", _Valeur)]


_verrou = threading.Lock()
#: `(pdh, requete, compteur_memoire, compteur_charge)`, ouverte une fois : la charge se calcule d'un relevé au suivant.
_session: Optional[tuple[Any, c_void_p, c_void_p, Optional[c_void_p]]] = None
_impossible = False
_dernier: tuple[float, Optional[ReleveCarte]] = (float("-inf"), None)
_totale: Optional[int] = None


def _ouvrir() -> Optional[tuple[Any, c_void_p, c_void_p, Optional[c_void_p]]]:
    global _impossible
    if _impossible or not sys.platform.startswith("win"):
        return None
    from backend.runtime.resources.vram_physique import COMPTEUR_OCCUPATION

    try:
        pdh = ctypes.WinDLL("pdh.dll")
        for nom in ("PdhOpenQueryW", "PdhAddEnglishCounterW", "PdhCollectQueryData", "PdhGetFormattedCounterArrayW"):
            getattr(pdh, nom).restype = c_ulong
        pdh.PdhAddEnglishCounterW.argtypes = [c_void_p, c_wchar_p, c_void_p, c_void_p]
        pdh.PdhCollectQueryData.argtypes = [c_void_p]
        pdh.PdhGetFormattedCounterArrayW.argtypes = [c_void_p, c_ulong, c_void_p, c_void_p, c_void_p]
        requete, memoire, charge = c_void_p(), c_void_p(), c_void_p()
        if pdh.PdhOpenQueryW(None, None, byref(requete)) == 0:
            # Le nom anglais, quelle que soit la langue de Windows.
            if pdh.PdhAddEnglishCounterW(requete, COMPTEUR_OCCUPATION, None, byref(memoire)) == 0:
                avec_charge = pdh.PdhAddEnglishCounterW(requete, _CHARGE, None, byref(charge)) == 0
                return pdh, requete, memoire, charge if avec_charge else None
    except Exception:  # noqa: BLE001 - une sonde ne casse pas ce qu'elle mesure
        logger.debug("compteurs Windows indisponibles", exc_info=True)
    _impossible = True
    return None


def _somme(pdh: Any, compteur: c_void_p) -> Optional[float]:
    """La somme des instances lisibles d'un compteur, ou `None` s'il n'y en a aucune."""
    taille, nombre = c_ulong(0), c_ulong(0)
    format_ = _PDH_FMT_DOUBLE | _PDH_FMT_NOCAP100
    # Un programme peut s'ouvrir entre la question « quelle taille ? » et la lecture : on redemande, pas plus de trois fois.
    for _ in range(3):
        tampon = ctypes.create_string_buffer(taille.value) if taille.value else None
        code = pdh.PdhGetFormattedCounterArrayW(compteur, format_, byref(taille), byref(nombre), tampon)
        if code == 0 and tampon is not None:
            elements = ctypes.cast(tampon, ctypes.POINTER(_Element))
            lues = [elements[i].FmtValue.doubleValue for i in range(nombre.value) if elements[i].FmtValue.CStatus in _DONNEE_BONNE]
            return sum(lues) if lues else None
        if code != _PDH_MORE_DATA:
            return None
    return None


def vram_totale() -> Optional[int]:
    """La mémoire de la plus grosse carte, en octets, telle que son pilote l'a écrite au registre. Lue une fois."""
    global _totale
    if _totale is None:
        from backend.runtime.resources import materiel

        _totale = max((octets for _, octets in materiel.adaptateurs_windows()), default=0) or None
    return _totale


def relever() -> Optional[ReleveCarte]:
    """La carte maintenant, en moins d'une milliseconde ; `None` si Windows ne répond pas."""
    global _session, _dernier
    with _verrou:
        quand, lu = _dernier
        if time.monotonic() - quand < _FRAICHEUR_S:
            return lu
        try:
            if _session is None:
                _session = _ouvrir()
            if _session is None:
                return None
            pdh, requete, memoire, charge = _session
            if pdh.PdhCollectQueryData(requete) != 0:
                return None
            occupee = _somme(pdh, memoire)
            pct = _somme(pdh, charge) if charge is not None else None
        except Exception:  # noqa: BLE001
            logger.debug("relevé des compteurs Windows impossible", exc_info=True)
            return None
        if occupee is None or occupee < 0:
            return None
        lu = ReleveCarte(vram_occupee=int(occupee), charge_pct=None if pct is None else min(100.0, max(0.0, pct)))
        _dernier = (time.monotonic(), lu)
        return lu


__all__ = ["ReleveCarte", "relever", "vram_totale"]
