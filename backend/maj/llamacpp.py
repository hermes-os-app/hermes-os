"""Recompiler llama.cpp, l'éprouver sur la carte, et seulement alors
basculer (2026-10-16).

## Pourquoi recompiler

Le paquet système est compilé sans `GGML_CUDA_FA_ALL_QUANTS` : pour une
paire KV mixte (q4_0/f16), l'attention retombe sur le CPU sans une ligne
d'erreur — 4,9 tok/s au lieu de 23,5 sur le 27B (2026-09-28). Une mise à
jour ne peut donc pas être « installer le paquet » : elle recompile la
release visée avec les options de `packaging/omarchy/build-llama-fa.sh`.

## Ne jamais basculer sur une promesse

    compilation dans un dossier neuf (l'ancien binaire n'est pas touché)
    → le binaire répond à --version, ses noyaux FA mixtes existent
    → essai sur la carte, sous bail : l'ANCIEN puis le NOUVEAU binaire, même
      modèle, même KV mixte, mêmes jetons — tous les calques sur le GPU et
      au moins 80 % du débit de l'ancien
    → bascule du lien `actif`, l'ancien gardé en `precedent`

Une compilation qui réussit ne prouve rien : un binaire sans noyaux FA
mixtes compile très bien, et tourne cinq fois moins vite. Seul l'essai
comparatif le montre.

## Le lien `actif`

`~/.local/share/hermes-os-llamacpp/actif` désigne la version servie ; `LLAMACPP_BINARY` doit
pointer à travers lui. Le lien est relu à chaque démarrage de llama-server :
une bascule prend effet au prochain chargement de modèle, sans redémarrer
le backend. La première mise à jour migre `.env` vers ce lien (copie de
sauvegarde à côté) — c'est le seul cas où un redémarrage du backend est
nécessaire, parce que la configuration est lue une fois par processus.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from backend.maj.composants import INSTALLATION, NOM_MARQUEUR, cle_release_llamacpp
from backend.runtime.resources.vram_physique import occupation_physique_linux

logger = logging.getLogger("hermes_os.maj.llamacpp")

Journal = Callable[[str], None]

SCRIPT_COMPILATION = INSTALLATION / "packaging" / "omarchy" / "build-llama-fa.sh"
#: Le modèle d'essai : petit (1,7 Go), texte, en service, donc présent sur la machine. LFM2.5-2.6B, retiré du
#: disque, a fait refuser la mise à jour v0.9.0 avant compilation (2026-11-05).
MODELE_ESSAI = "LFM3-1.7B-Q8_0.gguf"
#: Ce que l'essai retient sur la carte : poids + KV 4k + tampons, large.
VRAM_ESSAI_OCTETS = 4 * 1024**3
PORT_ESSAI = 8097
#: Le nouveau binaire doit tenir au moins ce rapport du débit de l'ancien.
RAPPORT_DEBIT_MIN = 0.80
DELAI_COMPILATION_S = 2 * 3600


class MajLlamaImpossible(RuntimeError):
    """Refus avant toute bascule."""


def dossier_versions() -> Path:
    """Hors de la racine d'état, délibérément : une compilation est un
    artefact qu'on refait, pas un état qu'on sauvegarde. Sous la racine,
    elle entrerait dans `preserve_set()` et chaque mise à jour de Hermes OS
    copierait plusieurs Go de binaires dans sa sauvegarde."""
    d = Path(os.environ.get("HERMES_LLAMACPP_VERSIONS")
             or Path.home() / ".local" / "share" / "hermes-os-llamacpp")
    d.mkdir(parents=True, exist_ok=True)
    return d


def lien_actif() -> Path:
    return dossier_versions() / "actif"


def lien_precedent() -> Path:
    return dossier_versions() / "precedent"


def binaire_de(checkout: Path) -> Path:
    return checkout / "build" / "bin" / "llama-server"


def basculer_lien(lien: Path, cible: Path) -> None:
    """Remplace un lien symbolique d'un seul `rename` : jamais un instant
    où llama-server démarrerait sur un lien absent."""
    tmp = lien.with_name(lien.name + ".tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(cible)
    os.replace(tmp, lien)


# ── compilation ──────────────────────────────────────────────────────

_PROGRES = re.compile(r"\[\s*(\d+)%\]")


def compiler(tag: str, destination: Path, journal: Journal, *, script: Path = SCRIPT_COMPILATION) -> Path:
    if not script.is_file():
        raise MajLlamaImpossible(f"script de compilation absent : {script}")
    binaire = binaire_de(destination)
    if binaire.is_file() and (destination / NOM_MARQUEUR).is_file():
        journal(f"{tag} déjà compilé dans {destination}, réutilisé")
        return binaire
    # Laisser deux cœurs à la machine : la compilation dure ~25 min et le
    # Cockpit, l'embedding et le résumé tournent sur le CPU pendant ce temps.
    jobs = str(max(1, (os.cpu_count() or 4) - 2))
    env = {**os.environ, "LLAMA_FA_COMMIT": tag, "LLAMA_FA_DIR": str(destination), "JOBS": jobs}
    journal(f"compilation de {tag} ({jobs} fils) — environ 25 min")
    journal_compil = destination.parent / f"{destination.name}.compilation.log"
    dernier = -1
    with journal_compil.open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(["nice", "-n", "10", "bash", str(script)], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, start_new_session=True, encoding="utf-8", errors="replace")
        assert proc.stdout is not None
        debut = time.monotonic()
        for ligne in proc.stdout:
            log.write(ligne)
            m = _PROGRES.search(ligne)
            if m and int(m.group(1)) >= dernier + 10:
                dernier = int(m.group(1))
                journal(f"compilation {dernier} %")
            if time.monotonic() - debut > DELAI_COMPILATION_S:
                proc.kill()
                raise RuntimeError(f"compilation au-delà de {DELAI_COMPILATION_S // 60} min, arrêtée")
        code = proc.wait()
    if code != 0 or not binaire.is_file():
        queue = journal_compil.read_text(encoding="utf-8", errors="replace")[-600:]
        raise RuntimeError(f"compilation en échec (code {code}) — {journal_compil} :\n{queue}")
    build = subprocess.run(["git", "-C", str(destination), "rev-list", "--count", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    commit = subprocess.run(["git", "-C", str(destination), "rev-parse", "HEAD"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.strip()
    (destination / NOM_MARQUEUR).write_text(json.dumps({
        "version": list(cle_release_llamacpp(tag)), "tag": tag, "build": int(build or 0),
        "commit": commit, "compile_le": time.time(), "options": "GGML_CUDA_FA_ALL_QUANTS=ON",
    }, indent=1), encoding="utf-8")
    return binaire


# ── essai sur la carte ───────────────────────────────────────────────

@dataclass
class Essai:
    binaire: str
    ok: bool
    debit: Optional[float] = None
    calques_gpu: str = ""
    raison: str = ""


def _calques(log: str) -> tuple[int, int] | None:
    m = re.search(r"offloaded (\d+)/(\d+) layers to GPU", log)
    return (int(m.group(1)), int(m.group(2))) if m else None


#: Part du fichier du modèle qui doit apparaître en VRAM pour dire « sur la carte ».
PART_VRAM_MIN = 0.80


def sur_la_carte(log: str, gain_vram: Optional[int], taille_modele: int) -> tuple[bool, str]:
    """Le modèle tourne-t-il sur la carte ? Réponse et preuve.

    2026-10-17 : llama.cpp v0.7.0 n'écrit plus « offloaded N/N layers to GPU »
    — l'ancien binaire non plus, à ce niveau de verbosité. La mise à jour a
    été refusée (« calques : inconnu ») alors que le nouveau binaire servait
    à 114 tok/s contre 116 pour l'ancien, 3,1 Gio de VRAM occupés. Le journal
    est un indice, pas le critère : une ligne qui disparaît ne doit pas
    refuser un binaire sain. Le critère est la VRAM physique prise par le
    serveur (compteur de la carte), qu'aucun changement de format ne touche.
    Une ligne de journal qui existe et qui annonce un déchargement partiel
    reste un refus.
    """
    c = _calques(log)
    if c is not None and c[0] < c[1]:
        return False, f"calques sur le GPU : {c[0]}/{c[1]}"
    if gain_vram is None:
        if c is not None:
            return True, f"{c[0]}/{c[1]}"
        return False, "ni journal de déchargement ni compteur de VRAM : non vérifiable"
    if taille_modele and gain_vram < PART_VRAM_MIN * taille_modele:
        return False, (f"VRAM occupée : {gain_vram / 1024**3:.2f} Gio pour un modèle de "
                       f"{taille_modele / 1024**3:.2f} Gio")
    return True, f"{c[0]}/{c[1]}" if c else f"VRAM +{gain_vram / 1024**3:.1f} Gio"


def essayer(binaire: str, modele: Path, *, port: int = PORT_ESSAI, jetons: int = 128) -> Essai:
    """Charge le modèle d'essai, KV mixte q4_0/f16, et mesure le débit de
    génération. Le KV mixte est le point : c'est lui qui retombait sur le
    CPU sans les noyaux FA_ALL_QUANTS."""
    argv = [binaire, "-m", str(modele), "-ngl", "99", "-dev", "ROCm0", "-sm", "none", "-fa", "on",
            "-ctk", "q4_0", "-ctv", "f16", "-c", "4096", "-np", "1",
            "--host", "127.0.0.1", "--port", str(port)]
    log_path = Path(f"/tmp/hermes-maj-essai-{port}.log")
    avant = occupation_physique_linux()
    gain_vram: Optional[int] = None
    with log_path.open("w") as log:
        proc = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        prete = False
        for _ in range(240):
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:  # noqa: S310
                    prete = r.status == 200
            except Exception:  # noqa: BLE001 — pas encore prêt
                prete = False
            if prete:
                break
            time.sleep(0.5)
        pendant = occupation_physique_linux()
        if avant is not None and pendant is not None:
            gain_vram = pendant - avant
        texte_log = log_path.read_text(errors="replace", encoding="utf-8")
        if not prete:
            return Essai(binaire, False, raison="le serveur n'a pas démarré : " + texte_log[-400:])
        corps = json.dumps({"prompt": "Explique en trois phrases ce qu'est un compilateur.",
                            "n_predict": jetons, "temperature": 0, "cache_prompt": False}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/completion", data=corps,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:  # noqa: S310
            reponse = json.loads(r.read())
        texte_log = log_path.read_text(errors="replace", encoding="utf-8")
        debit = (reponse.get("timings") or {}).get("predicted_per_second")
        carte_ok, preuve = sur_la_carte(texte_log, gain_vram, modele.stat().st_size)
        essai = Essai(binaire, True, float(debit) if debit else None, preuve)
        if not reponse.get("content"):
            essai.ok, essai.raison = False, "aucun texte généré"
        elif not carte_ok:
            essai.ok, essai.raison = False, f"calques sur le GPU : {preuve}"
        elif not essai.debit:
            essai.ok, essai.raison = False, "débit non rapporté par le serveur"
        return essai
    except Exception as exc:  # noqa: BLE001
        return Essai(binaire, False, raison=str(exc))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()


def comparer(ancien: Essai, nouveau: Essai) -> tuple[bool, str]:
    if not nouveau.ok:
        return False, f"le nouveau binaire échoue à l'essai : {nouveau.raison}"
    if not ancien.ok or not ancien.debit:
        # Sans référence, on ne compare pas : on le dit, et on exige au
        # moins que le nouveau ait tout servi sur la carte (vérifié ci-dessus).
        return True, (f"nouveau : {nouveau.debit:.1f} tok/s, calques {nouveau.calques_gpu} ; "
                      f"ancien non mesurable ({ancien.raison})")
    rapport = nouveau.debit / ancien.debit
    resume = (f"ancien {ancien.debit:.1f} tok/s → nouveau {nouveau.debit:.1f} tok/s "
              f"({rapport:.0%}), calques {nouveau.calques_gpu}")
    if rapport < RAPPORT_DEBIT_MIN:
        return False, f"débit en recul au-delà de {1 - RAPPORT_DEBIT_MIN:.0%} : {resume}"
    return True, resume


def essai_comparatif(ancien: str, nouveau: str, modele: Path, journal: Journal, *,
                     ordonnanceur: object = None, arreter_llama: Callable[[], None] | None = None) -> tuple[bool, str]:
    """Les deux essais sous un seul bail : la carte ne peut pas être
    occupée par une mission entre les deux mesures."""
    from backend.runtime.execution_lease import BailRefuse, get_execution_scheduler

    ordo = ordonnanceur or get_execution_scheduler()
    if ordo.llama_server_tenu() is not None:  # type: ignore[attr-defined]
        raise MajLlamaImpossible("llama-server est tenu par un bail : essai reporté")
    if arreter_llama:
        journal("déchargement du modèle résident (aucun bail ne le tient)")
        arreter_llama()
    try:
        bail = ordo.accorder(source="maj", model="llamacpp-essai", task_type="essai_binaire",  # type: ignore[attr-defined]
                             resource_bytes=VRAM_ESSAI_OCTETS, raison="essai d'un nouveau llama-server",
                             decideur="mise_a_jour")
    except BailRefuse as exc:
        raise MajLlamaImpossible(f"GPU non disponible pour l'essai : {exc}") from exc
    try:
        journal("essai de l'ancien binaire sur la carte")
        a = essayer(ancien, modele)
        journal("essai du nouveau binaire sur la carte")
        n = essayer(nouveau, modele)
    finally:
        ordo.liberer(bail)  # type: ignore[attr-defined]
    return comparer(a, n)


# ── bascule ──────────────────────────────────────────────────────────

def binaire_via_actif() -> str:
    return str(binaire_de(lien_actif()))


def migrer_env(fichier_env: Path, journal: Journal) -> bool:
    """Pointe `LLAMACPP_BINARY` sur le lien `actif`. Rend vrai si `.env` a
    changé — le backend doit alors redémarrer pour relire sa configuration."""
    voulu = f"LLAMACPP_BINARY={binaire_via_actif()}"
    lignes = fichier_env.read_text(encoding="utf-8").splitlines() if fichier_env.is_file() else []
    if voulu in lignes:
        return False
    sauvegarde = fichier_env.with_name(f"{fichier_env.name}.avant-maj-{time.strftime('%Y%m%d-%H%M%S')}")
    if fichier_env.is_file():
        shutil.copy2(fichier_env, sauvegarde)
    nouvelles = [l for l in lignes if not l.startswith("LLAMACPP_BINARY=")] + [voulu]
    tmp = fichier_env.with_name(fichier_env.name + ".tmp")
    tmp.write_text("\n".join(nouvelles) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, fichier_env)
    journal(f".env : {voulu} (ancien fichier : {sauvegarde.name})")
    return True


def checkout_de(binaire: str) -> Path:
    return Path(binaire).resolve().parent.parent.parent


def mettre_a_jour(tag: str, journal: Journal, *, binaire_actuel: Optional[str] = None,
                  repertoire_modeles: Optional[Path] = None, fichier_env: Path = INSTALLATION / ".env",
                  arreter_llama: Callable[[], None] | None = None) -> tuple[str, bool]:
    """(résumé, redémarrage du backend nécessaire)."""
    from backend.core.config import get_settings

    reglages = get_settings()
    binaire_actuel = binaire_actuel or reglages.llamacpp_binary
    modele = (repertoire_modeles or Path(reglages.llamacpp_gguf_dir)) / MODELE_ESSAI
    if not modele.is_file():
        raise MajLlamaImpossible(f"modèle d'essai absent : {modele}")
    ancien_checkout = checkout_de(binaire_actuel)
    destination = dossier_versions() / tag
    nouveau = compiler(tag, destination, journal)

    from backend.runtime.llamacpp_binary import verifier_binaire

    journal("contrôle statique du nouveau binaire")
    v = verifier_binaire(str(nouveau))
    if not v.kv_mixte_sur_gpu:
        raise RuntimeError(f"nouveau binaire sans noyaux FA mixtes ({v.verdict} : {v.raison}) — non basculé")

    ok, resume = essai_comparatif(binaire_actuel, str(nouveau), modele, journal, arreter_llama=arreter_llama)
    if not ok:
        raise RuntimeError(f"{resume} — non basculé, l'ancien binaire reste servi")

    journal("bascule")
    if ancien_checkout != destination:
        basculer_lien(lien_precedent(), ancien_checkout)
    basculer_lien(lien_actif(), destination)
    redemarrer = migrer_env(fichier_env, journal)
    effet = ("effectif après redémarrage du backend (première bascule : .env pointé sur le lien actif)"
             if redemarrer else "effectif au prochain chargement de modèle")
    return f"{tag} : {resume} ; {effet}", redemarrer


def revenir() -> str:
    """Rebascule sur la version précédente — un `rename`, sans recompiler."""
    precedent, actif = lien_precedent(), lien_actif()
    if not precedent.is_symlink():
        raise MajLlamaImpossible("aucune version précédente enregistrée")
    ancien = Path(os.readlink(precedent))
    courant = Path(os.readlink(actif)) if actif.is_symlink() else None
    basculer_lien(actif, ancien)
    if courant is not None:
        basculer_lien(precedent, courant)
    return f"llama.cpp servi depuis {ancien} (au prochain chargement de modèle)"
