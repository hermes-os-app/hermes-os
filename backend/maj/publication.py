"""Publier une version de Hermes OS pour les autres PC. **Ne part jamais dans le paquet** (`packaging/windows/assembler.py`).

    python -m backend.maj.publication preparer            une fois : la clé, le lien secret, le petit serveur
    python -m backend.maj.publication adresse             ce que `assembler.py --source` attend
    python -m backend.maj.publication fabriquer           ce que lance le bouton « Publier »
    python -m backend.maj.publication essayer             tout contrôler sans rien publier (`controles.py`)

Trois verrous, du plus visible au plus solide. Le bouton et ses routes n'existent que si `est_l_auteur()`. Ce fichier n'est pas livré
aux autres. Et surtout, une version ne vaut que signée par la clé privée, qui ne quitte pas ce PC : les copies installées portent
l'autre moitié (`config/publication_cle_publique.txt`) et refusent le reste (`versions_signees.py`).

Perdre cette clé, c'est ne plus pouvoir mettre à jour les copies déjà installées. Elle vit dans la racine d'état, donc dans la
sauvegarde de nuit.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Callable, Optional

from backend.maj import controles
from backend.maj.composants import INSTALLATION
from backend.maj.versions_signees import CLE_PUBLIQUE, NOM_FICHE, cle_publique

UNITE = "hermes-os-publication"
SERVEUR = "hermes-os-versions"
PORT = 8045
PORT_PUBLIC = 10000
CHEMIN_PUBLIC = "/versions-hermes-os"
#: Un nom neutre : Next écrit le chemin de construction dans ce qu'il produit, et le dossier personnel porte le nom de l'auteur.
ATELIER = Path("/var/tmp/hermes-os-publication")
GARDEES = 2
#: Windows s'arrête à 260 caractères, dossier d'installation compris.
CHEMIN_MAX = 170


def dossier() -> Path:
    from backend.core import etat

    d = etat.racine() / "config" / "publication"
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def versions() -> Path:
    from backend.core import etat

    d = etat.racine() / "versions"
    d.mkdir(exist_ok=True)
    return d


def _cle_privee():  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    return load_pem_private_key((dossier() / "cle_privee.pem").read_bytes(), password=None)


def _moitie_publique(cle) -> bytes:  # type: ignore[no-untyped-def]
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return cle.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def est_l_auteur() -> bool:
    """La clé privée est là, et c'est celle que les copies installées reconnaissent. Une clé fabriquée ailleurs ne suffit pas."""
    try:
        return (INSTALLATION / ".git").exists() and _moitie_publique(_cle_privee()) == cle_publique()
    except (OSError, ValueError):
        return False


def signer(fiche: dict) -> dict:
    texte = json.dumps(fiche, ensure_ascii=False)
    return {"fiche": texte, "signature": base64.b64encode(_cle_privee().sign(texte.encode("utf-8"))).decode("ascii")}


# ── Ce qui est publié ────────────────────────────────────────────────────

def _git(*args: str) -> str:
    r = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(INSTALLATION), *args], capture_output=True, text=True, timeout=60, encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:])
    return r.stdout.strip()


def derniere() -> dict:
    try:
        return json.loads(json.loads((versions() / NOM_FICHE).read_text(encoding="utf-8"))["fiche"])
    except (OSError, ValueError, KeyError):
        return {}


def prochaine(precedente: str, jour: Optional[time.struct_time] = None) -> str:
    j = jour or time.localtime()
    date = f"{j.tm_year}.{j.tm_mon}.{j.tm_mday}"
    m = re.fullmatch(re.escape(date) + r"\.(\d+)", precedente)
    # Un `.exe` fabriqué le même jour porte un petit numéro : partir de 10 laisse la version publiée au-dessus.
    return f"{date}.{int(m[1]) + 1 if m else 10}"


def _outils_paquet():  # type: ignore[no-untyped-def]
    chemin = str(INSTALLATION / "packaging" / "windows")
    if chemin not in sys.path:
        sys.path.insert(0, chemin)
    import assembler
    import publier

    return assembler, publier


def _depuis() -> str:
    if commit := derniere().get("commit"):
        return str(commit)
    try:
        return (dossier() / "depuis").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _suivi() -> dict:
    try:
        d = json.loads((dossier() / "suivi.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if d.get("statut") == "en_cours" and time.time() - d.get("debut", 0) > 15 and not _unite_active():
        d |= {"statut": "echec", "message": "la fabrication s'est arrêtée avant la fin, rien n'a été publié"}
    return d


def _unite_active() -> bool:
    r = subprocess.run(["systemctl", "--user", "is-active", UNITE], capture_output=True, text=True, timeout=10, encoding="utf-8", errors="replace")
    return r.stdout.strip() in ("active", "activating")


def _banc_en_cours() -> bool:
    """La suite de tests prend la mémoire et le processeur : une mesure de modèle à côté serait fausse."""
    from backend.benchmark_suite.echelle.moteur import get_moteur_banc
    from backend.benchmark_suite.engine import _qualification_en_cours

    return bool(get_moteur_banc().active()) or _qualification_en_cours()


def composants_essayes() -> dict[str, str]:
    """Ce qui tourne sur ce PC, donc ce que l'auteur a essayé. Un composant absent ou illisible n'y figure pas."""
    from backend.core.config import get_settings
    from backend.maj import composants as _c, graphify, strata

    build = _c.lire_build(get_settings().llamacpp_binary)
    trouves = {_c.HERMES_AGENT: _c.version_agent_installee(_c.racine_agent()), _c.LLAMACPP: f"b{build.build}" if build else "",
               _c.STRATA: strata.version_installee() or "", _c.GRAPHIFY: graphify.version_installee()}
    return {i: v for i, v in trouves.items() if re.search(r"\d", v or "")}


def composants_livres() -> dict[str, str]:
    """Les versions que l'installation pose chez les autres. Graphify n'y est pas : la fabrication y écrit celle de l'auteur."""
    from backend.maj import composants as _c
    from installer import moteurs_windows, paquet

    _outils_paquet()
    import strata_qwen4

    return {_c.HERMES_AGENT: paquet.AGENT_VERSION, _c.LLAMACPP: moteurs_windows.VERSION, _c.STRATA: strata_qwen4.VERSION}


def jamais_essayes() -> str:
    """Une version livrée plus récente que celle de l'auteur n'a été essayée par personne. Plus ancienne, elle l'a été."""
    from backend.maj.composants import NOMS

    essayes = composants_essayes()
    trop = [f"{NOMS[i]} {v} (ici : {essayes.get(i, 'absent')})" for i, v in composants_livres().items()
            if _nombres(v) > _nombres(essayes.get(i, ""))]
    return f"la version livrerait ce que ce PC n'a pas essayé : {', '.join(trop)}" if trop else ""


def _nombres(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version))


def _inscrire_graphify(cible: Path, version: str) -> None:
    fichier = cible / "backend" / "installation" / "carte.py"
    texte, n = re.subn(r'^VERSION = "[^"]+"$', f'VERSION = "{version}"', fichier.read_text(encoding="utf-8"), count=1, flags=re.MULTILINE)
    if n != 1:
        raise RuntimeError("la version de Graphify n'a pas pu être inscrite dans la version publiée")
    fichier.write_text(texte, encoding="utf-8")


def _etiqueter(version: str, commit: str) -> None:
    """Les copies git suivent ces étiquettes, jamais `main`. L'envoi vers le dépôt des autres reste celui du miroir."""
    _git("tag", "--force", f"version-{version}", commit)


def _envoyer_l_etiquette(noter: Callable[[str], None]) -> None:
    """Tout de suite : dès qu'une livraison suit, le miroir ne peut plus poser l'étiquette sans emporter du travail non publié.
    La version est déjà partie : un échec ici se dit, il ne l'annule pas."""
    miroir = INSTALLATION / "prive" / "miroir.py"
    if not miroir.is_file():
        return
    try:
        r = subprocess.run([sys.executable, str(miroir), "envoyer"], cwd=INSTALLATION, capture_output=True, text=True, timeout=600,
                           encoding="utf-8", errors="replace")
        suite = "envoyé" if r.returncode == 0 else f"en échec : {(r.stderr or r.stdout).strip()[-200:]}"
    except (OSError, subprocess.SubprocessError) as exc:
        suite = f"en échec : {exc}"
    noter(f"Numéro de version pour les copies Linux : {suite}")


def _refus() -> str:
    if _git("status", "--porcelain", "--untracked-files=no"):
        return "des fichiers sont modifiés sans être enregistrés : une version publiée doit correspondre à un commit"
    if _git("rev-parse", "HEAD") == derniere().get("commit"):
        return "rien de nouveau depuis la dernière version publiée"
    return jamais_essayes()


def apercu() -> dict:
    _, publier = _outils_paquet()
    d, depuis, suivi = derniere(), _depuis(), _suivi()
    return {"derniere": {k: d[k] for k in ("version", "commit", "publiee_le", "taille")} if d else None,
            "prochaine": prochaine(str(d.get("version") or "")), "commit": _git("rev-parse", "HEAD"),
            "nouveautes": publier.nouveautes(publier.diff_changelog(depuis)), "refus": _refus(), "suivi": suivi or None}


def lancer() -> None:
    """Dans une unité à part : la fabrication dure plusieurs minutes et survit à un redémarrage du backend."""
    if _suivi().get("statut") == "en_cours":
        raise RuntimeError("une publication est déjà en cours")
    if refus := _refus():
        raise RuntimeError(refus)
    if _banc_en_cours():
        raise RuntimeError("un banc de modèles tourne : les tests d'avant publication le fausseraient. Réessaie quand il est fini")
    _ecrire_suivi({"statut": "en_cours", "debut": time.time(), "journal": [], "message": ""})
    env = [f"--setenv={k}={os.environ[k]}" for k in ("HERMES_DATA_DIR", "PATH") if os.environ.get(k)]
    r = subprocess.run(["systemd-run", "--user", f"--unit={UNITE}", "--collect", "--quiet", "-p", "MemoryHigh=9G", "-p", "Nice=10", *env,
                        f"--working-directory={INSTALLATION}", str(INSTALLATION / ".venv" / "bin" / "python"),
                        "-m", "backend.maj.publication", "fabriquer"], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    if r.returncode:
        message = f"la fabrication n'a pas pu partir : {(r.stderr or r.stdout).strip()[-200:]}"
        _ecrire_suivi({"statut": "echec", "debut": time.time(), "journal": [], "message": message})
        raise RuntimeError(message)


def _ecrire_suivi(d: dict) -> None:
    f = dossier() / "suivi.json"
    f.with_suffix(".tmp").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(f.with_suffix(".tmp"), f)


# ── Fabriquer ────────────────────────────────────────────────────────────

def restes_personnels(racine: Path, interdits: "re.Pattern[str]") -> list[str]:
    """Le cockpit construit, que `assembler.copier` ne voit pas : il n'existe qu'après lui."""
    motif = re.compile(interdits.pattern.encode("utf-8"), re.IGNORECASE)
    return [f"{f.relative_to(racine)}: {m[0].decode('utf-8', 'replace')}" for f in sorted(racine.rglob("*")) if f.is_file()
            and (m := motif.search(f.read_bytes()))]


def emballer(source: Path, sortie: Path) -> None:
    fichiers = [f for f in sorted(source.rglob("*")) if f.is_file() and "node_modules" not in f.relative_to(source).parts]
    longs = [n for f in fichiers if len(n := f.relative_to(source).as_posix()) > CHEMIN_MAX]
    if longs:
        raise RuntimeError(f"chemin trop long pour Windows : {longs[0]}")
    with zipfile.ZipFile(sortie, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in fichiers:
            z.write(f, f.relative_to(source).as_posix())


def _construire(cible: Path) -> None:
    from installer import etapes
    from installer.systeme import Execution

    ex = Execution(racine=cible, oui=True)
    ex.lancer(["npm", "ci", "--prefix", cible / "frontend", "--no-audit", "--no-fund"], echec="dépendances du cockpit non installées")
    etapes.construire(ex)
    shutil.rmtree(cible / "frontend" / ".next" / "cache", ignore_errors=True)


def _verts() -> str:
    """Le commit dont la suite a déjà passé : une publication reprise après une coupure n'attend pas cinq minutes de plus."""
    try:
        return str(json.loads((dossier() / "controles.json").read_text(encoding="utf-8"))["commit"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def fabriquer(noter: Callable[[str], None], *, construire: Callable[[Path], None] = _construire, atelier: Path = ATELIER,
              controler: Callable[..., None] = controles.controler, essai: bool = False) -> dict:
    """Une version, contrôlée puis publiée. `essai` s'arrête avant la signature : tout est vérifié, rien ne part."""
    assembler, publier = _outils_paquet()
    from installer.maj_windows import empreinte
    from installer.paquet import AGENT_COMMIT

    if refus := _refus():
        raise RuntimeError(refus)
    commit, version, depuis = _git("rev-parse", "HEAD"), prochaine(str(derniere().get("version") or "")), _depuis()
    shutil.rmtree(atelier, ignore_errors=True)
    _git("worktree", "prune")
    atelier.mkdir(parents=True, mode=0o700)
    try:
        # Une copie du commit, pas du dossier : une livraison peut arriver pendant la fabrication.
        _git("worktree", "add", "--detach", "--quiet", str(atelier / "commit"), commit)
        cible = atelier / "HermesOS"
        noter("Copie du code, sans rien de personnel")
        if restes := assembler.copier(cible, atelier / "commit"):
            raise RuntimeError("il reste des données personnelles, rien n'est publié : " + " ; ".join(restes[:5]))
        assembler.ecrire_fiche(cible, version, commit, "", adresse())
        essayes = composants_essayes()
        if essayes.get("graphify"):
            _inscrire_graphify(cible, essayes["graphify"])
        noter("Script d'installation de Hermes Agent")
        agent = cible / "outils" / "hermes-agent-install.ps1"
        agent.parent.mkdir(parents=True)
        agent.write_bytes(b"\xef\xbb\xbf" + assembler.recevoir(assembler.AGENT.format(commit=AGENT_COMMIT), assembler.AGENT_SHA))
        noter("Construction de l'interface, quelques minutes")
        construire(cible)
        if restes := restes_personnels(cible / "frontend" / ".next", assembler.INTERDITS):
            raise RuntimeError("il reste des données personnelles dans l'interface, rien n'est publié : " + " ; ".join(restes[:5]))
        # Le paquet d'abord : ouvrir la version pour l'essayer y écrit des fichiers qui n'ont pas à partir.
        noter("Mise en paquet")
        emballer(cible, atelier / "paquet.zip")
        precedente = None
        if ancien := str(derniere().get("commit") or ""):
            precedente = atelier / "precedente"
            _git("worktree", "add", "--detach", "--quiet", str(precedente), ancien)
        controler(atelier / "commit", cible, noter, deja_verts=_verts() == commit, precedente=precedente)
        (dossier() / "controles.json").write_text(json.dumps({"commit": commit, "le": time.time()}), encoding="utf-8")
        if essai:
            return {"version": version, "commit": commit, "taille": 0}
        noter("Signature")
        paquet = versions() / f"{version}.zip"
        shutil.move(atelier / "paquet.zip", paquet)
        fiche = {"version": version, "commit": commit, "sha256": empreinte(paquet), "taille": paquet.stat().st_size,
                 "nouveautes": publier.nouveautes(publier.diff_changelog(depuis)), "publiee_le": time.time(),
                 "composants": {**composants_livres(), **({"graphify": essayes["graphify"]} if essayes.get("graphify") else {})}}
        _etiqueter(version, commit)
        # La fiche en dernier : tant qu'elle n'a pas changé, personne ne voit la nouvelle version.
        temp = versions() / "derniere.tmp"
        temp.write_text(json.dumps(signer(fiche), ensure_ascii=False), encoding="utf-8")
        os.replace(temp, versions() / NOM_FICHE)
        _envoyer_l_etiquette(noter)
    finally:
        shutil.rmtree(atelier, ignore_errors=True)
        _git("worktree", "prune")
    from backend.maj.exe import rang

    for ancien in sorted(versions().glob("*.zip"), key=lambda f: rang(f.stem))[:-GARDEES]:
        ancien.unlink()
    return fiche


# ── La mise en place, une fois ───────────────────────────────────────────

def adresse() -> str:
    return (dossier() / "adresse").read_text(encoding="ascii").strip()


def _ecrire_prive(f: Path, contenu: bytes) -> None:
    with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as s:
        s.write(contenu)


def unites(racine: Path, versions_: Path, secret: Path) -> dict[str, str]:
    return {
        f"{SERVEUR}.socket": f"""[Unit]
Description=Hermes OS : versions publiées, réveillé à la première demande

[Socket]
ListenStream=127.0.0.1:{PORT}

[Install]
WantedBy=sockets.target
""",
        f"{SERVEUR}.service": f"""[Unit]
Description=Hermes OS : sert les versions publiées, en lecture seule
Requires={SERVEUR}.socket

[Service]
ExecStart=/usr/bin/python3 -I "{racine / 'backend' / 'maj' / 'serveur_versions.py'}" "{versions_}" "{secret}"
NoNewPrivileges=yes
MemoryMax=200M
"""}


def preparer(depuis: str = "") -> None:
    """Ne refait rien de ce qui existe : une clé remplacée couperait toutes les copies déjà installées."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    d = dossier()
    if not (d / "cle_privee.pem").exists():
        if CLE_PUBLIQUE.exists():
            raise SystemExit("une clé publique est déjà livrée mais sa clé privée n'est pas ici : la remettre depuis une sauvegarde")
        _ecrire_prive(d / "cle_privee.pem", Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    if not CLE_PUBLIQUE.exists():
        CLE_PUBLIQUE.write_text(base64.b64encode(_moitie_publique(_cle_privee())).decode("ascii") + "\n", encoding="ascii")
    if not (d / "secret").exists():
        _ecrire_prive(d / "secret", secrets.token_urlsafe(32).encode("ascii"))
    if depuis:
        (d / "depuis").write_text(depuis, encoding="ascii")
    nom = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, check=True, encoding="utf-8", errors="replace").stdout)["Self"]["DNSName"]
    (d / "adresse").unlink(missing_ok=True)
    _ecrire_prive(d / "adresse", f"https://{nom.rstrip('.')}:{PORT_PUBLIC}{CHEMIN_PUBLIC}/{(d / 'secret').read_text(encoding='ascii')}".encode("ascii"))
    systemd = Path.home() / ".config" / "systemd" / "user"
    # Le dossier installé, pas ce worktree : le service doit survivre à la session qui le met en place.
    commun = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=INSTALLATION, capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")
    for unite, texte in unites(Path(commun.stdout.strip()).parent, versions(), d / "secret").items():
        (systemd / unite).write_text(texte, encoding="utf-8")
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", "--now", f"{SERVEUR}.socket"], check=True)
    subprocess.run(["tailscale", "funnel", "--bg", f"--https={PORT_PUBLIC}", f"--set-path={CHEMIN_PUBLIC}", f"http://127.0.0.1:{PORT}"],
                   check=True, stdout=subprocess.DEVNULL)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("geste", choices=("preparer", "adresse", "fabriquer", "essayer"))
    p.add_argument("--depuis", default="", help="le commit du dernier `.exe` distribué : le point de départ des nouveautés")
    a = p.parse_args()
    if a.geste == "preparer":
        preparer(a.depuis)
        return 0
    if a.geste == "adresse":
        print(adresse())
        return 0
    if a.geste == "essayer":  # tout sauf publier : l'écran n'en dit rien, et le vrai clic ira plus vite
        try:
            print("prête à publier :", fabriquer(lambda m: print(time.strftime("%H:%M:%S"), m, flush=True), essai=True)["version"])
        except (Exception, SystemExit) as exc:  # noqa: BLE001 — même raison que plus bas
            print(exc, file=sys.stderr)
            return 1
        return 0
    suivi = {"statut": "en_cours", "debut": time.time(), "journal": [], "message": ""}

    def noter(message: str) -> None:
        print(message, flush=True)
        suivi["journal"].append({"t": time.time(), "message": message})  # type: ignore[attr-defined]
        _ecrire_suivi(suivi)

    try:
        fiche = fabriquer(noter)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 — l'écran est le seul endroit où l'auteur le lira ; les outils du paquet lèvent `SystemExit`
        _ecrire_suivi({**suivi, "statut": "echec", "message": str(exc)})
        print(exc, file=sys.stderr)
        return 1
    _ecrire_suivi({**suivi, "statut": "reussi", "message": f"version {fiche['version']} publiée, {fiche['taille'] / 1e6:.0f} Mo"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
