"""Les commandes de Hermes Agent que Hermes OS expose sans les réimplémenter (2026-10-23).

Chacune est une commande de l'agent, lancée avec son interpréteur et son `HERMES_HOME`, sous l'environnement
minimal ; Hermes OS n'en tire aucune décision à la place de l'agent et n'écrit rien dans sa base.

- **sauvegarde** (`hermes backup`) : archive de `~/.hermes` hors code de l'agent. Avant ce module, les sauvegardes
  se faisaient à la main avant chaque risque (migration 0.22.5 du 2026-10-23). Complète tous les 7 jours, cinq
  gardées ; un instantané rapide (config, base d'état, cron) avant toute opération risquée.
- **audit de sécurité** (`hermes security audit`) : vulnérabilités connues (OSV.dev) du venv de l'agent, des
  plugins et des serveurs MCP épinglés. Aucun contrôle de ce genre n'existait. Il contacte osv.dev : seulement à
  la demande de l'opérateur, jamais en tâche de fond.
- **arrêt d'urgence** (`hermes pause` / `resume`) : suspend les nouveaux travaux de l'agent (cron, kanban, nouveaux
  tours), sans tuer ce qui tourne. Les tours de chat sont des tours du gateway : ils sont retenus aussi.
- **suggestions d'approbation** (`hermes approvals suggest`) : lecture seule. Propose des entrées pour la liste
  d'autorisation des commandes à partir des décisions passées. Hermes OS ne les applique pas : l'autorité reste
  Aegis et l'opérateur.
- **recette d'un projet** (`hermes verify --detect-only`) : comment un projet se construit, se teste et se lance,
  sans rien exécuter.
"""
from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.services.outils_agent")

#: Une sauvegarde complète est refaite au-delà de ce délai.
SAUVEGARDE_TOUS_LES_S = 7 * 24 * 3600.0
SAUVEGARDES_GARDEES = 5


def _commande(*args: str) -> tuple[list[str], dict, str]:
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig
    from backend.security.sous_processus import environnement_minimal
    from backend.services.routines_agent import _hermes_home

    config = HermesAgentCliConfig()
    env = environnement_minimal({"HERMES_HOME": str(_hermes_home()), "PYTHONUTF8": "1"})
    return [config.python_exe, "-m", "hermes_cli.main", *args], env, config.agent_root


def lancer(*args: str, delai: float = 120.0) -> dict:
    """Une commande de l'agent, rendue avec son code et sa sortie. Ne lève pas : un échec est une réponse."""
    commande, env, racine = _commande(*args)
    debut = time.monotonic()
    try:
        r = subprocess.run(commande, cwd=racine, env=env, capture_output=True, text=True, timeout=delai, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": None, "raison": f"au-delà de {delai:.0f} s", "sortie": "", "erreurs": ""}
    except OSError as exc:
        return {"ok": False, "code": None, "raison": f"{type(exc).__name__}: {exc}", "sortie": "", "erreurs": ""}
    return {"ok": r.returncode == 0, "code": r.returncode, "duree_s": round(time.monotonic() - debut, 1),
            "sortie": r.stdout[-6000:], "erreurs": r.stderr[-1500:]}


# ── Sauvegarde ─────────────────────────────────────────────────────────


def _dossier_sauvegardes() -> Path:
    from backend.core import etat

    dossier = etat.chemin("agent", "sauvegardes", "x").parent
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def _fichier_etat() -> Path:
    from backend.core import etat

    return etat.chemin("agent", "sauvegarde.json")


def derniere_sauvegarde() -> Optional[dict]:
    try:
        return json.loads(_fichier_etat().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def sauvegarde_due(maintenant: Optional[float] = None) -> bool:
    fiche = derniere_sauvegarde() or {}
    if not fiche.get("ok"):
        return True
    return (time.time() if maintenant is None else maintenant) - float(fiche.get("a") or 0) >= SAUVEGARDE_TOUS_LES_S


def sauvegarder(*, rapide: bool = False, etiquette: str = "") -> dict:
    """`hermes backup`. Vérifié sur le disque : un zip présent et non vide, pas un `exit 0` sur parole."""
    dossier = _dossier_sauvegardes()
    nom = f"hermes-backup-{time.strftime('%Y%m%d-%H%M%S')}{'-rapide' if rapide else ''}.zip"
    cible = dossier / nom
    # `-q` désigne --quick dans l'agent : seules les options documentées de `hermes backup --help`.
    args = ["backup", "-o", str(cible)] + (["--quick"] + (["-l", etiquette] if etiquette else [])
                                           if rapide else ["-k", str(SAUVEGARDES_GARDEES)])
    resultat = lancer(*args, delai=1800.0)
    # `--quick` peut écrire ailleurs que dans `-o` selon la version : on retient le zip qui existe vraiment.
    trouve = cible if cible.is_file() else None
    if trouve is None:
        candidats = sorted(dossier.glob("hermes-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        trouve = candidats[0] if candidats and candidats[0].stat().st_mtime >= time.time() - 7200 else None
    ok = bool(resultat["ok"] and trouve is not None and trouve.stat().st_size > 0)
    fiche = {"ok": ok, "a": time.time(), "rapide": rapide, "fichier": str(trouve) if trouve else None,
             "octets": trouve.stat().st_size if trouve else 0, "code": resultat.get("code"),
             "erreurs": resultat.get("erreurs", "")[-300:]}
    if not rapide:
        ecrire_texte(_fichier_etat(), json.dumps(fiche, ensure_ascii=False, indent=2))
    if not ok:
        logger.warning("sauvegarde de l'agent non aboutie : %s", fiche)
    return fiche


# ── Audit de sécurité ──────────────────────────────────────────────────


def audit_securite() -> dict:
    """`hermes security audit` : OSV.dev. À la demande seulement (sortie réseau)."""
    resultat = lancer("security", "audit", delai=300.0)
    resultat["source"] = "OSV.dev (osv.dev, interrogé par la commande de l'agent)"
    return resultat


# ── Arrêt d'urgence ────────────────────────────────────────────────────


def arret_urgence(engager: bool, raison: str = "") -> dict:
    args = ["pause", "--reason", raison[:200] or "arrêt d'urgence demandé depuis Hermes OS"] if engager else ["resume"]
    resultat = lancer(*args, delai=60.0)
    resultat["engage"] = engager if resultat["ok"] else None
    return resultat


def etat_arret_urgence() -> dict:
    """Lu sur le disque, comme l'agent : le jalon d'arrêt est un fichier de `HERMES_HOME`."""
    from backend.services.routines_agent import _hermes_home

    jalon = _hermes_home() / "ESTOP"  # `agent/estop.py` : SENTINEL_NAME
    if jalon.exists():
        try:
            contenu = jalon.read_text(encoding="utf-8", errors="replace")[:300]
        except OSError:
            contenu = ""
        return {"engage": True, "jalon": str(jalon), "detail": contenu}
    return {"engage": False, "jalon": None, "detail": ""}


# ── Suggestions d'approbation, recette de projet ───────────────────────


#: `hermes approvals suggest` relit tout l'historique des sessions : 25 s de CPU sur 90 jours comme sur 30 (mesuré le
#: 2026-10-28, les passages du briefing pèsent des dizaines de milliers de jetons), 4 s sur 7 jours. Au-delà de 30 s,
#: `test_no_route_returns_5xx` voyait la route tomber sous charge. Fenêtre de 7 jours, et le résultat se garde 10 min :
#: l'écran le relit à chaque ouverture, la proposition ne change pas à ce rythme.
FENETRE_SUGGESTIONS_JOURS = 7
DUREE_CACHE_SUGGESTIONS_S = 600.0
_cache_suggestions: dict[str, Any] = {"le": 0.0, "valeur": None}


def suggestions_approbations() -> dict:
    import time

    if _cache_suggestions["valeur"] is not None and time.monotonic() - _cache_suggestions["le"] < DUREE_CACHE_SUGGESTIONS_S:
        return _cache_suggestions["valeur"]
    resultat = lancer("approvals", "suggest", "--days", str(FENETRE_SUGGESTIONS_JOURS), delai=120.0)
    if resultat.get("ok"):
        _cache_suggestions.update(le=time.monotonic(), valeur=resultat)
    return resultat


def recette_projet(chemin: str) -> dict:
    """`hermes verify --detect-only --json` : rien n'est exécuté."""
    dossier = Path(chemin).expanduser().resolve()
    if not dossier.is_dir():
        return {"ok": False, "raison": f"pas un dossier : {dossier}"}
    resultat = lancer("verify", "--detect-only", "--json", str(dossier), delai=120.0)
    try:
        resultat["recette"] = json.loads(resultat["sortie"]) if resultat["ok"] else None
    except ValueError:
        resultat["recette"] = None
    return resultat


__all__ = ["audit_securite", "arret_urgence", "derniere_sauvegarde", "etat_arret_urgence", "lancer",
           "recette_projet", "sauvegarde_due", "sauvegarder", "suggestions_approbations"]
