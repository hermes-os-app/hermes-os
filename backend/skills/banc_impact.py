"""Banc d'impact d'une Skill : avec, sans, plusieurs essais (§9.3 Lot D, item 23).

La question : une Skill installée aide-t-elle l'agent, ou ne fait-elle
qu'allonger son prompt ? Rien dans Hermes OS n'y répondait : les Skills
s'installaient (item 14), se découvraient (item 22) et s'importaient
(item 24) sans qu'une seule mesure dise si elles servaient.

Ce que le banc fait, et pourquoi chaque fois :

- **La même épreuve, deux bras.** Le bras « sans » désactive la Skill par
  `skills.disabled` dans un foyer d'agent de substitution — l'agent lit
  cette clé dans le `config.yaml` *brut* de son foyer, pas dans la
  surcouche gérée (`agent/skill_utils._load_raw_config`) — et en retire le
  dossier, que le conteneur de l'agent monterait sinon. Le foyer réel
  `~/.hermes` n'est jamais modifié : chaque essai a sa copie, jetée après.
- **Les bras alternés** (avec, sans, avec, sans…) : une dérive — un
  serveur qui chauffe, un cache qui se remplit — touche les deux bras
  pareil au lieu de s'accumuler sur le second.
- **Le verdict lu sur le disque.** Une commande de vérification tourne
  dans le conteneur Docker sans réseau qui sert déjà de terminal à
  l'agent ; code 0 = réussi. Les fichiers de vérification sont posés
  *après* l'essai : l'agent ne les voit pas et ne peut pas les réécrire.
  Jamais le texte du modèle (CLAUDE.md, « ne jamais croire un succès sur
  parole »).
- **L'essai se contrôle lui-même.** Le `state.db` du foyer d'essai dit si
  la Skill figurait à l'index du prompt système et si l'agent l'a ouverte
  (`skill_view`). Un essai « sans » qui la voyait encore rend le banc
  invalide : on aurait comparé la Skill à elle-même. Un essai « avec » qui
  ne l'a jamais ouverte est compté, et signalé — l'effet mesuré est alors
  celui de l'index, pas du contenu.
- **Une statistique qui dit ce qu'elle ne peut pas dire.** Test exact de
  Fisher bilatéral, et le plus petit p *atteignable* avec ce nombre
  d'essais : à 3 essais par bras, même 3/3 contre 0/3 donne p = 0,10. Le
  banc le dit plutôt que de laisser lire « sans effet » là où il ne
  pouvait rien voir.
- **Le chemin des missions.** Chaque essai est une session du harnais ACP
  (`HermesAgentACP`), sur le foyer de l'essai, sous bail : le modèle servi
  par `servir_sous_bail`, les requêtes de l'agent passées par le relais
  (`relais_agent`) qui les rattache au bail. Entre deux essais, le chat
  peut reprendre la main. Ses suites d'outils ne vont pas à la découverte
  de Skills : huit essais de la même épreuve y feraient une candidate.

Hermes OS ne raisonne pas ici à la place de l'agent : il prépare deux
foyers, lance le même agent sur la même consigne, et lit le disque.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, AsyncIterator, Optional

from backend.security.sous_processus import executer_groupe

logger = logging.getLogger("hermes_os.skills.banc_impact")

ESSAIS_DEFAUT = 4
ESSAIS_MAX = 10
#: Un essai d'agent sur une petite épreuve de code : la sonde agentique en
#: prend 2 à 5 minutes. Au-delà de 15, c'est l'épreuve qu'il faut réduire.
DELAI_ESSAI_S = 900.0
DELAI_VERIFICATION_S = 180.0
TOURS_MAX = 20
#: Ce qu'une épreuve peut poser dans le workspace, en tout. Une épreuve de
#: banc tient en quelques fichiers ; au-delà, c'est un projet.
OCTETS_MAX = 256 * 1024
#: Ce que le chat peut attendre avant qu'un essai prenne la carte.
ATTENTE_BAIL_S = 600.0

#: Jamais désactivable côté agent (`ESSENTIAL_SKILLS`) : un bras « sans »
#: la verrait quand même, et le banc serait invalide par construction.
ESSENTIELLES = frozenset({"hermes-agent"})


class BancRefuse(ValueError):
    """Épreuve mal formée, Skill inconnue, ou un banc déjà en cours."""


@dataclass
class Epreuve:
    competence: str
    consigne: str
    verification: str
    fichiers: dict[str, str] = field(default_factory=dict)
    fichiers_verification: dict[str, str] = field(default_factory=dict)
    essais: int = ESSAIS_DEFAUT
    modele: str = ""
    delai_s: float = DELAI_ESSAI_S


# ---------------------------------------------------------------------------
# Statistique
# ---------------------------------------------------------------------------

def fisher_bilateral(a: int, n_a: int, b: int, n_b: int) -> float:
    """p bilatéral du test exact de Fisher sur deux proportions (a/n_a contre
    b/n_b) : la somme des tables de mêmes marges au plus aussi probables que
    celle observée. Écrit à la main : SciPy n'est pas une dépendance."""
    if n_a <= 0 or n_b <= 0:
        return 1.0
    k = a + b
    total = math.comb(n_a + n_b, k)

    def prob(x: int) -> float:
        return math.comb(n_a, x) * math.comb(n_b, k - x) / total

    observee = prob(a)
    bas, haut = max(0, k - n_b), min(k, n_a)
    # Tolérance relative : deux tables symétriques ont la même probabilité,
    # que le flottant ne rend pas toujours au dernier bit près.
    p = sum(prob(x) for x in range(bas, haut + 1) if prob(x) <= observee * (1 + 1e-9))
    return min(1.0, p)


def p_minimal(n_a: int, n_b: int) -> float:
    """Le plus petit p que ce banc pouvait produire : tout d'un côté, rien de
    l'autre. Au-dessus de 0,05, aucun résultat n'aurait été significatif."""
    return fisher_bilateral(n_a, n_a, 0, n_b)


def bilan(essais: list[dict], prevus: int) -> dict:
    """Le verdict d'un banc, depuis ses essais. Pur : les tests le prennent
    seul."""
    comptes = [e for e in essais if e.get("statut") in ("reussi", "echoue")]
    avec = [e for e in comptes if e["bras"] == "avec"]
    sans = [e for e in comptes if e["bras"] == "sans"]
    r_avec = sum(e["statut"] == "reussi" for e in avec)
    r_sans = sum(e["statut"] == "reussi" for e in sans)
    p = fisher_bilateral(r_avec, len(avec), r_sans, len(sans))
    p_min = p_minimal(len(avec), len(sans)) if avec and sans else 1.0
    # Fuite : ce que l'essai « sans » a réellement eu sous les yeux. Une
    # tentative refusée ou un chemin nommé ne le sont pas — le dossier de
    # la Skill est retiré de son foyer, il n'y a rien à lire.
    fuites = [e["n"] for e in essais if e["bras"] == "sans"
              and any((e.get("trace") or {}).get(k) for k in ("indexee", "ouverte"))]
    non_ouverte = [e["n"] for e in avec
                   if not any((e.get("trace") or {}).get(k) for k in ("ouverte", "lue"))]
    erreurs = [e["n"] for e in essais if e.get("statut") == "erreur"]
    delais = [e["n"] for e in comptes if e.get("delai_depasse")]

    if fuites:
        verdict = "invalide"
        lecture = (f"La Skill restait visible dans des essais sans elle "
                   f"({', '.join(map(str, fuites))}) : indexée ou rendue par skill_view — "
                   f"les deux bras la voyaient.")
    elif not avec or not sans:
        verdict = "incomplet"
        lecture = "Un des deux bras n'a aucun essai exploitable."
    elif p < 0.05:
        verdict = "aide" if r_avec / len(avec) > r_sans / len(sans) else "nuit"
        lecture = (f"{r_avec}/{len(avec)} avec, {r_sans}/{len(sans)} sans "
                   f"(Fisher bilatéral p = {p:.3f}).")
    elif p_min >= 0.05:
        verdict = "non_concluant"
        lecture = (f"{r_avec}/{len(avec)} avec, {r_sans}/{len(sans)} sans. "
                   f"Avec {len(avec)} et {len(sans)} essais, même un écart total "
                   f"ne donnait que p = {p_min:.3f} : ce banc ne pouvait rien "
                   f"conclure. Augmenter le nombre d'essais.")
    else:
        verdict = "sans_effet_mesurable"
        lecture = (f"{r_avec}/{len(avec)} avec, {r_sans}/{len(sans)} sans "
                   f"(p = {p:.3f}) : aucun écart mesurable à cette taille.")
    return {
        "verdict": verdict, "lecture": lecture,
        "avec": {"reussis": r_avec, "comptes": len(avec)},
        "sans": {"reussis": r_sans, "comptes": len(sans)},
        "p": round(p, 4), "p_minimal": round(p_min, 4),
        "prevus_par_bras": prevus,
        "essais_en_erreur": erreurs,
        "delais_depasses": delais,
        "avec_sans_ouverture": non_ouverte,
    }


# ---------------------------------------------------------------------------
# Épreuve
# ---------------------------------------------------------------------------

def _chemin_relatif(nom: str) -> str:
    p = PurePosixPath(str(nom).replace("\\", "/"))
    if not nom or p.is_absolute() or ".." in p.parts or str(p) in (".", ""):
        raise BancRefuse(f"chemin de fichier refusé : {nom!r} (relatif, sans '..')")
    return str(p)


def _fichiers(brut: Any, quoi: str) -> dict[str, str]:
    if brut in (None, {}):
        return {}
    if not isinstance(brut, dict):
        raise BancRefuse(f"{quoi} : un objet {{chemin: contenu}}")
    return {_chemin_relatif(k): str(v) for k, v in brut.items()}


def valider(brut: dict, *, competences: Optional[set[str]] = None) -> Epreuve:
    """L'épreuve envoyée par l'opérateur, ou `BancRefuse` qui dit pourquoi."""
    from backend.skills import registre

    nom = str(brut.get("competence") or "").strip()
    connues = competences if competences is not None else {c.nom for c in registre.lire()}
    if not nom:
        raise BancRefuse("competence : le nom de la Skill à mesurer")
    if nom in ESSENTIELLES:
        raise BancRefuse(f"{nom} ne peut pas être désactivée côté agent : "
                         "le bras « sans » la verrait quand même")
    if nom not in connues:
        raise BancRefuse(f"Skill inconnue de l'agent : {nom}")
    consigne = str(brut.get("consigne") or "").strip()
    verification = str(brut.get("verification") or "").strip()
    if not consigne:
        raise BancRefuse("consigne : la tâche donnée à l'agent")
    if not verification:
        raise BancRefuse("verification : une commande shell, code 0 = réussi")
    fichiers = _fichiers(brut.get("fichiers"), "fichiers")
    caches = _fichiers(brut.get("fichiers_verification"), "fichiers_verification")
    taille = sum(len(v.encode()) for v in [*fichiers.values(), *caches.values()])
    if taille > OCTETS_MAX:
        raise BancRefuse(f"fichiers trop lourds ({taille} octets, max {OCTETS_MAX})")
    try:
        essais = int(brut.get("essais") or ESSAIS_DEFAUT)
        delai = float(brut.get("delai_s") or DELAI_ESSAI_S)
    except (TypeError, ValueError) as exc:
        raise BancRefuse("essais et delai_s : des nombres") from exc
    if not 1 <= essais <= ESSAIS_MAX:
        raise BancRefuse(f"essais : entre 1 et {ESSAIS_MAX} par bras")
    if not 30 <= delai <= 3600:
        raise BancRefuse("delai_s : entre 30 et 3600 secondes par essai")
    return Epreuve(competence=nom, consigne=consigne, verification=verification,
                   fichiers=fichiers, fichiers_verification=caches, essais=essais,
                   modele=str(brut.get("modele") or "").strip() or _modele_par_defaut(),
                   delai_s=delai)


def _modele_par_defaut() -> str:
    """Le modèle du rôle `standard` : celui que l'agent sert le plus souvent,
    donc celui pour lequel la réponse compte."""
    from backend.core.config import load_models_config

    roles = load_models_config().get("roles") or {}
    return str((roles.get("standard") or {}).get("model") or "")


# ---------------------------------------------------------------------------
# Foyers d'agent de substitution
# ---------------------------------------------------------------------------

def _foyer_reel() -> Path:
    from backend.skills.registre import _foyer_par_defaut

    return _foyer_par_defaut()


def preparer_foyer_de_base(dest: Path, source: Optional[Path] = None) -> Path:
    """Copie de ce que l'agent lit pour composer son prompt : `config.yaml`,
    `SOUL.md`, `skills/`. Ni mémoires, ni sessions, ni identifiants : un
    essai ne doit dépendre ni de l'historique de l'opérateur, ni l'emporter
    dans un résultat de banc. La mémoire est coupée dans les deux bras."""
    import yaml

    source = source or _foyer_reel()
    dest.mkdir(parents=True, exist_ok=True)
    config: dict = {}
    if (source / "config.yaml").is_file():
        config = yaml.safe_load((source / "config.yaml").read_text(encoding="utf-8")) or {}
    memoire = config.get("memory") if isinstance(config.get("memory"), dict) else {}
    memoire.update({"memory_enabled": False, "user_profile_enabled": False})
    config["memory"] = memoire
    (dest / "config.yaml").write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
                                      encoding="utf-8")
    if (source / "SOUL.md").is_file():
        shutil.copy2(source / "SOUL.md", dest / "SOUL.md")
    if (source / "skills").is_dir():
        shutil.copytree(source / "skills", dest / "skills", symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__"))
    return dest


def preparer_foyer_d_essai(base: Path, dest: Path, competence: str, avec: bool) -> Path:
    """Un foyer par essai, copié de la base : l'agent peut patcher une Skill
    (`skill_manage`) en cours d'essai, et l'essai suivant ne doit pas en
    hériter. Le bras « sans » ajoute la Skill à `skills.disabled`."""
    import yaml

    shutil.copytree(base, dest, symlinks=True)
    if not avec:
        # Désactivée ne suffit pas : l'agent monte une copie de `skills/`
        # dans son conteneur, et l'essai réel du 2026-10-01 l'a vu y lire
        # d'autres SKILL.md au terminal pour s'en inspirer. La Skill
        # désactivée y serait restée lisible, hors de tout `skill_view`.
        #
        # La recherche est close avant la première suppression : retirer un
        # dossier pendant que `rglob` parcourt l'arbre fait reprendre son
        # générateur par un `scandir` du dossier disparu. Python 3.13+
        # l'avale, 3.11 lève `FileNotFoundError` — la CI était rouge sur ce
        # seul point depuis le 2026-10-01, invisible sur la machine de dev.
        cibles = sorted({f.parent for f in (dest / "skills").rglob("SKILL.md")
                         if _nom_de(f) == competence})
        for dossier in cibles:
            # Une cible imbriquée dans une précédente est déjà partie.
            if dossier.exists():
                shutil.rmtree(dossier)
        fichier = dest / "config.yaml"
        config = yaml.safe_load(fichier.read_text(encoding="utf-8")) or {}
        skills = config.get("skills") if isinstance(config.get("skills"), dict) else {}
        desactivees = list(skills.get("disabled") or [])
        if competence not in desactivees:
            desactivees.append(competence)
        skills["disabled"] = desactivees
        config["skills"] = skills
        fichier.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
                           encoding="utf-8")
    return dest


def _nom_de(skill_md: Path) -> str:
    """Le `name:` de l'entête, ou le nom du dossier — comme l'agent l'indexe."""
    try:
        tete = skill_md.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return skill_md.parent.name
    m = re.search(r"^name:\s*[\"']?([^\"'\n]+?)[\"']?\s*$", tete, re.M)
    return m.group(1).strip() if m else skill_md.parent.name


def poser_fichiers(workspace: Path, fichiers: dict[str, str]) -> None:
    for nom, contenu in fichiers.items():
        cible = workspace / nom
        cible.parent.mkdir(parents=True, exist_ok=True)
        cible.write_text(contenu, encoding="utf-8")


# ---------------------------------------------------------------------------
# Trace de l'essai, lue dans le state.db du foyer d'essai
# ---------------------------------------------------------------------------

def trace(foyer: Path, competence: str) -> dict:
    """Ce que l'agent a vu et fait de la Skill pendant l'essai.

    `indexee` : la Skill figurait-elle à l'index `<available_skills>` du
    prompt système (`None` si aucun prompt n'a été enregistré) ; `ouverte` :
    un `skill_view` l'a-t-il **rendue** (`success: true`) ; `tentee` : un
    `skill_view` l'a-t-il visée, même en vain — banc du 2026-10-01, un
    essai « sans » l'a demandée, a reçu un refus, et s'affichait « Skill
    ouverte » ; `lue` : un outil a-t-il nommé un chemin de son dossier.
    Le reste vient du compteur de session de l'agent, pas d'une expression
    régulière sur sa sortie."""
    db = foyer / "state.db"
    sortie: dict[str, Any] = {"indexee": None, "ouverte": False, "tentee": False, "lue": False,
                              "appels_outils": None,
                              "jetons_sortie": None, "appels_api": None}
    if not db.is_file():
        return sortie
    motif = re.compile(rf"^\s*-\s*{re.escape(competence)}\s*:", re.M)
    # Son SKILL.md lu par chemin (terminal, read_file) : l'agent monte une
    # copie de `skills/` et sait la parcourir sans `skill_view`.
    chemin = re.compile(rf"[/\\]{re.escape(competence)}[/\\]")
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            prompts = [r[0] or "" for r in con.execute("SELECT prompt FROM system_prompts")]
            if prompts:
                sortie["indexee"] = any(motif.search(p) for p in prompts)
            visees: set[str] = set()
            for (brut,) in con.execute(
                    "SELECT tool_calls FROM messages WHERE tool_calls IS NOT NULL"):
                try:
                    appels = json.loads(brut) or []
                except ValueError:
                    continue
                for appel in appels:
                    fonction = (appel or {}).get("function") or {}
                    if chemin.search(str(fonction.get("arguments") or "")):
                        sortie["lue"] = True
                    if fonction.get("name") != "skill_view":
                        continue
                    try:
                        args = json.loads(fonction.get("arguments") or "{}")
                    except ValueError:
                        args = {}
                    if str(args.get("name") or "").strip() == competence:
                        sortie["tentee"] = True
                        visees.update(str(appel.get(k)) for k in ("id", "call_id") if appel.get(k))
            for (contenu,) in con.execute(
                    "SELECT content FROM messages WHERE tool_call_id IN (%s)"
                    % ",".join("?" * len(visees)), tuple(visees)) if visees else []:
                try:
                    rendu = json.loads(contenu or "{}")
                except ValueError:
                    continue
                if isinstance(rendu, dict) and rendu.get("success") is True:
                    sortie["ouverte"] = True
            ligne = con.execute(
                "SELECT SUM(tool_call_count), SUM(output_tokens), SUM(api_call_count) "
                "FROM sessions").fetchone()
            if ligne:
                sortie["appels_outils"], sortie["jetons_sortie"], sortie["appels_api"] = ligne
        finally:
            con.close()
    except sqlite3.Error as exc:
        sortie["erreur"] = f"state.db illisible : {exc}"
    return sortie


# ---------------------------------------------------------------------------
# Agent et vérification
# ---------------------------------------------------------------------------

def consigne_d_essai(consigne: str, workspace: Path, terminal_isole: bool) -> str:
    """La consigne de l'opérateur, et où travailler — la même phrase dans
    les deux bras. Sous isolation, terminal **et** outils de fichiers voient
    le dossier de la session sous `/workspace` : les seconds passent par le
    conteneur du premier (smoke test du 2026-10-07 — un `write_file` au
    chemin hôte, « completed », rien sur le disque)."""
    if terminal_isole:
        ou = (f"Répertoire de travail : /workspace — le dossier {workspace} monté "
              "dans ton conteneur, pour le terminal comme pour les outils de "
              "fichiers ; son chemin hôte n'y existe pas")
    else:
        ou = f"Répertoire de travail : {workspace}"
    return f"{consigne}\n\n{ou}."


async def executer_agent(foyer: Path, workspace: Path, consigne: str, modele: str,
                         base_url: str, delai_s: float) -> dict:
    """Un tour de Hermes Agent par le harnais ACP — celui du chat et des
    missions —, sur le foyer de l'essai.

    Pas `cli.py --query` comme la sonde agentique : en mode CLI, sous
    isolation par session (`container_persistent: false`), l'agent ne monte
    aucun dossier dans son terminal — il ne monte que celui qu'une session
    ACP a enregistré (`tools/terminal_tool._resolve_task_host_cwd`).
    Mesuré au premier essai réel (2026-10-01) : `/workspace` vide, l'agent
    a fouillé le disque du conteneur puis tenté un `git clone` sans réseau,
    et dit de passer par les outils de fichiers, il est retourné au
    terminal. Le banc mesurait alors l'environnement, pas la Skill."""
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP
    from backend.ral.adapters.lanceur_agent import environnement_terminal

    client = HermesAgentACP()
    client.point_d_acces = base_url
    client.foyer = str(foyer)
    client.consigner_sequences = False
    debut = time.perf_counter()
    try:
        await client.ouvrir(str(workspace))
        await client.choisir_modele(modele)
        tour = await client.tour(consigne_d_essai(consigne, workspace, bool(environnement_terminal())),
                                 delai=delai_s)
    except Exception as exc:  # noqa: BLE001 — l'essai dit pourquoi il n'a pas eu lieu
        return {"erreur": f"agent non lancé : {type(exc).__name__}: {exc}"[:500],
                "duree_s": round(time.perf_counter() - debut, 1)}
    finally:
        await client.fermer()
    sortie: dict[str, Any] = {"duree_s": round(time.perf_counter() - debut, 1),
                              "fin": tour.stop or None, "jetons_sortie": tour.jetons_sortie}
    if tour.erreur:
        # Délai dépassé ou flux rompu : l'essai a eu lieu, le disque jugera.
        sortie["delai_depasse"] = "Timeout" in tour.erreur or "délai" in tour.erreur
        sortie["incident"] = tour.erreur[:300]
    return sortie


def _image_du_terminal() -> str:
    import yaml

    from backend.ral.adapters.lanceur_agent import chemin_config_execution_gouvernee

    profil = yaml.safe_load(Path(chemin_config_execution_gouvernee()).read_text(encoding="utf-8")) or {}
    return str((profil.get("terminal") or {}).get("docker_image")
               or "nikolaik/python-nodejs:python3.11-nodejs20")


def verifier(workspace: Path, commande: str, fichiers_caches: dict[str, str],
             delai_s: float = DELAI_VERIFICATION_S) -> dict:
    """La commande de l'épreuve, dans un conteneur jetable sans réseau, sur
    le workspace de l'essai. Les fichiers cachés sont posés maintenant, par-
    dessus ce que l'agent aurait pu écrire sous le même nom."""
    poser_fichiers(workspace, fichiers_caches)
    nom = f"hermes-banc-{secrets.token_hex(4)}"
    docker = [
        "docker", "run", "--rm", "--name", nom, "--network", "none",
        "--memory", "2g", "--cpus", "2",
        "-v", f"{workspace}:/workspace", "-w", "/workspace",
        _image_du_terminal(), "sh", "-c", commande,
    ]
    try:
        fini = executer_groupe(docker, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=delai_s)
    except subprocess.TimeoutExpired:
        # Tuer le client ne tue pas le conteneur.
        subprocess.run(["docker", "rm", "-f", nom], capture_output=True, timeout=30)
        return {"reussi": False, "code": None, "sortie": f"vérification > {delai_s:.0f} s"}
    except OSError as exc:
        return {"reussi": None, "code": None, "sortie": f"docker indisponible : {exc}"}
    # 125-127 : docker n'a pas lancé la commande (image, montage) — une
    # erreur du banc, pas un échec de l'agent.
    if fini.returncode in (125, 126, 127) and "docker:" in (fini.stderr or ""):
        return {"reussi": None, "code": fini.returncode, "sortie": (fini.stderr or "")[-600:]}
    return {"reussi": fini.returncode == 0, "code": fini.returncode,
            "sortie": ((fini.stdout or "") + (fini.stderr or ""))[-1200:]}


@asynccontextmanager
async def _sous_bail(modele: str, cle: str) -> AsyncIterator[str]:
    """Un bail pour l'essai, le modèle servi, et l'URL du relais rattachée
    à ce bail. Rend l'URL `/v1` à donner à l'agent."""
    from backend.conversation.harnais import fenetre_de
    from backend.runtime import relais_agent
    from backend.runtime.execution_lease import get_execution_scheduler

    from backend.runtime.planning_carte import laisser_passer

    fenetre = fenetre_de(modele) or None
    ordo = get_execution_scheduler()
    await laisser_passer("Un banc de compétence")
    bail = await ordo.accorder_async(
        source="banc_skill", model=modele, num_ctx=fenetre, runtime_id="llamacpp",
        raison=f"banc d'impact de Skill ({cle})", attente_s=ATTENTE_BAIL_S)
    try:
        await relais_agent.servir_sous_bail(bail, modele, fenetre or 0)
        url = relais_agent.point_d_acces(cle)
        with relais_agent.pendant_le_tour(cle, bail):
            yield url
    finally:
        ordo.liberer(bail)


# ---------------------------------------------------------------------------
# Bancs : exécution, persistance
# ---------------------------------------------------------------------------

_verrou = threading.Lock()
_en_cours: dict[str, asyncio.Task] = {}


def _dossier() -> Path:
    from backend.core import etat

    return etat.chemin("skills", "bancs", "x").parent


def _fichier(banc_id: str) -> Path:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", banc_id or ""):
        raise BancRefuse(f"identifiant de banc invalide : {banc_id!r}")
    return _dossier() / f"{banc_id}.json"


def _ecrire(banc: dict) -> None:
    fichier = _fichier(banc["id"])
    temporaire = fichier.with_suffix(".tmp")
    temporaire.write_text(json.dumps(banc, indent=2, ensure_ascii=False), encoding="utf-8")
    temporaire.replace(fichier)


def lire(banc_id: str) -> dict:
    fichier = _fichier(banc_id)
    if not fichier.is_file():
        raise BancRefuse(f"aucun banc {banc_id}")
    banc = json.loads(fichier.read_text(encoding="utf-8"))
    with _verrou:
        vivant = banc_id in _en_cours
    if banc.get("statut") == "en_cours" and not vivant:
        # Le backend a redémarré pendant le banc : personne ne le finira.
        banc["statut"] = "interrompu"
    return banc


def lister(limite: int = 20) -> list[dict]:
    fichiers = sorted(_dossier().glob("*.json"), reverse=True)[:limite]
    sortie = []
    for f in fichiers:
        try:
            b = lire(f.stem)
        except (BancRefuse, ValueError, OSError):
            continue
        sortie.append({k: b.get(k) for k in ("id", "statut", "competence", "modele",
                                             "debut", "fin", "bilan")}
                      | {"essais_faits": len(b.get("essais") or []),
                         "essais_prevus": 2 * int((b.get("epreuve") or {}).get("essais") or 0)})
    return sortie


def demarrer(brut: dict) -> dict:
    """Valide l'épreuve et lance le banc en tâche de fond. Un seul à la fois :
    deux bancs concurrents se disputeraient la carte et chacun mesurerait
    l'autre."""
    epreuve = valider(brut)
    if not epreuve.modele:
        raise BancRefuse("aucun modèle : ni dans l'épreuve, ni au rôle standard")
    with _verrou:
        if _en_cours:
            raise BancRefuse(f"un banc est déjà en cours : {next(iter(_en_cours))}")
        _balayer()
        banc_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}"
        banc = {"id": banc_id, "statut": "en_cours", "competence": epreuve.competence,
                "modele": epreuve.modele, "debut": time.time(), "fin": None,
                "epreuve": asdict(epreuve), "essais": [], "bilan": None}
        _ecrire(banc)
        tache = asyncio.get_running_loop().create_task(_executer(banc))
        _en_cours[banc_id] = tache
    tache.add_done_callback(lambda _t: _oublier(banc_id))
    return banc


_PREFIXE_TMP = "hermes_banc_skill_"


def _balayer() -> None:
    """Les dossiers d'essai qu'un redémarrage du backend a laissés : le
    `finally` de `_executer` ne court pas quand le processus est tué.
    Appelé quand aucun banc ne tourne — tout dossier à ce préfixe est un
    reste (constaté le 2026-10-01 au premier redémarrage pendant un banc)."""
    for reste in Path(tempfile.gettempdir()).glob(f"{_PREFIXE_TMP}*"):
        shutil.rmtree(reste, ignore_errors=True)


def _oublier(banc_id: str) -> None:
    with _verrou:
        _en_cours.pop(banc_id, None)


def ordre_des_essais(n: int) -> list[str]:
    """avec, sans, avec, sans… : une dérive touche les deux bras pareil."""
    return [b for _ in range(n) for b in ("avec", "sans")]


async def _executer(banc: dict) -> dict:
    epreuve = Epreuve(**banc["epreuve"])
    racine = Path(tempfile.mkdtemp(prefix=_PREFIXE_TMP))
    try:
        base = await asyncio.to_thread(preparer_foyer_de_base, racine / "base")
        for n, bras in enumerate(ordre_des_essais(epreuve.essais), start=1):
            essai = await _un_essai(epreuve, base, racine / f"essai-{n:02d}", n, bras, banc["id"])
            banc["essais"].append(essai)
            banc["bilan"] = bilan(banc["essais"], epreuve.essais)
            _ecrire(banc)
        banc["statut"] = "termine"
    except asyncio.CancelledError:
        banc["statut"] = "interrompu"
        raise
    except Exception as exc:  # noqa: BLE001 — le banc doit dire pourquoi il s'arrête
        logger.exception("banc %s arrêté", banc["id"])
        banc["statut"] = "erreur"
        banc["erreur"] = str(exc)[:500]
    finally:
        banc["fin"] = time.time()
        banc["bilan"] = bilan(banc["essais"], epreuve.essais)
        _ecrire(banc)
        # Les foyers et workspaces d'essai sont les nôtres : rien d'autre
        # ne vit sous ce dossier temporaire.
        shutil.rmtree(racine, ignore_errors=True)
    return banc


async def _un_essai(epreuve: Epreuve, base: Path, dossier: Path, n: int, bras: str,
                    banc_id: str) -> dict:
    from backend.runtime.execution_lease import BailRefuse

    foyer, workspace = dossier / "foyer", dossier / "workspace"
    await asyncio.to_thread(preparer_foyer_d_essai, base, foyer, epreuve.competence,
                            bras == "avec")
    workspace.mkdir(parents=True)
    poser_fichiers(workspace, epreuve.fichiers)
    essai: dict[str, Any] = {"n": n, "bras": bras}
    try:
        async with _sous_bail(epreuve.modele, f"banc:{banc_id}") as url:
            agent = await executer_agent(foyer, workspace, epreuve.consigne,
                                         epreuve.modele, url, epreuve.delai_s)
    except BailRefuse as exc:
        return essai | {"statut": "erreur", "erreur": f"bail refusé : {exc}"}
    essai |= agent
    essai["trace"] = await asyncio.to_thread(trace, foyer, epreuve.competence)
    if agent.get("erreur"):
        return essai | {"statut": "erreur"}
    # Vérifié même après un délai dépassé : l'artefact peut être là, et
    # c'est le disque qui juge. Le dépassement reste noté.
    verif = await asyncio.to_thread(verifier, workspace, epreuve.verification,
                                    epreuve.fichiers_verification)
    essai["verification"] = verif
    if verif["reussi"] is None:
        return essai | {"statut": "erreur", "erreur": verif["sortie"]}
    return essai | {"statut": "reussi" if verif["reussi"] else "echoue"}
