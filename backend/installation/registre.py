"""La liste de ce qui s'installe : à quoi ça sert, ce que ça pèse, sous quelle licence, et comment on sait que ça marche."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from backend.installation import agent, carte, essais, principal
from backend.installation.commandes import SANS_FENETRE, AttenteRedemarrage, AttenteUtilisateur, InstallationEchouee, executer, winget

Noter = Callable[[str], None]
Avancer = Callable[[int, int], None]


@dataclass(frozen=True)
class Element:
    id: str
    nom: str
    sert_a: str
    groupe: str  # "modele", "outil" ou "guide"
    present: Callable[[], bool]
    installer: Optional[Callable[[Noter, Avancer], None]] = None
    essai: Optional[Callable[[Noter], Awaitable[str]]] = None
    octets: int = 0
    licence: str = ""
    lien: str = ""
    memoire: str = ""
    #: Pourquoi ce PC ne peut pas l'avoir ; vide s'il peut.
    impossible: str = ""
    #: L'écran du cockpit où finir le réglage : `[vue, paramètre]`.
    page: tuple[str, str] = ("", "")
    #: À confirmer en plus de la licence, mot pour mot.
    condition: str = ""
    retirer: Optional[Callable[[], None]] = None
    #: Il tourne par llama.cpp : sous Linux, le moteur se pose avant lui s'il manque.
    moteur: bool = False


def _docker(*mots: str, delai: float = 30) -> int:
    try:
        return subprocess.run(["docker", *mots], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=delai, creationflags=SANS_FENETRE).returncode
    except (OSError, subprocess.TimeoutExpired):
        return 127


def _atelier() -> Any:
    import importlib.util

    from installer.systeme import RACINE

    spec = importlib.util.spec_from_file_location("atelier_docker", RACINE / "packaging" / "windows" / "atelier_docker.py")
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


#: Ce que `sc query` rend pour un service inconnu de Windows.
SERVICE_ABSENT = 1060
#: La clé que Windows garde tant qu'un composant installé attend le redémarrage ; lisible sans droits d'administration.
REDEMARRAGE_ATTENDU = r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending"


def _docker_desktop() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe"


def _outils_windows(noter: Noter) -> None:
    """WSL et Docker Desktop par `packaging/windows/outils.ps1`, celui de l'installeur : Windows demande l'accord une seule fois.

    Docker s'ouvrait sans jamais arriver à « Engine running » quand WSL manquait, et rien ne le disait (2026-12-28)."""
    import tempfile

    from installer.systeme import RACINE
    from installer.windows import _litteral, commande_powershell

    def lire(*mots: str) -> tuple[int, str]:
        try:
            r = subprocess.run(list(mots), capture_output=True, timeout=60, creationflags=SANS_FENETRE)
            return r.returncode, r.stdout.decode("utf-8", errors="replace").strip()
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""

    # Une fois un hyperviseur lancé, le processeur ne dit plus si le BIOS l'autorise : sa présence suffit.
    code, dit = lire("powershell", "-NoProfile", "-NonInteractive", "-Command", "(Get-CimInstance Win32_ComputerSystem).HypervisorPresent -or "
                     "(Get-CimInstance Win32_Processor | Select-Object -First 1).VirtualizationFirmwareEnabled")
    if not code and dit == "False":
        raise AttenteRedemarrage("la virtualisation est éteinte dans le BIOS de ce PC, et Docker ne démarre pas sans elle")
    if _docker_desktop().is_file() and not lire("wsl.exe", "--status")[0]:
        # WSL se dit prêt dès qu'il est posé, mais la machine virtuelle dont Docker a besoin n'arrive qu'au redémarrage : jusque-là, son service
        # n'existe pas. Docker était lancé quand même, attendu cinq minutes, puis abandonné sans être repris après le redémarrage (2027-01-01).
        # Là où Hyper-V servait déjà, ce service existe d'avance : Windows dit alors lui-même qu'il attend un redémarrage.
        if lire("sc.exe", "query", "vmcompute")[0] != SERVICE_ABSENT and lire("reg.exe", "query", REDEMARRAGE_ATTENDU)[0]:
            return
        if lire("powershell", "-NoProfile", "-NonInteractive", "-Command",
                "(Get-CimInstance Win32_OptionalFeature -Filter \"Name='VirtualMachinePlatform'\").InstallState")[1] == "1":
            raise AttenteRedemarrage("WSL et Docker sont installés : redémarre Windows, la suite reprendra seule")
    noter("WSL et Docker Desktop : Windows va demander ton accord dans une fenêtre")
    with tempfile.TemporaryDirectory(prefix="hermes-outils-") as temp:
        sortie = Path(temp) / "outils.txt"
        script = RACINE / "packaging" / "windows" / "outils.ps1"
        arguments = f'-NoProfile -ExecutionPolicy Bypass -File "{script}" -Sortie "{sortie}" -Compte "{os.environ.get("USERDOMAIN", ".")}\\{os.environ.get("USERNAME", "")}"'
        executer(commande_powershell(f"Start-Process powershell -Verb RunAs -Wait -ArgumentList {_litteral(arguments)}"), noter)
        lignes = sortie.read_text(encoding="utf-8-sig").splitlines() if sortie.is_file() else []
    if not lignes:
        raise AttenteUtilisateur("Windows n'a pas reçu ton accord : réessaie, puis réponds « Oui » dans sa fenêtre")
    if rate := [ligne.split("|", 2)[-1] for ligne in lignes if ligne.startswith("echec|")]:
        raise InstallationEchouee("WSL ou Docker Desktop ne s'est pas installé : " + " ; ".join(rate))
    if any(ligne.startswith("redemarrer|") for ligne in lignes):
        raise AttenteRedemarrage("WSL et Docker sont installés : redémarre Windows, la suite reprendra seule")


#: Le nom du paquet, quand ce n'est pas « docker ».
_PAQUET_DOCKER = {"apt": "docker.io", "dnf": "moby-engine"}


def _manque_a_docker_linux(prise: Path = Path("/var/run/docker.sock")) -> str:
    """Ce qu'il manque et la commande qui le règle. « Lance Docker » s'affichait aussi là où il n'était pas installé (2026-12-31)."""
    import shutil

    from installer.systeme import gestionnaire

    droits = "sudo usermod -aG docker $USER"
    if shutil.which("docker") is None:
        gestion = gestionnaire()
        poser = {"pacman": "sudo pacman -S --needed", "apt": "sudo apt install", "dnf": "sudo dnf install", "zypper": "sudo zypper install"}.get(gestion)
        if poser is None:
            return "Docker n'est pas installé sur ce PC : installe-le depuis https://docs.docker.com/engine/install/, puis réessaie"
        return (f"Docker n'est pas installé. Dans un terminal : « {poser} {_PAQUET_DOCKER.get(gestion, 'docker')} && sudo systemctl enable --now docker "
                f"&& {droits} », puis redémarre le PC")
    if prise.exists() and not os.access(prise, os.W_OK):
        # Le service d'Hermes OS garde ses droits d'avant tant que la session de l'utilisateur vit : fermer la fenêtre ne suffit pas toujours.
        return f"ton compte n'a pas le droit d'employer Docker. Dans un terminal : « {droits} », puis redémarre le PC"
    return "Docker est arrêté. Dans un terminal : « sudo systemctl enable --now docker », puis réessaie"


def installer_docker(noter: Noter, avancer: Avancer) -> None:
    from installer.systeme import RACINE

    if _docker("info"):
        if sys.platform != "win32":
            manque = _manque_a_docker_linux() if sys.platform == "linux" else ""
            if "redémarre le PC" in manque:
                raise AttenteRedemarrage(manque)
            raise AttenteUtilisateur(manque or "lance Docker sur cette machine, puis réessaie")
        _outils_windows(noter)
        subprocess.Popen([str(_docker_desktop())])
        noter("Docker démarre ; la première fois, il te demande d'accepter ses conditions")
        fin = time.monotonic() + 300
        while _docker("info"):
            if time.monotonic() > fin:
                raise AttenteUtilisateur("ouvre Docker Desktop, accepte ses conditions, attends « Engine running », puis réessaie")
            time.sleep(5)
    executer([sys.executable, str(RACINE / "packaging" / "windows" / "atelier_docker.py")], noter)


async def _essai_docker(noter: Noter) -> str:
    if not await asyncio.to_thread(_atelier().ecrit_sur_le_disque):
        raise InstallationEchouee("le conteneur n'écrit pas sur ton disque : Docker Desktop, Settings, Resources, File sharing, ajoute ton dossier personnel")
    return "un conteneur a écrit un fichier, relu sur ton disque"


# ── Obsidian ─────────────────────────────────────────────────────────────

ACCUEIL = """# Hermes OS

Hermes OS range ici ce qu'il apprend : notes de projets, décisions, résumés. Tu peux tout lire et tout modifier.

Tes autres coffres ne sont jamais modifiés. Pour qu'Hermes OS les lise : Mémoire, Coffres, « Relier ».
"""


def _obsidian() -> Optional[Path]:
    candidats = [Path(os.environ[c]) / s for c, s in (("LOCALAPPDATA", "Programs/Obsidian/Obsidian.exe"), ("LOCALAPPDATA", "Obsidian/Obsidian.exe"),
                                                       ("ProgramFiles", "Obsidian/Obsidian.exe")) if os.environ.get(c)]
    trouve = next((c for c in candidats if c.is_file()), None) or shutil.which("obsidian")
    return Path(trouve) if trouve else None


def _coffre() -> Path:
    from backend.knowledge.vaults import RegistreVaults

    return RegistreVaults().hermes().racine


def installer_obsidian(noter: Noter, avancer: Avancer) -> None:
    if _obsidian() is None:
        if sys.platform != "win32":
            raise AttenteUtilisateur("installe Obsidian avec le gestionnaire de paquets de ce système, puis réessaie")
        winget("Obsidian.Obsidian", noter)
    coffre = _coffre()
    if not coffre.is_dir() or not any(coffre.iterdir()):
        coffre.mkdir(parents=True, exist_ok=True)
        (coffre / "Accueil.md").write_text(ACCUEIL, encoding="utf-8")
        noter(f"Coffre créé : {coffre}")
    noter(f"Dans Obsidian : « Ouvrir un dossier comme coffre », puis {coffre}")


async def _essai_voix(autre: str) -> str:
    # L'une dit, l'autre écrit : il faut les deux. Seule, la première installée échouait toujours dans l'offre complète (2026-12-25).
    from installer import petits_modeles as pm

    p = next(x for x in pm.PETITS if x.id == autre)
    if not pm.present(p):
        raise AttenteUtilisateur(f"installé ; il s'essaie avec {p.nom}")
    return await essais.voix()


async def _agent_sans_modele(noter: Noter) -> str:
    # « Prêt » n'est dit que d'une mission réussie : sur un Windows sans carte, l'agent l'était sans avoir rien fait (2026-12-25).
    raise AttenteUtilisateur("installé, mais sa mission d'essai demande un modèle principal, que cette carte ne fait pas tourner")


#: Leur propre programme, pas llama.cpp.
SANS_MOTEUR = frozenset({"ecoute", "parole", "decide"})


def assurer_le_moteur(noter: Noter, *, avec_carte: bool = False) -> None:
    """Avant tout téléchargement de modèle : sans moteur, 1,85 Go arrivaient pour rien dans un Linux neuf (2026-12-31)."""
    from backend.runtime.moteur import CPU
    from installer.moteurs_linux import assurer

    if sys.platform == "win32":
        from installer.moteurs_windows import suivre_la_carte

        return suivre_la_carte(noter)
    m = assurer(noter)
    if avec_carte and m is not None and m.backend == CPU:
        raise AttenteUtilisateur("le moteur ne voit pas ta carte graphique : installe son pilote Vulkan (paquet « mesa-vulkan-drivers » ou celui de NVIDIA), puis réessaie")


#: Chaque petit modèle dort derrière un port que systemd tient ouvert (`packaging/omarchy/hermes-os-*.socket`).
PORTS = {"embedding": 8095, "resume": 8096, "decide": 8099}


def ouvrir_le_port(id_: str, noter: Noter) -> None:
    """Sous Linux, le modèle arrivait et rien n'allumait sa socket : seul un préréglage choisi à la main le faisait. Sur un Ubuntu neuf,
    Granite était dit « en échec », et la recherche par le sens, le résumé et le routage ne répondaient jamais (2027-01-01)."""
    from backend.runtime.veille import SOCKETS, a_la_demande

    port = PORTS.get(id_)
    if port is None or sys.platform != "linux" or a_la_demande(port):
        return
    noter("Ouverture de son port")
    executer(["systemctl", "--user", "enable", "--now", SOCKETS[port]], noter)


async def _reveille(id_: str, noter: Noter, essai: Callable[[], Awaitable[str]]) -> str:
    # Ici plutôt qu'à l'installation : un modèle déjà sur le disque, lui, ne repasse que par son essai.
    await asyncio.to_thread(ouvrir_le_port, id_, noter)
    return await essai()


def _retirer(petit: Any) -> None:
    """Sa socket d'abord : ouverte sans modèle derrière, elle le dirait disponible."""
    from backend.runtime.veille import SOCKETS, a_la_demande
    from installer import petits_modeles as pm

    port = PORTS.get(petit.id)
    if port is not None and sys.platform == "linux" and a_la_demande(port):
        socket = SOCKETS[port]
        executer(["systemctl", "--user", "disable", "--now", socket], lambda m: None)
        executer(["systemctl", "--user", "stop", socket.removesuffix(".socket") + ".service"], lambda m: None)
    pm.retirer(petit)


async def _essai_agent(tag: str, noter: Noter) -> str:
    # Installé avant le modèle, il était dit « en échec » : vu dans un Linux neuf, où l'agent marchait (2026-12-31).
    if not principal.present(tag):
        raise AttenteUtilisateur("installé ; sa mission d'essai demande le modèle principal : installe-le, puis réessaie")
    if await asyncio.to_thread(_docker, "info"):
        # Sans conteneur, la mission échouerait trois fois et l'agent serait dit « en échec ».
        raise AttenteRedemarrage("installé ; sa mission d'essai demande Docker : installe-le, redémarre le PC si on te le dit, puis réessaie")
    return await essais.mission(tag, noter)


async def _essai_obsidian(noter: Noter) -> str:
    if _obsidian() is None:
        raise InstallationEchouee("Obsidian n'est pas installé")
    temoin = _coffre() / ".essai-hermes-os"
    temoin.write_text("ok", encoding="utf-8")
    temoin.unlink()
    return f"Obsidian est là, et Hermes OS écrit dans {_coffre()}"


# ── Graphify, Studio, guides ─────────────────────────────────────────────

async def _essai_graphify(noter: Noter) -> str:
    import asyncio
    import tempfile

    def essayer() -> None:
        with tempfile.TemporaryDirectory(prefix="hermes-carte-", ignore_cleanup_errors=True) as d:
            (Path(d) / "Projet Phare.md").write_text("# Projet Phare\n\nVoir [[Budget]].\n", encoding="utf-8")
            (Path(d) / "Budget.md").write_text("# Dépenses\n\nCelles du [[Projet Phare]].\n", encoding="utf-8")
            sortie = Path(d) / "sortie"
            sortie.mkdir()
            carte._lancer(["update", "."], Path(d), sortie, 120)
            rendu = carte._lancer(["query", "dépenses", "--graph", str(sortie / "graph.json")], Path(d), sortie, 60)
        if "Phare" not in rendu:
            raise InstallationEchouee("la carte d'essai ne relie pas deux notes liées")

    await asyncio.to_thread(essayer)
    return "il a relié deux notes d'essai"


OCTETS_STUDIO = 66_000_000_000
#: Modèle, encodeur, décodeurs de l'image et du son (`profil_leger.MODELES_LTX`).
OCTETS_LTX = 30_800_000_000


def _dossier_studio() -> Path:
    from backend.core.etat import racine

    from installer.emplacement import gros_fichiers

    return gros_fichiers(racine() / "studio")


def _studio_a_soi(h3: bool, ltx: bool = False) -> bool:
    """Un ComfyUI installé par la personne et relié à Hermes OS : la Garde le disait « impossible » pendant qu'il servait (2026-12-31)."""
    racine = os.environ.get("HERMES_COMFYUI_ROOT", "").strip()
    if not racine or not (Path(racine) / "main.py").is_file():
        return False
    modeles = Path(racine) / "models"
    return any(modeles.glob("diffusion_models/**/ltx-2.5*" if ltx else "vae/minimax_h3_video_vae*" if h3 else "diffusion_models/*.*"))


def _studio_present(h3: bool, ltx: bool = False) -> bool:
    if os.name != "nt" and _studio_a_soi(h3, ltx):
        return True
    try:
        from installer import studio_windows as s

        racine = s.windows.reglages_du_studio().get("HERMES_COMFYUI_ROOT")
        if not racine:
            return False
        return all((Path(racine) / "models" / dossier / f.local).is_file() for dossier, f in s.fichiers(h3, ltx))
    except (ImportError, OSError, ValueError):
        return False


def _installer_studio(h3: bool, ltx: bool = False) -> Callable[[Noter, Avancer], None]:
    def installer(noter: Noter, avancer: Avancer) -> None:
        from installer.studio_windows import fichiers

        total = sum(f.octets for _, f in fichiers(h3, ltx))
        executer([sys.executable, "-m", "installer.studio_windows", "--oui", "--sans-redemarrer", *(["--h3"] if h3 else []), *(["--ltx"] if ltx else [])], noter,
                 dossier=_dossier_studio(), total=total, avancer=avancer)
        noter("Le Studio sera pris en compte au prochain redémarrage de Hermes OS")
    return installer


def _telegram_pret() -> bool:
    from backend.services.telegram import config

    return config()[0] is not None


def _telephone_pret() -> bool:
    from backend.mobile.appareils import registre

    return any(a.actif for a in registre().lister())


def elements() -> list[Element]:
    from backend.runtime.resources.materiel import GIO, detecter
    from installer import petits_modeles as pm
    from installer import studio_carte

    from backend.studio.profil_leger import LICENCE_KREA as krea

    LICENCE_KREA = krea[1]
    materiel = detecter()
    vram = materiel.vram_de_service / GIO
    tag, refus = principal.choisir(materiel, sur_le_disque=principal._recus())

    def recevoir(noter: Noter, avancer: Avancer) -> None:
        if not principal.present(tag):
            principal.recevoir(tag, noter, avancer)
        roles = principal.donner_les_roles(tag)
        noter(f"{len(roles)} rôles donnés à {tag}" if roles else "Chaque rôle avait déjà son modèle")

    def recevoir_la_base(noter: Noter, avancer: Avancer) -> None:
        resume = next(p for p in pm.PETITS if p.id == "resume")
        if not pm.present(resume):
            pm.installer(resume, noter, avancer)
        try:
            ouvrir_le_port("resume", noter)
        except InstallationEchouee as exc:  # Dialogue répond sans lui : seuls les souvenirs tirés des conversations attendront
            noter(f"Son port ne s'est pas ouvert : {exc}")
        noter("Dialogue peut répondre" if principal.donner_la_base() else "Dialogue avait déjà son modèle")

    resume = next(p for p in pm.PETITS if p.id == "resume")
    # Hermes Agent refuse un modèle sous 64 000 jetons de contexte : sans modèle principal, aucune mission ne part. « Essentiel » téléchargeait
    # quand même 6 Go d'agent et d'atelier sur un Ubuntu sans carte (2027-01-01).
    sans_modele = "" if tag else refus
    liste = [
        Element("base", "Modèle de base", "répondre dans Dialogue tout de suite, même sans carte graphique", "modele",
                present=lambda: principal.present(principal.BASE), installer=recevoir_la_base,
                essai=lambda noter: essais.dialogue(principal.BASE), octets=pm.octets(resume), licence=resume.licence, lien=resume.lien,
                memoire="2,5 Go de mémoire, le temps de répondre", moteur=True),
        Element("principal", "Modèle principal", "répondre dans Dialogue et travailler dans l'Atelier", "modele",
                present=lambda: principal.present(tag), installer=recevoir if tag else None,
                essai=(lambda noter: principal.regler(tag, noter, essais.debit)) if tag else None, octets=principal.octets(tag) if tag else 0,
                licence=principal.licence(tag), lien=principal.lien(tag), memoire=principal.memoire(tag), impossible=refus,
                moteur=tag not in principal.OCTETS_STRATA),
        Element("docker", "Docker et l'Atelier", "laisser l'agent écrire et exécuter sans toucher à ton PC", "outil",
                present=lambda: _docker("image", "inspect", _atelier().IMAGE) == 0, installer=installer_docker, essai=_essai_docker,
                impossible=sans_modele, octets=2_800_000_000, licence="Docker Desktop : gratuit pour un usage personnel" if sys.platform == "win32" else "Apache-2.0",
                lien="https://www.docker.com/legal/docker-subscription-service-agreement/" if sys.platform == "win32" else "https://github.com/moby/moby"),
        Element("agent", "Hermes Agent", "mener une mission du début à la fin", "outil", present=_agent_present,
                installer=agent.installer if sys.platform == "linux" else None, octets=agent.OCTETS if sys.platform == "linux" else 0,
                licence="MIT", lien="https://github.com/NousResearch/hermes-agent",
                essai=(lambda noter: _essai_agent(tag, noter)) if tag else _agent_sans_modele, impossible=sans_modele),
    ]
    par_essai: dict[str, Callable[[Noter], Awaitable[str]]] = {
        "embedding": lambda n: _reveille("embedding", n, essais.embedding), "reranker": lambda n: essais.reranker(), "ocr": lambda n: essais.ocr(),
        "resume": lambda n: _reveille("resume", n, essais.resume), "decide": lambda n: _reveille("decide", n, essais.decide), "vision": lambda n: essais.vision(),
        "ecoute": lambda n: _essai_voix("parole"), "parole": lambda n: _essai_voix("ecoute")}
    from backend.core.config import load_models_config

    # Un modèle principal qui voit n'a besoin d'aucun second modèle : la carte de 8 Go ne pouvait pas l'avoir, et la page disait « impossible ».
    voit = bool(tag and (((load_models_config() or {}).get("llamacpp") or {}).get(tag) or {}).get("images"))
    for p in pm.PETITS:
        if p.id == "vision" and voit and vram < p.vram_min_gio:
            liste.append(Element("vision", "Vision", p.sert_a, "modele", present=lambda: principal.present(tag), essai=par_essai["vision"],
                                 licence="Apache-2.0", lien=principal.lien(tag), memoire="rien de plus, le modèle principal regarde lui-même"))
            continue
        liste.append(Element(
            p.id, p.nom, p.sert_a, "modele", present=lambda p=p: pm.present(p), installer=lambda n, a, p=p: pm.installer(p, n, a),
            essai=par_essai[p.id], octets=pm.octets(p), licence=p.licence, lien=p.lien, memoire=p.memoire,
            impossible="" if vram >= p.vram_min_gio else
            f"il demande {p.vram_min_gio:.0f} Go de carte graphique, la tienne en a {vram:.0f}" if vram else
            f"il demande une carte graphique d'au moins {p.vram_min_gio:.0f} Go",
            retirer=(lambda p=p: _retirer(p)) if p.id != "ecoute" else None, moteur=p.id not in SANS_MOTEUR))
    sans_carte = studio_carte.empechement(materiel.carte_de_service, materiel.systeme)
    liste += [
        Element("obsidian", "Obsidian", "lire et corriger ce que Hermes OS retient", "outil", present=lambda: _obsidian() is not None and _coffre().is_dir(),
                installer=installer_obsidian, essai=_essai_obsidian, octets=300_000_000, licence="Obsidian : gratuit", lien="https://obsidian.md/license"),
        Element("graphify", "Graphify", "donner à l'agent la carte du coffre et des projets", "outil", present=lambda: carte.programme() is not None,
                installer=carte.installer, essai=_essai_graphify, octets=250_000_000, licence="MIT", lien="https://pypi.org/project/graphifyy/"),
        Element("studio", "Studio (images)", "créer et agrandir des images", "outil", present=lambda: _studio_present(False),
                installer=_installer_studio(False), octets=OCTETS_STUDIO, licence="Krea 2 Community, Apache-2.0, ComfyUI GPL-3.0",
                lien=LICENCE_KREA, impossible=sans_carte),
        Element("studio-video", "Studio (vidéo)", "créer des vidéos avec MiniMax H3", "outil", present=lambda: _studio_present(True),
                installer=_installer_studio(True), octets=85_000_000_000, licence="MiniMax H3", impossible=sans_carte,
                condition="Dans l'Union européenne, au Royaume-Uni, en Corée du Sud et aux États-Unis, la licence de MiniMax H3 interdit d'utiliser "
                          "ce modèle et les vidéos qu'il crée, même gratuitement, sans accord écrit de MiniMax (api@minimax.io). "
                          "J'ai lu cette limite et je l'installe sous ma responsabilité."),
        Element("studio-ltx", "Studio (vidéo, LTX 2.5)", "créer des vidéos avec LTX 2.5, autorisé en Europe", "outil",
                present=lambda: _studio_present(False, True), installer=_installer_studio(False, True), octets=OCTETS_STUDIO + OCTETS_LTX,
                licence="LTX 2.x Community : gratuite sous 10 millions de dollars de revenus par an, une vidéo créée par IA doit être annoncée comme telle",
                lien="https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2_x", impossible=sans_carte),
        Element("telephone", "Téléphone", "parler à Hermes OS depuis ton téléphone", "guide", present=_telephone_pret, page=("security", "")),
        Element("telegram", "Telegram", "recevoir le briefing et les alertes", "guide", present=_telegram_pret, page=("automatismes", "")),
    ]
    return liste


def _agent_present() -> bool:
    from backend.maj.composants import racine_agent

    return (racine_agent() / "cli.py").is_file()


#: Les choix de l'installation. `base` ouvre chacun : Dialogue répond pendant que les gros fichiers arrivent. `studio-video` n'est
#: dans aucun : sa licence se confirme à part.
#: La voix tourne sur le processeur et pèse 0,9 Go : chaque formule l'a (l'opérateur, 2026-12-27).
_BASE = ("base", "ecoute", "parole")
_ESSENTIEL = (*_BASE, "principal", "embedding", "reranker", "ocr", "resume", "decide", "docker", "agent")
_COMPLET = (*_ESSENTIEL, "vision", "obsidian", "graphify")
LOTS: dict[str, tuple[str, ...]] = {"base": _BASE, "essentiel": _ESSENTIEL, "complet": _COMPLET, "studio": (*_COMPLET, "studio")}
#: « Prêt » ne s'affiche que quand ces deux essais ont réussi : une vraie question, une vraie petite mission.
PREUVES = ("principal", "agent")
