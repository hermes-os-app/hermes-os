"""Énergie d'un appel mesuré : watts moyens, joules, prefill/décodage (§9.3 A-1).

Repris d'OpenJarvis (`telemetry/energy_amd.py`, `phase_metrics.py`) pour la
mesure seule. Source : `power1_average` du hwmon `amdgpu` — le PPT de la
puce, **pas** la prise murale : ni le CPU, ni la RAM, ni l'alimentation.
Un joule par jeton ici se compare d'un modèle à l'autre sur cette carte,
jamais à une facture.

Deux propriétés du capteur, mesurées le 2026-09-29 sur la RX 6800, dictent
la forme de ce module :

* il se rafraîchit toutes les ~0,1 s, en watts entiers (µW au format) ;
* c'est une **moyenne glissante** : au démarrage d'un décodage Ornith, il
  monte de 31 à 180 W en ~0,4 s. L'énergie de l'appel s'étale donc au-delà
  de sa fin ; l'échantillonnage continue `TRAINE_S` après, faute de quoi
  l'intégrale perdrait la queue que la moyenne a retardée.

Conséquence assumée : sous ~0,5 s, la frontière prefill/décodage est
brouillée par ce retard. `prefill_fiable` le dit plutôt que de laisser un
chiffre précis mais faux (CLAUDE.md, « ni un échec sur parole »).
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path
from typing import Optional

_SYSFS_DRM = Path("/sys/class/drm")

#: Au pas de rafraîchissement du capteur ; plus fin ne mesure rien de plus.
PAS_S = 0.1
#: Queue échantillonnée après la fin de l'appel — le retard de la moyenne
#: glissante mesuré (~0,4 s), arrondi au-dessus.
TRAINE_S = 0.5
#: En dessous, le retard du capteur couvre la phase : pas de ventilation.
PREFILL_MIN_FIABLE_S = 0.5
#: Sous une seconde de décodage, pas de J/jeton. Mesuré le 2026-09-29 sur
#: un run Quick d'Ornith : une réponse de 5 jetons (~0,05 s) sortait à
#: 4 J/jeton, soit la traîne du capteur divisée par cinq, et sa lecture de
#: « repos » valait 60 W au lieu de 33 — la moyenne glissante portait
#: encore l'appel précédent. La sonde de régime (128 jetons) passe le seuil.
DECODE_MIN_FIABLE_S = 1.0


def capteur_puissance(*, sysfs_root: Path = _SYSFS_DRM) -> Optional[Path]:
    """Le fichier `power1_average` de la carte AMD qui porte la VRAM, ou
    `None`. La carte au plus de VRAM : un iGPU AMD en expose un aussi."""
    meilleur: tuple[int, Optional[Path]] = (-1, None)
    try:
        devices = sorted(sysfs_root.glob("card*/device"))
    except OSError:
        return None
    for device in devices:
        try:
            vram = int((device / "mem_info_vram_total").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        for hwmon in sorted(device.glob("hwmon/hwmon*")):
            fichier = hwmon / "power1_average"
            try:
                if (hwmon / "name").read_text(encoding="utf-8").strip() != "amdgpu" or not fichier.is_file():
                    continue
            except OSError:
                continue
            if vram > meilleur[0]:
                meilleur = (vram, fichier)
    return meilleur[1]


def lire_watts(fichier: Path) -> Optional[float]:
    try:
        return int(fichier.read_text(encoding="utf-8").strip()) / 1e6
    except (OSError, ValueError):
        return None


def _integrale(echantillons: list[tuple[float, float]], debut: float, fin: float) -> float:
    """Trapèzes sur [debut, fin], les échantillons étant (t, watts)."""
    points = [(t, w) for t, w in echantillons if debut <= t <= fin]
    if len(points) < 2:
        return 0.0
    return sum((t2 - t1) * (w1 + w2) / 2 for (t1, w1), (t2, w2) in zip(points, points[1:]))


def bilan(
    echantillons: list[tuple[float, float]], *, debut: float,
    premier_jeton: Optional[float], fin: float,
    jetons_sortie: Optional[int], repos_w: Optional[float],
) -> dict[str, Optional[float]]:
    """Réduit une série (t, watts) à ce qu'un banc compare.

    `fin` est la fin de l'appel ; la queue jusqu'à `fin + TRAINE_S` compte
    dans le total et dans le décodage (le retard du capteur l'y a
    déplacée). Rend des `None` quand la série est trop courte pour dire
    quoi que ce soit — jamais zéro.
    """
    vide: dict[str, Optional[float]] = {
        "power_avg_w": None, "power_idle_w": repos_w, "energy_j": None,
        "energy_prefill_j": None, "energy_decode_j": None,
        "joules_per_output_token": None, "prefill_fiable": None,
        "decode_fiable": None,
    }
    horizon = fin + TRAINE_S
    utiles = [(t, w) for t, w in echantillons if debut <= t <= horizon]
    if len(utiles) < 2:
        return vide
    total = _integrale(utiles, debut, horizon)
    duree = utiles[-1][0] - utiles[0][0]
    resultat = dict(vide)
    resultat["energy_j"] = round(total, 2)
    resultat["power_avg_w"] = round(total / duree, 1) if duree > 0 else None
    if premier_jeton is not None:
        prefill = _integrale(utiles, debut, premier_jeton)
        decode = total - prefill
        resultat["energy_prefill_j"] = round(prefill, 2)
        resultat["energy_decode_j"] = round(decode, 2)
        resultat["prefill_fiable"] = (premier_jeton - debut) >= PREFILL_MIN_FIABLE_S
        resultat["decode_fiable"] = (fin - premier_jeton) >= DECODE_MIN_FIABLE_S
        if jetons_sortie and resultat["decode_fiable"]:
            # Marginal : ce que le décodage a coûté **au-dessus du repos**.
            # Mesuré le 2026-09-29 sur un run Quick d'Ornith : en brut, une
            # réponse de moins d'une seconde affichait 7 à 11 J/jeton contre
            # 2,8 à 5,3 pour une longue — la traîne et les ~31 W de repos
            # pesaient plus que le décodage. Le brut reste dans energy_*.
            # La durée des segments que `decode` intègre réellement :
            # toute la série moins la part que `_integrale` a donnée au
            # prefill — sinon le segment à cheval sur le premier jeton
            # serait compté d'un côté et pas de l'autre.
            avant = [t for t, _ in utiles if t <= premier_jeton]
            duree_prefill = avant[-1] - avant[0] if len(avant) >= 2 else 0.0
            duree_decode = (utiles[-1][0] - utiles[0][0]) - duree_prefill
            net = decode - (repos_w or 0.0) * duree_decode
            resultat["joules_per_output_token"] = round(max(net, 0.0) / jetons_sortie, 4)
    return resultat


class Wattmetre:
    """Échantillonne le capteur pendant un appel. Inerte sans capteur :
    `bilan()` rend alors des `None`, et l'appel mesuré n'en souffre pas."""

    def __init__(self, fichier: Optional[Path] = None) -> None:
        self._fichier = fichier if fichier is not None else capteur_puissance()
        self.echantillons: list[tuple[float, float]] = []
        self.repos_w: Optional[float] = None
        self._stop = asyncio.Event()
        self._tache: Optional[asyncio.Future] = None

    @property
    def disponible(self) -> bool:
        return self._fichier is not None

    async def _boucle(self) -> None:
        assert self._fichier is not None
        while not self._stop.is_set():
            w = await asyncio.to_thread(lire_watts, self._fichier)
            if w is not None:
                self.echantillons.append((time.perf_counter(), w))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=PAS_S)

    def demarrer(self) -> None:
        if self._fichier is None:
            return
        # La lecture d'avant l'appel : ce que la carte tirait sans lui.
        self.repos_w = lire_watts(self._fichier)
        self._tache = asyncio.ensure_future(self._boucle())

    async def arreter(self) -> None:
        if self._tache is None:
            return
        await asyncio.sleep(TRAINE_S)
        self._stop.set()
        await self._tache
