"""Quel llama-server pour cette machine, vérifié avant de s'en servir (roadmap commerciale, phase 1.4).

`LLAMACPP_BINARY` désignait le binaire d'une seule machine, et `-dev ROCm0` était écrit en dur dans le catalogue : sur une
carte NVIDIA, le serveur aurait refusé de démarrer sur un appareil inconnu. Ce module choisit le binaire **et**
l'appareil, dans l'esprit de `llamacpp_binary` : on lit ce que le binaire dit de lui-même, on ne le suppose pas.

Un binaire n'est retenu que s'il **existe**, **se lance** (`--version`) et **annonce la carte détectée**
(`--list-devices` : même famille d'appareil, même mémoire à 10 % près). Un paquet compilé pour le processeur se lance
très bien sur une RTX : il répondrait dix fois plus lentement, sans une erreur.

Aucune de ces deux commandes ne charge de modèle. Démontré le 2026-12-23 sur la RX 6800 (HIP et Vulkan) ; CUDA et le
processeur seul sont **simulés, non démontrés**.

    python -m backend.runtime.moteur [--json]

Bibliothèque standard seulement : l'installateur s'en sert avant que `.venv` existe.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Optional

from backend.runtime.resources import materiel as _materiel
from backend.runtime.resources.materiel import AMD, INTEL, NVIDIA, Carte, Executeur, Materiel

HIP, CUDA, VULKAN, CPU = "hip", "cuda", "vulkan", "cpu"

#: Le préfixe sous lequel llama.cpp annonce chaque famille d'appareils.
_PREFIXES = {HIP: "ROCm", CUDA: "CUDA", VULKAN: "Vulkan"}

_LIGNE_APPAREIL = re.compile(r"^\s*((?:ROCm|CUDA|Vulkan)\d+):\s*(.+?)\s*\((\d+) MiB, (\d+) MiB free\)\s*$", re.MULTILINE)

#: Écart toléré entre la mémoire annoncée par le binaire et celle du pilote. CUDA en retient quelques centaines de Mio ;
#: au-delà, c'est une autre carte.
_ECART_MEMOIRE = 0.10

#: Gardé libre sur la carte choisie : les besoins du catalogue sont des mesures, pas des garanties.
MARGE_CARTE_GIO = 0.5

#: Première initialisation d'un pilote : plusieurs secondes. Au-delà, le binaire est figé, pas lent.
_DELAI_S = 30.0


@dataclass(frozen=True)
class Moteur:
    binaire: str
    backend: str
    #: `ROCm0`, `CUDA0`, `Vulkan0`, ou `none` sur le processeur. Plusieurs cartes : `CUDA0,CUDA1`, et `placement` choisit à chaque modèle.
    appareil: str
    retenu: bool
    raison: str
    version: str = ""
    #: Attention d'une paire KV mixte sur la carte (`llamacpp_binary`) : `complet`, `incomplet`, `inconnu` ou vide.
    kv_mixte: str = ""


def backends_pour(materiel: Materiel) -> tuple[str, ...]:
    """Les familles à essayer, de la meilleure à la dernière. Vide : machine non prise en charge."""
    if not materiel.pris_en_charge:
        return ()
    carte = materiel.carte_de_service
    if carte is None:
        # Une carte Intel n'expose pas sa mémoire dans sysfs : l'admission refuserait, donc processeur.
        return (CPU,)
    return {AMD: (HIP, VULKAN, CPU), NVIDIA: (CUDA, VULKAN, CPU), INTEL: (VULKAN, CPU)}.get(carte.constructeur, (CPU,))


def binaires_connus(configure: str = "", *, accueil: Optional[Path] = None) -> list[str]:
    """Où chercher : le binaire réglé, ceux que Hermes OS a compilés, puis celui du système."""
    accueil = accueil or Path.home()
    nom = "llama-server.exe" if os.name == "nt" else "llama-server"
    lieux = [configure,
             str(accueil / ".local/share/hermes-os-llamacpp/actif/build/bin" / nom),
             str(accueil / ".local/share/hermes-os/llama.cpp-fa/build/bin" / nom),
             str(accueil / ".local/share/hermes-os/llama.cpp" / nom)]  # l'archive officielle (`installer/moteurs_linux.py`)
    if os.name == "nt":
        lieux.append(str(Path(os.environ.get("LOCALAPPDATA") or accueil) / "HermesOS" / "llama.cpp" / nom))
    lieux.append(shutil.which("llama-server") or "")
    return list(dict.fromkeys(b for b in lieux if b))


def appareils(sortie: Optional[str]) -> list[tuple[str, str, int]]:
    """(appareil, nom, Mio) de chaque ligne de `--list-devices`."""
    return [(m[1], m[2], int(m[3])) for m in _LIGNE_APPAREIL.finditer(sortie or "")]


def _appareil_de(carte: Carte, annonces: list[tuple[str, str, int]]) -> Optional[tuple[str, str, int]]:
    """Celui dont la mémoire est la plus proche de la carte de service : un portable annonce aussi son iGPU."""
    attendu = (carte.vram_totale or 0) / _materiel.MIO
    proche = min(annonces, key=lambda a: abs(a[2] - attendu), default=None)
    return proche if proche and attendu and abs(proche[2] - attendu) <= _ECART_MEMOIRE * attendu else None


def _appareils_de(cartes: Iterable[Carte], annonces: list[tuple[str, str, int]]) -> list[str]:
    """Un appareil par carte de service, la plus grande d'abord. Deux cartes identiques ne prennent pas deux fois le même."""
    restantes, retenus = list(annonces), []
    for carte in sorted(cartes, key=lambda c: -(c.vram_totale or 0)):
        if trouve := _appareil_de(carte, restantes):
            restantes.remove(trouve)
            retenus.append(trouve[0])
    return retenus


def placement(binaire: str, appareils_regles: str, besoin_gio: float, executer: Optional[Executeur] = None) -> list[str]:
    """Où charger un modèle : la carte la plus libre s'il y tient, toutes sinon, par tranches de couches.

    Une seule carte est plus rapide : rien ne passe de l'une à l'autre. Sans mesure ou sans besoin connu, toutes : un modèle
    réparti qui aurait tenu seul répond un peu moins vite, un modèle trop gros pour une carte ne répond pas."""
    noms = [n.strip() for n in appareils_regles.split(",") if n.strip()]
    if len(noms) > 1 and besoin_gio:
        libres = {m[1]: int(m[4]) / 1024 for m in _LIGNE_APPAREIL.finditer((executer or _lancer)([binaire, "--list-devices"]) or "") if m[1] in noms}
        seule = max(libres, key=lambda n: libres[n], default="")
        if seule and libres[seule] >= besoin_gio + MARGE_CARTE_GIO:
            noms = [seule]
    return ["-dev", ",".join(noms), "-sm", "none" if len(noms) == 1 else "layer"]


def _lancer(commande: list[str]) -> Optional[str]:
    # `--version` écrit sur la sortie d'erreur, `--list-devices` sur la sortie standard (relevé le 2026-12-23).
    try:
        r = subprocess.run(commande, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                           timeout=_DELAI_S, encoding="utf-8")
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def verifier(binaire: str, backend: str, carte: Optional[Carte] = None,
             executer: Optional[Executeur] = None, *, cartes: tuple[Carte, ...] = ()) -> Moteur:
    """Le binaire existe, se lance, et annonce la bonne carte. Ne charge aucun modèle."""
    executer = executer or _lancer
    chemin = shutil.which(binaire) or str(Path(binaire).expanduser())

    def refus(raison: str, version: str = "") -> Moteur:
        return Moteur(chemin, backend, "", False, raison, version)

    if not Path(chemin).is_file():
        return refus("binaire introuvable")
    if not os.access(chemin, os.X_OK):
        return refus("fichier non exécutable")
    sortie = executer([chemin, "--version"])
    if sortie is None:
        return refus("le binaire ne se lance pas (`--version` en échec : bibliothèque manquante ?)")
    m = re.search(r"version:\s*(.+)", sortie)
    version = m[1].strip() if m else ""
    if backend == CPU:
        return Moteur(chemin, CPU, "none", True, "processeur seul", version)
    if carte is None:
        return refus("aucune carte à servir", version)
    annonces = appareils(executer([chemin, "--list-devices"]))
    famille = [a for a in annonces if a[0].startswith(_PREFIXES[backend])]
    if not famille:
        vus = ", ".join(a[0] for a in annonces) or "aucun appareil"
        return refus(f"compilé sans {backend.upper()}, ou pilote absent : il annonce {vus}", version)
    trouve = _appareil_de(carte, famille)
    if trouve is None:
        return refus(f"annonce {famille[0][0]} ({famille[0][2]} Mio), pas la carte détectée "
                     f"({(carte.vram_totale or 0) // _materiel.MIO} Mio)", version)
    kv = ""
    if backend in (HIP, CUDA):
        from backend.runtime.llamacpp_binary import verifier_binaire

        kv = verifier_binaire(chemin).verdict
    tous = _appareils_de(cartes, famille) if len(cartes) > 1 else [trouve[0]]
    raison = f"{trouve[0]} : {trouve[1]}" + (f", avec {', '.join(tous[1:])}" if len(tous) > 1 else "")
    return Moteur(chemin, backend, ",".join(tous), True, raison, version, kv)


def choisir(materiel: Materiel, configure: str = "", *, binaires: Optional[Iterable[str]] = None,
            executer: Optional[Executeur] = None) -> tuple[Optional[Moteur], list[Moteur]]:
    """Le moteur retenu, et tous les refus dans l'ordre où ils ont été prononcés.

    Le binaire réglé par l'utilisateur passe devant, sur toutes les familles : il l'a choisi. Le repli sur le processeur
    n'est jamais silencieux, le refus de la carte est dans la liste rendue."""
    familles = backends_pour(materiel)
    connus = list(binaires) if binaires is not None else binaires_connus(configure)
    essais = [(b, f) for f in familles if f != CPU for b in connus if b == configure]
    essais += [(b, f) for f in familles for b in connus if (b, f) not in essais]
    refuses: list[Moteur] = []
    for binaire, famille in essais:
        moteur = verifier(binaire, famille, materiel.carte_de_service, executer, cartes=_materiel.cartes_de_service(materiel.cartes))
        if moteur.retenu:
            return moteur, refuses
        refuses.append(moteur)
    return None, refuses


def a_faire(materiel: Materiel) -> str:
    """La commande exacte quand rien ne convient. Jamais lancée d'ici."""
    familles = backends_pour(materiel)
    if not familles:
        return "machine non prise en charge"
    if familles[0] == HIP and materiel.systeme == "Linux":
        return "./packaging/omarchy/build-llama-fa.sh"
    if materiel.systeme == "Windows":
        return ("télécharger llama.cpp (https://github.com/ggml-org/llama.cpp/releases, archive "
                f"{'cuda' if familles[0] == CUDA else 'vulkan' if familles[0] != CPU else 'cpu'}) et l'extraire dans "
                r"%LOCALAPPDATA%\HermesOS\llama.cpp")
    options = {CUDA: " -DGGML_CUDA=ON -DGGML_CUDA_FA_ALL_QUANTS=ON", VULKAN: " -DGGML_VULKAN=ON"}.get(familles[0], "")
    dossier = "~/.local/share/hermes-os/llama.cpp-fa"
    return (f"git clone https://github.com/ggml-org/llama.cpp {dossier} && cmake -S {dossier} -B {dossier}/build{options}"
            f" -DCMAKE_BUILD_TYPE=Release && cmake --build {dossier}/build -j --target llama-server")


def main(argv: Optional[list[str]] = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    configure = os.environ.get("LLAMACPP_BINARY", "")
    if not configure:
        try:
            from backend.core.config import get_settings

            configure = get_settings().llamacpp_binary
        except ImportError:  # avant l'installation des dépendances
            pass
    machine = _materiel.detecter()
    moteur, refuses = choisir(machine, configure)
    if "--json" in argv:
        print(json.dumps({"retenu": asdict(moteur) if moteur else None, "refuses": [asdict(r) for r in refuses]},
                         ensure_ascii=False, indent=2))
    else:
        for r in refuses:
            print(f"écarté  {r.backend:<6} {r.binaire} : {r.raison}")
        print(f"retenu  {moteur.backend:<6} {moteur.binaire} ({moteur.raison}, KV mixte {moteur.kv_mixte or 'sans objet'})"
              if moteur else f"aucun moteur utilisable. À faire : {a_faire(machine)}")
    return 0 if moteur else 1


if __name__ == "__main__":
    raise SystemExit(main())
