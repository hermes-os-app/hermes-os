"""Recompiler Strata, l'éprouver sur la carte, et seulement alors basculer (2026-12-11).

Strata sert les modèles que llama.cpp ne lit pas (Mistral 5 Nano, Swift-Heretic : docs/INTEGRATIONS.md).
Ses releases (`vX.Y.Z` de Niko1221/Strata) se compilent ici, comme llama.cpp, parce que ses paquets Linux visent les
roues ROCm TheRock et non le ROCm du système, et que la RX 6000 n'y est que « compilée, jamais essayée ».

    sources clonées au tag (seul moment où il faut le réseau, avec le pip du serveur)
    → compilation dans bwrap sans réseau, dans un dossier neuf : l'ancien moteur n'est pas touché
    → les programmes servis existent et trouvent leurs bibliothèques
    → essai sur la carte, sous bail : Inkling 2 Mini sur l'ANCIEN puis le NOUVEAU moteur, même réponse demandée,
      au moins 80 % du débit de l'ancien
    → bascule du lien `actif`, l'ancien gardé en `precedent`

Inkling sert d'essai parce qu'il est le plus léger des modèles servis par Strata (10,8 Gio sur la carte) et qu'il passe
par `strata-inkling`, le programme qui change le plus d'une release à l'autre.

Les notes des bancs survivent à la bascule : l'empreinte d'une note ne contient pas la version du moteur, l'Arsenal dit seulement
qu'elle a changé (`benchmark_suite/echelle/memoire.py`, 2026-12-29).
"""

from __future__ import annotations

import base64
import io
import filecmp
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from backend.core.plateforme import SIGKILL
from backend.maj.composants import INSTALLATION

Journal = Callable[[str], None]

DEPOT = "https://github.com/Niko1221/Strata.git"
SCRIPT_COMPILATION = INSTALLATION / "packaging" / "omarchy" / "build-strata.sh"
LANCEUR_ESSAI = INSTALLATION / "packaging" / "omarchy" / "strata-inkling.sh"
PROGRAMMES = ("strata", "strata-device", "strata-inkling", "strata-q4exp", "strata-nemochonk")
#: Le lecteur d'images de Swift-Heretic. Hors de `PROGRAMMES` : son absence ne retient jamais une mise à jour (décision de l'opérateur,
#: 2026-12-24), elle se répare (`_rendre_la_vue`).
LECTEUR = "strata-vision"
#: Ce qu'Inkling retient sur la carte (10,8 Gio mesurés le 2026-11-27), large.
VRAM_ESSAI_OCTETS = 12 * 1024**3
#: Les Qwen4, large.
#: Mesuré à la fenêtre servie la plus grande (15,0 Gio nets à un million de jetons, 2026-12-23).
VRAM_ESSAI_QWEN4_OCTETS = int(15.2 * 1024**3)
#: 8096 est le service de résumé : un essai sur ce port aurait répondu avec lui, ou refusé de démarrer.
PORT_ESSAI = 8196
FENETRE_ESSAI = 8192
RAPPORT_DEBIT_MIN = 0.80
DELAI_COMPILATION_S = 2 * 3600
DELAI_DEMARRAGE_S = 600


@dataclass(frozen=True)
class Famille:
    """Un modèle servi par Strata, que la bascule touche en plus d'Inkling."""
    nom: str
    lanceur: str
    variable_moteur: str
    pack: str
    #: La plus grande fenêtre servie. L'essai à 8 192 passait alors que 524k et un million se bloquaient au démarrage.
    fenetre: int = FENETRE_ESSAI
    #: Il lit des images : l'essai lui en montre une. Le lanceur se passe du lecteur absent sans une erreur, et le Studio
    #: décrivait alors des images qu'il n'avait pas vues (relevé par l'opérateur le 2026-12-24).
    vision: bool = False
    #: Lien vers le moteur de ce seul modèle, quand la nouvelle version ne lui rend pas la vue : les autres avancent sans lui.
    epingle: str = ""


#: Inkling seul servait d'essai jusqu'au 2026-12-23 : la 0.2.35 est passée, et Qwen4 ne démarrait plus (il convertit son
#: fichier au premier lancement, avec une bibliothèque que l'installation ne copiait pas). Chaque famille installée
#: répond donc une fois sur le nouveau moteur avant la bascule.
FAMILLES = (
    Famille("Qwen4 Compact", "strata-qwen4.sh", "STRATA_QWEN4_MOTEUR", "qwen4-35b-a3b", 1_048_576),
    # Le chat, le Studio et les images depuis le 2026-12-30.
    Famille("Swift-Heretic", "strata-swift-heretic.sh", "STRATA_HERETIC_MOTEUR", "swift-heretic-35b-q4kxl", 524_288, vision=True,
            epingle="actif-swift-heretic"),
    # 2026-12-29 : sept rôles sur dix-huit, et le seul essai de `strata-nemochonk`. Texte seul : il n'a pas de lien à épingler.
    Famille("Mistral 5 Nano", "strata-mistral.sh", "STRATA_MISTRAL_MOTEUR", "mistral-5-nano", 262_144),
)


class MajStrataImpossible(RuntimeError):
    """Refus avant toute bascule."""


def installation() -> Path:
    """L'installation unique de Strata, hors du dépôt et de la racine d'état (les sauvegardes ne l'emportent pas)."""
    return Path(os.environ.get("HERMES_OS_STRATA") or Path.home() / ".local/share/hermes-os-strata")


def lien_actif() -> Path:
    return installation() / "actif"


def lien_precedent() -> Path:
    return installation() / "precedent"


def moteur_servi() -> Path:
    """Le moteur que lisent les lanceurs : le lien `actif`, sinon `moteur/`, l'installation d'avant ce module."""
    return lien_actif() if lien_actif().exists() else installation() / "moteur"


_VERSION = re.compile(r"\bv?(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?\b")


def cle_version(texte: str) -> tuple[int, ...]:
    m = _VERSION.search(texte or "")
    return tuple(int(x) for x in m.groups() if x is not None) if m else ()


def version_installee(moteur: Optional[Path] = None) -> str:
    """`vX.Y.Z` lu dans le VERSION du moteur servi ; "" s'il est illisible (jamais supposé à jour)."""
    try:
        texte = ((moteur or moteur_servi()) / "VERSION").read_text(encoding="utf-8")
    except OSError:
        return ""
    cle = cle_version(texte)
    return "v" + ".".join(map(str, cle)) if cle else ""


_TAG = re.compile(r"refs/tags/(v\d+\.\d+\.\d+(?:\.\d+)?)$")


def derniere_release(lire: Callable[[], str] | None = None) -> str:
    """Le plus haut tag `vX.Y.Z[.W]` du dépôt : les tags sont les releases de Strata, rien d'autre n'en porte."""
    def _lire() -> str:
        r = subprocess.run(["git", "ls-remote", "--tags", DEPOT], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout).strip()[:300])
        return r.stdout
    tags = [m.group(1) for ligne in (lire or _lire)().splitlines() if (m := _TAG.search(ligne.strip()))]
    if not tags:
        raise RuntimeError("aucun tag de release lisible")
    return max(tags, key=cle_version)


def basculer_lien(lien: Path, cible: Path) -> None:
    tmp = lien.with_name(lien.name + ".tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(cible)
    os.replace(tmp, lien)


# ── compilation ──────────────────────────────────────────────────────

def sources(tag: str, journal: Journal) -> Path:
    dossier = installation() / "sources" / tag
    if (dossier / "engine").is_dir():
        return dossier
    journal(f"téléchargement des sources {tag}")
    if dossier.exists():
        shutil.rmtree(dossier)
    dossier.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", tag, DEPOT, str(dossier)], capture_output=True,
                       text=True, timeout=1800, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise MajStrataImpossible(f"sources {tag} injoignables : {(r.stderr or r.stdout).strip()[:300]}")
    return dossier


def sans_reseau(cmd: list[str]) -> list[str]:
    """La compilation n'a rien à télécharger : dans bwrap, elle ne le peut pas (comme les compilations à la main)."""
    bwrap = shutil.which("bwrap")
    return [bwrap, "--dev-bind", "/", "/", "--unshare-net", *cmd] if bwrap else cmd


def compiler(tag: str, src: Path, destination: Path, journal: Journal, *, script: Path = SCRIPT_COMPILATION) -> None:
    if all((destination / "bin" / p).is_file() for p in PROGRAMMES) and (destination / "VERSION").is_file():
        journal(f"{tag} déjà compilé : {destination}")
        return
    jobs = max(1, (os.cpu_count() or 4) - 2)
    journal(f"compilation de {tag} ({jobs} fils) — environ 8 min")
    log = destination.with_name(destination.name + ".compilation.log")
    env = {**os.environ, "STRATA_SRC": str(src), "STRATA_OUT": str(destination), "JOBS": str(jobs)}
    with open(log, "w", encoding="utf-8") as sortie:
        p = subprocess.Popen(sans_reseau(["nice", "-n", "10", "bash", str(script)]), env=env, stdout=subprocess.PIPE,
                             stderr=sortie, text=True, encoding="utf-8", errors="replace")
        debut = time.time()
        assert p.stdout is not None
        for ligne in p.stdout:
            sortie.write(ligne)
            if ligne.startswith("[strata]"):
                journal("compilation " + ligne[len("[strata]"):].strip())
            if time.time() - debut > DELAI_COMPILATION_S:
                p.kill()
                raise RuntimeError(f"compilation au-delà de {DELAI_COMPILATION_S // 60} min — abandonnée ({log})")
        if p.wait() != 0:
            raise RuntimeError(f"compilation échouée (sortie {p.returncode}) — voir {log}")
    manquants = [p for p in PROGRAMMES if not (destination / "bin" / p).is_file()]
    if manquants:
        raise RuntimeError(f"programmes absents après compilation : {', '.join(manquants)}")
    (destination / "VERSION").write_text(f"Strata {tag}, HIP gfx1030, compilé depuis {src} le {time.strftime('%Y-%m-%d')} "
                                         f"(packaging/omarchy/build-strata.sh, mise à jour du Cockpit)\n", encoding="utf-8")


def installer_python(destination: Path, journal: Journal) -> None:
    """Le Python du serveur de Strata, dans le dossier du moteur : le lien `actif` bascule les deux ensemble."""
    venv = destination / "venv"
    if (venv / "bin" / "python").exists():
        return
    journal("dépendances Python du serveur")
    subprocess.run(["python3", "-m", "venv", str(venv)], check=True, capture_output=True, timeout=300)
    r = subprocess.run([str(venv / "bin" / "pip"), "install", "-q", "-r", str(destination / "terminal" / "requirements.txt")],
                       capture_output=True, text=True, timeout=1800, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        shutil.rmtree(venv, ignore_errors=True)
        raise RuntimeError(f"pip a échoué : {(r.stderr or r.stdout).strip()[-300:]}")


def controle_statique(destination: Path) -> None:
    """Chaque programme trouve ses bibliothèques : un ROCm mis à jour entre-temps se voit ici, pas au premier client."""
    for p in PROGRAMMES:
        r = subprocess.run(["ldd", str(destination / "bin" / p)], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
        absentes = [l.split()[0] for l in r.stdout.splitlines() if "not found" in l]
        if absentes:
            raise RuntimeError(f"{p} : bibliothèques introuvables : {', '.join(absentes)}")
    if not (destination / "terminal" / "third_party" / "strata-gguf-py" / "gguf").is_dir():
        raise RuntimeError("bibliothèque GGUF absente de terminal/third_party : Qwen4 ne démarrerait pas")


# ── essai sur la carte ───────────────────────────────────────────────

@dataclass
class Essai:
    moteur: str
    ok: bool
    debit: float = 0.0
    raison: str = ""
    #: A-t-il lu l'image d'essai ? `None` : ce modèle n'en lit pas.
    voit: Optional[bool] = None
    #: Le moteur où ce modèle doit rester ; posé à la bascule, jamais avant.
    garder: Optional[Path] = None


def _http(chemin: str, corps: Optional[dict] = None, delai: float = 600) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT_ESSAI}{chemin}", json.dumps(corps).encode() if corps else None,
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=delai) as r:  # noqa: S310 — boucle locale
        return json.loads(r.read())


NOMBRE_D_ESSAI = "4827"


def texte_d_essai() -> str:
    """Environ 20 000 jetons, la taille des consignes de l'agent, et un nombre à y retrouver. Une question courte ne prouvait rien :
    la 0.2.45 y répondait avec Mistral, puis tombait sur « memory access fault » au premier texte long (2026-12-29)."""
    lignes = [f"Fiche {i} : l'outil {i} lit un dossier et rend la valeur {i * 7 % 1000}." for i in range(900)]
    lignes[300] = f"Le code du coffre est {NOMBRE_D_ESSAI}."
    return "\n".join(lignes) + "\n\nQuel est le code du coffre ? Réponds seulement par le nombre."


def image_d_essai() -> list[dict]:
    """Une image qui porte un nombre, et la question : sans lecteur d'images, aucun modèle ne le devine."""
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (640, 320), "white")
    ImageDraw.Draw(image).text((120, 80), NOMBRE_D_ESSAI, fill="black", font=ImageFont.load_default(size=160))
    tampon = io.BytesIO()
    image.save(tampon, "PNG")
    return [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode()}},
            {"type": "text", "text": "Quel nombre est écrit sur cette image ? Réponds seulement par ce nombre."}]


def essayer(moteur: Path, *, jetons: int = 128, famille: Optional[Famille] = None) -> Essai:
    """Ce modèle (Inkling par défaut) sur ce moteur, sur un port à lui : une question, le débit des `timings`."""
    if famille is None:
        lanceur = LANCEUR_ESSAI
        env = {**os.environ, "STRATA_INKLING_MOTEUR": str(moteur), "STRATA_INKLING_VENV": str(moteur / "venv")
               if (moteur / "venv").exists() else str(installation() / "venv")}
    else:
        lanceur = LANCEUR_ESSAI.parent / famille.lanceur
        env = {**os.environ, famille.variable_moteur: str(moteur)}
    log = open(f"/tmp/hermes-maj-strata-{PORT_ESSAI}.log", "w", encoding="utf-8")
    fenetre = famille.fenetre if famille else FENETRE_ESSAI
    p = subprocess.Popen([str(lanceur), str(PORT_ESSAI), str(fenetre)], env=env, start_new_session=True,
                         stdout=log, stderr=subprocess.STDOUT)
    try:
        debut = time.time()
        while True:
            if p.poll() is not None:
                return Essai(str(moteur), False, raison=f"le serveur s'est arrêté (sortie {p.returncode})")
            try:
                _http("/v1/models", delai=5)
                break
            except Exception:  # noqa: BLE001 — pas encore prêt
                if time.time() - debut > DELAI_DEMARRAGE_S:
                    return Essai(str(moteur), False, raison=f"pas prêt en {DELAI_DEMARRAGE_S // 60} min")
                time.sleep(3)
        question = {"messages": [{"role": "user", "content": "Explique en détail ce qu'est un cache de clés et valeurs."}],
                    "max_tokens": jetons, "temperature": 0}
        _http("/v1/chat/completions", {**question, "max_tokens": 8})  # chauffe
        r = _http("/v1/chat/completions", question)
        debit = float((r.get("timings") or {}).get("predicted_per_second") or 0)
        message = (r.get("choices") or [{}])[0].get("message") or {}
        texte = message.get("content") or message.get("reasoning_content") or ""   # un modèle qui réfléchit répond tard
        if debit <= 0 or not texte.strip():
            return Essai(str(moteur), False, raison="réponse vide ou débit illisible")
        if famille:
            lu = _http("/v1/chat/completions", {"messages": [{"role": "user", "content": texte_d_essai()}], "max_tokens": 200,
                                                "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
            if NOMBRE_D_ESSAI not in (((lu.get("choices") or [{}])[0].get("message") or {}).get("content") or ""):
                return Essai(str(moteur), False, debit=debit, raison="un long texte est mal relu")
        if famille and famille.vision:
            lu = _http("/v1/chat/completions", {"messages": [{"role": "user", "content": image_d_essai()}], "max_tokens": 400,
                                                "temperature": 0, "chat_template_kwargs": {"enable_thinking": False}})
            vu = ((lu.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            return Essai(str(moteur), True, debit=debit, voit=NOMBRE_D_ESSAI in vu)
        return Essai(str(moteur), True, debit=debit)
    except (OSError, ValueError) as exc:   # HTTPError est un OSError : un moteur qui se fige répond 503
        return Essai(str(moteur), False, raison=f"pas de réponse à la question d'essai : {exc}")
    finally:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(60)
        except Exception:  # noqa: BLE001
            try:
                os.killpg(p.pid, SIGKILL)
            except ProcessLookupError:
                pass
        log.close()


def comparer(ancien: Essai, nouveau: Essai) -> tuple[bool, str]:
    if not nouveau.ok:
        return False, f"nouveau moteur en échec : {nouveau.raison}"
    if not ancien.ok:
        return True, f"ancien moteur en échec ({ancien.raison}) ; nouveau {nouveau.debit:.1f} tok/s"
    rapport = nouveau.debit / ancien.debit
    resume = f"Inkling : ancien {ancien.debit:.1f} tok/s → nouveau {nouveau.debit:.1f} tok/s ({rapport:.0%})"
    return rapport >= RAPPORT_DEBIT_MIN, resume


def essai_comparatif(ancien: Path, nouveau: Path, journal: Journal, *, ordonnanceur: object = None,
                     arreter_llama: Callable[[], None] | None = None) -> tuple[bool, str]:
    """Les deux essais sous un seul bail, comme llama.cpp : rien ne prend la carte entre les deux mesures."""
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

    ordo = ordonnanceur or get_execution_scheduler()
    if ordo.llama_server_tenu() is not None:  # type: ignore[attr-defined]
        raise MajStrataImpossible("le serveur de modèles est tenu par un bail : essai reporté")
    if arreter_llama:
        journal("déchargement du modèle résident (aucun bail ne le tient)")
        arreter_llama()
    try:
        bail = ordo.accorder(source="maj", model="strata-essai", task_type="essai_binaire",  # type: ignore[attr-defined]
                             resource_bytes=VRAM_ESSAI_OCTETS, raison="essai d'un nouveau moteur Strata",
                             decideur="mise_a_jour")
    except BailRefuse as exc:
        raise MajStrataImpossible(f"GPU non disponible pour l'essai : {exc}") from exc
    try:
        journal("essai de l'ancien moteur sur la carte (Inkling 2 Mini)")
        a = essayer(ancien)
        journal("essai du nouveau moteur sur la carte")
        n = essayer(nouveau)
    finally:
        ordo.liberer(bail)  # type: ignore[attr-defined]
    return comparer(a, n)


def familles_installees() -> list[Famille]:
    return [f for f in FAMILLES if (installation() / "packs" / f.pack).is_dir()]


def _rendre_la_vue(famille: Famille, essai: Essai, nouveau: Path, ancien: Optional[Path], journal: Journal) -> Essai:
    """Heretic a perdu la vue à deux mises à jour de Strata sur deux. Aucune ne l'attend plus : on la lui rend.

    D'abord le dernier lecteur qui a lu l'image d'essai (il ne dépend que du système, pas du moteur). Sinon il reste seul sur son
    moteur d'avant, où il voit, et la mise à jour suivante réessaie."""
    prouve, neuf = installation() / "vision" / LECTEUR, nouveau / "bin" / LECTEUR
    if essai.voit:
        if neuf.is_file():
            prouve.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(neuf, prouve)
        return essai
    if essai.ok and prouve.is_file() and not (neuf.is_file() and filecmp.cmp(prouve, neuf, shallow=False)):
        journal(f"{famille.nom} ne lit pas l'image d'essai : reprise du dernier lecteur qui marchait")
        if neuf.is_file():
            neuf.replace(neuf.with_name(LECTEUR + ".refuse"))
        neuf.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prouve, neuf)
        repris = essayer(nouveau, famille=famille)
        if repris.ok and repris.voit:
            return repris
    lien = installation() / famille.epingle
    avant = lien.resolve() if lien.exists() else ancien.resolve() if ancien else None
    if avant is None or avant == nouveau.resolve():
        journal(f"{famille.nom} ne lit pas les images avec cette version ; il répond aux textes")
        return essai
    journal(f"{famille.nom} reste sur {avant.name}, où il lit les images ; les autres modèles passent à la nouvelle version")
    return Essai(essai.moteur, True, essai.debit, "reste sur " + avant.name, essai.voit, garder=avant)


def essai_des_familles(nouveau: Path, journal: Journal, *, ancien: Optional[Path] = None, ordonnanceur: object = None) -> list[Essai]:
    """Chaque autre modèle installé démarre, répond et garde son débit sur le nouveau moteur. S'arrête au premier échec.

    Le débit n'était jugé que sur Inkling : la 0.2.41 lui laissait le sien et prenait un tiers de celui de Qwen4."""
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

    ordo = ordonnanceur or get_execution_scheduler()
    resultats: list[Essai] = []
    for famille in familles_installees():
        try:
            bail = ordo.accorder(source="maj", model="strata-essai", task_type="essai_binaire",  # type: ignore[attr-defined]
                                 resource_bytes=VRAM_ESSAI_QWEN4_OCTETS, raison=f"essai de {famille.nom}",
                                 decideur="mise_a_jour")
        except BailRefuse as exc:
            raise MajStrataImpossible(f"GPU non disponible pour l'essai de {famille.nom} : {exc}") from exc
        try:
            journal(f"essai du nouveau moteur avec {famille.nom}")
            essai = essayer(nouveau, famille=famille)
            if famille.vision and essai.ok:
                essai = _rendre_la_vue(famille, essai, nouveau, ancien, journal)
            if essai.ok and essai.garder is None and ancien is not None:
                avant = essayer(ancien, famille=famille)
                if avant.ok and essai.debit < RAPPORT_DEBIT_MIN * avant.debit:
                    # Un creux juste après le chargement a fait refuser la 0.2.45 à 22 tok/s, elle qui en donne 38 (2026-12-29).
                    journal(f"{famille.nom} : {essai.debit:.0f} tok/s au lieu de {avant.debit:.0f}, mesuré une seconde fois")
                    encore = essayer(nouveau, famille=famille)
                    if encore.ok and encore.debit > essai.debit:
                        essai.debit = encore.debit
                if avant.ok and essai.debit < RAPPORT_DEBIT_MIN * avant.debit:
                    essai = Essai(essai.moteur, False, essai.debit, f"{essai.debit:.0f} tok/s au lieu de {avant.debit:.0f}")
        finally:
            ordo.liberer(bail)  # type: ignore[attr-defined]
        essai.moteur = famille.nom
        resultats.append(essai)
        if not essai.ok:
            break
    return resultats


# ── bascule ──────────────────────────────────────────────────────────

def pack_essai() -> Path:
    return installation() / "packs" / "inkling-2-mini-sq15"


def mettre_a_jour(tag: str, journal: Journal, *, arreter_llama: Callable[[], None] | None = None) -> str:
    # Inkling a quitté le disque le 2026-12-29 : chaque modèle installé est comparé à l'ancien moteur, il n'est plus indispensable.
    inkling = pack_essai().is_dir()
    if not inkling and not familles_installees():
        raise MajStrataImpossible(f"modèle d'essai absent : {pack_essai()}, et aucun autre modèle de Strata installé")
    ancien = moteur_servi().resolve()
    destination = installation() / f"moteur-{tag.lstrip('v')}"
    src = sources(tag, journal)
    compiler(tag, src, destination, journal)
    installer_python(destination, journal)
    journal("contrôle statique des programmes")
    controle_statique(destination)
    if inkling:
        ok, resume = essai_comparatif(ancien, destination, journal, arreter_llama=arreter_llama)
    else:
        from backend.runtime.execution_lease import get_execution_scheduler

        # Même garde que l'essai d'Inkling : jamais d'arrêt d'un serveur qu'un bail tient.
        if get_execution_scheduler().llama_server_tenu() is not None:
            raise MajStrataImpossible("le serveur de modèles est tenu par un bail : essai reporté")
        if arreter_llama is not None:
            arreter_llama()
        ok, resume = True, "essai par les modèles installés"
    if not ok:
        raise RuntimeError(f"{resume} — non basculé, l'ancien moteur reste servi")
    for essai in essai_des_familles(destination, journal, ancien=ancien):
        if not essai.ok:
            raise RuntimeError(f"{essai.moteur} ne passe pas sur {tag} ({essai.raison}) — non basculé, "
                               "l'ancien moteur reste servi")
        resume += f" ; {essai.moteur} " + (essai.raison if essai.garder else f"{essai.debit:.0f} tok/s"
                                           + (", sans les images pour l'instant" if essai.voit is False else ""))
        famille = next((f for f in FAMILLES if f.nom == essai.moteur and f.epingle), None)
        if famille and essai.garder:
            basculer_lien(installation() / famille.epingle, essai.garder)
        elif famille:
            (installation() / famille.epingle).unlink(missing_ok=True)
    journal("bascule")
    if ancien != destination.resolve():
        basculer_lien(lien_precedent(), ancien)
    basculer_lien(lien_actif(), destination)
    return f"{tag} : {resume} ; effectif au prochain chargement d'un modèle de Strata (les notes des bancs restent)"


def revenir() -> str:
    precedent, actif = lien_precedent(), lien_actif()
    if not precedent.is_symlink():
        raise MajStrataImpossible("aucune version précédente enregistrée")
    ancien = Path(os.readlink(precedent))
    courant = Path(os.readlink(actif)) if actif.is_symlink() else None
    basculer_lien(actif, ancien)
    if courant is not None:
        basculer_lien(precedent, courant)
    return f"Strata servi depuis {ancien} (au prochain chargement de modèle)"
