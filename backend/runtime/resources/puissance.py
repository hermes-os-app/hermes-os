"""La puissance électrique du PC, telle que la machine la mesure (2026-10-16).

## Ce que cette machine sait mesurer — relevé le 2026-10-16

* **GPU** : `power1_average` du hwmon `amdgpu` (étiquette `PPT`), lisible
  par l'utilisateur. Puissance de la **puce** — pas la carte entière, pas la
  prise. Moyenne glissante d'environ 0,4 s (`benchmark_suite/energie.py`).
  Sous Windows, le pilote AMD donne la même grandeur (`temperature_gpu.py`,
  2027-01-01) et `nvidia-smi` celle d'une carte NVIDIA.
* **CPU** : le compteur d'énergie RAPL `intel-rapl:0` (`package-0`) existe,
  mais `energy_uj` est en mode `0400 root` : le noyau le ferme aux
  utilisateurs depuis l'attaque PLATYPUS (CVE-2020-8694), qui lit des
  secrets dans les variations de consommation. Le rendre lisible est une
  décision de l'opérateur (règle udev, documentée), pas de ce module.
* **Prise murale** : aucun wattmètre (ni onduleur, ni IPMI, ni prise
  connectée). La consommation **totale** du PC n'est donc pas mesurable ici.

## Ce que ce module rend

Chaque composant avec sa source et un statut explicite — `mesure`,
`indisponible` (et pourquoi), ou `en_attente` (RAPL : une puissance est un
écart entre deux lectures d'énergie). La somme des composants mesurés est
rendue comme **partielle**, nommée comme telle : jamais une estimation
présentée comme la consommation du PC. Aucune estimation n'est fabriquée
pour ce qui n'est pas mesuré.

Lectures de fichiers sysfs seulement — quelques microsecondes, jamais de
sous-processus ni d'attente. La puissance CPU est la moyenne entre deux
appels : le rythme de rafraîchissement de l'interface fait la fenêtre.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

RACINE_POWERCAP = Path("/sys/class/powercap")
#: Sous cet écart, deux lectures RAPL ne font pas une moyenne fiable.
ECART_MIN_S = 0.2
#: Au-delà, la moyenne couvre trop large pour dire « maintenant ».
ECART_MAX_S = 120.0


@dataclass
class _Precedente:
    energie_uj: int
    instant: float


_verrou = threading.Lock()
_precedente: dict[str, _Precedente] = {}


def _watts_nvidia() -> Optional[float]:
    """Le dernier champ de la lecture de `nvidia-smi` que `materiel` partage déjà avec les jauges : aucun appel de plus."""
    from backend.runtime.resources import materiel

    for ligne in (materiel._sortie_nvidia_smi() or "").splitlines():
        try:
            return float(ligne.rsplit(",", 1)[-1])
        except ValueError:
            continue
    return None


def _gpu(fichier_gpu: Optional[Path]) -> dict[str, Any]:
    from backend.benchmark_suite.energie import capteur_puissance, lire_watts
    from backend.runtime.resources import temperature_gpu

    fichier = fichier_gpu if fichier_gpu is not None else capteur_puissance()
    if fichier is None and (nvidia := _watts_nvidia()) is not None:
        return {"composant": "gpu", "statut": "mesure", "watts": round(nvidia, 1), "source": "nvidia-smi",
                "portee": "carte graphique entière, mesurée par son pilote"}
    if fichier is None and (amd := temperature_gpu.puissance_puce()) is not None:
        return {"composant": "gpu", "statut": "mesure", "watts": round(amd, 1), "source": "pilote AMD (atiadlxx.dll)",
                "portee": "puce graphique, mesurée par son pilote — pas la carte entière"}
    if fichier is None:
        return {"composant": "gpu", "statut": "indisponible",
                "raison": "aucun capteur de puissance : ni amdgpu (power1_average), ni pilote NVIDIA, ni pilote AMD de Windows"}
    watts = lire_watts(fichier)
    if watts is None:
        return {"composant": "gpu", "statut": "indisponible",
                "raison": f"capteur illisible : {fichier}"}
    return {"composant": "gpu", "statut": "mesure", "watts": round(watts, 1),
            "source": str(fichier),
            "portee": "puce graphique (PPT), moyenne glissante ~0,4 s — pas la carte entière"}


def _domaines_rapl(racine: Path) -> list[Path]:
    """Les domaines « package » (un par processeur physique)."""
    try:
        candidats = sorted(p for p in racine.glob("intel-rapl:*") if p.name.count(":") == 1)
    except OSError:
        return []
    return [p for p in candidats if (p / "energy_uj").exists()]


def _cpu(racine: Path, maintenant: float) -> dict[str, Any]:
    domaines = _domaines_rapl(racine)
    if not domaines:
        return {"composant": "cpu", "statut": "indisponible",
                "raison": "aucun compteur RAPL (powercap) sur cette machine"}
    total_w = 0.0
    attente = False
    for d in domaines:
        try:
            energie = int((d / "energy_uj").read_text(encoding="utf-8").strip())
        except PermissionError:
            return {"composant": "cpu", "statut": "indisponible", "raison": (
                "compteur RAPL lisible par root seulement (protection PLATYPUS, "
                "CVE-2020-8694) — voir docs/EXPLOITATION.md")}
        except (OSError, ValueError) as exc:
            return {"composant": "cpu", "statut": "indisponible",
                    "raison": f"compteur RAPL illisible : {type(exc).__name__}"}
        try:
            plage = int((d / "max_energy_range_uj").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            plage = 0
        cle = str(d)
        with _verrou:
            avant = _precedente.get(cle)
            _precedente[cle] = _Precedente(energie, maintenant)
        if avant is None:
            attente = True
            continue
        ecart = maintenant - avant.instant
        if not ECART_MIN_S <= ecart <= ECART_MAX_S:
            attente = True
            continue
        delta = energie - avant.energie_uj
        if delta < 0 and plage:
            delta += plage  # le compteur a fait le tour
        if delta < 0:
            attente = True
            continue
        total_w += delta / 1e6 / ecart
    if attente:
        return {"composant": "cpu", "statut": "en_attente",
                "raison": "une puissance RAPL est l'écart entre deux lectures : prochaine lecture"}
    return {"composant": "cpu", "statut": "mesure", "watts": round(total_w, 1),
            "source": ", ".join(str(d / "energy_uj") for d in domaines),
            "portee": "paquet processeur (RAPL), moyenne depuis la lecture précédente"}


def mesurer(*, fichier_gpu: Optional[Path] = None, racine_rapl: Path = RACINE_POWERCAP,
            horloge: Any = time.monotonic) -> dict[str, Any]:
    """Ce que la machine mesure maintenant, composant par composant."""
    maintenant = horloge()
    composants = [_gpu(fichier_gpu), _cpu(racine_rapl, maintenant)]
    mesures = [c for c in composants if c["statut"] == "mesure"]
    somme = round(sum(c["watts"] for c in mesures), 1) if mesures else None
    noms = " + ".join(c["composant"].upper() for c in mesures)
    return {
        "composants": composants,
        # Partielle par construction : aucun wattmètre à la prise ici.
        "mesure_partielle_w": somme,
        "perimetre": noms or "aucun",
        "total_pc_mesure": False,
        "avertissement": ("Somme des composants mesurés (" + (noms or "aucun") + ") — "
                          "ni RAM, ni disques, ni carte mère, ni pertes de l'alimentation : "
                          "ce n'est pas la consommation totale du PC, qu'aucun capteur ne "
                          "mesure sur cette machine."),
        "horodatage": time.time(),
    }


def oublier() -> None:
    """Pour les tests : oublier les lectures RAPL précédentes."""
    with _verrou:
        _precedente.clear()


__all__ = ["mesurer", "oublier"]
