"""La détection du matériel, une seule fois (roadmap commerciale, phase 1.1, 2026-12-23).

## Le défaut

Chaque question posée au matériel avait sa propre sonde : `vram_physique` ne
lisait que le sysfs AMD, `GPUMonitor` avait son `nvidia-smi`, l'installateur
le sien (sans la VRAM occupée), et aucun ne disait la même chose. Sur une
machine NVIDIA, `vram_physique` rendait `None` : l'admission refusait tout,
et le cockpit affichait une carte absente.

Ce module lit la machine : cartes, RAM, processeur. `vram_physique` garde son
rôle (la source d'admission) et son contrat (« sans mesure, on refuse ») ; il
agrège les cartes lues ici.

## Ce qui est démontré, et ce qui est simulé

| Chemin | État au 2026-12-23 |
|---|---|
| AMD sous Linux, sysfs | **démontré** : RX 6800, la machine de référence |
| CPU seul | simulé (arborescence `/proc` et sysfs enregistrée) |
| NVIDIA, NVML puis `nvidia-smi` | **simulé, non démontré** : aucune carte NVIDIA ici |
| Windows, registre et compteurs | compteur démontré jusqu'au 2026-09-12, le reste **simulé** |
| Apple, mémoire unifiée | décrite, **non prise en charge** |

## Trois règles

- **`None` n'est pas zéro.** Une grandeur qu'on n'a pas lue vaut `None`, et
  une carte présente mais illisible reste dans la liste : « pas de carte » et
  « carte muette » mènent à des décisions opposées (A-15).
- **L'occupation NVIDIA est `total - libre`.** Depuis le pilote 510,
  `memory.used` exclut la mémoire réservée par le pilote. Une source qui
  sous-estime ne sert jamais à admettre.
- **Bibliothèque standard seulement.** L'installateur lit la machine avant
  que `.venv` existe. `pynvml` est pris s'il est là, jamais exigé.
"""
from __future__ import annotations

import os
import platform
import re
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Optional

AMD, NVIDIA, INTEL, APPLE = "AMD", "NVIDIA", "Intel", "Apple"
_VENDEURS = {"0x1002": AMD, "0x10de": NVIDIA, "0x8086": INTEL}

MIO = 1024 ** 2
GIO = 1024 ** 3

_RACINE = Path("/")
SYSFS_DRM = Path("/sys/class/drm")

#: En dessous, une seconde carte n'aide pas un modèle.
CARTE_UTILE_OCTETS = 6 * GIO
#: Tampons de calcul que chaque carte de plus garde pour elle quand un modèle est réparti. Estimé : aucune machine à deux cartes ici.
TAMPONS_PAR_CARTE_GIO = 1.0

#: Lance une commande et rend sa sortie, ou `None` si elle manque ou échoue.
Executeur = Callable[[list[str]], Optional[str]]


@dataclass(frozen=True)
class Carte:
    """Une carte graphique telle que le système la décrit, en octets."""

    constructeur: str
    modele: str
    vram_totale: Optional[int]
    #: `None` : non mesurée. Jamais 0 pour « je ne sais pas ».
    vram_occupee: Optional[int]
    source: str
    identifiant_pci: str = ""
    revision_pci: str = ""
    temperature: Optional[float] = None
    utilisation: Optional[float] = None


@dataclass(frozen=True)
class Materiel:
    systeme: str
    architecture: str
    processeur: str
    fils: int
    ram_totale: Optional[int]
    ram_disponible: Optional[int]
    cartes: tuple[Carte, ...] = ()
    #: Apple Silicon : la « VRAM » est de la RAM. Décrit, pas encore servi.
    memoire_unifiee: bool = False
    pris_en_charge: bool = True
    remarques: tuple[str, ...] = ()

    @property
    def carte_de_service(self) -> Optional[Carte]:
        """La carte sur laquelle un modèle serait servi, ou `None` en CPU seul."""
        retenues = cartes_de_service(self.cartes)
        return max(retenues, key=lambda c: c.vram_totale or 0) if retenues else None

    @property
    def vram_de_service(self) -> int:
        """La mémoire de toutes les cartes qui servent, en octets."""
        return sum(c.vram_totale or 0 for c in cartes_de_service(self.cartes))

    def place_gio(self, part: float = 1.0, repos: float = 0.0) -> float:
        """Ce qu'un modèle peut prendre : la plus grande carte, ou toutes ensemble si elles offrent plus.

        Réparti, chaque carte de plus garde ses propres tampons de calcul : `TAMPONS_PAR_CARTE_GIO` en moins à chaque fois."""
        places = sorted(((c.vram_totale or 0) / GIO * part - repos for c in cartes_de_service(self.cartes)), reverse=True)
        return max(places[0], sum(places) - TAMPONS_PAR_CARTE_GIO * (len(places) - 1)) if places else 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── Lancer une commande ────────────────────────────────────────────────────

def _executer(commande: list[str], delai: float = 5.0) -> Optional[str]:
    options: dict[str, Any] = {}
    if os.name == "nt":  # sans cela, une console clignote à chaque relevé
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(commande, capture_output=True, text=True, timeout=delai, **options)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _lire(chemin: Path) -> str:
    try:
        return chemin.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _entier(texte: Any) -> Optional[int]:
    try:
        return int(float(str(texte).strip()))
    except (TypeError, ValueError, OverflowError):
        return None  # « [N/A] », « [Not Supported] », vide


# ── AMD et inventaire PCI sous Linux ───────────────────────────────────────

def cartes_sysfs(sysfs_root: Path = SYSFS_DRM, pci_ids: Optional[Path] = None) -> tuple[Carte, ...]:
    """Les cartes que le noyau expose, avec leur VRAM si le pilote la publie (`amdgpu`).

    Une carte Intel ou NVIDIA y apparaît sans chiffre : elle existe, sa
    mémoire se lit ailleurs ou pas du tout."""
    try:
        dossiers = sorted(sysfs_root.glob("card*/device"))
    except OSError:
        return ()
    cartes = []
    for d in dossiers:
        total = _entier(_lire(d / "mem_info_vram_total"))
        occupee = _entier(_lire(d / "mem_info_vram_used"))
        vendeur = _lire(d / "vendor").lower()
        if not vendeur and total is None:
            continue  # un connecteur (`card1-DP-1`), pas une carte
        # Les compteurs `mem_info_vram_*` n'existent que chez amdgpu.
        constructeur = _VENDEURS.get(vendeur, AMD if total is not None else "inconnu")
        if total is not None and total <= 0:
            total = None
        if total is None or occupee is None or occupee < 0:
            occupee = None
        else:
            occupee = min(occupee, total)
        identifiant = _lire(d / "device").lower().removeprefix("0x")
        cartes.append(Carte(
            constructeur=constructeur,
            modele=_nom_pci(vendeur.removeprefix("0x"), identifiant, pci_ids) or f"carte {constructeur}",
            vram_totale=total, vram_occupee=occupee, source="sysfs",
            identifiant_pci=identifiant, revision_pci=_lire(d / "revision").lower().removeprefix("0x")))
    return tuple(cartes)


_PCI_IDS = (Path("/usr/share/hwdata/pci.ids"), Path("/usr/share/misc/pci.ids"))
_noms_pci: dict[tuple[str, str, str], str] = {}


def _nom_pci(vendeur: str, identifiant: str, base: Optional[Path] = None) -> str:
    """Le nom commercial d'une carte d'après la base PCI du système, ou une chaîne vide.

    Mis en cache : la base fait 1,6 Mo et l'occupation est relue deux fois par seconde."""
    if not vendeur or not identifiant:
        return ""
    fichiers = (base,) if base else _PCI_IDS
    cle = (str(fichiers[0]), vendeur, identifiant)
    if cle not in _noms_pci:
        nom = ""
        for fichier in fichiers:
            dans_le_vendeur = False
            for ligne in _lire(fichier).splitlines():
                if ligne.startswith("#") or not ligne:
                    continue
                if not ligne.startswith("\t"):
                    if dans_le_vendeur:
                        break
                    dans_le_vendeur = ligne.startswith(f"{vendeur}  ")
                elif dans_le_vendeur and ligne.startswith(f"\t{identifiant}  "):
                    nom = ligne.strip().split("  ", 1)[1].strip()
                    break
            if nom:
                break
        _noms_pci[cle] = nom
    return _noms_pci[cle]


# ── NVIDIA : NVML, puis nvidia-smi ─────────────────────────────────────────

_REQUETE_NVIDIA = ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,memory.free,"
                   "temperature.gpu,utilization.gpu,power.draw", "--format=csv,noheader,nounits"]

#: `nvidia-smi` est un processus ; le cockpit relit la carte deux fois par seconde. Une seconde de mémoire suffit,
#: et reste sous le cache de 2 s que `GPUMonitor` pose déjà devant l'admission.
_MEMOIRE_NVIDIA_SMI_S = 1.0
_dernier_nvidia_smi: tuple[float, Optional[str]] = (float("-inf"), None)


def _occupee_nvidia(total: Optional[int], utilisee: Optional[int], libre: Optional[int]) -> Optional[int]:
    """La plus haute des deux lectures. `None` si aucune n'est lisible."""
    if not total:
        return None
    lectures = [v for v in (utilisee, total - libre if libre is not None else None) if v is not None and v >= 0]
    return min(max(lectures), total) if lectures else None


def _cartes_nvml(nvml: Any = None) -> Optional[tuple[Carte, ...]]:
    """`None` si NVML est absente ou muette : l'appelant passe à `nvidia-smi`."""
    if nvml is None:
        try:
            import pynvml as nvml  # type: ignore[import-not-found,no-redef]
        except Exception:  # noqa: BLE001 — absente, ou présente sans bibliothèque système
            return None
    try:
        nvml.nvmlInit()
    except Exception:  # noqa: BLE001 — pas de pilote
        return None
    try:
        cartes = []
        for i in range(nvml.nvmlDeviceGetCount()):
            h = nvml.nvmlDeviceGetHandleByIndex(i)
            nom = nvml.nvmlDeviceGetName(h)
            m = nvml.nvmlDeviceGetMemoryInfo(h)
            total = int(m.total) or None
            cartes.append(Carte(
                constructeur=NVIDIA, modele=nom.decode() if isinstance(nom, bytes) else str(nom),
                vram_totale=total, vram_occupee=_occupee_nvidia(total, int(m.used), int(m.free)), source="nvml",
                temperature=_facultatif(lambda h=h: nvml.nvmlDeviceGetTemperature(h, 0)),
                utilisation=_facultatif(lambda h=h: nvml.nvmlDeviceGetUtilizationRates(h).gpu)))
        return tuple(cartes) or None
    except Exception:  # noqa: BLE001 — une lecture partielle ne vaut pas une mesure
        return None
    finally:
        try:
            nvml.nvmlShutdown()
        except Exception:  # noqa: BLE001
            pass


def _facultatif(lecture: Callable[[], Any]) -> Optional[float]:
    try:
        return float(lecture())
    except Exception:  # noqa: BLE001 — un capteur absent n'invalide pas la mémoire
        return None


def _sortie_nvidia_smi() -> Optional[str]:
    global _dernier_nvidia_smi
    quand, sortie = _dernier_nvidia_smi
    if time.monotonic() - quand > _MEMOIRE_NVIDIA_SMI_S:
        sortie = _executer(_REQUETE_NVIDIA)
        _dernier_nvidia_smi = (time.monotonic(), sortie)
    return sortie


def lire_nvidia_smi(sortie: Optional[str]) -> tuple[Carte, ...]:
    """Une ligne par carte. L'ancien lecteur découpait la sortie entière à la virgule : avec deux cartes, le champ
    « utilisation » de la première avalait le nom de la seconde et la mesure entière était jetée."""
    cartes = []
    for ligne in (sortie or "").splitlines():
        champs = [c.strip() for c in ligne.split(",")]
        if len(champs) < 4 or not champs[0]:
            continue
        total, utilisee, libre = (v * MIO if v is not None else None for v in map(_entier, champs[1:4]))
        total = total or None
        cartes.append(Carte(
            constructeur=NVIDIA, modele=champs[0], vram_totale=total,
            vram_occupee=_occupee_nvidia(total, utilisee, libre), source="nvidia-smi",
            temperature=_facultatif(lambda: champs[4]), utilisation=_facultatif(lambda: champs[5])))
    return tuple(cartes)


def cartes_nvidia(executer: Optional[Executeur] = None, nvml: Any = None) -> tuple[Carte, ...]:
    """Les cartes NVIDIA, ou un tuple vide. **Simulé, non démontré** : aucune carte NVIDIA sur la machine de référence."""
    if executer is None or nvml is not None:
        lues = _cartes_nvml(nvml)
        if lues:
            return lues
    return lire_nvidia_smi(executer(_REQUETE_NVIDIA) if executer else _sortie_nvidia_smi())


def _nvidia_plausible(vues: tuple[Carte, ...], racine: Path) -> bool:
    """Un indice que NVIDIA est là, pour ne pas lancer `nvidia-smi` deux fois par seconde sur une machine AMD.

    Le pilote propriétaire sans `nvidia-drm` n'apparaît pas dans sysfs, d'où `/proc/driver/nvidia` ; sous WSL, seul
    `/dev/dxg` existe."""
    return (any(c.constructeur == NVIDIA for c in vues)
            or (racine / "proc/driver/nvidia/version").exists() or (racine / "dev/dxg").exists())


def cartes_linux(sysfs_root: Path = SYSFS_DRM, *, racine: Optional[Path] = None,
                 executer: Optional[Executeur] = None, nvml: Any = None,
                 pci_ids: Optional[Path] = None) -> tuple[Carte, ...]:
    """Toutes les cartes d'une machine Linux. NVIDIA est lue par son pilote, le reste par le noyau.

    Avec un `sysfs_root` de test et pas de `racine`, seuls ses indices comptent : `/proc` de la machine qui exécute la
    suite n'a rien à dire d'une arborescence simulée."""
    if racine is None:
        racine = _RACINE if sysfs_root == SYSFS_DRM else sysfs_root
    vues = cartes_sysfs(sysfs_root, pci_ids)
    if not _nvidia_plausible(vues, racine):
        return vues
    lues = cartes_nvidia(executer, nvml)
    if not lues:  # nouveau, ou pilote absent : la carte reste, muette
        return vues
    return tuple(c for c in vues if c.constructeur != NVIDIA) + lues


def cartes_de_service(cartes: tuple[Carte, ...]) -> tuple[Carte, ...]:
    """Les cartes dont la mémoire répond à « un modèle tient-il ? ».

    Un seul constructeur à la fois, celui de la plus grande carte : un portable Ryzen + RTX porte deux mémoires qu'aucun
    llama-server n'additionne. Depuis le 2026-12-31, deux cartes de 12 Go en valent une de 24 : le moteur répartit les couches
    (`moteur.placement`). Une carte de moins de 6 Go à côté d'une plus grande reste à l'écran : elle ralentirait tout le modèle."""
    lisibles = [c for c in cartes if c.vram_totale]
    if not lisibles:
        return ()
    plus_grande = max(lisibles, key=lambda c: c.vram_totale or 0)
    seuil = CARTE_UTILE_OCTETS if (plus_grande.vram_totale or 0) >= CARTE_UTILE_OCTETS else 0
    return tuple(c for c in lisibles if c.constructeur == plus_grande.constructeur and (c.vram_totale or 0) >= seuil)


# ── Windows ────────────────────────────────────────────────────────────────

_CLE_AFFICHAGE = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


def adaptateurs_windows() -> list[tuple[str, int]]:
    """(nom, octets) de chaque adaptateur du registre. `Win32_VideoController.AdapterRAM` plafonne à 4 Gio, pas ceci."""
    try:
        import winreg
    except ImportError:
        return []
    trouves: list[tuple[str, int]] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _CLE_AFFICHAGE) as racine:  # type: ignore[attr-defined]
            for index in range(16):
                try:
                    nom_cle = winreg.EnumKey(racine, index)  # type: ignore[attr-defined]
                except OSError:
                    break
                try:
                    with winreg.OpenKey(racine, nom_cle) as cle:  # type: ignore[attr-defined]
                        taille, _ = winreg.QueryValueEx(  # type: ignore[attr-defined]
                            cle, "HardwareInformation.qwMemorySize")
                        try:
                            nom, _ = winreg.QueryValueEx(cle, "DriverDesc")  # type: ignore[attr-defined]
                        except OSError:
                            nom = ""
                        trouves.append((str(nom), int(taille)))
                except (OSError, TypeError, ValueError):
                    continue
    except OSError:
        pass
    return trouves


def _constructeur_du_nom(nom: str) -> str:
    bas = nom.lower()
    for marque, constructeur in (("nvidia", NVIDIA), ("geforce", NVIDIA), ("amd", AMD), ("radeon", AMD), ("intel", INTEL)):
        if marque in bas:
            return constructeur
    return "inconnu"


def _cartes_windows(executer: Optional[Executeur], nvml: Any, adaptateurs: Optional[list[tuple[str, int]]],
                    occupation: Optional[Callable[[], Optional[int]]]) -> tuple[Carte, ...]:
    if occupation is None:
        from backend.runtime.resources.vram_physique import occupation_physique_octets

        def occupation() -> Optional[int]:
            return occupation_physique_octets(platform_name="Windows")
    nvidia = cartes_nvidia(executer, nvml)
    autres = [a for a in (adaptateurs_windows() if adaptateurs is None else adaptateurs)
              if a[1] > 0 and not (nvidia and _constructeur_du_nom(a[0]) == NVIDIA)]
    # Le compteur additionne tous les adaptateurs ; il ne s'attribue qu'au plus grand, et par excès : vers le refus.
    plus_grand = max(autres, key=lambda a: a[1], default=None)
    somme = occupation() if autres and not nvidia else None
    return nvidia + tuple(
        Carte(constructeur=_constructeur_du_nom(nom), modele=nom or "carte inconnue", vram_totale=total,
              vram_occupee=min(somme, total) if somme is not None and (nom, total) == plus_grand else None,
              source="registre Windows")
        for nom, total in autres)


# ── RAM et processeur ──────────────────────────────────────────────────────

def _ram_linux(racine: Path) -> tuple[Optional[int], Optional[int]]:
    valeurs = {m[1]: int(m[2]) * 1024 for m in
               re.finditer(r"^(\w+):\s+(\d+) kB", _lire(racine / "proc/meminfo"), re.MULTILINE)}
    return valeurs.get("MemTotal"), valeurs.get("MemAvailable")


def _ram_windows() -> tuple[Optional[int], Optional[int]]:
    import ctypes

    class Etat(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    etat = Etat()
    etat.dwLength = ctypes.sizeof(Etat)
    try:
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(etat)):  # type: ignore[attr-defined]
            return int(etat.ullTotalPhys), int(etat.ullAvailPhys)
    except (AttributeError, OSError):
        pass
    return None, None


def _processeur_windows() -> str:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,  # type: ignore[attr-defined]
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as cle:
            return str(winreg.QueryValueEx(cle, "ProcessorNameString")[0]).strip()  # type: ignore[attr-defined]
    except (ImportError, OSError):
        return platform.processor()


# ── L'entrée ───────────────────────────────────────────────────────────────

def detecter(systeme: Optional[str] = None, *, racine: Path = _RACINE, executer: Optional[Executeur] = None,
             nvml: Any = None, adaptateurs: Optional[list[tuple[str, int]]] = None,
             occupation: Optional[Callable[[], Optional[int]]] = None,
             architecture: Optional[str] = None) -> Materiel:
    """La machine, telle qu'elle est lisible maintenant.

    Tout ce qui touche au système s'injecte : c'est la seule façon de tester une RTX, un Windows ou un Mac d'ici."""
    systeme = systeme or platform.system()
    architecture = architecture or platform.machine()
    fils = os.cpu_count() or 1
    if systeme == "Linux":
        cpuinfo = _lire(racine / "proc/cpuinfo")
        nom = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.MULTILINE)
        fils = len(re.findall(r"^processor\s*:", cpuinfo, re.MULTILINE)) or fils
        total, disponible = _ram_linux(racine)
        cartes = cartes_linux(racine / "sys/class/drm", racine=racine, executer=executer, nvml=nvml)
        remarques = tuple(f"{c.modele} : mémoire illisible par le système" for c in cartes
                          if c.constructeur in (AMD, NVIDIA) and c.vram_occupee is None)
        return Materiel(systeme, architecture, nom[1].strip() if nom else architecture, fils, total, disponible,
                        cartes, remarques=remarques)
    if systeme == "Windows":
        total, disponible = _ram_windows() if os.name == "nt" else (None, None)
        return Materiel(systeme, architecture, _processeur_windows() or architecture, fils, total, disponible,
                        _cartes_windows(executer, nvml, adaptateurs, occupation),
                        remarques=("Windows : chemin simulé, non démontré",))
    if systeme == "Darwin":
        lancer = executer or _executer
        total = _entier(lancer(["sysctl", "-n", "hw.memsize"]) or "")
        puce = (lancer(["sysctl", "-n", "machdep.cpu.brand_string"]) or "").strip()
        unifiee = architecture == "arm64"
        return Materiel(systeme, architecture, puce or architecture, fils, total, None,
                        (Carte(APPLE, puce or "Apple", None, None, "sysctl"),) if unifiee else (),
                        memoire_unifiee=unifiee, pris_en_charge=False,
                        remarques=("macOS n'est pas pris en charge : la capacité en mémoire unifiée n'est ni définie "
                                   "ni mesurée, donc aucune admission n'est possible",))
    return Materiel(systeme, architecture, architecture, fils, None, None, pris_en_charge=False,
                    remarques=(f"système inconnu : {systeme}",))
