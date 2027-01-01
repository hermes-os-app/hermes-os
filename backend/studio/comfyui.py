"""Le client de ComfyUI, vu depuis Hermes OS (HOS-190).

## Ce que ce module est

Un client HTTP, et rien d'autre. Il soumet un graphe, suit une file, relit
un historique. Il ne compose pas de graphe, ne choisit pas de modèle et
n'enchaîne pas d'étapes : c'est le travail de Hermes Agent, et la règle qui
prime sur tout dans ce dépôt interdit qu'une seconde boucle agentique
s'installe sur le chemin d'une mission.

## Pourquoi ComfyUI et pas une bibliothèque de diffusion

Parce qu'il est déjà là, monté et éprouvé sur ce matériel — ROCm natif,
`gfx1030`, avec les nœuds d'attention qui contournent l'absence de Flash.
Réimplémenter un pipeline de diffusion pour refaire ce qu'il fait déjà
serait le genre de travail que ce projet évite.

## Ce qui compte vraiment ici

La VRAM. ComfyUI ignore qu'un modèle de langage occupe la carte, et
réciproquement : les deux allouent jusqu'à ce que ROCm complète en mémoire
système, **sans lever d'erreur**. Mesuré le 2026-08-27, attention à 16 384
jetons : 3 226 ms en débordement contre 187 ms sur la carte, soit dix-sept
fois le temps pour un résultat identique.

C'est pourquoi ce client expose `pic_vram_octets()` et pourquoi
`backend/studio/arbitrage.py` existe. Un rendu qui réussit n'est pas un
rendu qui a tenu sur la carte.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from urllib import error, request

logger = logging.getLogger("hermes_os.studio.comfyui")

#: Au-delà de cette fraction de la VRAM, ROCm complète en mémoire système
#: sans rien dire. Ce n'est pas une marge de confort : c'est le seuil
#: au-dessus duquel un rendu qui « réussit » a en réalité débordé.
SEUIL_DEBORDEMENT = 0.985


@dataclass(frozen=True)
class EtatComfy:
    """Ce que le serveur dit de lui-même."""

    joignable: bool
    version: str = ""
    vram_totale: int = 0
    vram_libre: int = 0
    #: Les drapeaux de lancement. Lus et non supposés : `--use-quad-cross-
    #: attention` décide du pic mémoire, et le vérifier coûte un appel.
    arguments: tuple[str, ...] = ()
    detail: str = ""

    @property
    def attention_sub_quadratique(self) -> bool:
        return "--use-quad-cross-attention" in self.arguments


@dataclass
class Rendu:
    """Le résultat d'une soumission, mesures comprises."""

    identifiant: str
    acheve: bool = False
    duree_s: float = 0.0
    fichiers: list[str] = field(default_factory=list)
    erreur: str = ""
    #: Pic de mémoire GPU **dédiée** relevé sur le processus, en octets.
    #: Zéro quand la mesure n'a pas pu être prise — jamais confondu avec
    #: « n'a rien consommé ».
    pic_vram_octets: int = 0
    #: ComfyUI a manqué de VRAM puis s'est figé en déchargeant ses modèles :
    #: le service a dû être relancé pour rendre la carte.
    bloque: bool = False

    def a_deborde(self, vram_totale: int) -> bool:
        """Le rendu est-il passé par la mémoire système ?

        Rend False quand le pic n'a pas pu être mesuré : affirmer
        « n'a pas débordé » sans l'avoir vu serait exactement le genre de
        succès sur parole que ce projet refuse. L'appelant doit tester
        `pic_vram_octets` avant de croire ce booléen.
        """
        if not self.pic_vram_octets or not vram_totale:
            return False
        return self.pic_vram_octets > vram_totale * SEUIL_DEBORDEMENT


def _refuser_si_eteint(base: str) -> None:
    """Sous Windows, essayer un port fermé coûte deux secondes ; la table des ports répond en quelques millisecondes."""
    if not sys.platform.startswith("win"):
        return
    from urllib.parse import urlsplit

    adresse = urlsplit(base)
    if adresse.hostname in ("127.0.0.1", "localhost") and pid_du_serveur(adresse.port or 80) is None:
        raise ConnectionRefusedError("ComfyUI n'est pas démarré")


def chemins_de_l_hote(graphe: dict, separateur: str = os.sep) -> dict:
    """Le graphe, avec les sous-dossiers de modèles écrits comme ComfyUI les liste : « a\\b.gguf » sous Windows, où « a/b.gguf » est refusé."""
    if separateur == "/":
        return graphe
    modele = (".safetensors", ".gguf", ".pth", ".ckpt")
    return {i: {**n, "inputs": {c: v.replace("/", separateur) if isinstance(v, str) and v.lower().endswith(modele) else v for c, v in n.get("inputs", {}).items()}}
            for i, n in graphe.items()}


class ComfyUI:
    """Le serveur de génération, joignable ou non."""

    def __init__(self, base: str = "http://127.0.0.1:8188",
                 delai: float = 30.0) -> None:
        self.base = base.rstrip("/")
        self.delai = delai

    # ── Transport ────────────────────────────────────────────────────

    def _lire(self, chemin: str, delai: Optional[float] = None) -> Any:
        _refuser_si_eteint(self.base)
        with request.urlopen(self.base + chemin,
                             timeout=delai or self.delai) as r:
            return json.loads(r.read().decode("utf-8"))

    def _poster(self, chemin: str, corps: dict) -> Any:
        _refuser_si_eteint(self.base)
        req = request.Request(
            self.base + chemin, data=json.dumps(corps).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        with request.urlopen(req, timeout=self.delai) as r:
            return json.loads(r.read().decode("utf-8"))

    # ── État ─────────────────────────────────────────────────────────

    def etat(self) -> EtatComfy:
        """Joignable, et dans quelle configuration.

        Ne lève pas : un Studio Center doit pouvoir afficher « ComfyUI
        n'est pas démarré » plutôt que planter, exactement comme le
        Runtime Center le fait pour Ollama.
        """
        try:
            d = self._lire("/system_stats", delai=8)
        except (error.URLError, OSError, ValueError) as e:
            return EtatComfy(joignable=False, detail=str(e)[:160])

        systeme = d.get("system") or {}
        appareils = d.get("devices") or [{}]
        premier = appareils[0]
        return EtatComfy(
            joignable=True,
            version=str(systeme.get("comfyui_version") or ""),
            vram_totale=int(premier.get("vram_total") or 0),
            vram_libre=int(premier.get("vram_free") or 0),
            arguments=tuple(str(a) for a in (systeme.get("argv") or [])),
        )

    def dossier_sortie(self) -> str:
        """Où ComfyUI écrit réellement, ou "" si on ne peut pas le savoir.

        Lu dans les arguments de lancement et non supposé : ce serveur
        écrit sur `E:` par `--output-directory`, et supposer
        `<comfy>/output` renverrait un chemin qui existe mais où rien
        n'arrive jamais — la pire des deux erreurs possibles.
        """
        args = self.etat().arguments
        try:
            return str(args[args.index("--output-directory") + 1])
        except (ValueError, IndexError):
            return ""

    def modeles(self, genre: str) -> list[str]:
        """Les fichiers qu'un chargeur voit, par genre.

        `genre` est le nom du champ dans le schéma du nœud —
        `unet_name`, `clip_name`, `vae_name`, `ckpt_name`. Sert au Studio
        Center pour proposer ce qui existe au lieu d'un champ libre où
        l'on se trompe de nom.

        `ckpt_name` manquait, et c'est pour cela que SDXL — installé,
        mesuré, fonctionnel — n'apparaissait nulle part dans l'écran : un
        modèle d'image est un *checkpoint*, pas un `unet`.
        """
        # 2026-12-11 : les graphes du Studio chargent H3 et Krea 2 par OTUNetLoaderW8A8 (int8), que la liste ne lisait
        # pas : « diffusion » revenait vide avec douze modèles sur le disque. Chaque chargeur est lu, l'union est rendue.
        noeuds = {
            "unet_name": ("OTUNetLoaderW8A8", "UnetLoaderGGUF", "UNETLoader"),
            "clip_name": ("CLIPLoaderGGUF",),
            "vae_name": ("VAELoader",),
            "ckpt_name": ("CheckpointLoaderSimple",),
        }
        vus: list[str] = []
        for noeud in noeuds.get(genre, ()):
            try:
                # 5 s, pas 15 : `/studio/models` en lit plusieurs à la suite, et un ComfyUI figé
                # (2026-11-18) tenait l'écran une minute.
                d = self._lire(f"/object_info/{noeud}", delai=5)
                champ = list(d.values())[0]["input"]["required"][genre][0]
            except Exception:
                logger.debug("schéma %s illisible", noeud, exc_info=True)
                continue
            if isinstance(champ, list):
                vus += [str(x) for x in champ if str(x) not in vus]
        return vus

    def file(self) -> dict[str, int]:
        try:
            d = self._lire("/queue", delai=10)
            return {
                "en_cours": len(d.get("queue_running") or []),
                "en_attente": len(d.get("queue_pending") or []),
            }
        except Exception:
            return {"en_cours": 0, "en_attente": 0}

    # ── Soumission ───────────────────────────────────────────────────

    def soumettre(self, graphe: dict) -> str:
        """Déposer un graphe et rendre son identifiant.

        Lève sur refus, en portant le message du serveur : un graphe mal
        formé produit une explication précise que l'appelant doit voir,
        pas un identifiant vide qu'il croira valide.
        """
        try:
            rep = self._poster("/prompt", {"prompt": chemins_de_l_hote(graphe)})
        except error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:800]
            raise ValueError(f"graphe refusé : {detail}") from e

        identifiant = rep.get("prompt_id")
        if not identifiant:
            raise ValueError(f"pas d'identifiant rendu : {json.dumps(rep)[:300]}")
        return str(identifiant)

    def attendre(self, identifiant: str, *, minutes: float = 45.0,
                 periode: float = 5.0,
                 sonde_vram=None,
                 silence_max_s: float = 60.0,
                 occupe_max_s: float = 900.0,
                 apres_oom_max_s: float = 120.0,
                 interruption_max_s: float = 120.0) -> Rendu:
        """Suivre un rendu jusqu'à son terme.

        `sonde_vram` est appelée à chaque tour et doit rendre les octets
        de mémoire GPU dédiée du processus, ou None. Elle est injectée
        plutôt que codée ici parce qu'elle est propre à Windows, et
        qu'un test doit pouvoir la remplacer.

        Trois issues avant la limite, parce que le bail du Studio attend
        ce retour : le 2026-11-15, un GPU Hang a laissé la carte réservée
        jusqu'au redémarrage du backend (90 min prévues). Un serveur muet
        plus de `silence_max_s`, ou un rendu absent à la fois de la file et
        de l'historique deux tours de suite, est un échec, pas une attente.

        Quatrième issue (2026-11-18) : après un « CUDA out of memory »,
        ComfyUI journalise « Got an OOM, unloading all loaded models. » et
        peut rester figé dans ce déchargement. Il répond encore, le rendu
        reste « en cours » : ni le silence ni la disparition ne le voyaient,
        et le Studio attendait sa limite (le 2026-11-16, il a fallu
        redémarrer ComfyUI à la main). Un OOM journalisé sans issue dans les
        `apres_oom_max_s` qui suivent est un échec, et le service est relancé
        pour rendre la carte.

        Muet n'est pas mort (2026-11-18) : pendant une purge mémoire de LTX,
        le fil principal de ComfyUI attend le verrou mémoire et ne répond
        plus, parfois plusieurs minutes, puis le rendu reprend. Le Studio le
        tuait à 60 s : trois plans perdus en une nuit. Un serveur planté
        **refuse** la connexion (`silence_max_s`) ; un serveur occupé laisse
        la requête **expirer**, et il a `occupe_max_s`.
        """
        t0 = time.time()
        rendu = Rendu(identifiant=identifiant)
        limite = t0 + minutes * 60
        # Lu une fois, avant la boucle : c'est un appel HTTP, et il ne
        # change pas pendant un rendu.
        racine = self.dossier_sortie()
        muet_depuis: Optional[float] = None
        introuvable = 0

        while time.time() < limite:
            if sonde_vram is not None:
                v = sonde_vram()
                if v:
                    rendu.pic_vram_octets = max(rendu.pic_vram_octets, int(v))

            time.sleep(periode)
            try:
                hist = self._lire(f"/history/{identifiant}", delai=15)
            except Exception as e:
                muet_depuis = muet_depuis or time.time()
                tolere = occupe_max_s if _expire(e) else silence_max_s
                if time.time() - muet_depuis >= tolere:
                    rendu.erreur = (f"ComfyUI ne répond plus depuis {tolere:.0f} s "
                                    "(plantage du serveur ou de la carte ?)")
                    break
                continue
            muet_depuis = None

            entree = hist.get(identifiant)
            if not entree:
                # Un serveur redémarré après un plantage répond, mais ne
                # connaît plus le rendu : l'attendre serait attendre la limite.
                if self._dans_la_file(identifiant) is False:
                    introuvable += 1
                    if introuvable >= 2:
                        rendu.erreur = "ComfyUI ne connaît plus ce rendu (serveur redémarré ?)"
                        break
                else:
                    introuvable = 0
                if self._fige_apres_oom(rendu, t0, apres_oom_max_s):
                    break
                continue
            introuvable = 0
            etat = entree.get("status") or {}
            if etat.get("completed"):
                rendu.acheve = True
                rendu.fichiers = _fichiers_de(entree, racine)
                break
            if etat.get("status_str") == "error":
                rendu.erreur = _erreur_de(etat)
                break
            if self._fige_apres_oom(rendu, t0, apres_oom_max_s):
                break

        if not rendu.acheve and not rendu.erreur:
            self._abandonner(identifiant, rendu, minutes, interruption_max_s, periode)
        rendu.duree_s = round(time.time() - t0, 1)
        return rendu

    def _abandonner(self, identifiant: str, rendu: Rendu, minutes: float,
                    interruption_max_s: float, periode: float) -> None:
        """Limite atteinte : arrêter le rendu avant que le bail ne rende la carte.

        Le 2026-11-18, un rendu LTX abandonné à 90 min tenait encore 16,9 Go dans ComfyUI (FILM, une paire d'images
        par minute) quand le Studio a rendu la carte : le modèle suivant aurait débordé. `/interrupt` n'est lu
        qu'entre deux pas d'un nœud, et ce soir-là il n'avait rien arrêté en deux minutes : passé
        `interruption_max_s`, le service est relancé, comme après un OOM figé.
        """
        self.interrompre()
        fin = time.time() + interruption_max_s
        while time.time() < fin:
            if self._dans_la_file(identifiant) is False:
                rendu.erreur = f"non achevé après {minutes:.0f} min ; rendu interrompu"
                return
            time.sleep(min(periode, 5.0))
        rendu.bloque = True
        rendu.erreur = (f"non achevé après {minutes:.0f} min, et ComfyUI ne s'arrêtait pas ; "
                        + ("service relancé" if self.relancer() else "relance du service impossible, à redémarrer à la main"))

    def _dans_la_file(self, identifiant: str) -> Optional[bool]:
        """Le rendu est-il en cours ou en attente ? None si la file est illisible."""
        try:
            d = self._lire("/queue", delai=10)
        except Exception:
            return None
        for entree in (d.get("queue_running") or []) + (d.get("queue_pending") or []):
            if isinstance(entree, (list, tuple)) and len(entree) > 1 and entree[1] == identifiant:
                return True
        return False

    def _fige_apres_oom(self, rendu: Rendu, t0: float, apres_oom_max_s: float) -> bool:
        oom = self.oom_journalise_depuis(t0)
        if oom is None or time.time() - oom < apres_oom_max_s:
            return False
        rendu.bloque = True
        rendu.erreur = ("ComfyUI a manqué de mémoire sur la carte puis s'est figé en déchargeant ses modèles ; "
                        + ("service relancé" if self.relancer() else "relance du service impossible, à redémarrer à la main"))
        return True

    def oom_journalise_depuis(self, depuis: float) -> Optional[float]:
        """Instant du premier « Got an OOM » journalisé par ComfyUI après `depuis`, ou None.

        Le journal se lit par `/internal/logs/raw` (horodatage ISO local) ;
        illisible, il ne prouve rien : None.
        """
        try:
            d = self._lire("/internal/logs/raw", delai=10)
        except Exception:
            return None
        for e in (d.get("entries") or []) if isinstance(d, dict) else []:
            if "Got an OOM" not in str(e.get("m", "")):
                continue
            try:
                t = datetime.fromisoformat(str(e.get("t"))).timestamp()
            except ValueError:
                continue
            if t >= depuis:
                return t
        return None

    def relancer(self, seulement_s_il_tourne: bool = False) -> bool:
        """Redémarrer le service ComfyUI : seul moyen de rendre une carte retenue par un serveur figé.

        `seulement_s_il_tourne` : un ComfyUI arrêté le reste (`try-restart`) ; seul le geste de
        l'opérateur le démarre.
        """
        unite = os.environ.get("HERMES_OS_COMFYUI_UNIT", "").strip() or "hermes-os-comfyui.service"
        verbe = "try-restart" if seulement_s_il_tourne else "restart"
        if os.name == "nt":
            return self._relancer_windows(seulement_s_il_tourne)
        try:
            r = subprocess.run(["systemctl", "--user", verbe, unite], capture_output=True, timeout=120)
        except Exception:
            logger.warning("relance de %s impossible", unite, exc_info=True)
            return False
        if r.returncode != 0:
            logger.warning("relance de %s : %s", unite, r.stderr.decode(errors="replace")[:200])
        return r.returncode == 0

    @staticmethod
    def _relancer_windows(seulement_s_il_tourne: bool) -> bool:
        """La tâche planifiée posée par `installer.studio_windows` tient lieu de service."""
        def tache(verbe: str) -> int:
            return subprocess.run(["schtasks", verbe, "/tn", r"\HermesOS\comfyui"], capture_output=True, timeout=60).returncode

        if seulement_s_il_tourne and pid_du_serveur() is None:
            return False  # arrêté, il le reste ; inutile d'attendre qu'il réponde
        tache("/end")
        # L'arrêt est demandé, pas constaté : l'ancien serveur répondait encore un instant, passait pour le nouveau, et le plan suivant de
        # la file échouait sur « ComfyUI n'est pas démarré » (2026-12-28).
        fin = time.time() + 30
        while pid_du_serveur() is not None and time.time() < fin:
            time.sleep(0.5)
        return tache("/run") == 0

    def interrompre(self) -> bool:
        try:
            self._poster("/interrupt", {})
            return True
        except Exception:
            return False

    def liberer(self, joignable_max_s: float = 90.0, periode: float = 1.0) -> bool:
        """Rendre la mémoire que le processus retient encore, en relançant le service.

        ComfyUI garde ses poids et ses tampons entre deux graphes — c'est
        voulu, ça évite de recharger un modèle à chaque rendu. Mais quand
        on enchaîne des essais **de mesure**, l'occupation s'accumule :
        deux essais de calibration consécutifs ont vu 19,29 puis
        25,64 Gio déjà alloués sur une carte de 15,98 Gio, si bien que le
        second débordait pour une raison étrangère à ce qu'il mesurait.

        Ce n'est plus `/free` (2026-11-18) : avec la VRAM dynamique, le
        déchargement défait les projections mémoire une à une, et après un
        rendu LTX il a tenu ComfyUI plus de 25 min dans `munmap`, sans
        répondre à rien. Le plan suivant d'une nuit aurait échoué sur
        « ComfyUI ne répond plus ». Un redémarrage rend tout en moins de
        25 s : la sortie du processus défait sa mémoire d'un bloc.

        Un rendu en cours ou en attente n'est jamais tué : rien n'est
        relancé. Un ComfyUI muet est relancé, c'est ce qu'il lui faut ;
        un ComfyUI arrêté le reste.
        """
        try:
            d = self._lire("/queue", delai=10)
            if d.get("queue_running") or d.get("queue_pending"):
                return False
        except Exception:
            pass
        return self.relancer_et_attendre(joignable_max_s, periode, seulement_s_il_tourne=True)

    def relancer_et_attendre(self, joignable_max_s: float = 90.0, periode: float = 1.0,
                             seulement_s_il_tourne: bool = False) -> bool:
        """Relancer le service, puis attendre qu'il réponde : rendu par systemd, il charge encore ses nœuds."""
        if not self.relancer(seulement_s_il_tourne):
            return False
        fin = time.time() + joignable_max_s
        while time.time() < fin:
            try:
                self._lire("/queue", delai=5)
                return True
            except Exception:
                time.sleep(periode)
        return False


def _expire(e: BaseException) -> bool:
    """Une requête restée sans réponse (serveur occupé), pas refusée (serveur mort)."""
    raison = getattr(e, "reason", e)
    return isinstance(raison, (TimeoutError, socket.timeout)) or "timed out" in str(raison)


def _erreur_de(etat: dict) -> str:
    """Le message d'erreur de ComfyUI, et le nœud qui l'a levé.

    La première version sérialisait `messages` entier et le coupait à
    600 caractères. Or ce tableau commence par `execution_start` et
    `execution_cached` : la coupe tombait donc **avant**
    `exception_message`, et l'appelant lisait un horodatage là où
    ComfyUI disait « CUDA out of memory ... VAEDecode ». Le journal
    portait la réponse et la rendait illisible.
    """
    for entree in (etat.get("messages") or []):
        if not (isinstance(entree, (list, tuple)) and len(entree) == 2):
            continue
        nom, corps = entree
        if nom != "execution_error" or not isinstance(corps, dict):
            continue
        noeud = corps.get("node_type") or "?"
        rang = corps.get("node_id")
        message = str(corps.get("exception_message") or "").strip()
        return f"{noeud}#{rang} : {message}"[:900]
    # Un rendu interrompu n'a pas d'`execution_error` : l'écran affichait le JSON brut
    # de l'historique (2026-11-16).
    for entree in (etat.get("messages") or []):
        if (isinstance(entree, (list, tuple)) and len(entree) == 2
                and entree[0] == "execution_interrupted" and isinstance(entree[1], dict)):
            noeud = entree[1].get("node_type") or "?"
            return f"rendu interrompu pendant {noeud}#{entree[1].get('node_id')}"
    return json.dumps(etat)[:600]


def en_demarrage() -> bool:
    """Lancé, il charge encore ses nœuds, une à deux minutes la première fois : ni prêt, ni arrêté. Lu sur sa tâche planifiée (4 : en cours)."""
    if os.name != "nt" or pid_du_serveur() is not None:
        return False
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        planificateur = win32com.client.Dispatch("Schedule.Service")
        planificateur.Connect()
        return planificateur.GetFolder("\\HermesOS").GetTask("comfyui").State == 4
    except Exception:  # noqa: BLE001 - une lecture ratée laisse l'écran dire « arrêté », comme avant
        return False


def pid_du_serveur(port: int = 8188) -> Optional[int]:
    """Le processus qui sert ComfyUI, ou None.

    Cherché par le **port qu'il écoute** et non par son nom d'image : le
    serveur tourne sous `python.exe`, comme cinq autres processus de cette
    machine. C'est la leçon du compteur GPU, qui nomme ses instances par
    pid parce qu'un nom d'image ne distingue rien.

    `/system_stats` ne le donne pas — vérifié, la clé n'existe pas. Le
    port, lui, désigne sans ambiguïté celui qui répond aux requêtes, ce
    qu'une correspondance sur la ligne de commande ne garantit pas.

    Une seule implémentation, appelée par les routes comme par la file de
    nuit : deux lectures du même fait finissent par diverger, et celle qui
    se trompe est toujours celle qu'on ne regarde pas.
    """
    if importlib.util.find_spec("psutil"):  # sous Windows aussi : le PowerShell plus bas prend deux à quatre secondes
        # Défaut 7 du 2026-11-15 : sous Linux, l'écran disait « ComfyUI
        # n'écoute pas » pendant un rendu. Même principe, par le port.
        try:
            import psutil

            for c in psutil.net_connections(kind="tcp"):
                if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == int(port) and c.pid:
                    return int(c.pid)
        except Exception:
            logger.debug("port %s illisible", port, exc_info=True)
        return None
    script = (f"(Get-NetTCPConnection -LocalPort {int(port)} -State Listen"
              " -ErrorAction SilentlyContinue | Select-Object -First 1)"
              ".OwningProcess")
    try:
        sortie = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace",
        ).stdout.strip()
        return int(sortie) if sortie.isdigit() else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _fichiers_de(entree: dict, racine: str = "") -> list[str]:
    """Les fichiers produits, tous nœuds de sortie confondus.

    Chemins **absolus** quand `racine` est donnée. L'historique de ComfyUI
    ne rend que `{filename, subfolder, type}` — trois morceaux dont aucun
    ne désigne un fichier ouvrable. La première version ne gardait que
    `filename`, et le relecteur recevait donc `rue_sodium_00001_.mp4` :
    aucune image n'en sortait, et le plan finissait `indetermine` alors
    que le rendu était bon.

    Ce défaut-là n'a rien cassé — c'est ce qui le rend intéressant. La
    file a dit « je n'ai pas pu vérifier » au lieu de « c'est réussi »,
    ce qui est exactement le comportement voulu, et c'est pourquoi il
    fallait lire le rapport pour le voir.
    """
    fichiers: list[str] = []
    for sortie in (entree.get("outputs") or {}).values():
        for lot in sortie.values():
            if not isinstance(lot, list):
                continue
            for element in lot:
                if not isinstance(element, dict) or not element.get("filename"):
                    continue
                if element.get("type") == "input":
                    # `LoadVideo` liste la vidéo qu'il lit parmi ses sorties : le rapport d'un agrandissement
                    # citait en premier un fichier qui n'existe pas sous les générations (2026-12-10).
                    continue
                morceaux = [racine] if racine else []
                if element.get("subfolder"):
                    morceaux.append(str(element["subfolder"]))
                morceaux.append(str(element["filename"]))
                fichiers.append(os.path.join(*morceaux) if len(morceaux) > 1
                                else morceaux[0])
    return fichiers
