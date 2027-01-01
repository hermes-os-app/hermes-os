"""Un seul diagnostic d'installation (§9.3 Lot E, item 28).

    .venv/bin/python -m backend.diagnostic          # lisible
    .venv/bin/python -m backend.diagnostic --json   # pour un script
    .venv/bin/python -m backend.diagnostic --rapport [fichier]   # pour le support, masqué (rapport_support)

Les contrôles existaient, dispersés : `bootstrap.sh` lisait les symboles du
binaire, `context_guard` comparait la fenêtre servie au démarrage du
backend, `/system/specialized-model-capabilities` disait les neuf
capacités. Aucun ne répondait à la question qu'on se pose après une
installation ou une mise à jour : **qu'est-ce qui ne va pas, et quoi
faire**. Chacun des défauts ci-dessous a déjà coûté une session de
débogage parce qu'il ne produit aucune erreur — seulement un système plus
lent, plus bête ou muet :

- le binaire du paquet système fait tourner l'attention d'une paire KV
  mixte sur le CPU (4,9 tok/s au lieu de 23,5) ;
- une fenêtre servie sous 64k tronque les schémas d'outils et l'agent
  répond qu'il n'a pas d'outils ;
- un résident CPU arrêté (embedding, Laya, résumé) rend `/memory/search`
  en 500 et fait router Laya sur ses règles de repli ;
- un ticker de routines tiers (`hermes gateway`, `hermes dashboard`)
  exécute les routines hors bail ;
- le fichier du modèle de résumé supprimé avec d'autres le 2026-10-31 : son
  service ne pouvait plus démarrer, et le diagnostic annonçait 28 contrôles
  corrects (audit A16).

**Une seule vérité** : chaque contrôle appelle le code que le chemin réel
emploie (`verifier_binaire`, `resolve_profile`, `vram_physique`,
`fournisseurs`), jamais une seconde implémentation qui divergerait. Aucun
modèle n'est démarré, aucune inférence n'est faite.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

OK, ALERTE, ECHEC = "OK", "ALERTE", "ÉCHEC"

#: Les rôles que Hermes Agent sert : sous 64k, ses schémas d'outils sont
#: tronqués (`ModelProfile.AGENTIC_MIN_CONTEXT`). Les autres — embedding,
#: reranker, OCR, résumé de fond — ne portent pas d'outils.
NON_AGENTIQUES = frozenset({"embedding", "reranker", "ocr", "resume_fond"})

#: Les services, et qui les démarre. Backend et frontend démarrent avec la
#: session depuis le 2026-12-23 (install.sh) ; éteints, ce n'est normal que
#: si l'opérateur a refusé ce démarrage. Les résidents CPU, eux, se
#: dégradent en silence s'ils manquent.
SESSION, RESIDENT = "session", "resident"
SERVICES = (
    ("hermes-os-backend.service", "API et cockpit", SESSION),
    ("hermes-os-frontend.service", "interface", SESSION),
    # Depuis le 2026-11-12, un résident CPU est sa socket : elle écoute toujours, le service ne tourne que s'il sert.
    ("hermes-os-embedding.socket", "recherche mémoire (sinon /memory/search en 500)", RESIDENT),
    # GLiNER2.5-Decide remplace Laya le 2026-10-02 (experiments/gliner-decide) ;
    # Laya reste installable et sélectionnable (HERMES_CLASSIFIEUR=laya),
    # mais n'est plus un résident attendu.
    ("hermes-os-decide.socket", "routage Decide (sinon règles de repli)", RESIDENT),
    ("hermes-os-resume.socket", "souvenirs tirés du chat (sinon aucun)", RESIDENT),
)

#: Les processus qui portent un ticker de routines propre à l'agent.
TICKERS_TIERS = (("hermes_cli.main", "gateway"), ("hermes_cli.main", "dashboard"),
                 ("hermes", "gateway"), ("hermes", "dashboard"))


@dataclass(frozen=True)
class Constat:
    domaine: str
    sujet: str
    statut: str
    raison: str
    action: str = ""


def _binaire() -> list[Constat]:
    from backend.core.config import get_settings
    from backend.runtime.llamacpp_binary import COMPLET, verifier_binaire

    from backend.runtime.resources.materiel import detecter

    v = verifier_binaire(get_settings().llamacpp_binary)
    if detecter().carte_de_service is None:
        return [Constat("binaire", v.binaire, OK, "sans carte, l'attention tourne sur le processeur de toute façon")]
    if v.verdict == COMPLET:
        return [Constat("binaire", v.binaire, OK, f"KV mixte sur GPU ({v.bibliotheque})")]
    # Alerte, pas échec : le défaut ne coûte que sur une paire KV mixte, et
    # c'est la ligne « fenêtre » du rôle concerné qui échoue alors. Mesuré :
    # avec le binaire du paquet, aucun rôle du catalogue actuel n'est mixte.
    return [Constat("binaire", v.binaire, ALERTE, f"{v.verdict} : {v.raison}",
                    "packaging/omarchy/build-llama-fa.sh, puis LLAMACPP_BINARY dans .env")]


def aucun_modele_installe() -> bool:
    """Une installation neuve : le dossier des modèles ne contient encore aucun fichier d'un rôle. Le premier essai Windows
    (2026-12-24) affichait alors « 21 échecs » à quelqu'un dont l'installation était bonne."""
    from backend.core.config import load_models_config
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    for spec in (load_models_config().get("roles") or {}).values():
        try:
            resolve_profile(str(spec.get("model") or ""), None)
            return False
        except LlamaCppCatalogError:
            continue
    return True


def installation_legere() -> bool:
    """« Démarrer léger » : le petit modèle tient le chat, le reste viendra avec le principal. Un Linux neuf où tout marchait annonçait
    dix-huit échecs (2026-12-31)."""
    from backend.core.config import load_models_config
    from backend.installation.principal import BASE

    return str(((load_models_config().get("roles") or {}).get("standard") or {}).get("model") or "") == BASE


def _fenetres(binaire_complet: bool) -> list[Constat]:
    """Pour chaque rôle : la fenêtre que `resolve_profile` servira — le même
    appel que `LlamaServerManager` — contre celle que le rôle déclare."""
    from backend.connectors.inference_client import resolved_backend_for
    from backend.core.config import get_settings, load_models_config
    from backend.model_intelligence.model_intelligence_models import ModelProfile
    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    if aucun_modele_installe():
        return [Constat("modèle", "missions", ALERTE, "aucun modèle installé pour l'instant : le cockpit marche, pas les réponses locales",
                        "Garde, Services, « État de l'installation »" if sys.platform == "win32"
                        else "python -m installer modeles --telecharger")]
    from backend.installation.principal import BASE

    constats, en_attente = [], []
    reglages = get_settings()
    roles = load_models_config().get("roles") or {}
    leger = installation_legere()
    for role, spec in roles.items():
        tag, voulu = str(spec.get("model") or ""), int(spec.get("num_ctx") or 0)
        if resolved_backend_for(reglages, tag) != "llamacpp":
            constats.append(Constat("fenêtre", role, OK, f"{tag} : servi par son propre service, voir « modèle »"))
            continue
        try:
            profil = resolve_profile(tag, voulu or None)
        except LlamaCppCatalogError as exc:
            if leger:
                en_attente.append(role)
                continue
            # Sous Windows, on n'installe que ce que la carte tient : les autres rôles restent sans fichier, sans que rien soit cassé.
            statut = ALERTE if sys.platform == "win32" else _facultatif_absent() if role in NON_AGENTIQUES else ECHEC
            constats.append(Constat("fenêtre", role, statut, str(exc),
                                    "télécharger le GGUF ou corriger config/models.yaml"))
            continue
        if profil.mmproj_path and not Path(profil.mmproj_path).exists():
            constats.append(Constat("fenêtre", role, ECHEC,
                                    f"{tag} : fichier de vision absent : {profil.mmproj_path}",
                                    "télécharger le fichier mmproj du modèle"))
        elif leger and tag == BASE:
            constats.append(Constat("fenêtre", role, OK, f"{tag} : le chat seulement"))
        elif voulu and profil.context < voulu:
            constats.append(Constat(
                "fenêtre", role, ECHEC,
                f"{tag} : {profil.context} servis pour {voulu} déclarés (plafond du catalogue)",
                "aligner num_ctx du rôle sur context_max du catalogue llamacpp:"))
        elif role not in NON_AGENTIQUES and profil.context < ModelProfile.AGENTIC_MIN_CONTEXT:
            constats.append(Constat(
                "fenêtre", role, ECHEC,
                f"{tag} : {profil.context} < {ModelProfile.AGENTIC_MIN_CONTEXT}, les schémas "
                "d'outils de l'agent seront tronqués", "servir au moins 64k pour ce rôle"))
        elif profil.ctk != profil.ctv and not binaire_complet and not profil.lanceur:
            # Un modèle servi par son propre lanceur (Strata) ne passe pas par ce binaire : l'accuser était un faux échec.
            constats.append(Constat(
                "fenêtre", role, ECHEC,
                f"{tag} : KV mixte {profil.ctk}/{profil.ctv} avec un binaire sans "
                "FA_ALL_QUANTS — attention sur le CPU", "recompiler le binaire (voir binaire)"))
        else:
            constats.append(Constat("fenêtre", role, OK,
                                    f"{tag} : {profil.context} servis, KV {profil.ctk}/{profil.ctv}"))
    if en_attente:
        constats.append(Constat("modèle", "missions", ALERTE, f"installation légère : {len(en_attente)} rôles attendent le modèle principal",
                                "Garde, Services, « État de l'installation »"))
    return constats


def _systemctl(*args: str) -> str:
    try:
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True,
                           timeout=5, check=False, encoding="utf-8", errors="replace")
        return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _depot() -> Path:
    return Path(__file__).resolve().parents[1]


def prereglages() -> dict[str, set[str]]:
    """`packaging/omarchy/presets.conf`, le fichier que `preset.sh` lit."""
    lignes = (_depot() / "packaging" / "omarchy" / "presets.conf").read_text(encoding="utf-8")
    return {nom.strip(): set(unites.split())
            for nom, _, unites in (l.partition("=") for l in lignes.splitlines()
                                   if l.strip() and not l.lstrip().startswith("#"))}


def _reglage(cle: str, environnement: Optional[Path] = None) -> str:
    # Le même chemin que `ENV_DIR` de targets.sh — pas XDG_CONFIG_HOME, que
    # l'installation ne lit pas.
    chemin = environnement or Path.home() / ".config" / "hermes-os" / "environment"
    try:
        for ligne in chemin.read_text(encoding="utf-8").splitlines():
            if ligne.startswith(f"{cle}="):
                return ligne.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def lire_la_configuration_en_service(environnement: Optional[Path] = None) -> Path:
    """Se place dans le dépôt que le service exécute, avec ses variables, comme le fait `hermes-os-backend`.

    Lancé depuis un worktree (sans `.env`), le diagnostic lisait les réglages par défaut : mauvais binaire, et sept
    échecs qui n'existaient pas (audit A16). Appelé par la ligne de commande seulement : dans le backend, le dossier
    courant et l'environnement sont déjà les bons."""
    fichier = environnement or Path.home() / ".config" / "hermes-os" / "environment"
    racine = Path(_reglage("HERMES_OS_ROOT", fichier).strip("'\"") or _depot()).expanduser()
    if not (racine / "config" / "models.yaml").is_file():
        return _depot()
    for ligne in fichier.read_text(encoding="utf-8").splitlines() if fichier.is_file() else ():
        cle, egal, valeur = ligne.strip().partition("=")
        if egal and re.fullmatch(r"\w+", cle):
            os.environ.setdefault(cle, valeur.strip().strip("'\""))
    os.chdir(racine)
    from backend.core.config import get_settings, load_models_config

    get_settings.cache_clear()
    load_models_config.cache_clear()
    return racine


def prereglage_choisi(environnement: Optional[Path] = None) -> str:
    return _reglage("HERMES_PRESET", environnement)


#: Les services qui chargent leur propre modèle, hors du catalogue llama.cpp, et ce qu'on perd sans eux.
MODELES_DE_SERVICE = {"embedding": "recherche dans la mémoire", "resume": "souvenirs tirés du chat"}
#: Ceux dont le modèle est un dossier nommé dans leur serveur : (variable, fichier du serveur, ce qu'on perd).
DOSSIERS_DE_SERVICE = {
    "decide": ("DECIDE_MODEL_DIR", "backend/integrations/decide/serveur.py", "routage des demandes"),
    "laya": ("LAYA_MODEL_DIR", "backend/integrations/laya/serveur.py", "ancien routage, remplacé par Decide"),
}


def _developper(expression: str, variables: Mapping[str, str]) -> str:
    """`${A:-${B:-défaut}}` tel que bash le lirait, sans lancer bash. Une variable vide vaut son défaut, comme `:-`."""
    texte = expression.replace("$HOME", str(Path.home()))
    while (m := re.search(r"\$\{(\w+):-([^${}]*)\}", texte)) is not None:
        texte = texte[:m.start()] + (variables.get(m[1]) or m[2]) + texte[m.end():]
    return texte


def modele_du_lanceur(lanceur: Path, variables: Mapping[str, str]) -> Optional[Path]:
    """Le GGUF que ce lanceur ouvrira : lu dans sa propre ligne `GGUF=`, jamais recopié ici — une copie aurait dit
    « présent » pour un modèle que le service ne charge plus."""
    try:
        m = re.search(r'^GGUF="(.+)"$', lanceur.read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return Path(_developper(m[1], variables)) if m else None


def _attendu(nom: str, systemctl: Callable[..., str]) -> bool:
    from backend.core.config import get_settings

    if nom == "resume" and (get_settings().resume_actif or get_settings().extraction_faits_active):
        return True
    return any(systemctl("is-enabled", f"hermes-os-{nom}.{genre}") == "enabled" for genre in ("socket", "service"))


def _constat_de_fichier(sujet: str, chemin: Path, perdu: str, attendu: bool, action: str) -> Constat:
    if chemin.exists():
        return Constat("modèle", sujet, OK, f"{chemin.name} présent ({perdu})")
    return Constat("modèle", sujet, ECHEC if attendu else ALERTE,
                   f"fichier absent : {chemin} ({perdu})"
                   + ("" if attendu else " ; le service est éteint, mais il ne pourrait pas démarrer"), action)


def _modeles_des_services(systemctl: Callable[..., str] = _systemctl,
                          lanceurs: Optional[Path] = None) -> list[Constat]:
    """Le fichier de chaque service installé qui porte son modèle. Un service jamais installé ne se contrôle pas."""
    dossier = lanceurs or Path.home() / ".local" / "bin"
    constats = []
    for nom, perdu in MODELES_DE_SERVICE.items():
        chemin = modele_du_lanceur(dossier / f"hermes-os-{nom}", os.environ)
        if chemin is not None:
            constats.append(_constat_de_fichier(f"service {nom}", chemin, perdu, _attendu(nom, systemctl),
                                                "relancer packaging/omarchy/install.sh (il remplace un lanceur ancien), "
                                                "puis python -m installer s'il manque encore"))
    for nom, (variable, serveur, perdu) in DOSSIERS_DE_SERVICE.items():
        # Éteint exprès, un classifieur sans modèle n'est pas un défaut : le routage a ses règles de repli.
        if not (dossier / f"hermes-os-{nom}").exists() or not _attendu(nom, systemctl):
            continue
        defaut = re.search(r'expanduser\("([^"]+)"\)', (_depot() / serveur).read_text(encoding="utf-8"))
        chemin = Path(os.environ.get(variable) or (defaut[1] if defaut else "")).expanduser()
        constats.append(_constat_de_fichier(f"service {nom}", chemin, perdu, True,
                                            f"packaging/omarchy/install-{nom}.sh"))
    return constats


def _facultatif_absent() -> str:
    """La voix, le tri des résultats et la lecture de documents se choisissent : jamais demandés, leur absence n'est pas une panne. Un Linux
    neuf où tout marchait finissait sur quatre échecs (2026-12-31). Un préréglage choisi dit que la machine devait les avoir."""
    return ECHEC if prereglage_choisi() not in ("", "minimal") else ALERTE


def _modeles_de_la_voix(reglages: Optional[Path] = None) -> list[Constat]:
    """Les modèles de Jarvis n'ont pas de rôle dans `models.yaml` : absents, la voix se dégradait sans qu'on le voie ici."""
    import yaml

    from backend.runtime.llamacpp_catalog import LlamaCppCatalogError, resolve_profile

    # Relatif au dossier courant, comme `config/models.yaml` : c'est le dépôt en service (voir plus bas).
    fichier = reglages or Path("config/jarvis.yaml")
    lu = yaml.safe_load((fichier if fichier.is_file() else _depot() / "config" / "jarvis.yaml").read_text(encoding="utf-8"))
    roles = {"parole": (lu.get("cerveau") or {}).get("modele"), "vision": (lu.get("omni") or {}).get("modele"),
             "tâches": (lu.get("agents") or {}).get("modele")}
    if aucun_modele_installe() or installation_legere():
        return [Constat("modèle", "Voix", ALERTE, "modèles de la voix non installés ; ils demandent plus de 8 Go de carte",
                        "facultatif : python -m installer modeles --telecharger")]
    constats = []
    for role, tag in roles.items():
        if not tag:
            continue
        try:
            resolve_profile(str(tag), None)
        except LlamaCppCatalogError as exc:
            constats.append(Constat("modèle", f"Voix, {role}", _facultatif_absent(), str(exc),
                                    "télécharger le fichier, ou changer le modèle dans config/jarvis.yaml"))
        else:
            constats.append(Constat("modèle", f"Voix, {role}", OK, f"{tag} présent"))
    return constats


def _service_de_session(unite: str, role: str, actif: str, systemctl: Callable[..., str],
                        refuse: bool) -> Constat:
    """Backend ou frontend, arrêté. Le défaut visé est l'audit A6 : après un redémarrage du PC, rien ne relançait
    Hermes OS, et aucune routine ne partait — sans qu'aucun contrôle ne le dise."""
    if refuse:
        return Constat("service", unite, OK, f"{actif or 'inconnu'} — {role}, démarrage avec la session refusé")
    if systemctl("is-enabled", unite) == "enabled":
        return Constat("service", unite, ECHEC, f"{actif or 'inconnu'} — {role}, activé avec la session mais arrêté",
                       f"journalctl --user -u {unite} -n 50, puis systemctl --user start {unite}")
    return Constat("service", unite, ALERTE,
                   f"{actif or 'inconnu'} — {role}, ne démarrera pas avec la session : aucune routine d'ici là",
                   "packaging/omarchy/install.sh --demarrage")


def _services_windows(repond: Optional[Callable[[int], bool]] = None) -> list[Constat]:
    """Sous Windows il n'y a pas systemd : deux tâches planifiées. Seule leur réponse dit qu'elles tournent."""
    import socket

    def port_ouvert(port: int) -> bool:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        except OSError:
            return False
        return True

    repond = repond or port_ouvert
    return [Constat("service", nom, OK if repond(port) else ALERTE, f"{role}, port {port}" + ("" if repond(port) else " : ne répond pas"),
                    "" if repond(port) else "menu Démarrer, Hermes OS, « Hermes OS »")
            for nom, role, port in (("backend", "le serveur", 8000), ("frontend", "le cockpit", 3000))]


def _services(systemctl: Callable[..., str] = _systemctl,
              prereglage: Optional[str] = None, demarrage: Optional[str] = None) -> list[Constat]:
    """Un résident éteint est un échec s'il devait tourner — activé, ou
    voulu par le préréglage — et rien s'il a été éteint exprès."""
    if sys.platform == "win32" and systemctl is _systemctl:
        return _services_windows()
    nom = prereglage_choisi() if prereglage is None else prereglage
    voulus = prereglages().get(nom) if nom else None
    refuse = (_reglage("HERMES_DEMARRAGE_SESSION") if demarrage is None else demarrage) == "0"
    constats = []
    for unite, role, genre in SERVICES:
        actif = systemctl("is-active", unite)
        if actif == "active":
            constats.append(Constat("service", unite, OK, role))
            continue
        if genre == SESSION:
            constats.append(_service_de_session(unite, role, actif, systemctl, refuse))
            continue
        if voulus is not None and unite not in voulus:
            constats.append(Constat("service", unite, OK,
                                    f"éteint par le préréglage « {nom} » — {role}"))
            continue
        attendu = systemctl("is-enabled", unite) == "enabled" or (
            voulus is not None and unite in voulus)
        constats.append(Constat(
            "service", unite, ECHEC if attendu else ALERTE,
            f"{actif or 'inconnu'} — {role}"
            + ("" if attendu else " ; désactivé, sans préréglage qui le dise voulu"),
            f"systemctl --user enable --now {unite}" if attendu
            else "packaging/omarchy/preset.sh <complet|standard|minimal>"))
    return constats


def _agent() -> list[Constat]:
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    c = HermesAgentCliConfig()
    manque = [p for p in (c.python_exe, c.cli_py) if not Path(p).exists()]
    if manque:
        return [Constat("agent", "Hermes Agent", ECHEC, f"absent : {', '.join(manque)}",
                        "installer Hermes Agent sous ~/.hermes/hermes-agent")]
    return [Constat("agent", "Hermes Agent", OK, f"interpréteur {c.python_exe}")]


def _terminal_isole(lancer: Optional[Callable[[list[str]], int]] = None) -> list[Constat]:
    """L'agent écrit et exécute dans un conteneur. Sans Docker ou sans son image, il répond mais ne construit rien, et son échec
    ressemble à celui d'un mauvais modèle (relevé le 2026-12-24 en préparant le premier essai Windows)."""
    import yaml

    from backend.ral.adapters.lanceur_agent import chemin_config_execution_gouvernee

    def code(mots: list[str]) -> int:
        try:
            return subprocess.run(mots, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode
        except (OSError, subprocess.TimeoutExpired):
            return 127

    lancer = lancer or code
    profil = yaml.safe_load(Path(chemin_config_execution_gouvernee()).read_text(encoding="utf-8")) or {}
    image = str((profil.get("terminal") or {}).get("docker_image") or "")
    preparer = ("Garde, Services, « État de l'installation »" if sys.platform == "win32"
                else "config/docker/android/construire.sh")
    if lancer(["docker", "info"]):
        return [Constat("agent", "conteneur", ALERTE, "Docker ne répond pas : l'agent ne peut ni écrire ni exécuter", preparer)]
    if lancer(["docker", "image", "inspect", image]):
        return [Constat("agent", "conteneur", ALERTE, f"image {image} absente : l'agent ne peut ni écrire ni exécuter", preparer)]
    return [Constat("agent", "conteneur", OK, f"image {image}")]


def _processus() -> Iterable[list[str]]:
    if not Path("/proc").is_dir():
        import psutil

        yield from (p.info["cmdline"] or [] for p in psutil.process_iter(["cmdline"]))
        return
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                yield (d / "cmdline").read_bytes().decode("utf-8", "replace").split("\0")
            except OSError:
                continue


def tickers_tiers(processus: Optional[Callable[[], Iterable[list[str]]]] = None) -> list[str]:
    """Les lignes de commande des `hermes gateway`/`dashboard` vivants.

    Partagé avec `backend/runtime/ticker_routines.py`, qui pose la même
    question à chaque minute : une seule définition de « ticker tiers »,
    pour que le diagnostic et le ticker ne divergent pas.

    Un gateway `--sessions-only` n'en est pas un : l'agent n'y démarre aucun
    ticker (`gateway/run_bootstrap.py`). `cli.py --query` en ouvre un à chaque
    sonde, et le 2026-12-23 l'alerte demandait d'arrêter un processus inoffensif."""
    trouves = []
    for args in (processus or _processus)():
        if "--sessions-only" in args:
            continue
        noms = [Path(a).name for a in args if a]
        for prog, sous in TICKERS_TIERS:
            if (prog in noms or prog in args) and sous in args:
                trouves.append(" ".join(a for a in args if a)[:120])
                break
    return trouves


def _tickers_tiers(processus: Optional[Callable[[], Iterable[list[str]]]] = None) -> list[Constat]:
    """Un `hermes gateway` ou `hermes dashboard` vivant fait tourner son
    propre ticker de routines : hors bail, hors du contrôle d'approbation
    de Hermes OS (`routines_agent`)."""
    trouves = tickers_tiers(processus)
    if trouves:
        return [Constat("routines", "ticker tiers", ALERTE,
                        f"{len(trouves)} processus : {trouves[0]}",
                        "l'arrêter : ses routines tourneraient hors bail, hors approbation")]
    return [Constat("routines", "ticker tiers", OK, "aucun : seul Hermes OS passe les routines")]


def _voix() -> list[Constat]:
    from backend.voice.locale import fournisseurs

    constats = []
    for nom, f in fournisseurs().items():
        try:
            dispo = bool(f.is_available())
        except Exception as exc:  # noqa: BLE001
            dispo = False
            nom = f"{nom} ({type(exc).__name__})"
        constats.append(Constat("voix", nom, OK if dispo else ALERTE,
                                f"{f.get_name()} {'installée' if dispo else 'indisponible'}",
                                "" if dispo else "voir /voice/state"))
    return constats


def _vram() -> list[Constat]:
    from backend.runtime.resources.materiel import GIO, detecter

    machine = detecter()
    if not machine.pris_en_charge:
        return [Constat("vram", machine.systeme, ECHEC, " ; ".join(machine.remarques), "voir la roadmap commerciale")]
    carte = machine.carte_de_service
    if carte is None and not machine.cartes:
        return [Constat("vram", "carte", ALERTE, "aucune carte graphique : processeur seul",
                        "python -m backend.runtime.paliers dit ce qui tient")]
    if carte is None or carte.vram_occupee is None:
        return [Constat("vram", "carte", ALERTE, "compteur GPU illisible : l'admission refusera",
                        "NVIDIA : nvidia-smi doit répondre ; AMD : /sys/class/drm/card*/device/mem_info_vram_*")]
    return [Constat("vram", "carte", OK,
                    f"{(carte.vram_occupee or 0) / GIO:.2f} Gio occupés sur {(carte.vram_totale or 0) / GIO:.2f}")]


def _moteur() -> list[Constat]:
    """Le binaire réglé annonce-t-il la carte réglée ? Aucun modèle n'est chargé (`--version`, `--list-devices`)."""
    from backend.core.config import get_settings
    from backend.runtime import moteur
    from backend.runtime.resources.materiel import cartes_de_service, detecter

    reglages, machine = get_settings(), detecter()
    refus = None
    for famille in moteur.backends_pour(machine):
        m = moteur.verifier(reglages.llamacpp_binary, famille, machine.carte_de_service, cartes=cartes_de_service(machine.cartes))
        if not m.retenu:
            refus = refus or m
            continue
        if m.appareil != reglages.llamacpp_device:
            return [Constat("moteur", famille, ECHEC,
                            f"le binaire annonce {m.appareil}, le réglage demande {reglages.llamacpp_device}",
                            f"LLAMACPP_DEVICE={m.appareil} dans .env")]
        if refus is not None:
            return [Constat("moteur", famille, ALERTE, f"servi par {m.appareil} ; {refus.backend} écarté : {refus.raison}",
                            moteur.a_faire(machine))]
        return [Constat("moteur", famille, OK, m.raison)]
    return [Constat("moteur", "llama-server", ECHEC, refus.raison if refus else "machine non prise en charge",
                    moteur.a_faire(machine))]


def _sauvegardes(resultats: Optional[dict] = None) -> list[Constat]:
    """Un mois de copies ratées (novembre 2026) n'avait été vu par personne : l'écran « Vérifier » le dit désormais."""
    import time

    from backend.sauvegardes import copie

    r = copie.resultats() if resultats is None else resultats
    ou = "Garde, Services et machine, Sauvegardes"
    dates = [c["le"] for c in (r.get("copie"), r.get("chiffree")) if c]
    if not dates:
        return [Constat("sauvegarde", "copie", ALERTE, "aucune copie faite par Hermes OS", f"choisir un disque dans {ou}")]
    jours = int((time.time() - max(dates)) // 86400)
    ratee = next((e["raison"] for e in (r.get("echec_copie"), r.get("echec_chiffree")) if e), "")
    constats = [Constat("sauvegarde", "copie", ECHEC if ratee else ALERTE if jours > 9 else OK,
                        f"dernière tentative en échec : {ratee}" if ratee else f"dernière copie il y a {jours} jour(s)",
                        f"voir {ou}")]
    essai = r.get("essai") or {}
    return constats + [Constat("sauvegarde", "restauration", OK if essai.get("fait") else ECHEC if essai else ALERTE,
                               f"restaurée et relue, {essai.get('lignes')} lignes" if essai.get("fait")
                               else essai.get("detail") or "jamais essayée", f"voir {ou}")]


def _essais_lents() -> list[Constat]:
    """Quinze tests lents étaient rouges depuis des semaines (octobre 2026) sans que rien ne le dise."""
    from backend import essais_lents

    ou = "voir Garde, Services et machine, Essais de la semaine"
    r = essais_lents.resultat()
    if r is None:
        return [Constat("essais", "tests lents", OK, "pas encore joués", ou)]
    rouge = r["interrompu"] or (f"{len(r['echecs'])} en échec" if r["echecs"] else "")
    return [Constat("essais", "tests lents", ECHEC if rouge else OK,
                    rouge or f"{r['reussis']} réussis, {len(r['sautes'])} sautés", ou)]


def _essai_de_nuit() -> list[Constat]:
    """La question, le travail d'Atelier et l'image que Hermes OS se demande chaque nuit."""
    from backend import essai_de_nuit

    ou = "rejouer depuis Garde, Services et machine"
    r = essai_de_nuit.resultat()
    if r is None:
        return [Constat("essais", "essai de nuit", OK, "pas encore joué", ou)]
    rates = essai_de_nuit.echecs(r)
    if rates:
        return [Constat("essais", "essai de nuit", ECHEC, " ; ".join(f"{n} : {dit}" for n, dit in rates), ou)]
    faits = sum(e["etat"] == "ok" for e in r["essais"].values())
    return [Constat("essais", "essai de nuit", OK if faits else ALERTE,
                    f"{faits} sur {len(r['essais'])} réussis" + ("" if faits == len(r["essais"]) else ", le reste n'a pas pu être joué"), ou)]


def _table_de_calcul(rocm: Optional[Path] = None, strata: Optional[Path] = None) -> list[Constat]:
    """La table rocBLAS mesurée ici vaut-elle encore pour le ROCm installé ? Absente, Strata lit les prompts plus lentement
    sans erreur : la mise à jour de ROCm vers 10.2 l'avait rendue muette, vu par hasard en décembre (2026-12-24)."""
    rocm = rocm or Path(os.environ.get("ROCM_PATH", "/opt/rocm"))
    dossier = (strata or Path(os.environ.get("HERMES_OS_STRATA", "~/.local/share/hermes-os-strata")).expanduser()) / "tables-rocblas"
    tables = sorted(dossier.glob("gfx*-rocblas-*.txt")) if dossier.is_dir() else []
    fiche = rocm / "lib" / "cmake" / "rocblas" / "rocblas-config-version.cmake"
    trouve = re.search(r'set\(PACKAGE_VERSION "(\d+\.\d+\.\d+)', fiche.read_text(encoding="utf-8")) if fiche.is_file() else None
    if not tables or trouve is None:
        return []
    version = trouve[1]
    if any(re.search(rf"-rocblas-{re.escape(version)}(?![0-9])", t.name) and t.stat().st_mtime >= fiche.stat().st_ctime
           for t in tables):
        return [Constat("moteur", "table rocBLAS", OK, f"mesurée pour rocBLAS {version}")]
    return [Constat("moteur", "table rocBLAS", ALERTE,
                    f"rocBLAS {version} a été installé après la dernière mesure : Gyro et Qwen4 lisent plus lentement",
                    "packaging/omarchy/reglage-rocblas.sh (~8 min, carte libre)")]


def _preuves_de_l_atelier() -> list[Constat]:
    """Un modèle de l'Atelier sans verdict agentique est remplacé en silence par le modèle de repli. Du 27 novembre au
    23 décembre 2026, ce repli ne tenait pas sur la carte : aucun travail ne pouvait partir, et rien ne le disait."""
    from backend.factory.modeles import modele_du_role
    from backend.factory.roles import registre
    from backend.model_intelligence.agentic_probe import measured_success_for

    par_modele: dict[str, list[str]] = {}
    for role in registre().roles.values():
        # Les rôles de Jarvis prennent leur modèle dans `config/jarvis.yaml`.
        if role.declenchement != "jarvis" and (tag := modele_du_role(role)):
            par_modele.setdefault(tag, []).append(str(role.id))
    constats = []
    for tag, roles in sorted(par_modele.items()):
        verdict = measured_success_for(tag)
        raison = {True: "sait mener un travail (mesuré)", False: "mesuré incapable de mener un travail",
                  None: "jamais sondé : le modèle de repli prend sa place"}[verdict]
        constats.append(Constat("atelier", tag, OK if verdict else ALERTE, f"{raison} ({len(roles)} rôle(s))",
                                "" if verdict else f"python scripts/sonder_modeles.py {tag}"))
    return constats


def diagnostiquer() -> list[Constat]:
    """Tous les contrôles. Un contrôle qui plante devient un constat, pas
    une trace : le diagnostic doit finir même sur une installation cassée."""
    constats: list[Constat] = []
    controles: list[tuple[str, Callable[[], list[Constat]]]] = [
        ("binaire", _binaire), ("moteur", _moteur), ("moteur", _table_de_calcul), ("agent", _agent), ("agent", _terminal_isole), ("service", _services),
        ("modèle", _modeles_des_services), ("modèle", _modeles_de_la_voix),
        ("voix", _voix), ("vram", _vram), ("routines", _tickers_tiers), ("sauvegarde", _sauvegardes),
        ("essais", _essais_lents), ("essais", _essai_de_nuit), ("atelier", _preuves_de_l_atelier)]
    for domaine, controle in controles:
        try:
            constats += controle()
        except Exception as exc:  # noqa: BLE001
            constats.append(Constat(domaine, "contrôle", ECHEC, f"{type(exc).__name__}: {exc}"))
    complet = any(c.domaine == "binaire" and c.statut == OK for c in constats)
    try:
        constats += _fenetres(complet)
    except Exception as exc:  # noqa: BLE001
        constats.append(Constat("fenêtre", "contrôle", ECHEC, f"{type(exc).__name__}: {exc}"))
    return _pas_encore_installes(constats) if aucun_modele_installe() else constats


def _pas_encore_installes(constats: list[Constat]) -> list[Constat]:
    """Avant le premier modèle, l'accueil n'a encore posé ni moteur ni agent : la suite, pas une panne. Une installation réussie sur un Linux
    neuf finissait sur cinq échecs (2026-12-31)."""
    return [replace(c, statut=ALERTE) if c.statut == ECHEC and c.sujet in ("llama-server", "Hermes Agent", "service resume") else c for c in constats]


def main(argv: Optional[list[str]] = None) -> int:
    from installer.langue import tr

    argv = sys.argv[1:] if argv is None else argv
    constats = diagnostiquer()
    if "--rapport" in argv:
        from backend import rapport_support

        suite = argv[argv.index("--rapport") + 1:]
        fichier = Path(suite[0]).expanduser() if suite and not suite[0].startswith("-") else None
        try:
            ecrit = rapport_support.ecrire(rapport_support.composer(constats), fichier)
        except (OSError, ValueError) as exc:
            print(exc, file=sys.stderr)
            return 2
        print(tr(f"Rapport pour le support : {ecrit}\nMasqué (secrets, identité, chemins personnels). À relire avant envoi."))
        return 0
    if "--json" in argv:
        print(json.dumps([asdict(c) for c in constats], ensure_ascii=False, indent=2))
    elif "--bref" in argv and not any(c.statut == ECHEC for c in constats):
        # Fin d'une première installation : quinze alertes sur des modèles pas encore choisis faisaient croire à une panne (2027-01-01).
        print(tr("Hermes OS marche. Le reste se règle dans Hermes OS, sur sa page d'accueil."))
    else:
        if "--bref" in argv:
            constats = [c for c in constats if c.statut == ECHEC]
        largeur = max(len(tr(c.sujet)) for c in constats)
        for c in constats:
            print(f"{tr(c.statut):<7} {tr(c.domaine):<9} {tr(c.sujet):<{largeur}}  {tr(c.raison)}")
            if c.action and c.statut != OK:
                print(f"{'':<7} {'':<9} {'':<{largeur}}  → {tr(c.action)}")
        n = {s: sum(c.statut == s for c in constats) for s in (OK, ALERTE, ECHEC)}
        print(tr(f"\n{n[OK]} OK, {n[ALERTE]} alerte{'s' * (n[ALERTE] > 1)}, {n[ECHEC]} échec{'s' * (n[ECHEC] > 1)}"))
    return 1 if any(c.statut == ECHEC for c in constats) else 0


if __name__ == "__main__":
    _lu = lire_la_configuration_en_service()
    if _lu.resolve() != _depot():
        print(f"Configuration lue dans le dépôt en service : {_lu}\n", file=sys.stderr)
    raise SystemExit(main())
