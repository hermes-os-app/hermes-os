"""Assemble le dossier que `HermesOS.iss` met en paquet. Tourne sur une machine Windows (`.github/workflows/windows.yml`).

    python packaging/windows/assembler.py <dossier hors du dépôt> [--sans-outils]

Ce que Hermes OS demande d'installer sous Linux est ici **inclus** : Python, Node, Git, les dépendances et le cockpit déjà
construit. Celui qui installe n'a ni terminal à ouvrir ni version à choisir.

**Rien de personnel ne part.** Le paquet est une liste de ce qui part, jamais « tout sauf », et l'assemblage échoue s'il reste un seul
mot que `packaging/personnel.py` refuse. Jusqu'au 2026-12-31, les noms étaient remplacés au passage : ceux que la liste ne connaissait
pas partaient. Ils ne figurent plus dans le dépôt.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))
if str(RACINE / "packaging") not in sys.path:
    sys.path.insert(0, str(RACINE / "packaging"))

import personnel  # noqa: E402

PARTENT = ("backend/", "config/", "data/", "frontend/", "installer/", "integrations/", "mobile/", "packaging/", "scripts/", "tools/",
           "requirements.txt", "LICENSE", "THIRD_PARTY_NOTICES.txt", "docs/LICENCES.md", "docs/UTILISATION.md")
RESTENT = re.compile(r"^backend/tests/|/__tests__/|\.test\.(ts|tsx|mjs)$|^scripts/validation/|\.apk$|^packaging/windows/habillage/(?!hermes-os\.ico$)|^backend/maj/(publication|serveur_versions|controles)\.py$|^packaging/windows/(assembler\.py|publier\.py|essai\.ps1)$")

INTERDITS = personnel.interdits()
_BINAIRES = {".png", ".webp", ".jpg", ".ico", ".woff2", ".wasm", ".onnx", ".gz", ".zip", ".safetensors"}

GIT = ("https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip",
       "e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28")


#: L'installeur officiel de l'agent, à la version que `installer/paquet.py` épingle.
AGENT = "https://raw.githubusercontent.com/NousResearch/hermes-agent/{commit}/scripts/install.ps1"
#: Relevée pour ce commit-là : les deux changent ensemble (`sha256sum` du script, sur GitHub et dans l'agent installé).
AGENT_SHA_RELEVEE_POUR = "d8778557d325ba4ad5c7da02ec9717c7e7b72e66"
AGENT_SHA = "7fb084a41f4cae4cbe215204815178b5ebac12482643c7105d1bc43c1439bcec"


#: Le paquet Visual C++ 2015-2022 de Microsoft, à une version figée. Installé sur la machine qui fabrique (administrateur), jamais chez
#: l'utilisateur : seules ses bibliothèques partent (`installer/bibliotheques.py`).
VC = ("https://download.visualstudio.microsoft.com/download/pr/c5d455ba-0384-409f-a5c4-c8faba4b0205/"
      "7ACA0477C32519E54D888102ECF02495C8C05F83D61858A73BF75958DDC29835/VC_redist.x64.exe",
      "7aca0477c32519e54d888102ecf02495c8c05f83d61858a73bf75958ddc29835")


def liste(racine: Path = RACINE) -> list[str]:
    suivis = subprocess.run(["git", "-C", str(racine), "ls-files", "-z"], capture_output=True, check=True).stdout.decode()
    return [f for f in suivis.split("\0") if f.startswith(PARTENT) and not RESTENT.search(f)]


def copier(cible: Path, racine: Path = RACINE) -> list[str]:
    """Copie, et rend ce qui reste de personnel : la liste doit être vide."""
    restes = []
    for nom in liste(racine):
        source, dest = racine / nom, cible / nom
        if not source.is_file():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() in _BINAIRES:
            shutil.copyfile(source, dest)
            continue
        texte = source.read_bytes().decode("utf-8")
        dest.write_bytes(texte.encode("utf-8"))
        restes += personnel.releve(nom, texte, INTERDITS)
    return restes


def certificats() -> Path:
    """Ceux de Mozilla, que pip porte déjà : la machine qui fabrique peut être un Windows neuf, sans aucun certificat à lui."""
    from pip._vendor import certifi

    return Path(certifi.where())


def recevoir(adresse: str, sha256: str) -> bytes:
    import hashlib
    import ssl

    with urllib.request.urlopen(adresse, timeout=120, context=ssl.create_default_context(cafile=str(certificats()))) as r:
        contenu = r.read()
    if hashlib.sha256(contenu).hexdigest() != sha256:
        raise SystemExit(f"empreinte différente de celle attendue : {adresse}")
    return contenu


def bibliotheques_vc(cible: Path) -> None:
    import os
    import tempfile

    from installer.bibliotheques import NOMS

    with tempfile.TemporaryDirectory() as temp:
        exe = Path(temp) / "vc_redist.x64.exe"
        exe.write_bytes(recevoir(*VC))
        code = subprocess.run([str(exe), "/install", "/quiet", "/norestart"]).returncode
    if code not in (0, 1638, 3010):  # 1638 : une version plus récente est déjà là ; 3010 : redémarrage conseillé
        raise SystemExit(f"les bibliothèques Visual C++ ne s'installent pas (code {code})")
    systeme = Path(os.environ["SystemRoot"]) / "System32"
    cible.mkdir(parents=True)
    for nom in NOMS:
        shutil.copyfile(systeme / nom, cible / nom)


def outils(cible: Path) -> None:
    import io
    import zipfile

    ici = cible / "outils"
    # L'installation complète, pas l'archive « embeddable » : celle-ci n'a pas `venv`.
    shutil.copytree(sys.base_prefix, ici / "python", ignore=lambda d, noms: [
        n for n in noms if n in ("__pycache__", "Doc", "Scripts", "site-packages") or (n in ("test", "idlelib") and Path(d).name == "Lib")])
    bibliotheques_vc(ici / "vc")
    for dll in (ici / "vc").glob("*.dll"):
        # À côté de `python.exe` : tous les environnements créés depuis lui les trouvent (onnxruntime, ctranslate2, torch).
        if not (ici / "python" / dll.name).exists():
            shutil.copyfile(dll, ici / "python" / dll.name)
    shutil.copyfile(certificats(), ici / "cacert.pem")  # lu par `installer/__init__.py`
    node = Path(shutil.which("node") or "").parent
    shutil.copytree(node, ici / "node", ignore=shutil.ignore_patterns("include", "share", "*.md"))
    zipfile.ZipFile(io.BytesIO(recevoir(*GIT))).extractall(ici / "git")
    from installer.paquet import AGENT_COMMIT

    # La marque UTF-8 : sans elle, Windows PowerShell 5.1 lit le script en cp1252, où un tiret long finit une chaîne.
    (ici / "hermes-agent-install.ps1").write_bytes(b"\xef\xbb\xbf" + recevoir(AGENT.format(commit=AGENT_COMMIT), AGENT_SHA))
    subprocess.run([sys.executable, "-m", "pip", "wheel", "--quiet", "-r", str(cible / "requirements.txt"), "-w", str(cible / "roues")],
                   check=True)


def cockpit(cible: Path) -> None:
    """Construit à sa place par le code de l'installeur : ses marques disent ensuite « déjà fait » chez l'utilisateur."""
    from installer.etapes import cockpit_pret, frontend
    from installer.systeme import Execution

    frontend(Execution(racine=cible, oui=True))
    npm = shutil.which("npm") or "npm"
    verrou = cible / "frontend" / "package-lock.json"
    avant = verrou.read_bytes()
    subprocess.run([npm, "prune", "--omit=dev", "--no-audit", "--no-fund"], cwd=cible / "frontend", check=True)
    print(f"package-lock.json {'intact' if verrou.read_bytes() == avant else 'réécrit par npm prune, remis'}", flush=True)
    verrou.write_bytes(avant)
    shutil.rmtree(cible / "frontend" / ".next" / "cache", ignore_errors=True)
    # Le 2026-12-26, les marques étaient dans le paquet et ne valaient plus rien : chaque PC a refait `npm ci` et le build.
    if not cockpit_pret(cible):
        raise SystemExit("le cockpit livré serait reconstruit chez l'utilisateur : ses marques ne correspondent plus")


def ecrire_fiche(cible: Path, version: str, commit: str, depot: str, source: str = "") -> None:
    """Ce que cette copie sait d'elle-même, et où elle cherche la suivante (`backend/maj/exe.py`) : une page GitHub (`depot`), ou
    l'adresse secrète des versions signées (`source`, prioritaire). Les deux vides : nulle part."""
    (cible / "paquet.json").write_text(json.dumps({"version": version, "commit": commit, "depot": depot, "source": source}, indent=1), encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("cible", type=Path)
    p.add_argument("--sans-outils", action="store_true", help="la copie seule, pour contrôler ce qui part")
    p.add_argument("--version", default="0", help="celle du .exe, année.mois.jour.numéro")
    p.add_argument("--commit", default="")
    p.add_argument("--depot", default="", help="propriétaire/nom de la page de téléchargement ; vide : pas de mise à jour")
    p.add_argument("--source", default="", help="adresse des versions signées (`python -m backend.maj.publication adresse`)")
    args = p.parse_args()
    cible = args.cible.resolve()
    if cible.is_relative_to(RACINE):
        # `empreinte_frontend` interrogerait le git du dépôt, et sa marque ne vaudrait plus chez l'utilisateur.
        raise SystemExit("le dossier d'assemblage doit être hors du dépôt")
    if cible.exists() and any(cible.iterdir()):
        raise SystemExit(f"{cible} n'est pas vide")
    restes = copier(cible)
    if restes:
        raise SystemExit("données personnelles dans le paquet, rien n'est assemblé :\n  " + "\n  ".join(restes[:40]))
    ecrire_fiche(cible, args.version, args.commit, args.depot, args.source)
    if not args.sans_outils:
        outils(cible)
        cockpit(cible)
    print(f"assemblé : {cible}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
