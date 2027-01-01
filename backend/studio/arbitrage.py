"""Qui occupe la carte, et à quel moment (HOS-190).

## Le défaut que ce module empêche

Les 16 Gio de la RX 6800 sont indivisibles. Ollama tenant gpt-oss-20b
occupe 13,21 Gio — mesuré sur le processus, et non les 9,55 Gio que
`/api/ps` annonce, qui ne compte que les poids. Un rendu LTX-2.5 en
réclame 7,75 au pic. **Ils ne peuvent pas coexister.**

Ce chiffre de 7,75 est mesuré, et il a remplacé un raisonnement faux. La
première version de ce module comptait le **poids du fichier** — 10,73 Gio
en Q3_K_M — en supposant que les poids résident sur la carte. Ils n'y
résident pas : `--cache-none` et `--disable-smart-memory` font que ComfyUI
les diffuse depuis la RAM, et trois quantifications de 10,7 à 17,4 Go ont
donné le même pic à deux centièmes près. La conclusion tenait quand même,
mais pour la mauvaise raison — et une raison fausse se propage.

Et rien ne le dit. ROCm ne lève pas quand une allocation dépasse la VRAM :
il complète en mémoire système. Mesuré le 2026-08-27 sur l'attention à
16 384 jetons — 3 226 ms en débordement contre 187 ms sur la carte, pour un
résultat identique. Dix-sept fois le temps, aucune erreur, aucun journal.

Un rendu lancé pendant qu'une mission tourne ne produit donc pas un échec :
il produit une lenteur que personne n'attribue à la bonne cause. C'est
exactement la forme de défaut que ce dépôt passe son temps à défaire.

## Ce que ce module fait

Un verrou, un déchargement, et une vérification.

Le troisième est le seul qui compte vraiment. Décharger et *croire* que la
VRAM est libre serait reproduire l'erreur d'un cran plus haut : Ollama rend
`success: true` dès que la requête aboutit, pas quand la mémoire est
effectivement rendue. On relit donc le compteur.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

logger = logging.getLogger("hermes_os.studio.arbitrage")

#: Un seul locataire lourd à la fois. Le verrou est un objet de processus :
#: il protège contre deux rendus concurrents et contre un rendu lancé
#: pendant qu'une mission tient la carte, dans ce processus. Un script
#: lancé à côté n'est pas couvert — comme le registre de sessions ACP, et
#: pour la même raison, que `system.py` documente déjà.
_VERROU = threading.Lock()

#: Ce qu'un rendu prend réellement sur la carte, plus une marge.
#:
#: Défini **ici** et nulle part ailleurs. Il a d'abord existé en quatre
#: exemplaires — routes, file de nuit, atelier, outil MCP — et quatre
#: copies d'un même chiffre finissent par diverger ; celle qui se trompe
#: est toujours celle qu'on ne regarde pas.
#:
#: La valeur d'origine, 11,5 Gio, était le poids du fichier Q3_K_M. Le
#: raisonnement était faux : ComfyUI **diffuse** les couches depuis la RAM
#: (`--cache-none`, `--disable-smart-memory`), et le pic ne dépend donc pas
#: de la quantification. Mesuré le 2026-08-27 sur trois quantifications de
#: 10,7 à 17,4 Go : 7,59 / 7,61 / 7,59 Gio, et 7,75 sur les rendus de nuit.
#:
#: Réserver 11,5 quand il en faut 7,8 n'est pas prudent — c'est faux dans
#: l'autre sens, et la file refuserait des rendus qui tiendraient. C'est le
#: faux échec que ce dépôt traque autant que le faux succès.
BESOIN_RENDU_OCTETS = 9_663_676_416


def _carte_totale() -> int:
    """La mémoire de la carte de service, en octets ; 0 si elle n'a pas pu être lue."""
    try:
        from backend.runtime.resources import materiel

        carte = materiel.detecter().carte_de_service
        return int(carte.vram_totale or 0) if carte else 0
    except Exception:
        logger.debug("mémoire totale de la carte illisible", exc_info=True)
        return 0


def besoin_sur_cette_carte(octets: int, total: int) -> int:
    """Ce qu'un rendu réserve sur cette carte-ci.

    Les 9 Gio sont mesurés sur une carte de 16 : sur 8 Go, l'ordonnanceur ne pouvait jamais les accorder, et chaque rendu
    attendait ses quinze minutes avant d'échouer (2026-12-28). Le profil allégé charge ses modèles morceau par morceau et
    s'arrange de la place qu'il trouve : les deux tiers de la carte lui sont réservés, le reste va à l'écran.
    """
    if not total or octets <= total or octets > BESOIN_RENDU_OCTETS:
        return octets
    from backend.studio import profil_leger

    return total * 2 // 3 if profil_leger.actif() else octets


@dataclass
class Occupation:
    """Ce qui a été libéré, et ce que la carte porte encore."""

    obtenu: bool
    modeles_decharges: list[str] = field(default_factory=list)
    vram_avant: int = 0
    vram_apres: int = 0
    #: Vrai quand le déchargement a été demandé mais que la VRAM n'a pas
    #: baissé. L'appelant doit alors renoncer plutôt que de rendre : le
    #: rendu déborderait, sans le dire.
    liberation_douteuse: bool = False
    detail: str = ""

    @property
    def libere_octets(self) -> int:
        """Ce que le déchargement a rendu, en octets.

        `vram_avant` et `vram_apres` portent la VRAM **libre** : elle
        augmente quand on décharge. La première version soustrayait dans
        l'autre sens et rendait donc toujours zéro — un chiffre qui
        n'aurait jamais alerté personne, puisqu'il ressemble à « rien
        n'a été libéré », un état plausible.
        """
        return max(0, self.vram_apres - self.vram_avant)


def vram_libre_octets(sonde: Optional[Callable[[], int]] = None) -> int:
    """La VRAM libre, en octets, ou 0 si la mesure échoue.

    Zéro signifie « non mesuré », pas « rien de libre ». Les appelants
    doivent traiter les deux différemment — c'est la même règle que pour
    un axe non mesuré dans le catalogue de modèles.

    2026-11-14 : la sonde par défaut lisait `torch.cuda`, absent du venv de
    Hermes OS ; elle rendait toujours zéro, et aucun rendu n'a jamais été
    vérifié. Elle lit désormais le compteur physique de la carte (sysfs),
    la même source que l'admission des baux.
    """
    if sonde is not None:
        try:
            return int(sonde())
        except Exception:
            return 0
    try:
        from backend.runtime.resources.vram_physique import (occupation_physique_linux,
                                                             vram_total_linux)

        total, occupe = vram_total_linux(), occupation_physique_linux()
        if total and occupe is not None:
            return max(0, int(total) - int(occupe))
    except Exception:
        logger.debug("compteur physique de VRAM illisible", exc_info=True)
    return 0


#: Ce qu'un bail du Studio déclare à l'ordonnanceur : hors llama-server, donc
#: jamais en conflit de profil avec lui, mais compté sur la même carte.
RUNTIME_STUDIO = "comfyui"


#: (source, modèle, raison) du bail : ce que la barre d'état et le planning de la carte affichent.
RENDU = ("studio", "comfyui", "rendu ComfyUI du Studio")


def _prendre_bail(besoin_octets: int, attente_s: float, ordonnanceur: Any,
                  abandonner: Callable[[], bool] = lambda: False, pour: tuple[str, str, str] = RENDU) -> tuple[Any, str]:
    """Le bail GPU du rendu, ou la raison du refus.

    Avant le 2026-11-14, le Studio ne prenait qu'un verrou de son propre
    processus et déchargeait Ollama, absent de cette machine : un rendu
    pouvait partir pendant qu'une mission, Jarvis ou la Factory tenait la
    carte. C'est l'ordonnanceur des baux qui décide désormais, comme pour
    toute inférence (CLAUDE.md, « Aucune inférence sans bail »).
    """
    from backend.runtime.execution_lease import BailRefuse

    source, modele, raison = pour
    demande = dict(source=source, model=modele, task_type="rendu" if pour is RENDU else "essai",
                   runtime_id=RUNTIME_STUDIO, resource_bytes=int(besoin_octets), decideur=source, raison=raison)
    # D'abord sans attendre : si la carte n'est prise que par un llama-server que plus aucun bail ne tient,
    # attendre ne la rendra jamais. Le 2026-11-18, le relecteur de la nuit (Saluki 27B) restait chargé après
    # chaque plan, et le plan suivant attendait ses quinze minutes avant que le serveur ne soit arrêté.
    # Et par petites attentes : le 2026-12-26, la voix du briefing a demandé la carte pendant un tour de chat. Le tour fini,
    # son modèle restait chargé, et une seule longue attente ne revenait jamais voir que plus personne ne s'en servait.
    fin = time.monotonic() + attente_s
    dernier_essai = False
    while True:
        if abandonner():
            return None, "arrêté à la demande, en attendant la carte"
        reste = fin - time.monotonic()
        depuis = time.monotonic()
        try:
            return ordonnanceur.accorder(**demande, attente_s=5.0 if dernier_essai else max(0.0, min(reste, 5.0))), ""
        except BailRefuse as e:
            refus = f"bail refusé : {e}"
        if dernier_essai:
            return None, refus
        if reste > 5.0 and time.monotonic() - depuis < 1.0:
            time.sleep(1.0)  # refusé sans attendre (la voix écoute) : ne pas redemander en boucle serrée
        tenu = ordonnanceur.llama_server_tenu() is not None
        if time.monotonic() >= fin:
            if tenu:
                return None, refus
            dernier_essai = True
        if not tenu:
            # Un llama-server resté chargé que plus aucun bail ne tient (le dernier tour du chat, la relecture d'un plan) :
            # même règle que la voix de Jarvis, on le rend avant de renoncer.
            try:
                from backend.runtime.execution_lease import _executer
                from backend.runtime.llamacpp_server import get_llamacpp_server_manager

                _executer(get_llamacpp_server_manager().stop)
            except Exception:
                logger.warning("arrêt du llama-server inactif impossible", exc_info=True)


def _ordonnanceur_par_defaut() -> Any:
    from backend.runtime.execution_lease import get_execution_scheduler

    return get_execution_scheduler()


@contextmanager
def carte_reservee(
    besoin_octets: int,
    *,
    attente_max_s: float = 0.0,
    sonde_vram: Optional[Callable[[], int]] = None,
    sonde_residents: Optional[Callable[[], list[str]]] = None,
    decharge: Optional[Callable[[str], bool]] = None,
    pause_s: float = 2.0,
    ordonnanceur: Any = None,
    rendre: Optional[Callable[[], Any]] = None,
    abandonner: Callable[[], bool] = lambda: False,
    pour: tuple[str, str, str] = RENDU,
) -> Iterator[Occupation]:
    """Réserver la carte pour un travail lourd, et la rendre après.

    Trois étages : le verrou du processus (deux rendus du Studio ne se
    doublent pas), le bail de l'ordonnanceur (personne d'autre ne charge
    un modèle pendant le rendu), puis la vérification du compteur.

    `rendre` est appelé avant de libérer le bail : ComfyUI garde ses poids
    entre deux graphes, et un bail rendu sur une carte encore pleine
    laisserait le modèle suivant déborder sans erreur.

    `attente_max_s` à zéro signifie « ne pas attendre » : si un autre
    travail lourd tient le verrou, on renonce immédiatement plutôt que de
    faire patienter une requête d'interface. Un appelant de fond passe une
    valeur.

    `sonde_residents` et `decharge` ne servent plus qu'injectés : l'éviction
    des modèles résidents appartient à l'ordonnanceur des baux.
    """
    total = _carte_totale()
    besoin_octets = besoin_sur_cette_carte(besoin_octets, total)
    if total and besoin_octets > total:
        # Attendre n'y changera rien : le dire tout de suite, plutôt qu'au bout de quinze ou trente minutes.
        yield Occupation(obtenu=False, detail=(f"ce travail demande {besoin_octets / 2**30:.1f} Go de mémoire graphique, "
                                               f"cette carte en a {total / 2**30:.0f}"))
        return

    obtenu, fin_du_verrou = _VERROU.acquire(blocking=False), time.monotonic() + attente_max_s
    while not obtenu and time.monotonic() < fin_du_verrou and not abandonner():
        obtenu = _VERROU.acquire(timeout=min(2.0, max(0.1, fin_du_verrou - time.monotonic())))

    if not obtenu:
        yield Occupation(obtenu=False, detail="la carte est déjà réservée")
        return

    ordonnanceur = ordonnanceur or _ordonnanceur_par_defaut()
    bail = None
    try:
        bail, refus = _prendre_bail(besoin_octets, attente_max_s, ordonnanceur, abandonner, pour)
        if bail is None:
            yield Occupation(obtenu=False, detail=refus)
            return

        occupation = Occupation(obtenu=True)
        occupation.vram_avant = vram_libre_octets(sonde_vram)

        if occupation.vram_avant and occupation.vram_avant < besoin_octets and sonde_residents:
            liberer = decharge or (lambda _m: False)
            for modele in sonde_residents():
                if liberer(modele):
                    occupation.modeles_decharges.append(modele)
            if occupation.modeles_decharges:
                # Un déchargement rend la main avant que le pilote n'ait
                # rendu la mémoire : sans pause, la vérification lirait
                # l'état d'avant.
                time.sleep(pause_s)

        occupation.vram_apres = vram_libre_octets(sonde_vram)

        if occupation.vram_apres and occupation.vram_apres < besoin_octets:
            occupation.liberation_douteuse = True
            occupation.detail = (
                f"{occupation.vram_apres / 2**30:.2f} Gio libres, "
                f"{besoin_octets / 2**30:.2f} demandés"
            )
            logger.warning(
                "VRAM insuffisante pour le rendu : %s. Un rendu lancé "
                "malgré cela déborderait en mémoire système sans lever "
                "d'erreur.", occupation.detail,
            )

        yield occupation
    finally:
        if rendre is not None and bail is not None:
            try:
                rendre()
            except Exception:
                logger.warning("la carte n'a pas pu être rendue par ComfyUI", exc_info=True)
        if bail is not None:
            ordonnanceur.liberer(bail)
        _VERROU.release()


def _vram_par_fdinfo(pid: int, proc: str = "/proc") -> Optional[int]:
    """VRAM tenue par un processus, d'après le pilote, ou None.

    Un client DRM peut être ouvert par plusieurs descripteurs : on compte
    chaque `drm-client-id` une seule fois, sinon le même tampon est
    additionné autant de fois qu'il a de descripteurs.
    """
    import glob

    clients: dict[tuple[str, str], int] = {}
    for chemin in glob.glob(f"{proc}/{int(pid)}/fdinfo/*"):
        try:
            with open(chemin, encoding="utf-8", errors="replace") as f:
                champs = dict(l.split(":", 1) for l in f.read().splitlines() if ":" in l)
        except OSError:
            continue
        brut = champs.get("drm-memory-vram") or champs.get("drm-resident-vram")
        if not brut or "drm-client-id" not in champs:
            continue
        valeur, *unite = brut.split()
        facteur = {"KiB": 2**10, "MiB": 2**20, "GiB": 2**30}.get(unite[0] if unite else "", 1)
        cle = (champs.get("drm-pdev", "").strip(), champs["drm-client-id"].strip())
        clients[cle] = int(valeur) * facteur
    total = sum(clients.values())
    return total or None


def pic_gpu_du_processus(pid: int) -> Optional[int]:
    """Mémoire GPU dédiée détenue par un processus, en octets.

    Sous Linux, lu dans `/proc/<pid>/fdinfo` (compteur amdgpu par client
    DRM) ; sous Windows, par le compteur de performances. Au mieux. Le compteur nomme ses instances par
    pid — jamais par nom d'image — et une correspondance sur le nom ne
    trouve rien tout en rapportant « non mesurable » : c'est ainsi que la
    première version de cette méthode a échoué dans ce dépôt, côté
    `model_bench.py`.
    """
    if not sys.platform.startswith("win"):
        return _vram_par_fdinfo(pid)
    script = (
        "(Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage'"
        " -ErrorAction SilentlyContinue).CounterSamples |"
        f" Where-Object {{ $_.InstanceName -like 'pid_{pid}_*' }} |"
        " Measure-Object CookedValue -Sum |"
        " ForEach-Object { [long]$_.Sum }"
    )
    try:
        sortie = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=40, encoding="utf-8", errors="replace",
        ).stdout.strip()
        return int(sortie) if sortie.isdigit() and int(sortie) > 0 else None
    except Exception:
        return None
