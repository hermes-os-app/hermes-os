"""Une fiche → une note Markdown déterministe.

Déterministe parce que l'idempotence en dépend : la même source doit
donner exactement les mêmes octets, sinon chaque passe réécrirait tout et
une note modifiée à la main ne se distinguerait plus d'un nouveau rendu.
Aucune date « de génération » n'entre donc dans la note.

Ce qui n'y entre jamais :
- un secret : tout texte passe par `audit_log.redact`, le même masque
  que le journal d'audit et les sorties d'outils affichées ;
- le raisonnement interne : la transcription vient de
  `conversation_message`, et un bloc `<think>` qui s'y serait glissé est
  retiré.
"""
from __future__ import annotations

import hashlib
import re
from typing import Callable

import yaml

from backend.core.audit_log import redact
from backend.knowledge.collecteurs import Fiche

VERSION_RENDU = 1

DOSSIERS = {
    "accueil": "00 - Accueil",
    "projets": "10 - Projets",
    "conversations": "20 - Conversations",
    "missions": "30 - Missions",
    "objectifs": "30 - Missions/Objectifs",
    "benchmarks": "40 - Benchmarks",
    "decisions": "50 - Décisions",
    "evolution": "60 - Évolution",
    "apprentissages": "70 - Apprentissages",
    "journal": "80 - Journal",
    "systeme": "99 - Système",
}

MAX_MESSAGE = 12_000
MAX_TEXTE = 6_000

_PENSEE = re.compile(r"<think>.*?(</think>|\Z)", re.DOTALL | re.IGNORECASE)
_INTERDITS = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]')

Lien = Callable[[str, str], str]


def nettoyer(texte: str, limite: int = MAX_TEXTE) -> str:
    texte = redact(_PENSEE.sub("", texte or "")).strip()
    if len(texte) > limite:
        texte = texte[:limite].rstrip() + f"\n\n*[… tronqué : {len(texte) - limite} caractères de plus dans la source]*"
    return texte


def nom_de_fichier(titre: str, source_id: str) -> str:
    """Titre assaini + identifiant court : deux sources de même titre ne
    se marchent jamais dessus, et le nom reste lisible dans Obsidian."""
    propre = re.sub(r"\s+", " ", _INTERDITS.sub(" ", titre)).strip(" .") or "Sans titre"
    # Empreinte de l'identifiant, pas sa fin : sept propositions
    # d'évolution finissaient toutes par `_agent_speed`.
    court = hashlib.sha256(source_id.encode()).hexdigest()[:8]
    return f"{propre[:80].rstrip(' .')} ({court}).md"


def dossier_pour(fiche: Fiche) -> str:
    base = DOSSIERS[fiche.famille]
    if fiche.famille == "conversations" and len(fiche.jour) >= 7:
        return f"{base}/{fiche.jour[:4]}/{fiche.jour[5:7]}"
    if fiche.famille == "decisions":
        return f"{base}/{'Aegis' if fiche.hos_id.startswith('aegis:') else 'Routage'}"
    return base


def _frontmatter(fiche: Fiche, tags: list[str], extra: dict | None = None) -> str:
    meta = {
        "hos_id": fiche.hos_id,
        "hos_type": fiche.famille,
        "hos_nature": fiche.nature,
        "hos_version": VERSION_RENDU,
        "hos_source": fiche.source_id,
        "projet": fiche.projet or None,
        "jour": fiche.jour or None,
        "maj": fiche.maj or None,
        "tags": sorted({"hermes-os", f"hermes-os/{fiche.famille}", *tags}),
    }
    meta.update(extra or {})
    meta = {k: v for k, v in meta.items() if v is not None}
    return "---\n" + yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).strip() + "\n---\n"


def _entete(fiche: Fiche, lien: Lien) -> list[str]:
    lignes = [f"# {nettoyer(fiche.titre, 200).lstrip('# ').strip() or fiche.hos_id}", ""]
    meta = []
    if fiche.projet and fiche.famille != "projets":
        meta.append(f"Projet : {lien('projet:' + fiche.projet, fiche.projet)}")
    if fiche.jour:
        meta.append(f"Jour : {lien('jour:' + fiche.jour, fiche.jour)}")
    if meta:
        lignes += [" · ".join(meta), ""]
    return lignes


def _cellule(v) -> str:
    return str("" if v is None else v).replace("|", "\\|").replace("\n", " ")[:160]


# ---------------------------------------------------------------------------
def _projet(f: Fiche, lien: Lien) -> list[str]:
    d = f.donnees
    out = []
    if d.get("description"):
        out += ["## Description", "", nettoyer(d["description"]), ""]
    out += ["## Fiche", "", f"- Genre : {d.get('kind') or '—'}", f"- Statut : {d.get('status') or '—'}",
            f"- Dépôt : {d.get('repository') or '—'} ({d.get('branch') or '—'})", ""]
    if d.get("instructions"):
        out += ["## Consignes du projet", "", nettoyer(d["instructions"]), ""]
    return out


def _conversation(f: Fiche, lien: Lien) -> list[str]:
    out = ["> Transcription : le texte final de chaque tour, sans le raisonnement interne "
           "du modèle. Source : `conversation_message`.", ""]
    for m in f.donnees["messages"]:
        qui = "Opérateur" if m["role"] == "user" else f"Hermes{' · ' + m['modele'] if m['modele'] else ''}"
        out += [f"### {qui} — {m['horodatage'] or 'heure inconnue'}", "",
                nettoyer(m["contenu"], MAX_MESSAGE) or "*(vide)*", ""]
    return out


def _mission(f: Fiche, lien: Lien) -> list[str]:
    d = f.donnees
    out = ["## Synthèse", "", f"- Statut : **{d['statut'] or '—'}**",
           f"- Créée : {d['cree_le'] or '—'} · démarrée : {d['demarre_le'] or '—'} · "
           f"finie : {d['fini_le'] or '—'}", ""]
    v = d.get("verification")
    if isinstance(v, dict) and v:
        out += ["## Vérification", "", "```json", nettoyer(_compact(v), 2000), "```", ""]
    if d["taches"]:
        out += ["## Tâches", "", "| Tâche | Statut | Modèle |", "|---|---|---|"]
        out += [f"| {_cellule(t['titre'])} | {_cellule(t['statut'])} | {_cellule(t['modele'])} |"
                for t in d["taches"]]
        out.append("")
        resumes = [t for t in d["taches"] if t["resume"]]
        if resumes:
            out += ["### Résultats déclarés", "",
                    "> Ce que l'agent a déclaré : ce n'est pas une preuve "
                    "(la vérification ci-dessus l'est).", ""]
            for t in resumes:
                out += [f"**{nettoyer(t['titre'], 200)}** — {nettoyer(t['resume'], 1500)}", ""]
    if d["runs"]:
        out += ["## Exécutions", "", "| Run | Tentative | Modèle | Statut | Cause |",
                "|---|---|---|---|---|"]
        out += [f"| `{r['identifiant']}` | {r['tentative']} | {_cellule(r['modele'])} | "
                f"{_cellule(r['statut'])} | {_cellule(r.get('cause') or r.get('raison'))} |"
                for r in d["runs"]]
        out.append("")
    if d["journal_types"]:
        total = sum(d["journal_types"].values())
        out += ["## Journal d'exécution (archivé en base)", "",
                f"{total} entrées, conservées dans `execution_journal` ; seules les erreurs "
                "sont recopiées ici.", ""]
        out += [f"- `{t}` : {n}" for t, n in sorted(d["journal_types"].items())]
        out.append("")
        for e in d["journal_erreurs"]:
            out.append(f"- ⚠ {e['horodatage']} — {nettoyer(e['titre'], 300)} (`{e['ref']}`)")
        if d["journal_erreurs"]:
            out.append("")
    if d["objectif"]:
        out += ["## Objectif d'origine", "", nettoyer(d["objectif"]), ""]
    return out


def _objectif(f: Fiche, lien: Lien) -> list[str]:
    d = f.donnees
    out = [f"- Statut : **{d['statut'] or '—'}**"]
    if d["mission"]:
        out.append(f"- Mission : {lien('mission:' + d['mission'], d['mission'])}")
    return out + ["", "## Demande", "", nettoyer(d["demande"]), ""]


def _benchmark(f: Fiche, lien: Lien) -> list[str]:
    d = f.donnees
    out = [f"- Modèle : `{d['modele']}` · niveau {d['niveau']} · statut **{d['statut']}**",
           f"- Rôles : {', '.join(d['roles']) or '—'}",
           f"- Du {d['cree_le'] or '—'} au {d['fini_le'] or '—'}", ""]
    if d["erreur"]:
        out += [f"Erreur : {nettoyer(d['erreur'], 500)}", ""]
    if d["executions"]:
        out += ["| Benchmark | Mode | Statut | Score | Items | Officiel |", "|---|---|---|---|---|---|"]
        out += [f"| {_cellule(e['benchmark'])} | {_cellule(e['mode'])} | {_cellule(e['statut'])} | "
                f"{'—' if e['score'] is None else round(float(e['score']), 3)} | "
                f"{e['items'] if e['items'] is not None else '—'} | {'oui' if e['officiel'] else 'non'} |"
                for e in d["executions"]]
        out.append("")
    return out


def _aegis(f: Fiche, lien: Lien) -> list[str]:
    out = ["| Heure | Action | Cible | Agent | Décision | Portée |", "|---|---|---|---|---|---|"]
    out += [f"| {x['quand'][11:19]} | {_cellule(x['action_type'])} | {_cellule(redact(x['target_path'] or ''))} | "
            f"{_cellule(x['requesting_agent'])} | **{_cellule(x['status'])}** | {_cellule(x['portee'])} |"
            for x in f.donnees["decisions"]]
    return out + [""]


def _routage(f: Fiche, lien: Lien) -> list[str]:
    out = ["| Heure | Genre | Type de tâche | Modèle | Issue | Mission |", "|---|---|---|---|---|---|"]
    for x in f.donnees["decisions"]:
        issue = "—" if x["issue"] is None else ("réussie" if x["issue"] else "échouée")
        # Le `|` d'un alias de wikilink couperait la cellule du tableau.
        mission = (lien("mission:" + x["mission"], x["mission"][:12]).replace("|", "\\|")
                   if x["mission"] else "—")
        out.append(f"| {x['quand'][11:19]} | {_cellule(x['genre'])} | {_cellule(x['type_tache'])} | "
                   f"{_cellule(x['modele'])} | {issue} | {mission} |")
    return out + [""]


def _evolution(f: Fiche, lien: Lien) -> list[str]:
    d = f.donnees
    return [f"- Statut : **{d['statut']}** · genre {d['genre'] or '—'} · cible `{d['cible'] or '—'}`",
            f"- Provenance : {d['provenance'] or '—'}", "", nettoyer(d["description"]), ""]


_CORPS = {
    "projets": _projet, "conversations": _conversation, "missions": _mission,
    "objectifs": _objectif, "benchmarks": _benchmark, "evolution": _evolution,
}


def _compact(v) -> str:
    import json

    return json.dumps(v, ensure_ascii=False, indent=1, sort_keys=True, default=str)


def rendre(fiche: Fiche, lien: Lien) -> str:
    if fiche.famille == "decisions":
        corps = _aegis if fiche.hos_id.startswith("aegis:") else _routage
    else:
        corps = _CORPS[fiche.famille]
    tags = [f"hermes-os/statut/{fiche.donnees['statut']}"] if fiche.donnees.get("statut") else []
    lignes = _entete(fiche, lien) + corps(fiche, lien)
    return _frontmatter(fiche, tags) + "\n" + "\n".join(lignes).rstrip() + "\n"


# -- agrégats ----------------------------------------------------------------
def rendre_jour(jour: str, notes: list[dict], lien: Lien) -> str:
    fiche = Fiche(hos_id=f"jour:{jour}", famille="journal", nature="synthese", source_id=jour,
                  titre=f"Journal du {jour}", maj=jour, jour=jour)
    lignes = [f"# Journal du {jour}", "",
              "> Synthèse : ce que Hermes OS a fait ce jour-là, par lien vers les notes. "
              "Les événements bruts restent dans les bases.", ""]
    par_famille: dict[str, list] = {}
    for n in notes:
        par_famille.setdefault(n["famille"], []).append(n)
    for famille in sorted(par_famille):
        lignes += [f"## {DOSSIERS.get(famille, famille).split(' - ', 1)[-1]}", ""]
        lignes += [f"- {lien(n['hos_id'], n['titre'])}" for n in sorted(par_famille[famille], key=lambda n: n["hos_id"])]
        lignes.append("")
    return _frontmatter(fiche, []) + "\n" + "\n".join(lignes).rstrip() + "\n"


def rendre_accueil(compteurs: dict, non_capturees: dict) -> str:
    fiche = Fiche(hos_id="accueil", famille="accueil", nature="reference", source_id="accueil",
                  titre="Hermes OS — mémoire durable", maj="", jour="")
    lignes = ["# Hermes OS — mémoire durable", "",
              "Ce vault est **écrit par Hermes OS**. Il projette son activité réelle "
              "(conversations, missions, benchmarks, décisions) en notes lisibles. "
              "Les sources de vérité restent les bases de Hermes OS : ce vault se reconstruit.", "",
              "Modifier une note est permis : Hermes OS ne l'écrasera plus et déposera son "
              "nouveau rendu à côté (`.hos-nouveau.md`), en signalant le conflit dans Knowledge.", "",
              "## Contenu", ""]
    for famille, n in sorted(compteurs.items()):
        lignes.append(f"- {DOSSIERS.get(famille, famille)} : {n} note(s)")
    lignes += ["", "## Non capturé (aucun producteur dans Hermes OS)", ""]
    lignes += [f"- **{k}** — {v}" for k, v in sorted(non_capturees.items())]
    return _frontmatter(fiche, []) + "\n" + "\n".join(lignes).rstrip() + "\n"


GABARITS = {
    "Gabarit - Note libre.md": "---\ntags: []\nprojet:\n---\n\n# Titre\n\n",
    "README.md": ("# 99 - Système\n\nGabarits et notes de service. Les notes portant `hos_id` "
                  "dans leur frontmatter sont gérées par Hermes OS ; les autres sont à toi.\n"),
}


def titre_court(titre: str) -> str:
    return (titre or "").lstrip("# ").strip().splitlines()[0][:80] if (titre or "").strip() else ""
