"""Le livrable se lance-t-il et se tient-il debout ? Contrôle déterministe, sans modèle, lu sur le disque.

Des tests verts n'engagent que ce qu'ils exercent : `TestClient` charge l'application en mémoire, mais le README peut
annoncer `uvicorn app.main:app` pour un module qui n'existe pas, et une page peut référencer une image ou une feuille de
style absentes (écart relevé sur les sites des essais Factory : tests et revues sans objection, page cassée). Deux
contrôles, tous deux lus sans rien exécuter :

* la commande de lancement du README (`uvicorn module:objet`) désigne un fichier qui définit bien cet objet ;
* chaque référence locale d'une page HTML (`src`, `href`, `url(...)` d'une feuille de style) existe dans le workspace.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path
from urllib.parse import unquote

_IGNORES = {".git", ".hermes", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}
_UVICORN = re.compile(r"\buvicorn\s+([\w.]+):(\w+)")
_REFERENCE = re.compile(r"""(?:src|href|poster)\s*=\s*["']([^"'#?]+)""", re.I)
_URL_CSS = re.compile(r"""url\(\s*["']?([^"')#?]+)""", re.I)
_PLAFOND = 5


def _fichiers(workspace: str, suffixes: tuple[str, ...]) -> list[Path]:
    trouves = []
    for dossier, sous, fichiers in os.walk(workspace):
        sous[:] = [s for s in sous if s not in _IGNORES]
        trouves += [Path(dossier) / f for f in fichiers if f.lower().endswith(suffixes)]
    return sorted(trouves)


def _locale(ref: str) -> bool:
    ref = ref.strip()
    return bool(ref) and not ref.startswith(("http:", "https:", "//", "data:", "mailto:", "tel:", "javascript:", "{{", "<"))


def references_cassees(workspace: str) -> list[str]:
    """`page → référence` pour chaque référence locale dont le fichier n'existe pas."""
    racine = Path(workspace).resolve()
    cassees: list[str] = []
    for page in _fichiers(workspace, (".html", ".htm", ".css")):
        try:
            texte = page.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        motif = _URL_CSS if page.suffix.lower() == ".css" else _REFERENCE
        for ref in dict.fromkeys(motif.findall(texte)):
            if not _locale(ref):
                continue
            cible = (racine / unquote(ref.lstrip("/")) if ref.startswith("/") else page.parent / unquote(ref)).resolve()
            if cible.is_relative_to(racine) and not cible.exists():
                cassees.append(f"{page.relative_to(racine)} → {ref}")
    return cassees


def commande_de_lancement_cassee(workspace: str) -> list[str]:
    """Les `uvicorn module:objet` du README dont le module ou l'objet n'existe pas."""
    racine = Path(workspace)
    problemes: list[str] = []
    for readme in [p for p in racine.glob("README*") if p.is_file()]:
        try:
            texte = readme.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for module, objet in dict.fromkeys(_UVICORN.findall(texte)):
            fichier = racine.joinpath(*module.split("."))
            source = fichier.with_suffix(".py") if fichier.with_suffix(".py").is_file() else fichier / "__init__.py"
            if not source.is_file():
                problemes.append(f"{readme.name} lance `{module}:{objet}` mais {module.replace('.', '/')}.py n'existe pas")
                continue
            try:
                arbre = ast.parse(source.read_text(encoding="utf-8"))
            except (OSError, SyntaxError):
                continue
            noms = {t.id for n in ast.walk(arbre) if isinstance(n, (ast.Assign, ast.AnnAssign))
                    for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
            noms |= {n.name for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
            noms |= {a.asname or a.name for n in ast.walk(arbre) if isinstance(n, ast.ImportFrom) for a in n.names}
            if objet not in noms:
                problemes.append(f"{readme.name} lance `{module}:{objet}` mais {source.name} ne définit pas `{objet}`")
    return problemes


def defauts(workspace: str) -> str:
    """Le texte du défaut à réparer, ou « » si le livrable se tient."""
    if not workspace or not Path(workspace).is_dir():
        return ""
    lignes = [*commande_de_lancement_cassee(workspace)]
    cassees = references_cassees(workspace)
    lignes += [f"référence locale introuvable : {c}" for c in cassees[:_PLAFOND]]
    if len(cassees) > _PLAFOND:
        lignes.append(f"… et {len(cassees) - _PLAFOND} autre(s) référence(s) introuvable(s)")
    return "le livrable ne se tient pas debout (contrôle sur le disque) : " + "; ".join(lignes) if lignes else ""


def _sources(m: dict) -> str:
    """Les éléments qui débordent à la source, mesurés par le navigateur : la réparation vise celui-là, pas une hypothèse."""
    el = m.get("elements_debordants") or []
    return (" ; déborde à la source : " + ", ".join(f"`{e['element']}` ({e['largeur']} px de large, bord droit à {e['droite']} px)"
                                                   for e in el)) if el else ""


def defauts_de_rendu(mesures: list[dict]) -> list[str]:
    """Les défauts qu'une mesure du navigateur établit à coup sûr (`site_statique.MESURES_JS`) : ils partent en réparation sans
    payer une revue d'interface. Le contraste et les cibles tactiles restent à la revue : ils ont des cas légitimes."""
    sortie = []
    for m in mesures or []:
        vue = f"{m.get('page', '?')} ({m.get('vue', '?')}, {m.get('largeur', '?')} px)"
        if m.get("debordement_horizontal"):
            sortie.append(f"{vue} : défilement horizontal, contenu large de {m.get('largeur_contenu')} px" + _sources(m))
        if m.get("images_cassees"):
            sortie.append(f"{vue} : {m['images_cassees']} image(s) cassée(s)")
        if m.get("images_sans_alt"):
            sortie.append(f"{vue} : {m['images_sans_alt']} image(s) sans alt")
        if m.get("h1") != 1 and "h1" in m:
            sortie.append(f"{vue} : {m['h1']} balise(s) h1, il en faut une")
        if m.get("bandeaux_envahissants"):
            sortie.append(f"{vue} : bandeau fixe plus haut que 40 % de la fenêtre")
        if m.get("viewport") is False:
            sortie.append(f"{vue} : <meta name=viewport> absent")
    return sortie


def mesurer_rendu(workspace: str, chemins: list[str]) -> list[str]:
    """Ouvre le site touché dans Chromium et rend ses défauts mesurés ; vide si rien n'a pu être ouvert."""
    from backend.mission import site_statique

    res = site_statique.capturer(workspace, chemins) or {}
    return defauts_de_rendu(res.get("mesures") or []) if res.get("ran") else []
