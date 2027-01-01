"""Le Studio (images et vidéos) sur cette machine : ComfyUI, ses nœuds et les modèles de la chaîne 8 Go.

    .venv\\Scripts\\python -m installer.studio_windows [--dossier D:\\HermesStudio] [--sans-modeles] [--oui]

À part de l'installation principale, et jamais lancé par elle : 66 Go à recevoir que tout le monde ne veut pas. Tout est
épinglé et vérifié par empreinte. Relancer reprend où l'installation s'est arrêtée.

Écrit pour Windows et NVIDIA (2026-12-23), étendu à AMD et à Linux le 2026-12-31 : ce qui dépend de la carte ou du système est dans
`studio_carte`. Le nom est resté, l'installateur Windows et les services l'appellent par lui.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from backend.runtime.resources.materiel import AMD, GIO, NVIDIA, detecter
from backend.studio import profil_leger

from .langue import tr
from . import studio_carte, windows
from .emplacement import gros_fichiers
from .etapes import cles_presentes, dossier_donnees
from .bibliotheques import poser
from .modeles import Fichier, TelechargementRefuse, _oui, _progression, telecharger
from .systeme import RACINE, EtapeEchouee, Execution

VERSION = "v0.49.0"
_COMFY = f"https://github.com/comfyanonymous/ComfyUI/releases/download/{VERSION}/"
ARCHIVES = {constructeur: Fichier(local=f"ComfyUI_windows_portable_{nom}.7z", modele="ComfyUI", roles=(), licence="GPL-3.0", lien="",
                                  commercial="oui", sha256=sha)
            for constructeur, nom, sha in ((NVIDIA, "nvidia", "e9b0c0ca2cb171082f814489e106e377aaa20034aa3a9acb3ffd32667e95405d"),
                                           (AMD, "amd", "3bc31e33469ad9872cda1b7bd1be7ee05f462135dc1014ca5217dcad5f8e4cef"))}
#: ComfyUI extrait et son archive, plus de quoi écrire des rendus. Sous Linux, PyTorch pour AMD : 18 Go posés, 6 de plus pendant la pose
#: (mesuré le 2026-12-31).
MARGE = (18 if os.name == "nt" else 28) * GIO
#: Lu par `installer.windows.servir` : les services n'héritent d'aucun réglage posé dans une console.
REGLAGES = "studio.env"


@dataclass(frozen=True)
class Noeud:
    nom: str
    depot: str
    commit: str
    correctif: str = ""


#: Les nœuds que les graphes emploient, aux versions avec lesquelles ils ont été mesurés.
NOEUDS = (
    # Le correctif compte : sans lui, un encodeur H3 qui porte sa vision voit les images de référence de travers, sans
    # message (2026-12-05).
    Noeud("ComfyUI-GGUF", "Nif00/ComfyUI-GGUF", "b6a9358c40e0f36febd6b1b06ec3d1cd0fa82ce7", "comfyui-gguf.patch"),
    Noeud("ComfyUI-VideoHelperSuite", "Kosinkadink/ComfyUI-VideoHelperSuite", "4d907bee61e92c2e65af3bd6383a4e4d356126d1"),
    Noeud("ComfyUI-ReCaVSR", "PedroMarinhoDev/ComfyUI-ReCaVSR", "831769467c89b35ee47926189ac8189be63883d1"),
    Noeud("ComfyUI-krea2-negpip", "blue-pen5805/ComfyUI-krea2-negpip", "6e2a66505033e4359d69adf4813aa21b74ad01de"),
    Noeud("comfyui-krea2edit", "lbouaraba/comfyui-krea2edit", "13ef60f20828949becada815d3cbc371eb5ccaab"),
    Noeud("RES4LYF", "ClownsharkBatwing/RES4LYF", "cb2c312d979b3ab4aaca97a3b70f892f4be554f4"),
)


def _extraire(archive: Path, cible: Path) -> None:
    # Le `tar` de Windows (bsdtar) lit le .7z ; celui de Git, s'il est devant dans le PATH, ne le lit pas.
    tar = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
    if subprocess.run([str(tar), "-xf", str(archive), "-C", str(cible)]).returncode:
        raise EtapeEchouee(f"{archive.name} ne s'extrait pas : Windows 11 à jour est nécessaire (son tar lit le .7z)")


def installer_comfyui(ex: Execution, base: Path, *, constructeur: str = NVIDIA, recevoir: Callable[..., Path] = telecharger,
                      extraire: Callable[[Path, Path], None] = _extraire) -> Path:
    racine = base / "ComfyUI_windows_portable"
    marque = racine / "hermes-version.txt"
    if marque.is_file() and marque.read_text(encoding="utf-8").strip() == VERSION:
        ex.dire(f"  ComfyUI {VERSION} : déjà là")
        return racine
    voulue = ARCHIVES[constructeur]
    archive = recevoir(voulue, base / "telechargements", url=_COMFY + voulue.local, avancer=_progression)
    with tempfile.TemporaryDirectory(dir=base, prefix="comfyui-") as temp:
        extraire(archive, Path(temp))
        neuf = Path(temp) / racine.name
        if not (neuf / "python_embeded" / "python.exe").is_file():
            raise EtapeEchouee("l'archive de ComfyUI n'a pas la forme attendue")
        poser(neuf)
        (neuf / marque.name).write_text(VERSION, encoding="utf-8")
        if racine.exists():
            # Mise à jour : les modèles et les images de l'utilisateur passent dans la nouvelle version, rien n'est perdu.
            for garde in ("models", "input", "output", "user"):
                ancien, nouveau = racine / "ComfyUI" / garde, neuf / "ComfyUI" / garde
                if ancien.is_dir():
                    shutil.rmtree(nouveau, ignore_errors=True)
                    shutil.move(str(ancien), str(nouveau))
            shutil.rmtree(racine)
        shutil.move(str(neuf), str(racine))
    archive.unlink(missing_ok=True)
    return racine


def installer_noeuds(ex: Execution, racine: Path, *, recevoir: Callable[..., Path] = telecharger) -> None:
    dossier = racine / "ComfyUI" / "custom_nodes"
    for n in NOEUDS:
        cible = dossier / n.nom
        marque = cible / "hermes-commit.txt"
        if marque.is_file() and marque.read_text(encoding="utf-8").strip() == n.commit:
            continue
        ex.dire(f"  nœud {n.nom}")
        with tempfile.TemporaryDirectory(dir=racine, prefix="noeud-") as temp:
            zip_ = recevoir(Fichier(local=f"{n.nom}.zip", modele=n.nom, roles=(), licence="", lien="", commercial=""), Path(temp),
                            url=f"https://codeload.github.com/{n.depot}/zip/{n.commit}")
            with zipfile.ZipFile(zip_) as z:
                z.extractall(Path(temp) / "x")
            neuf = next((Path(temp) / "x").iterdir())
            if n.correctif:
                ex.lancer(["git", "apply", "--ignore-whitespace", str(ex.racine / "packaging" / "comfyui" / "correctifs" / n.correctif)],
                          cwd=neuf, echec=f"le correctif de {n.nom} ne s'applique pas")
            besoins = neuf / "requirements.txt"
            if besoins.is_file():
                if ex.windows:
                    besoins.write_text(besoins_windows(besoins.read_text(encoding="utf-8")), encoding="utf-8")
                elif studio_carte.triton_amd_present(racine):
                    besoins.write_text(studio_carte.besoins_radeon(besoins.read_text(encoding="utf-8")), encoding="utf-8")
                studio_carte.pip(ex, racine, "-r", besoins, echec=f"les dépendances de {n.nom} ne s'installent pas")
            (neuf / marque.name).write_text(n.commit, encoding="utf-8")
            shutil.rmtree(cible, ignore_errors=True)
            shutil.move(str(neuf), str(cible))


def besoins_windows(texte: str) -> str:
    """`triton` n'est publié que pour Linux ; sous Windows, la même équipe (triton-lang) le publie sous un autre nom. Sans lui,
    ReCaVSR arrêtait l'installation du Studio (essai n° 9, 2026-12-24) ; il est aussi ce qui le rend rapide."""
    return "\n".join("triton-windows==3.9.0.post30" if ligne.strip().lower() == "triton" else ligne for ligne in texte.splitlines()) + "\n"


def fichiers(h3: bool = True, ltx: bool = False) -> list[tuple[str, Fichier]]:
    return [(m.dossier, Fichier(local=m.fichier, modele=m.fichier, roles=("studio",), licence=m.licence[0], lien=m.licence[1],
                                commercial="à vérifier", depot=m.depot, distant=m.chemin, octets=m.octets, sha256=m.sha256))
            for m in (*profil_leger.MODELES, *(profil_leger.MODELES_LTX if ltx else ())) if h3 or m.licence is not profil_leger.H3]


def telecharger_modeles(ex: Execution, racine: Path, *, h3: bool = True, ltx: bool = False, recevoir: Callable[..., Path] = telecharger) -> int:
    echecs = 0
    for i, (dossier, f) in enumerate(liste := fichiers(h3, ltx), 1):
        cible = racine / "ComfyUI" / "models" / dossier
        if (cible / f.local).is_file() and (cible / f.local).stat().st_size == f.octets:
            continue
        ex.dire(f"  {i} sur {len(liste)} : {f.local}, {f.octets / GIO:.1f} Gio")
        try:
            recevoir(f, cible, avancer=_progression)
            ex.dire("")
        except (TelechargementRefuse, OSError, urllib.error.URLError) as erreur:
            echecs += 1
            ex.dire(f"  échec : {erreur}")
    return echecs


def noeuds_inconnus(adresse: str = "http://127.0.0.1:8188/object_info") -> list[str]:
    """Les nœuds de la chaîne 8 Go que le ComfyUI en marche ne connaît pas : un nœud tiers qui ne se charge pas ne se
    voit sinon qu'au premier rendu."""
    with urllib.request.urlopen(adresse, timeout=60) as reponse:
        connus = set(json.load(reponse))
    voulus: set[str] = set()
    for nom in profil_leger.WORKFLOWS:
        graphe = json.loads((RACINE / "backend" / "studio" / "workflows" / f"{nom}.api.json").read_text(encoding="utf-8"))
        voulus |= {n["class_type"] for n in profil_leger.adapter(nom, graphe).values()}
    return sorted(voulus - connus)


def script_tache(racine: Path) -> str:
    """Sans déclencheur : ComfyUI ne prend de la mémoire que lorsqu'on ouvre le Studio."""
    python = windows.python_du_venv(racine, windows.WINDOWS).with_name("pythonw.exe")
    return "\n".join((
        "$ErrorActionPreference = 'Stop'",
        "$moi = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name",
        f"$action = New-ScheduledTaskAction -Execute {windows._litteral(python)} -Argument '-m installer.windows comfyui' "
        f"-WorkingDirectory {windows._litteral(racine)}",
        "$droits = New-ScheduledTaskPrincipal -UserId $moi -LogonType Interactive -RunLevel Limited",
        "$reglages = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew "
        "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskPath {windows._litteral(windows.DOSSIER_TACHES)} -TaskName 'comfyui' -Action $action "
        "-Principal $droits -Settings $reglages -Force | Out-Null"))


def ecrire_reglages(base: Path, racine: Path) -> Path:
    fichier = dossier_donnees() / "config" / REGLAGES
    fichier.parent.mkdir(parents=True, exist_ok=True)
    # `leger` : ce sont les modèles reçus ici. Sans lui, au-dessus de 11 Go de carte, le Studio demandait ceux de la machine de
    # référence, que personne d'autre n'a (2026-12-31).
    reglages = {"HERMES_COMFYUI_ROOT": racine / "ComfyUI", "HERMES_COMFYUI_PYTHON": studio_carte.python_du_studio(racine),
                "HERMES_STUDIO_GENERATIONS": base / "Rendus", "HERMES_STUDIO_PROFIL": profil_leger.LEGER}
    fichier.write_text("".join(f"{k}={v}\n" for k, v in reglages.items()), encoding="utf-8")
    (base / "Rendus").mkdir(parents=True, exist_ok=True)
    return fichier


def installer(ex: Execution, base: Path, *, modeles: bool = True, h3: bool = True, ltx: bool = False, relancer: bool = True) -> int:
    base.mkdir(parents=True, exist_ok=True)
    carte = detecter().carte_de_service
    ex.dire("Étape 1 sur 4 : ComfyUI")
    if ex.windows:
        racine = installer_comfyui(ex, base, constructeur=carte.constructeur if carte and carte.constructeur in ARCHIVES else NVIDIA)
        studio_carte.poser_pytorch(ex, racine, carte, ex.systeme)
    else:
        racine = studio_carte.installer_comfyui_linux(ex, base, VERSION)
        studio_carte.poser_pytorch(ex, racine, carte, ex.systeme)
        studio_carte.terminer_comfyui_linux(ex, racine, VERSION)
    ex.dire("Étape 2 sur 4 : les nœuds du Studio")
    installer_noeuds(ex, racine)
    ex.dire("Étape 3 sur 4 : les modèles")
    echecs = telecharger_modeles(ex, racine, h3=h3, ltx=ltx) if modeles else 0
    ex.dire("Étape 4 sur 4 : branchement à Hermes OS")
    reglages = ecrire_reglages(base, racine)
    if ex.windows:
        windows._executer(ex, script_tache(ex.racine), "tâche du Studio non créée")
    else:
        studio_carte.brancher_linux(ex, base, cles_presentes(reglages))
    if relancer and ex.windows:
        windows.arreter(ex)
        windows.demarrer(ex)
    if echecs:
        ex.dire(f"\n{echecs} modèle(s) manquent. Relancer la même commande reprend où elle s'est arrêtée.")
        return 1
    ex.dire("\nLe Studio est prêt : menu Démarrer, Hermes OS, Ouvrir le Studio." if ex.windows else
            "\nLe Studio est prêt : redémarre Hermes OS, puis ouvre le Studio.")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="installer.studio_windows", description=__doc__.splitlines()[0])
    p.add_argument("--dossier", type=Path, default=gros_fichiers(dossier_donnees() / "studio"))
    p.add_argument("--sans-modeles", action="store_true")
    p.add_argument("--oui", action="store_true", help=tr("accepter les licences de Krea 2 et de ReCaVSR sans question"))
    p.add_argument("--h3", action="store_true", help=tr("installer aussi MiniMax H3 : tu confirmes avoir le droit de l'utiliser"))
    p.add_argument("--ltx", action="store_true", help=tr("installer aussi LTX 2.5, l'autre moteur de vidéo, autorisé en Europe"))
    p.add_argument("--sans-redemarrer", action="store_true", help=tr("lancé par Hermes OS : l'arrêter arrêterait aussi ce programme"))
    p.add_argument("--verifier", action="store_true", help=tr("demander au ComfyUI en marche s'il connaît chaque nœud"))
    args = p.parse_args(argv)
    for flux in (sys.stdout, sys.stderr):
        flux.reconfigure(encoding="utf-8", errors="replace")
    if args.verifier:
        inconnus = noeuds_inconnus()
        print(tr("Nœuds inconnus de ComfyUI : " + ", ".join(inconnus) if inconnus else "ComfyUI connaît tous les nœuds du Studio."))
        return 1 if inconnus else 0
    os.environ["PATH"] = windows.chemin_avec_outils(dict(os.environ))
    carte, modeles = detecter().carte_de_service, not args.sans_modeles
    h3, ltx = args.h3, args.ltx
    if modeles:
        if motif := studio_carte.empechement(carte, platform.system()) or studio_carte.droits_sur_la_carte(carte):
            print(tr(f"Le Studio ne s'installe pas ici : {motif}."), file=sys.stderr)
            return 1
        print(tr(f"Krea 2 (images) : {profil_leger.LICENCE_KREA[1]}\nReCaVSR (agrandir) : {profil_leger.APACHE[1]}\n"
              f"MiniMax H3 (vidéo et images clés) : {profil_leger.H3[1]}\n"
              "  Cette licence n'autorise pas l'usage dans l'Union européenne, au Royaume-Uni, en Corée du Sud et aux États-Unis\n"
              "  sans accord écrit de MiniMax. Sans lui, choisis LTX 2.5 pour faire des vidéos.\n"
              f"LTX 2.5 (vidéo) : {profil_leger.LTX[1]}\n"
              "  Autorisée en Europe, gratuite sous 10 millions de dollars de revenus par an. Tu dois dire qu'une vidéo est créée par IA.\n"))
        if not args.oui:
            if not _oui("Accepter les licences de Krea 2 et de ReCaVSR ?"):
                print(tr("Rien n'a été téléchargé."))
                return 0
            h3 = h3 or _oui("Installer aussi MiniMax H3, en ayant le droit de l'utiliser ?")
            ltx = ltx or _oui("Installer aussi LTX 2.5 ?")
        total = sum(f.octets for _, f in fichiers(h3, ltx)) + MARGE
        existant = next(d for d in (args.dossier, *args.dossier.parents) if d.exists())
        deja = sum(f.stat().st_size for f in args.dossier.rglob("*") if f.is_file()) if args.dossier.exists() else 0
        if shutil.disk_usage(existant).free + deja < total:
            print(tr(f"Il faut {total / GIO:.0f} Gio libres sur ce disque. Autre disque : --dossier D:\\HermesStudio"), file=sys.stderr)
            return 1
    try:
        return installer(Execution(oui=True, racine=RACINE), args.dossier.resolve(), modeles=modeles, h3=h3, ltx=ltx, relancer=not args.sans_redemarrer)
    except (EtapeEchouee, TelechargementRefuse, OSError) as erreur:
        print(tr(f"\nInstallation du Studio arrêtée : {erreur}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
