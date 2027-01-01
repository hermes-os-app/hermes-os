"""Le README du livrable : comment l'installer, le lancer et le vérifier, d'après ce que la Factory a mesuré (B2, v4).

Pas de rédaction par un modèle : la section ne contient que des faits relevés sur le disque et par l'essai réel
(`essai_reel.py`). Une commande de lancement écrite ici a été lancée pour de vrai ; le README des essais Factory annonçait
parfois `uvicorn app.main:app` pour un module absent (`lancement.commande_de_lancement_cassee`).

La section vit entre deux marqueurs et se réécrit à chaque livraison ; le reste du README appartient au constructeur et
n'est jamais touché. Sans README, un fichier minimal est créé avec le titre et la demande du travail.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from backend.factory import atelier

DEBUT = "<!-- factory:lancer -->"
FIN = "<!-- /factory:lancer -->"


def _installer(workspace: str) -> list[str]:
    m = atelier.manifestes(workspace)
    lignes = []
    for f in m["pip"]:
        lignes.append(f"python -m venv .venv && .venv/bin/pip install -r {f}")
    for pj in m["npm"]:
        dossier = str(Path(pj).parent)
        lignes.append("npm install" if dossier in ("", ".") else f"(cd {dossier} && npm install)")
    return lignes


def _tester(workspace: str) -> list[str]:
    racine = Path(workspace)
    lignes = []
    if any(p for p in racine.rglob("test_*.py") if not ({".hermes", "node_modules", ".venv"} & set(p.parts))):
        lignes.append(".venv/bin/python -m pytest -q")
    try:
        if "test" in (json.loads((racine / "package.json").read_text(encoding="utf-8")).get("scripts") or {}):
            lignes.append("npm test")
    except (OSError, ValueError):
        pass
    return lignes


def _lancer(essai: dict[str, Any]) -> list[str]:
    genre, cible = essai.get("genre"), essai.get("cible", "")
    if genre == "api":
        return [f".venv/bin/python -m uvicorn {cible} --port 8000", "# puis http://127.0.0.1:8000/docs"]
    if genre == "node":
        dossier = str(Path(cible).parent)
        return ["npm start" if dossier in ("", ".") else f"(cd {dossier} && npm start)"]
    if genre == "cli":
        return [f".venv/bin/python {cible} --help"]
    return []


def section(workspace: str, essai: dict[str, Any]) -> str:
    def bloc(lignes: list[str]) -> str:
        return "```bash\n" + "\n".join(lignes) + "\n```\n"

    morceaux = [DEBUT, "## Lancer et vérifier", "",
                f"_Écrit par la Factory le {time.strftime('%Y-%m-%d')} d'après ce qu'elle a lancé ; réécrit à chaque livraison._", ""]
    if inst := _installer(workspace):
        morceaux += ["### Installer", "", bloc(inst)]
    if lancer := _lancer(essai):
        morceaux += ["### Lancer", "", bloc(lancer)]
    if tests := _tester(workspace):
        morceaux += ["### Tester", "", bloc(tests)]
    if essai.get("ran"):
        morceaux += ["### Essai réel", "", "Lancé dans un conteneur sans réseau :", ""]
        if essai.get("genre") == "cli":
            morceaux.append(f"- `{essai.get('cible')} --help` rend {essai.get('code_sortie')}")
        for r in essai.get("requetes") or []:
            morceaux.append(f"- `{r['methode']} {r['chemin']}` → {r['code'] if r['code'] is not None else 'pas de réponse'}")
        morceaux.append("")
    morceaux.append(FIN)
    return "\n".join(morceaux)


def ecrire(workspace: str, titre: str, demande: str, essai: dict[str, Any]) -> str:
    """Pose la section dans `README.md` (créé au besoin) et rend le chemin relatif écrit, ou « » si rien à dire."""
    if not essai.get("ran"):
        return ""
    racine = Path(workspace)
    chemin = next((p for p in sorted(racine.glob("README*")) if p.is_file() and p.suffix.lower() in (".md", "")), None)
    neuve = section(workspace, essai)
    if chemin is None:
        chemin = racine / "README.md"
        texte = f"# {titre}\n\n{demande.strip().splitlines()[0] if demande.strip() else ''}\n\n{neuve}\n"
    else:
        texte = chemin.read_text(encoding="utf-8", errors="replace")
        if DEBUT in texte and FIN in texte:
            avant, reste = texte.split(DEBUT, 1)
            texte = avant + neuve + reste.split(FIN, 1)[1]
        else:
            texte = texte.rstrip("\n") + "\n\n" + neuve + "\n"
    chemin.write_text(texte, encoding="utf-8")
    return chemin.name
