"""Aucun module de `backend/` ne reste sans appelant.

Incident : l'audit du 2026-12-23 a trouvé 2979 lignes de moteur autonome, de l'arborescence
de mission, un évaluateur de calibration et un module d'intelligence de code que plus rien
n'appelait, mais que des tests gardaient « verts » : un module testé n'est pas un module
utilisé. Ici, les tests ne comptent donc pas comme appelants.

Un module est vivant s'il est importé (ou nommé `backend.x.y` / `backend/x/y.py`) par un
module vivant, ou par une racine hors `backend/` : scripts, configuration, installation,
cockpit, mobile. Les modules qu'un sous-processus lance par chemin se déclarent dans
`LANCES_A_PART` ; les outils gardés pour un test précis dans `OUTILS_D_AUDIT`. Toute entrée
doit dire pourquoi : une liste qui grossit sans raison redonne le défaut qu'elle empêche.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]

# Lancés par `python -m` ou par chemin depuis un sous-processus : aucun import ne les relie.
LANCES_A_PART = {
    "backend.maj.serveur_versions": "lancé par chemin, par l'unité hermes-os-versions que `maj/publication.py` écrit",
    "backend.benchmark_suite.qualif.pilotes.gliner_classer": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.ifbench_noter": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_agentdojo": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_bfcl": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_lcb": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_livebench": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_mmmu_pro": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_swebench": "pilote lancé par le banc de qualification",
    "backend.benchmark_suite.qualif.pilotes.pilote_toolperf": "pilote lancé par le banc de qualification",
    "backend.knowledge.cli": "ligne de commande de la base de connaissances",
    "backend.sauvegardes.__main__": "copie hebdomadaire, lancée par packaging/omarchy/hermes-os-sauvegarde",
    "backend.studio.blender.scene_camera": "script exécuté dans le Python de Blender",
    "backend.applications.aides_blender": "copié à côté du script et importé dans le Python de Blender (applications/service.py)",
    "backend.studio.detection_visages": "lancé en sous-processus par le Studio",
    "backend.voice._pocket_tts_worker": "processus de voix séparé (autre environnement Python)",
    "backend.voice._qwen3tts_worker": "processus de voix séparé (autre environnement Python)",
}

# Pas appelés par le serveur, gardés parce qu'un test en dépend.
OUTILS_D_AUDIT = {
    "backend.runtime.gguf_metadata": "lu par test_capacites_des_gabarits (métadonnées des poids)",
    "backend.security.frontieres_donnees": "outil d'audit de test_frontieres_donnees",
}

RACINES_HORS_BACKEND = (
    "scripts", "tools", "config", "packaging", "installer", "omarchy", "integrations",
    ".github", "frontend/src", "mobile",
)
SUFFIXES = {".py", ".yaml", ".yml", ".sh", ".service", ".timer", ".socket", ".toml",
            ".json", ".ts", ".tsx", ".js"}
NOM = re.compile(r"backend(?:\.[A-Za-z_0-9]+)+")
CHEMIN = re.compile(r"backend/[\w/]+\.py")


def _modules(racine: Path) -> dict[str, Path]:
    sortie = {}
    for p in (racine / "backend").rglob("*.py"):
        rel = p.relative_to(racine)
        if "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        nom = ".".join(rel.with_suffix("").parts)
        sortie[nom[:-9] if nom.endswith(".__init__") else nom] = p
    return sortie


def _resoudre(nom: str, modules) -> set[str]:
    morceaux = nom.split(".")
    return {".".join(morceaux[:i]) for i in range(1, len(morceaux) + 1)} & set(modules)


def _noms_cites(texte: str, modules) -> set[str]:
    trouves = set()
    for m in NOM.findall(texte):
        trouves |= _resoudre(m, modules)
    for m in CHEMIN.findall(texte):
        trouves |= _resoudre(m[:-3].replace("/", "."), modules)
    return trouves


def _imports(texte: str, nom: str, est_init: bool, modules) -> set[str]:
    try:
        arbre = ast.parse(texte)
    except SyntaxError:
        return set()
    paquet = nom if est_init else nom.rsplit(".", 1)[0] if "." in nom else ""
    trouves = set()
    for n in ast.walk(arbre):
        if isinstance(n, ast.Import):
            for a in n.names:
                trouves |= _resoudre(a.name, modules)
        elif isinstance(n, ast.ImportFrom):
            if n.level:
                base = paquet.split(".")
                base = base[: len(base) - (n.level - 1)] if n.level > 1 else base
                plein = ".".join(base) + ("." + n.module if n.module else "")
            else:
                plein = n.module or ""
            trouves |= _resoudre(plein, modules)
            for a in n.names:
                trouves |= _resoudre(plein + "." + a.name, modules)
    return trouves


def modules_sans_appelant(racine: Path = RACINE) -> list[str]:
    modules = _modules(racine)
    aretes = {}
    for nom, p in modules.items():
        texte = p.read_text(encoding="utf-8", errors="ignore")
        aretes[nom] = (_imports(texte, nom, p.name == "__init__.py", modules)
                       | _noms_cites(texte, modules)) - {nom}
    vivants_de_depart = {"backend.main"}
    for d in RACINES_HORS_BACKEND:
        base = racine / d
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if (not p.is_file() or p.suffix not in SUFFIXES
                    or {"node_modules", ".next"} & set(p.parts)):
                continue
            texte = p.read_text(encoding="utf-8", errors="ignore")
            vivants_de_depart |= _noms_cites(texte, modules)
            if p.suffix == ".py":
                vivants_de_depart |= _imports(texte, "", False, modules)
    vus, pile = set(), list(vivants_de_depart)
    while pile:
        x = pile.pop()
        if x in vus:
            continue
        vus.add(x)
        pile.extend(aretes.get(x, ()))
        morceaux = x.split(".")
        pile.extend(".".join(morceaux[:i]) for i in range(1, len(morceaux))
                    if ".".join(morceaux[:i]) in modules)
    return sorted(set(modules) - vus - set(LANCES_A_PART) - set(OUTILS_D_AUDIT))


def test_aucun_module_du_backend_sans_appelant():
    morts = modules_sans_appelant()
    assert morts == [], (
        "modules que rien n'importe, ne lance ni ne nomme : les supprimer, ou les déclarer "
        "dans LANCES_A_PART / OUTILS_D_AUDIT avec la raison : " + ", ".join(morts))


def test_les_listes_blanches_ne_mentent_pas():
    """Une entrée dont le module a disparu, ou qui est devenue appelée, est du bruit."""
    modules = _modules(RACINE)
    for nom in list(LANCES_A_PART) + list(OUTILS_D_AUDIT):
        assert nom in modules, f"{nom} n'existe plus : retirer l'entrée"


def test_un_module_ajoute_sans_appelant_fait_echouer_le_test(tmp_path):
    """Mutation : un faux dépôt avec un module appelé et un module orphelin."""
    (tmp_path / "backend" / "x").mkdir(parents=True)
    (tmp_path / "backend" / "main.py").write_text("from backend.x import vivant\n")
    (tmp_path / "backend" / "x" / "__init__.py").write_text("")
    (tmp_path / "backend" / "x" / "vivant.py").write_text("")
    (tmp_path / "backend" / "x" / "orphelin.py").write_text("")
    assert modules_sans_appelant(tmp_path) == ["backend.x.orphelin"]
