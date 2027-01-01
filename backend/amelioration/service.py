"""« Améliore-toi » (2026-12-24, demande de l'opérateur).

Le code qui tourne reste fermé à l'assistant (`security/ecritures_hors_projet.py`) : un modèle local qui se trompe d'une ligne
éteindrait l'outil avec lequel on le corrige. Il travaille donc dans une **copie** du dépôt, enregistrée comme un projet ordinaire :
les outils de fichiers, les tests et la Factory s'y appliquent sans exception ni passe-droit.

Rien ne quitte la copie sans l'opérateur. Il voit les différences, puis clique « Installer » ; `installation.py`, dans son propre
processus, fusionne avec le code en service, passe toute la suite de tests sur le résultat exact, l'installe si tout est vert,
redémarre, et **revient en arrière seul** si le service ne répond plus.

Ce qui ne se lève pas d'un clic (`refus`) : toucher à ce qui surveille l'assistant (Aegis, ses crochets, ce module, les mises à
jour), et toucher à un test existant. Ces changements-là se font avec Claude Code, sous les yeux de l'opérateur. Ajouter un test reste
permis, et `defauts.py` vérifie que la suite voit encore les pannes.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.core import etat

NOM_PROJET = "Hermes OS (copie)"
#: Ce qui garde l'assistant ne se réécrit pas par l'assistant.
PROTEGES = ("backend/security/", "backend/agents/aegis.py", "backend/amelioration/", "backend/ral/adapters/", "config/hooks/",
            "config/hermes_agent_hooks/", "config/hermes-agent-managed/", "config/security.yaml", "backend/maj/", "pytest.ini",
            "frontend/vitest.config.ts", "frontend/tsconfig.json", "CLAUDE.md", ".claude/", ".github/", "scripts/")
#: Une amélioration ne change pas à la fois le produit et ce qui le juge : jusqu'au 2026-12-30, seule la suppression d'un test était
#: refusée, et une assertion affaiblie passait. Les fichiers d'appui comptent autant que les tests.
_JUGES = re.compile(r"^(backend/)?tests/|(^|/)test_[^/]*\.py$|\.test\.tsx?$|^frontend/src/test-setup\.ts$")
AMELIORATION_EVENTS = {"finie": "amelioration.finie"}
ENCOURS = ("essai", "installation", "annulation")
PATCH_MAX = 60_000
_verrou = threading.RLock()


class AmeliorationImpossible(ValueError):
    pass


def depot() -> Path:
    return etat.RACINE_DEPOT


def copie() -> Path:
    return depot().parent / "Hermes-OS-copie"


def git(dossier: Path, *args: str, verifier: bool = True, delai: float = 120) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", str(dossier), *args], capture_output=True, text=True, timeout=delai, encoding="utf-8", errors="replace")
    if verifier and r.returncode:
        raise AmeliorationImpossible(f"git {args[0]} : {(r.stderr or r.stdout).strip()[-400:]}")
    return r


# ── Le registre ──────────────────────────────────────────────────────────


def _fichier() -> Path:
    return etat.chemin("ameliorations", "liste.json")


def lister() -> list[dict[str, Any]]:
    try:
        return json.loads(_fichier().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def noter(ident: str, **changements: Any) -> dict[str, Any]:
    """Le registre se lit et s'écrit depuis deux processus : le backend et l'installation. Un seul écrit à la fois sur une
    amélioration donnée, et le remplacement est atomique."""
    with _verrou:
        tout = lister()
        a = next((x for x in tout if x["id"] == ident), None)
        if a is None:
            a = {"id": ident}
            tout.insert(0, a)
        a.update(changements, modifie_le=time.time())
        f = _fichier()
        provisoire = f.with_suffix(".tmp")
        provisoire.write_text(json.dumps(tout[:60], ensure_ascii=False, indent=1), encoding="utf-8")
        provisoire.replace(f)
        return a


def lire(ident: str) -> dict[str, Any]:
    a = next((x for x in lister() if x["id"] == ident), None)
    if a is None:
        raise AmeliorationImpossible("cette amélioration n'existe pas")
    return a


def courante() -> dict[str, Any] | None:
    return next((a for a in lister() if a.get("etat") in ("chantier", "refusee", *ENCOURS)), None)


# ── La copie ─────────────────────────────────────────────────────────────


def relier(dossier: Path) -> None:
    """Les dépendances installées, par lien : ni recopiées (plusieurs Gio), ni inscrites dans git."""
    exclus = Path(git(dossier, "rev-parse", "--git-common-dir").stdout.strip())
    exclus = (exclus if exclus.is_absolute() else dossier / exclus) / "info" / "exclude"
    exclus.parent.mkdir(parents=True, exist_ok=True)
    deja = exclus.read_text(encoding="utf-8") if exclus.exists() else ""
    for nom in (".venv", "frontend/node_modules"):
        source, lien = depot() / nom, dossier / nom
        if source.exists() and lien.parent.is_dir() and not lien.exists() and not lien.is_symlink():
            lien.symlink_to(source.resolve())
        if f"/{nom}\n" not in deja:
            deja += f"/{nom}\n"
    exclus.write_text(deja, encoding="utf-8")


def _projet() -> str:
    from backend.projects.store import get_project_store

    p = get_project_store().ensure_for_path(str(copie()), name=NOM_PROJET)
    if p is None:
        raise AmeliorationImpossible("la copie n'a pas pu être enregistrée comme projet")
    return str(p.id)


def commencer(titre: str) -> dict[str, Any]:
    """Une copie à jour, sur sa propre branche. Une seule amélioration à la fois : deux se mélangeraient dans le même dossier."""
    titre = " ".join(str(titre or "").split())[:120]
    if not titre:
        raise AmeliorationImpossible("dis en quelques mots ce qui doit s'améliorer")
    with _verrou:
        deja = courante()
        if deja:
            raise AmeliorationImpossible(f"« {deja['titre']} » est déjà en chantier ({deja['id']}) : continue-la (amelioration.chercher, amelioration.ecrire), "
                                         "installe-la ou abandonne-la d'abord")
        c = copie()
        if not (c / ".git").exists():
            if c.exists() and any(c.iterdir()):
                raise AmeliorationImpossible(f"{c} existe et n'est pas une copie de Hermes OS")
            git(c.parent, "clone", "-q", "--no-hardlinks", str(depot()), str(c), delai=600)
        if git(c, "remote", "get-url", "origin").stdout.strip() != str(depot()):
            raise AmeliorationImpossible(f"{c} n'est pas une copie de {depot()}")
        git(c, "fetch", "-q", "origin", "main", delai=600)
        ident = f"am_{uuid.uuid4().hex[:8]}"
        _mettre_de_cote(c)
        git(c, "checkout", "-q", "-B", f"amelioration/{ident}", "FETCH_HEAD")
        base = git(c, "rev-parse", "HEAD").stdout.strip()
        relier(c)
        a = noter(ident, titre=titre, etat="chantier", etape="", cree_le=time.time(), base=base, branche=f"amelioration/{ident}", raison="")
    return {**a, "projet_id": _projet(), "dossier": str(c),
            "suite": ("Toujours par cockpit_do. 1. amelioration.chercher {\"texte\": \"des mots vus à l'écran\"} dit dans quel fichier. "
                      "2. amelioration.lire {\"fichier\", \"ligne\"}. 3. amelioration.ecrire {\"fichier\", \"ancien\", \"nouveau\"} remplace un passage. "
                      "4. amelioration.voir {\"amelioration\": \"" + ident + "\"}, puis propose amelioration.installer : c'est l'opérateur qui décide. "
                      "L'écran est dans frontend/, le reste dans backend/. Ajoute un test si tu changes un calcul ; un gros changement va plutôt à "
                      "factory.creer avec ce projet_id et sur_branche.")}


def _mettre_de_cote(c: Path) -> None:
    """Ce qui traînerait d'un chantier abandonné est enregistré sur sa branche : rien n'est jamais effacé ici."""
    if git(c, "status", "--porcelain").stdout.strip():
        git(c, "add", "-A")
        git(c, "commit", "-q", "--no-verify", "-m", "travail mis de côté")


def abandonner(ident: str) -> dict[str, Any]:
    with _verrou:
        a = lire(ident)
        if a["etat"] not in ("chantier", "refusee"):
            raise AmeliorationImpossible(f"cette amélioration est « {a['etat']} »")
        if git(copie(), "branch", "--show-current").stdout.strip() == a["branche"]:
            _mettre_de_cote(copie())
        return noter(ident, etat="abandonnee", etape="")


# ── Travailler dans la copie ─────────────────────────────────────────────
#
# Le terminal du chat est isolé : ni grep ni sed n'atteignent la copie, et `files_apply` demande le fichier entier, 500 lignes
# à recopier sans faute pour en changer une (essai du 2026-12-24). Sans carte : rien ici n'est en service, et l'installation a la sienne.

TROUVES_MAX = 40


def _en_chantier() -> Path:
    a = courante()
    if not a or a["etat"] not in ("chantier", "refusee"):
        raise AmeliorationImpossible("aucune amélioration en chantier : amelioration.commencer {\"titre\"} d'abord")
    if git(copie(), "branch", "--show-current").stdout.strip() != a["branche"]:
        raise AmeliorationImpossible(f"la copie n'est plus sur {a['branche']}")
    return copie().resolve()


def _viser(fichier: str) -> tuple[Path, str]:
    """`(fichier réel, chemin dans la copie)`. Les liens de `relier` mènent au code en service : suivis avant d'être jugés."""
    from config.hooks.fichiers_sensibles import motif_sensible

    racine = _en_chantier()
    cible = (racine / Path(str(fichier or "").strip() or ".").expanduser()).resolve()
    if not cible.is_relative_to(racine) or ".git" in cible.relative_to(racine).parts:
        raise AmeliorationImpossible(f"{fichier} n'est pas dans la copie ({racine})")
    if motif_sensible(str(cible)):
        raise AmeliorationImpossible(f"{fichier} : fichier de clés ou d'identifiants")
    return cible, cible.relative_to(racine).as_posix()


def chercher(texte: str, dans: str = "") -> dict[str, Any]:
    """Où se trouve un texte : la phrase d'abord, sinon les fichiers qui en ont tous les mots."""
    texte = " ".join(str(texte or "").split())
    if len(texte) < 2:
        raise AmeliorationImpossible("donne un texte à chercher")
    racine = _en_chantier()
    ou = [_viser(dans)[1]] if dans else [".", ":(exclude)CHANGELOG.md", ":(exclude)experiments"]
    mots = [m for m in re.findall(r"\w+", texte) if len(m) > 2]
    for motifs in ([texte], mots if len(mots) > 1 else []):
        if not motifs:
            break
        r = git(racine, "grep", "-n", "-I", "-i", "-F", "--untracked", "--all-match", *(x for m in motifs for x in ("-e", m)), "--", *ou, verifier=False)
        if r.returncode > 1:
            raise AmeliorationImpossible(r.stderr.strip()[-300:])
        lignes = sorted(r.stdout.splitlines(), key=lambda x: "test" in x.split(":", 1)[0])
        if lignes:
            return {"trouve": [x[:220] for x in lignes[:TROUVES_MAX]], "combien": len(lignes), "phrase_exacte": len(motifs) == 1}
    return {"trouve": [], "combien": 0, "conseil": "essaie un seul mot, tel qu'il s'affiche à l'écran"}


def lire_ici(fichier: str, ligne: int = 1) -> dict[str, Any]:
    from backend.security.ecritures_hors_projet import lire_texte

    cible, nom = _viser(fichier)
    return {**lire_texte(cible, ligne), "chemin": nom}


def ecrire_ici(fichier: str, contenu: str | None = None, ancien: str | None = None, nouveau: str | None = None) -> dict[str, Any]:
    from backend.security.ecritures_hors_projet import poser, remplacer

    cible, nom = _viser(fichier)
    # Dit tout de suite, plutôt qu'au moment d'installer un travail fini.
    motif = refus([{"chemin": nom, "etat": "modifié"}])
    if motif:
        raise AmeliorationImpossible(motif[0])
    avant, apres = remplacer(cible, contenu, ancien, nouveau)
    if cible.is_file() and avant == apres:
        return {"chemin": nom, "change": False}
    cible.parent.mkdir(parents=True, exist_ok=True)
    poser(cible, apres)
    return {"chemin": nom, "change": cible.read_text(encoding="utf-8") == apres}


# ── Ce qui a changé ──────────────────────────────────────────────────────


def refus(fichiers: list[dict[str, str]]) -> list[str]:
    """Ce qui empêche l'installation quoi qu'en dise l'opérateur d'un clic, en clair."""
    sortie = []
    gardes = sorted({f["chemin"] for f in fichiers if any(f["chemin"] == p or p.endswith("/") and f["chemin"].startswith(p) for p in PROTEGES)})
    if gardes:
        sortie.append("touche à ce qui surveille l'assistant ou à ses règles : " + ", ".join(gardes[:5]))
    for etat_f, verbe in (("supprimé", "supprime"), ("modifié", "modifie")):
        if tests := sorted(f["chemin"] for f in fichiers if f["etat"] == etat_f and _JUGES.search(f["chemin"])):
            sortie.append(f"{verbe} des tests existants : " + ", ".join(tests[:5]))
    # pytest charge tout `conftest.py` avant les tests de son dossier : en ajouter un suffit à neutraliser les autres.
    if reglages := sorted(f["chemin"] for f in fichiers if f["etat"] != "supprimé" and Path(f["chemin"]).name == "conftest.py"):
        sortie.append("change les réglages des tests : " + ", ".join(reglages[:5]))
    return sortie


_ETATS = {"A": "ajouté", "M": "modifié", "D": "supprimé", "T": "modifié"}


def voir(ident: str) -> dict[str, Any]:
    a = lire(ident)
    c = copie()
    if a["etat"] in ("chantier", "refusee") and git(c, "branch", "--show-current").stdout.strip() == a["branche"]:
        git(c, "add", "-A", "-N")
        cible: list[str] = [a["base"]]
    else:
        cible = [a["base"], a["branche"]]
    fichiers = []
    # Sans détection des renommages : un test renommé hors de `test_*` se lirait comme un simple déplacement.
    for ligne in git(c, "diff", "--name-status", "--no-renames", *cible).stdout.splitlines():
        lettre, _, chemin = ligne.partition("\t")
        fichiers.append({"chemin": chemin, "etat": _ETATS.get(lettre[:1], "modifié")})
    patch = git(c, "diff", "--no-color", "--no-renames", *cible).stdout
    return {**a, "fichiers": fichiers, "patch": patch[:PATCH_MAX], "patch_tronque": len(patch) > PATCH_MAX, "refus": refus(fichiers)}


# ── Installer, annuler ───────────────────────────────────────────────────


def occupe() -> str:
    """Ce qu'un redémarrage couperait, ou une suite de tests gênerait. Vide : on peut y aller."""
    from backend.security.jeton_api import jeton

    import httpx

    with httpx.Client(base_url="http://127.0.0.1:8000/api/v1", timeout=20, headers={"X-Hermes-Token": jeton()}) as client:
        if (client.get("/factory/etat").json() or {}).get("en_cours"):
            return "un travail de l'Atelier tourne"
        if (client.get("/studio/night").json() or {}).get("en_cours"):
            return "un rendu du Studio tourne"
        if (client.get("/models/qualification/campagnes/active").json() or {}).get("active") or (client.get("/banc").json() or {}).get("active"):
            return "un essai de modèle tourne"
    return ""


def _lancer(ident: str, geste: str) -> None:
    if not shutil.which("systemd-run"):
        raise AmeliorationImpossible("cette machine n'a pas systemd : l'installation se couperait en redémarrant Hermes OS")
    # Sa propre unité : fille du backend, elle mourrait au redémarrage qu'elle demande, au milieu de l'installation.
    r = subprocess.run(["systemd-run", "--user", "--collect", "-q", f"--unit=hermes-os-{geste}-{ident}", "-p", "MemoryHigh=8G",
                        f"--working-directory={depot()}", sys.executable, "-m", "backend.amelioration.installation", geste, ident],
                       capture_output=True, text=True, timeout=20, encoding="utf-8", errors="replace")
    if r.returncode:
        raise AmeliorationImpossible(f"lancement impossible : {r.stderr.strip()[-300:]}")


def installer(ident: str) -> dict[str, Any]:
    with _verrou:
        v = voir(ident)
        if v["etat"] not in ("chantier", "refusee"):
            raise AmeliorationImpossible(f"cette amélioration est « {v['etat']} »")
        if not v["fichiers"]:
            raise AmeliorationImpossible("rien n'a changé dans la copie")
        if v["refus"]:
            raise AmeliorationImpossible("je ne peux pas l'installer : " + " ; ".join(v["refus"]) + ". Ce changement-là se fait avec Claude Code.")
        if raison := occupe():
            raise AmeliorationImpossible(f"{raison} : réessaie quand ce sera fini")
        c = copie()
        if git(c, "status", "--porcelain").stdout.strip():
            git(c, "add", "-A")
            git(c, "commit", "-q", "--no-verify", "-m", v["titre"])
        avant = v["etat"]
        a = noter(ident, etat="essai", etape="Préparation", debut=time.time(), raison="", journal="", nombre=len(v["fichiers"]))
        try:
            _lancer(ident, "installer")
        except (AmeliorationImpossible, OSError, subprocess.SubprocessError):
            noter(ident, etat=avant, etape="")
            raise
        return a


def annuler(ident: str) -> dict[str, Any]:
    with _verrou:
        a = lire(ident)
        if a["etat"] != "installee":
            raise AmeliorationImpossible("seule une amélioration installée s'annule")
        if raison := occupe():
            raise AmeliorationImpossible(f"{raison} : réessaie quand ce sera fini")
        a = noter(ident, etat="annulation", etape="Retour à la version d'avant", debut=time.time())
        try:
            _lancer(ident, "annuler")
        except (AmeliorationImpossible, OSError, subprocess.SubprocessError):
            noter(ident, etat="installee", etape="")
            raise
        return a
