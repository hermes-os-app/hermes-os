"""La carte du code de Hermes OS dans le coffre Obsidian, tirée du graphe graphify (2026-11-18).

`graphify export obsidian` écrit une note par nœud : 43 365 notes pour ce dépôt, de quoi noyer le coffre et sa vue
graphe. Ici, une note par **module** (un dossier de `backend/`, une fonctionnalité de `frontend/src/features/`…) :
son rôle (la docstring de ses fichiers), ses fichiers, et des liens `[[...]]` vers les modules qu'il appelle et ceux
qui l'appellent, pondérés par le nombre de liens du graphe. La vue graphe d'Obsidian montre alors l'architecture.

Le dossier cible est réécrit en entier à chaque passage : il ne contient que des notes générées, signalées en tête.
Les notes de l'opérateur vivent ailleurs dans le coffre et ne sont jamais touchées.

Usage : graphify_vers_obsidian.py [--graphe graphify-out/graph.json] [--coffre "~/Documents/Obsidian Vault"]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from collections import Counter, defaultdict
from pathlib import Path

DOSSIER = "Projets/Hermes OS/Code"
PREFIXE = "Code — "
#: Les relations qui disent qu'un module se sert d'un autre (pas « contient » ni « méthode de »).
USAGE = {"calls", "imports", "imports_from", "uses", "indirect_call", "inherits", "references"}
MARQUE = "genere_par: scripts/graphify_vers_obsidian.py"


def module_de(chemin: str) -> str | None:
    p = chemin.split("/")
    if p[0] == "backend" and len(p) > 2:
        return "backend." + p[1] if p[1] != "tests" else "backend.tests"
    if p[0] == "backend":
        return "backend"
    if p[:3] == ["frontend", "src", "features"] and len(p) > 4:
        return "frontend.features." + p[3]
    if p[:2] == ["frontend", "src"] and len(p) > 3:
        return "frontend." + p[2]
    if p[0] in ("scripts", "packaging", "android", "mobile", "config", "experiments") and len(p) > 1:
        return p[0]
    return None


def nom_note(module: str) -> str:
    return PREFIXE + module


def main() -> None:
    a = argparse.ArgumentParser()
    a.add_argument("--graphe", default="graphify-out/graph.json")
    a.add_argument("--coffre", default=os.path.expanduser("~/Documents/Obsidian Vault"))
    o = a.parse_args()
    g = json.load(open(o.graphe, encoding="utf-8"))
    noeuds = {n["id"]: n for n in g["nodes"]}
    mod = {nid: module_de(n.get("source_file") or "") for nid, n in noeuds.items()}

    fichiers: dict[str, set[str]] = defaultdict(set)
    role: dict[str, str] = {}          # fichier → première phrase de sa docstring
    symboles: Counter = Counter()
    for nid, n in noeuds.items():
        m, f = mod[nid], n.get("source_file") or ""
        if not m:
            continue
        fichiers[m].add(f)
        if n.get("file_type") == "rationale" and n.get("source_location") == "L1" and f not in role:
            role[f] = n["label"].replace("\n", " ").strip()
        elif n.get("file_type") == "code" and n.get("_callable"):
            symboles[m] += 1

    appelle: dict[str, Counter] = defaultdict(Counter)
    for l in g["links"]:
        if l.get("relation") not in USAGE:
            continue
        a_, b_ = mod.get(l["source"]), mod.get(l["target"])
        if a_ and b_ and a_ != b_:
            appelle[a_][b_] += 1
    appele_par: dict[str, Counter] = defaultdict(Counter)
    for a_, cibles in appelle.items():
        for b_, k in cibles.items():
            appele_par[b_][a_] += k

    cible = Path(o.coffre) / DOSSIER
    # Réécrit en entier, mais seulement si le dossier est bien le nôtre : jamais une note de l'opérateur.
    if cible.exists():
        etrangeres = [p for p in cible.glob("*.md") if MARQUE not in p.read_text(encoding="utf-8")[:400]]
        if etrangeres:
            raise SystemExit(f"{cible} contient des notes non générées ({etrangeres[0].name}…) : rien n'est écrit.")
        shutil.rmtree(cible)
    cible.mkdir(parents=True)

    commit = g.get("built_at_commit", "")[:8]
    modules = sorted(fichiers)
    for m in modules:
        fs = sorted(fichiers[m])
        lignes = ["---", "tags: [code, hermes-os, genere]", MARQUE, f"commit: {commit}", "---", "",
                  f"# {m}", "", f"Module de [[Hermes OS]] : {len(fs)} fichier(s), {symboles[m]} fonction(s) ou "
                  f"classe(s). Note générée depuis le graphe graphify : ne pas l'éditer, elle est réécrite.", ""]
        if appelle[m]:
            lignes += ["## Se sert de", ""]
            lignes += [f"- [[{nom_note(b)}]] ({k} liens)" for b, k in appelle[m].most_common(12)]
            lignes.append("")
        if appele_par[m]:
            lignes += ["## Sert à", ""]
            lignes += [f"- [[{nom_note(b)}]] ({k} liens)" for b, k in appele_par[m].most_common(12)]
            lignes.append("")
        lignes += ["## Fichiers", ""]
        for f in fs[:60]:
            r = role.get(f, "")
            lignes.append(f"- `{f}`" + (f" — {r[:160]}" if r else ""))
        if len(fs) > 60:
            lignes.append(f"- … et {len(fs) - 60} autres")
        (cible / f"{nom_note(m)}.md").write_text("\n".join(lignes) + "\n", encoding="utf-8")

    index = ["---", "tags: [code, hermes-os, genere, moc]", MARQUE, f"commit: {commit}", "---", "",
             "# Code — carte de Hermes OS", "",
             f"Carte générée depuis le graphe graphify ({len(noeuds)} nœuds, commit `{commit}`), une note par module. "
             "Réécrite à chaque commit. Pour une question précise sur le code : `graphify query \"…\"` dans le dépôt.",
             "", "## Les modules les plus reliés", ""]
    poids = Counter({m: sum(appelle[m].values()) + sum(appele_par[m].values()) for m in modules})
    index += [f"- [[{nom_note(m)}]] ({k} liens)" for m, k in poids.most_common(25)]
    index += ["", "## Tous les modules", ""] + [f"- [[{nom_note(m)}]]" for m in modules]
    (cible / "Code — carte de Hermes OS.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    print(f"{len(modules)} modules écrits dans {cible}")


if __name__ == "__main__":
    main()
