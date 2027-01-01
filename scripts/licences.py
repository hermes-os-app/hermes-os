"""Écrit docs/LICENCES.md (roadmap commerciale, phase 0).

    .venv/bin/python scripts/licences.py              # régénère le document
    .venv/bin/python scripts/licences.py --verifier   # dit ce qui manque, n'écrit rien (sortie 1)

Deux sources, jamais mélangées :

- les **dépendances**, lues dans les métadonnées installées (Python) et dans `frontend/package-lock.json` (Node) ;
- les **modèles et composants**, relevés à la main avec leur lien dans `config/licences.yaml`.

Une licence absente s'écrit « non trouvée ». Le document se régénère, il ne se corrige pas à la main : la correction
serait perdue au passage suivant, ou pire, contredirait sa source.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from importlib import metadata
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml
from packaging.requirements import Requirement

RACINE = Path(__file__).resolve().parents[1]
DOCUMENT = RACINE / "docs" / "LICENCES.md"
RELEVE = RACINE / "config" / "licences.yaml"
NON_TROUVEE = "non trouvée"

#: Les classifieurs PyPI, ramenés à un identifiant SPDX. Un classifieur absent d'ici est rendu tel quel.
_CLASSIFIEURS = {"MIT License": "MIT", "Apache Software License": "Apache-2.0", "BSD License": "BSD",
                 "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0", "ISC License (ISCL)": "ISC",
                 "Python Software Foundation License": "PSF-2.0"}


# ── Lire ───────────────────────────────────────────────────────────────────

def licence_de(meta: Any) -> str:
    """Expression SPDX, puis champ libre s'il est court, puis classifieurs. Le champ libre contient parfois le texte entier."""
    if expression := meta.get("License-Expression"):
        return str(expression)
    libre = str(meta.get("License") or "").strip()
    if libre and "\n" not in libre and len(libre) <= 60 and libre.lower() not in ("unknown", "dual license"):
        return "Apache-2.0" if libre.lower() in ("apache 2.0", "apache license 2.0", "apache-2") else libre
    classes = [str(c).split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if str(c).startswith("License ::")]
    return " ou ".join(_CLASSIFIEURS.get(c, c) for c in classes if c != "OSI Approved") or NON_TROUVEE


def exigences(fichier: Path) -> list[Requirement]:
    lignes = (l.split("#", 1)[0].strip() for l in fichier.read_text(encoding="utf-8").splitlines())
    return [Requirement(l) for l in lignes if l and not l.startswith("-")]


def dependances_python(fichier: Path) -> tuple[list[tuple[str, str, str]], list[tuple[str, str, str]]]:
    """(directes, indirectes) : nom, version installée, licence. Une dépendance non installée reste, « non trouvée »."""
    directes, indirectes, vues = [], [], set()
    a_voir = [(r, True) for r in exigences(fichier)]
    while a_voir:
        exigence, directe = a_voir.pop(0)
        cle = re.sub(r"[-_.]+", "-", exigence.name).lower()
        if cle in vues:
            continue
        vues.add(cle)
        try:
            dist = metadata.distribution(exigence.name)
        except metadata.PackageNotFoundError:
            if directe:
                directes.append((exigence.name, str(exigence.specifier) or "?", NON_TROUVEE))
            continue
        (directes if directe else indirectes).append((exigence.name, dist.version, licence_de(dist.metadata)))
        extras = exigence.extras or {""}
        for brut in dist.requires or []:
            suite = Requirement(brut)
            if suite.marker is None or any(suite.marker.evaluate({"extra": e}) for e in extras):
                a_voir.append((suite, False))
    return directes, sorted(indirectes, key=lambda d: d[0].lower())


def dependances_node(dossier: Path) -> tuple[list[tuple[str, str, str, bool]], list[tuple[str, str, str]]]:
    """(directes, indirectes livrées), d'après le verrou : il porte la licence de chaque paquet. Le quatrième champ des
    directes dit si le paquet ne sert qu'au développement, donc n'est pas livré."""
    paquet = json.loads((dossier / "package.json").read_text(encoding="utf-8"))
    verrou = json.loads((dossier / "package-lock.json").read_text(encoding="utf-8")).get("packages", {})

    def lire(entree: dict[str, Any]) -> tuple[str, str]:
        licence = entree.get("license") or NON_TROUVEE
        return str(entree.get("version") or "?"), licence if isinstance(licence, str) else json.dumps(licence)

    directes = [(nom, *lire(verrou.get(f"node_modules/{nom}", {})), champ == "devDependencies")
                for champ in ("dependencies", "devDependencies") for nom in paquet.get(champ, {})]
    noms = {d[0] for d in directes}
    indirectes = sorted({(chemin.split("node_modules/")[-1], *lire(e)) for chemin, e in verrou.items()
                         if chemin and not e.get("dev") and chemin.split("node_modules/")[-1] not in noms})
    return directes, indirectes


def usage(licence: str) -> str:
    """Ce qu'une dépendance permet dans un produit fermé. Avec un choix (`OR`), la branche permissive suffit."""
    if licence == NON_TROUVEE:
        return "à vérifier"
    branches = re.split(r"\s+(?:OR|ou)\s+", licence)
    verdicts = []
    for b in branches:
        if re.search(r"(?i)\bA?GPL", b):
            verdicts.append("non en licence fermée")
        elif re.search(r"(?i)\bLGPL", b):
            verdicts.append("conditions")
        elif re.search(r"(?i)\bMPL|EPL|CDDL", b):
            verdicts.append("oui, fichiers modifiés à publier")
        elif re.search(r"(?i)\b(MIT|BSD|0BSD|Apache|ISC|PSF|Python|Zlib|Unlicense|CC0|HPND|BlueOak|CC-BY-4|WTFPL|MIT-CMU)", b):
            verdicts.append("oui")
        else:
            verdicts.append("à vérifier")
    ordre = ("oui", "oui, fichiers modifiés à publier", "conditions", "à vérifier", "non en licence fermée")
    return min(verdicts, key=ordre.index)


# ── Écrire ─────────────────────────────────────────────────────────────────

def _table(entetes: Iterable[str], lignes: Iterable[Iterable[str]]) -> list[str]:
    entetes = list(entetes)
    corps = ["| " + " | ".join(str(c).replace("|", "\\|").replace("\n", " ").strip() for c in l) + " |" for l in lignes]
    return ["| " + " | ".join(entetes) + " |", "|" + "---|" * len(entetes), *corps, ""]


def _lien(licence: str, lien: str) -> str:
    return f"[{licence}]({lien})" if lien else licence


def composer(racine: Path = RACINE, *, le: Optional[str] = None) -> str:
    releve = yaml.safe_load((racine / "config" / "licences.yaml").read_text(encoding="utf-8"))
    roles = yaml.safe_load((racine / "config" / "models.yaml").read_text(encoding="utf-8")).get("roles") or {}
    tenus: dict[str, list[str]] = {}
    for role, spec in roles.items():
        tenus.setdefault(str(spec.get("model")), []).append(role)
    py, py_ind = dependances_python(racine / "requirements.txt")
    node, node_ind = dependances_node(racine / "frontend")

    a_regler = [(m["nom"], "modèle", _lien(m["licence"], m["lien"]), m["commercial"]) for m in releve["modeles"]
                if m["commercial"] != "oui"]
    a_regler += [(c["nom"], "composant", _lien(c["licence"], c["lien"]), c["commercial"]) for c in releve["composants"]
                 if c["commercial"] != "oui"]
    livrees = [(n, v, l) for n, v, l in py] + [(n, v, l) for n, v, l, dev in node if not dev]
    a_regler += [(f"{n} {v}", "dépendance", l, usage(l)) for n, v, l in livrees if not usage(l).startswith("oui")]
    rang = {"non": 0, "non en licence fermée": 0, "conditions": 1, "à vérifier": 2}
    a_regler.sort(key=lambda l: rang.get(l[3], 3))

    t = ["# Licences", "",
         "> Écrit par `scripts/licences.py` : ne pas corriger à la main. Les dépendances viennent des métadonnées",
         "> installées, les modèles et composants de [`config/licences.yaml`](../config/licences.yaml), où chaque ligne",
         "> porte sa source. « Non trouvée » veut dire non trouvée. Ce n'est pas un avis juridique.", ">",
         f"> Généré le **{le or date.today().isoformat()}**.", "",
         "## À régler avant de vendre", "",
         "Tout ce qui n'est pas librement permis dans un produit commercial fermé, le plus bloquant d'abord. Le détail et le",
         "remplaçant éventuel sont dans les tableaux suivants.", ""]
    t += _table(("Élément", "Type", "Licence", "Usage commercial"), a_regler)
    t += ["## Modèles de `config/models.yaml`", ""]
    t += _table(("Modèle", "Tags", "Rôles tenus", "Licence", "Commercial", "Note"), (
        (m["nom"], ", ".join(f"`{x}`" for x in m["tags"]), ", ".join(r for x in m["tags"] for r in tenus.get(x, [])) or "aucun",
         _lien(m["licence"], m["lien"]), m["commercial"], m.get("note", "")) for m in releve["modeles"]))
    t += ["## Agent, moteurs, voix et Studio", ""]
    t += _table(("Composant", "Rôle", "Licence", "Commercial", "Note"), (
        (c["nom"], c["role"], _lien(c["licence"], c["lien"]), c["commercial"], c.get("note", "")) for c in releve["composants"]))
    t += ["## Dépendances Python directes (`requirements.txt`)", ""]
    t += _table(("Paquet", "Version", "Licence", "Commercial"), ((n, v, l, usage(l)) for n, v, l in py))
    t += ["## Dépendances Node directes (`frontend/package.json`)", "",
          "« Développement » : employée pour construire ou tester, non livrée.", ""]
    t += _table(("Paquet", "Version", "Licence", "Commercial", "Livrée"), (
        (n, v, l, usage(l), "développement" if dev else "oui") for n, v, l, dev in node))
    suspectes = [("Python", n, v, l) for n, v, l in py_ind if usage(l) != "oui"]
    # Un même binaire est publié en un paquet par plateforme : quinze lignes identiques cachent les autres.
    familles: dict[tuple[str, str, str], list[str]] = {}
    for n, v, l in node_ind:
        if usage(l) != "oui":
            nom = re.sub(r"-(darwin|linux|linuxmusl|win32|wasm32|freebsd)(-.*)?$", "-*", n)
            familles.setdefault((nom, v, l), []).append(n)
    suspectes += [("Node", nom if len(noms) > 1 else noms[0], v, l) for (nom, v, l), noms in familles.items()]
    t += ["## Dépendances indirectes à surveiller", "",
          f"{len(py_ind)} paquets Python et {len(node_ind)} paquets Node arrivent par les précédents. Seuls figurent ici ceux",
          "dont la licence n'est pas simplement permissive, ou n'est pas déclarée.", ""]
    t += _table(("Côté", "Paquet", "Version", "Licence", "Commercial"), ((*s, usage(s[3])) for s in suspectes))
    return "\n".join(t).rstrip("\n") + "\n"


def manques(racine: Path = RACINE) -> list[str]:
    """Ce qu'un ajout récent aurait oublié : un modèle du catalogue sans licence relevée, un document jamais régénéré."""
    releve = yaml.safe_load((racine / "config" / "licences.yaml").read_text(encoding="utf-8"))
    catalogue = yaml.safe_load((racine / "config" / "models.yaml").read_text(encoding="utf-8"))
    connus = {t for m in releve["modeles"] for t in m["tags"]}
    tags = set(catalogue.get("llamacpp") or {}) | {str(r["model"]) for r in (catalogue.get("roles") or {}).values()}
    sorties = [f"modèle sans licence relevée : {t} (config/licences.yaml)" for t in sorted(tags - connus)]
    document = racine / "docs" / "LICENCES.md"
    texte = document.read_text(encoding="utf-8") if document.is_file() else ""
    directes = [r.name for r in exigences(racine / "requirements.txt")]
    paquet = json.loads((racine / "frontend" / "package.json").read_text(encoding="utf-8"))
    directes += [n for champ in ("dependencies", "devDependencies") for n in paquet.get(champ, {})]
    sorties += [f"absent de docs/LICENCES.md : {n}" for n in directes if f"| {n} |" not in texte]
    return sorties


def main(argv: list[str]) -> int:
    if "--verifier" in argv:
        for m in (trouves := manques()):
            print(m)
        return 1 if trouves else 0
    if sans := [t for t in manques() if t.startswith("modèle")]:
        print("\n".join(sans), file=sys.stderr)
        return 1
    DOCUMENT.write_text(composer(), encoding="utf-8")
    print(f"écrit : {DOCUMENT.relative_to(RACINE)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
