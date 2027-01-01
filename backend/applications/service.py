"""Ouvrir une application, et faire travailler Blender, LibreOffice et Kdenlive depuis le chat (2026-12-24).

Trois voies ont été regardées avant celle-ci. Le pilotage de l'écran (`cua-driver`, déjà installé) ne voit que les fenêtres X11 :
sous Hyprland, mesuré ce jour, il n'en trouve aucune. Le serveur MCP de Blender demande une extension à télécharger et agit dans la
fenêtre ouverte de l'opérateur, sur son vrai fichier. Le terminal de l'agent tourne dans un conteneur où ces programmes n'existent pas.

Reste ce qu'ils savent tous faire : travailler sans fenêtre, sur un fichier. Le fichier est **copié**, le programme tourne sous
bubblewrap — réseau coupé, disque en lecture seule, dossier personnel absent —, et n'écrit que dans un dossier neuf. Un script
Blender est du Python écrit par un modèle : c'est ce confinement, et non une question à chaque essai, qui le rend sans danger.
L'original n'est jamais touché ; l'opérateur ouvre le résultat dans la vraie application quand il lui plaît.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat

DELAI_S = 900.0
#: L'agent laisse 300 s à un outil : on rend la main avant, avec de quoi relire la suite.
PATIENCE_S = 200.0
DOSSIERS_DE_LANCEURS = ("~/.local/share/applications", "/usr/local/share/applications", "/usr/share/applications",
                        "~/.local/share/flatpak/exports/share/applications", "/var/lib/flatpak/exports/share/applications")
FORMATS_BUREAU = ("pdf", "docx", "odt", "xlsx", "ods", "pptx", "odp", "csv", "txt", "html", "png")
SUFFIXES_BUREAU = {".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".html", ".xls", ".xlsx", ".ods", ".csv", ".ppt", ".pptx", ".odp"}


class ApplicationRefusee(ValueError):
    pass


# ── Les applications installées ──────────────────────────────────────────


def lister(cherche: str = "") -> list[dict[str, str]]:
    trouvees: dict[str, dict[str, str]] = {}
    if os.name == "nt":
        from backend.core import bureau_windows

        trouvees = {a["id"]: a for a in bureau_windows.lister_applications()}
    for dossier in DOSSIERS_DE_LANCEURS:
        for f in sorted(Path(dossier).expanduser().glob("*.desktop")):
            if f.stem in trouvees:
                continue  # le lanceur de l'utilisateur l'emporte sur celui du paquet
            lu = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                lu.read_string(f.read_text(encoding="utf-8", errors="replace"))
                e = lu["Desktop Entry"]
            except (configparser.Error, KeyError, OSError):
                continue
            if e.get("Type") != "Application" or "true" in (e.get("NoDisplay", "").lower(), e.get("Hidden", "").lower()):
                trouvees[f.stem] = {}
                continue
            trouvees[f.stem] = {"id": f.stem, "nom": e.get("Name[fr]") or e.get("Name", f.stem), "role": e.get("Comment[fr]") or e.get("Comment", ""),
                                "fichier": "oui" if re.search(r"%[fFuU]", e.get("Exec", "")) else "non"}
    # Blender installé depuis son archive n'a pas de lanceur : son programme en tient lieu.
    if "blender" not in " ".join(trouvees).lower() and (chemin := shutil.which("blender", path=f"{Path.home()}/.local/bin:/usr/bin:/usr/local/bin")):
        trouvees["blender"] = {"id": "blender", "nom": "Blender", "role": "Modélisation et rendu 3D", "fichier": "oui", "programme": chemin}
    q = cherche.strip().lower()
    return sorted((a for a in trouvees.values() if a and (q in a["nom"].lower() or q in a["id"].lower())), key=lambda a: a["nom"].lower())


def _lisible(brut: str) -> Path:
    """Un fichier que l'opérateur a déjà ouvert à l'assistant : un projet, un dossier autorisé, un rendu, un résultat d'ici."""
    from backend.projects.store import active_validated_project_roots
    from backend.security import dossiers_lecture
    from backend.studio import emplacements

    f = Path(str(brut or "")).expanduser()
    if not f.is_absolute():
        raise ApplicationRefusee("donne le chemin entier du fichier sur la machine")
    f = f.resolve()
    if not f.is_file():
        raise ApplicationRefusee(f"fichier introuvable : {f}")
    racines = [*active_validated_project_roots(), *(d["chemin"] for d in dossiers_lecture.lister() if d["present"]),
               emplacements.sous(""), _sorties()]
    for r in racines:
        racine = Path(r).resolve()
        if f.is_relative_to(racine):
            if any(p.startswith(".") for p in f.relative_to(racine).parts):
                raise ApplicationRefusee("un fichier caché ne s'ouvre pas d'ici")
            return f
    raise ApplicationRefusee(f"{f.parent} n'est pas ouvert à l'assistant : l'opérateur l'ouvre dans Réglages, « Dossiers que l'assistant peut lire »")


def ouvrir(application: str, fichier: str = "") -> dict[str, Any]:
    q = str(application or "").strip().lower()
    apps = lister()
    choix = [a for a in apps if q in (a["id"].lower(), a["nom"].lower())] or [a for a in apps if q and (q in a["nom"].lower() or q in a["id"].lower())]
    if len(choix) != 1:
        noms = ", ".join(f"{a['nom']} ({a['id']})" for a in choix[:8])
        raise ApplicationRefusee(f"plusieurs applications répondent à « {application} » : {noms}" if choix else f"aucune application « {application} »")
    a, args = choix[0], []
    if fichier:
        if a["fichier"] != "oui":
            raise ApplicationRefusee(f"{a['nom']} n'accepte pas de fichier au lancement")
        args = [str(_lisible(fichier))]
    if os.name == "nt":
        from backend.core import bureau_windows

        try:
            bureau_windows.ouvrir_fichier(args[0]) if args else bureau_windows.ouvrir_application(a["id"])
        except OSError as exc:
            raise ApplicationRefusee(str(exc)) from exc
        return {"ouverte": "le logiciel que Windows associe à ce fichier" if args else a["nom"], "fichier": args[0] if args else ""}
    # `uwsm app` donne à l'application sa propre unité : fille du backend, elle mourrait à son prochain redémarrage.
    if shutil.which("uwsm"):
        cmd = ["uwsm", "app", "--", a.get("programme") or f"{a['id']}.desktop", *args]
    elif a.get("programme"):
        cmd = [a["programme"], *args]
    elif shutil.which("gtk-launch"):
        cmd = ["gtk-launch", a["id"], *args]
    else:
        raise ApplicationRefusee("aucun lanceur d'applications sur cette machine")
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True, encoding="utf-8", errors="replace")
    try:
        # Le lanceur rend la main aussitôt quand il échoue ; une application qui tourne, elle, ne finit pas.
        _, err = p.communicate(timeout=3)
        if p.returncode:
            raise ApplicationRefusee(f"{a['nom']} ne s'est pas ouverte : {(err or '').strip()[-300:]}")
    except subprocess.TimeoutExpired:
        pass
    return {"ouverte": a["nom"], "fichier": args[0] if args else ""}


# ── Le travail sans fenêtre ──────────────────────────────────────────────

_travaux: dict[str, dict[str, Any]] = {}
_un_a_la_fois = threading.Lock()


def _sorties() -> Path:
    return etat.chemin("applications", "sorties", "x").parent


def _confiner(cmd: list[str], dossier: Path, *, lecture: tuple[Path, ...], carte: bool) -> list[str]:
    from backend.benchmark_suite.qualif.bac_a_sable import commande_bwrap

    conf = [Path(p) for p in ("/etc/fonts", "/etc/ssl", "/etc/ld.so.cache", "/etc/libreoffice", "/etc/passwd", "/lib64", "/bin") if Path(p).exists()]
    sortie = commande_bwrap(cmd, ecriture=[dossier], lecture=[*conf, *lecture], cwd=dossier)
    fin = len(sortie) - len(cmd)
    ajouts = ["--setenv", "HOME", str(dossier / ".maison"), "--setenv", "XDG_RUNTIME_DIR", "/tmp", "--unsetenv", "DISPLAY", "--unsetenv", "WAYLAND_DISPLAY"]
    if carte and Path("/dev/dri").exists():
        ajouts += ["--dev-bind", "/dev/dri", "/dev/dri", "--ro-bind-try", "/sys/dev/char", "/sys/dev/char", "--ro-bind-try", "/sys/devices", "/sys/devices"]
    return [*sortie[:fin], *ajouts, *sortie[fin:]]


def _lancer(genre: str, titre: str, cmd: list[str], dossier: Path, *, lecture: tuple[Path, ...] = (), carte: bool = False,
            entrees: frozenset[str] = frozenset(), patience: float = PATIENCE_S) -> dict[str, Any]:
    from backend.security.sous_processus import environnement_minimal, executer_groupe

    ident = dossier.name
    t: dict[str, Any] = {"id": ident, "genre": genre, "titre": titre, "etat": "en_cours", "debut": time.time(), "dossier": str(dossier)}
    _travaux[ident] = t
    (dossier / ".maison").mkdir(exist_ok=True)
    complet = _confiner(cmd, dossier, lecture=lecture, carte=carte)

    def tourner() -> None:
        with _un_a_la_fois:  # deux rendus Blender en même temps se disputeraient la carte et la mémoire
            try:
                r = executer_groupe(complet, capture_output=True, text=True, timeout=DELAI_S, env=environnement_minimal())
                journal, code = f"{r.stdout or ''}\n{r.stderr or ''}", r.returncode
            except subprocess.TimeoutExpired:
                journal, code = f"arrêté après {DELAI_S / 60:.0f} min", -1
            except Exception as e:  # noqa: BLE001 - la panne se lit dans le travail, elle ne tue pas le fil en silence
                journal, code = str(e), -1
        shutil.rmtree(dossier / ".maison", ignore_errors=True)
        faits = [str(f) for f in sorted(dossier.rglob("*")) if f.is_file() and f.name not in entrees and not f.name.startswith(".")]
        # Blender rend 0 même quand le script a levé : la trace le dit, le code de sortie non.
        rate = code != 0 or "Traceback (most recent call last)" in journal
        t.update(etat="echoue" if rate else "termine", fin=time.time(), code=code, fichiers=faits, journal=journal.strip()[-3000:])
        # Un rendu réussi peut ne rien montrer de ce qui était demandé (`aides_blender.py`).
        cadres = [ligne[6:] for ligne in journal.splitlines() if ligne.startswith("CADRE {")]
        if cadres:
            try:
                t.update(json.loads(cadres[-1]))
            except ValueError:
                pass

    fil = threading.Thread(target=tourner, name=f"application-{ident}", daemon=True)
    fil.start()
    fil.join(patience)
    return suivre(ident)


def suivre(ident: str) -> dict[str, Any]:
    t = _travaux.get(str(ident))
    if t is None:
        raise ApplicationRefusee("ce travail n'existe pas, ou Hermes OS a redémarré depuis")
    r = {**t, "duree_s": round(t.get("fin", time.time()) - t["debut"], 1)}
    if r["etat"] == "en_cours":
        r["suite"] = "applications.suivre avec cet id, dans une minute"
    return r


def sortie(ident: str, nom: str) -> Path:
    """Un fichier rendu, pour l'afficher dans le chat : rien d'autre que le contenu direct d'un dossier de sortie."""
    racine = _sorties().resolve()
    f = (racine / str(ident) / str(nom)).resolve()
    if len(f.relative_to(racine).parts if f.is_relative_to(racine) else ()) != 2 or not f.is_file():
        raise ApplicationRefusee("ce fichier n'est plus là")
    return f


def _dossier_neuf(genre: str) -> Path:
    d = _sorties() / f"{time.strftime('%Y-%m-%d_%Hh%M')}_{genre}_{uuid.uuid4().hex[:4]}"
    d.mkdir(parents=True)
    return d


def _programme(*noms: str) -> str:
    # Le lien `~/.local/bin/blender` ne mène nulle part dans le bac : on part de la cible réelle.
    for n in noms:
        chemin = shutil.which(n) or shutil.which(n, path=str(Path.home() / ".local/bin"))
        if chemin:
            reel = os.path.realpath(chemin)
            return reel if str(Path.home()) in reel else chemin
    raise ApplicationRefusee(f"{noms[0]} n'est pas installé")


#: Donné aussi dans les consignes du chat (`mcp_server/cockpit.py`) : un petit modèle imite mieux qu'il ne se souvient de Blender 5.
EXEMPLE_BLENDER = ("sol((0.5, 0.5, 0.5)); s = sphere((0, 0, 1), 1, (0.05, 0.15, 0.8)); cube((2.5, 0, 0.5), 1, (0.8, 0.1, 0.1)); "
                   "camera((6, -8, 4), s); soleil(3); rendre('image.png', 1280, 720)")
GESTES_BLENDER = ("`sphere(position, rayon, rvb)`, `cube(position, taille, rvb)`, `cylindre(début, fin, rayon, rvb)`, `texte(mots, position, taille, rvb)`, "
                  "`sol(rvb)`, `couleur(objet, rvb)`, `camera(position, objet_visé)`, `soleil(force)`, `rendre(nom, largeur, hauteur)`")


def blender(script: str, fichier: str = "", titre: str = "", patience: float = PATIENCE_S) -> dict[str, Any]:
    """Un script Python dans Blender, sans fenêtre, sur une copie du fichier donné (ou une scène vide)."""
    if not str(script or "").strip():
        raise ApplicationRefusee("il manque le script")
    programme = _programme("blender")
    source = _lisible(fichier) if fichier else None
    if source and source.suffix.lower() != ".blend":
        raise ApplicationRefusee("un fichier .blend est attendu ; un modèle 3D s'importe depuis le script")
    d = _dossier_neuf("blender")
    # Le dossier de travail est le seul endroit où écrire : le script le trouve sous un nom simple.
    shutil.copyfile(Path(__file__).with_name("aides_blender.py"), d / "aides_blender.py")
    # Sans fichier, une scène vide : la première chose que fait chaque script est d'effacer le cube de départ, souvent mal.
    vide = "" if source else "bpy.data.batch_remove(list(bpy.data.objects))\n"
    (d / "script.py").write_text(f"import bpy, sys; SORTIE = {json.dumps(str(d))}; sys.path.insert(0, SORTIE); sys.dont_write_bytecode = True\n"
                                 f"from aides_blender import *\n{vide}{script}\n", encoding="utf-8")
    cmd = [programme, "--background", "--factory-startup", "--disable-autoexec"]
    if source:
        shutil.copy2(source, d / source.name)
        cmd.append(str(d / source.name))
    cmd += ["--python-exit-code", "1", "--python", str(d / "script.py")]
    fait = _lancer("blender", titre or "Blender", cmd, d, carte=True, entrees=frozenset({"script.py", "aides_blender.py"}), lecture=(Path(programme).parent,), patience=patience)
    # Le conseil arrive avec l'échec : c'est là que le modèle le lit. Sans lui, 17 scripts pour une sphère (2026-12-24).
    if fait["etat"] == "echoue":
        fait["conseil"] = f"Repars de cet exemple, qui marche, avec ces gestes ({GESTES_BLENDER}) : {EXEMPLE_BLENDER}"
    elif fait.get("hors_de_l_image") and not fait.get("dans_l_image"):
        fait["conseil"] = "Rien n'est dans l'image. Donne l'objet à viser à la caméra : camera((6, -6, 4), objet)."
    elif fait["etat"] == "termine" and fait["fichiers"]:
        fait["affichage"] = "L'opérateur voit déjà ce rendu dans le chat. Ton terminal n'y a pas accès : ne le cherche pas."
    return fait


def convertir(fichier: str, format: str, patience: float = PATIENCE_S) -> dict[str, Any]:  # noqa: A002 - le mot de l'agent
    """Un document de bureau dans un autre format, par LibreOffice."""
    voulu = str(format or "").lower().lstrip(".")
    if voulu not in FORMATS_BUREAU:
        raise ApplicationRefusee(f"format inconnu : {format}. Possibles : {', '.join(FORMATS_BUREAU)}")
    source = _lisible(fichier)
    if source.suffix.lower() not in SUFFIXES_BUREAU:
        raise ApplicationRefusee(f"LibreOffice ne convertit pas un fichier {source.suffix}")
    if voulu == source.suffix.lower().lstrip("."):
        raise ApplicationRefusee("le fichier est déjà dans ce format")
    programme = _programme("soffice", "libreoffice")
    d = _dossier_neuf("document")
    shutil.copy2(source, d / source.name)
    return _lancer("document", f"{source.name} en {voulu}", [
        programme, "--headless", "--norestore", f"-env:UserInstallation=file://{d}/.maison/lo", "--convert-to", voulu, "--outdir", str(d), str(d / source.name)],
        d, entrees=frozenset({source.name}), patience=patience)


def creer_document(contenu: str, format: str, titre: str = "", patience: float = PATIENCE_S) -> dict[str, Any]:  # noqa: A002
    """Un fichier Word, Excel, PowerPoint ou PDF, à partir d'un texte Markdown (`bureau.py`)."""
    from backend.applications import bureau

    voulu = str(format or "").lower().lstrip(".")
    if voulu not in bureau.FORMATS:
        raise ApplicationRefusee(f"format inconnu : {format}. Possibles : {', '.join(bureau.FORMATS)}")
    if len(contenu) > 400_000:
        raise ApplicationRefusee("contenu trop long : 400 000 caractères au plus")
    sans_bureau = voulu == "pdf" and os.name == "nt"  # Edge l'imprime : LibreOffice et bubblewrap n'existent pas ici
    soffice = _programme("soffice", "libreoffice") if voulu == "pdf" and not sans_bureau else ""
    blocs = bureau.lire(contenu)
    nom = bureau.nom_de_fichier(str(titre or ""), blocs)
    d = _dossier_neuf("document")
    ecrit = "docx" if voulu == "pdf" and not sans_bureau else voulu
    f = d / f"{nom}.{ecrit}"
    debut = time.time()
    try:
        if sans_bureau:
            from backend.core import bureau_windows

            bureau_windows.pdf(nom, blocs, f)
        else:
            bureau.ECRIVAINS[ecrit](blocs, f)
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise
    if voulu == "pdf" and not sans_bureau:
        return _lancer("document", nom, [soffice, "--headless", "--norestore", f"-env:UserInstallation=file://{d}/.maison/lo", "--convert-to", "pdf",
                                         "--outdir", str(d), str(f)], d, entrees=frozenset({f.name}), patience=patience)
    _travaux[d.name] = {"id": d.name, "genre": "document", "titre": nom, "etat": "termine", "debut": debut, "fin": time.time(), "dossier": str(d),
                        "fichiers": [str(f)], "code": 0, "journal": ""}
    return suivre(d.name)


def rendre_montage(fichier: str, patience: float = PATIENCE_S) -> dict[str, Any]:
    """Un projet Kdenlive rendu en MP4 par `melt`, sans ouvrir Kdenlive. Les médias du projet sont lus là où ils sont."""
    source = _lisible(fichier)
    if source.suffix.lower() not in (".kdenlive", ".mlt"):
        raise ApplicationRefusee("un projet .kdenlive est attendu")
    from backend.studio import emplacements

    programme = _programme("melt")
    d = _dossier_neuf("montage")
    shutil.copy2(source, d / source.name)
    sortie = d / f"{source.stem}.mp4"
    medias = tuple(p for p in (Path(emplacements.sous("")), source.parent) if p.is_dir())
    return _lancer("montage", source.stem, [programme, str(d / source.name), "-consumer", f"avformat:{sortie}", "vcodec=libx264", "crf=16", "preset=medium",
                                           "pix_fmt=yuv420p", "acodec=aac", "ab=192k", "movflags=+faststart"],
                   d, lecture=medias, entrees=frozenset({source.name}), patience=patience)
