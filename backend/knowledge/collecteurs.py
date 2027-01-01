"""Lire les sources de vérité, sans jamais y écrire.

Chaque base est ouverte en `mode=ro` : un collecteur qui écrirait dans
`hermes.db` pendant une campagne de qualification serait exactement le
genre d'effet de bord qui a coûté l'incident du 2026-10-15. La
qualification est lue en SQL, jamais par son moteur ni ses routes.

**Un événement n'est pas une connaissance** (amendement de l'opérateur,
2026-10-16). Les 2158 événements de tour et les 345 entrées du journal
d'exécution ne deviennent pas autant de notes :

- une conversation est **une** note, sa *transcription*, lue dans
  `conversation_message` (le texte final des tours), jamais dans les
  événements de flux, qui portent aussi le raisonnement interne ;
- une mission est **une** note, sa *synthèse* : tâches, verdict de
  vérification, décompte du journal et ses seules erreurs. Le journal
  reste archivé en base et est cité par identifiant ;
- les décisions Aegis et de routage sont regroupées **par jour**.

Les familles sans producteur (apprentissages, incidents, commits) ne
sont pas inventées : `FAMILLES_NON_CAPTUREES` les nomme.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

logger = logging.getLogger(__name__)

FAMILLES_NON_CAPTUREES = {
    "apprentissages": "aucun producteur durable : la boucle d'apprentissage garde ses "
                      "leçons en mémoire vive, `learning/propositions.json` est vide",
    "incidents": "aucun registre d'incidents dans le backend",
    "commits": "aucun producteur : CHANGELOG et historique git sont tenus à la main",
}


@dataclass
class Fiche:
    hos_id: str
    famille: str
    nature: str            # transcription | synthese | reference
    source_id: str
    titre: str
    maj: str               # ISO UTC, ordre du curseur
    jour: str              # AAAA-MM-JJ de l'activité
    projet: str = ""
    donnees: dict = field(default_factory=dict)

    @property
    def cle_curseur(self) -> str:
        return f"{self.maj}|{self.hos_id}"


def iso(valeur) -> str:
    """Horodatage hétérogène (ISO avec ou sans fuseau, `DATETIME`
    SQLAlchemy, époque flottante) → ISO UTC à la seconde. Vide si
    illisible : un horodatage inventé déplacerait la note dans le temps."""
    if valeur in (None, ""):
        return ""
    try:
        if isinstance(valeur, (int, float)):
            d = datetime.fromtimestamp(float(valeur), tz=timezone.utc)
        else:
            d = datetime.fromisoformat(str(valeur).replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return ""


def jour_local(valeur) -> str:
    """Le jour de l'opérateur : coupée dans la date UTC, une conversation de minuit et demi se rangeait la veille (2026-12-28)."""
    quand = iso(valeur)
    return datetime.fromisoformat(quand.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d") if quand else ""


def _json(texte, defaut):
    try:
        v = json.loads(texte) if texte else defaut
        return v if isinstance(v, type(defaut)) else defaut
    except (ValueError, TypeError):
        return defaut


@dataclass
class Sources:
    hermes_db: Path
    hermes_os_db: Path

    @classmethod
    def par_defaut(cls) -> "Sources":
        from backend.config.config_models import DatabaseConfig
        from backend.core.config import get_settings

        os_db = DatabaseConfig().connection_string.replace("sqlite:///", "")
        return cls(Path(get_settings().sqlite_path), Path(os_db))

    @contextmanager
    def lire(self, base: Path) -> Iterator[sqlite3.Connection | None]:
        if not base.is_file():
            yield None
            return
        conn = sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()


def _table(conn: sqlite3.Connection | None, nom: str) -> bool:
    return conn is not None and conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nom,)).fetchone() is not None


# ---------------------------------------------------------------------------
def projets(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_db) as c:
        if not _table(c, "projects"):
            return []
        rows = c.execute("SELECT * FROM projects").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        out.append(Fiche(
            hos_id=f"projet:{d['id']}", famille="projets", nature="reference",
            source_id=d["id"], titre=d.get("name") or d["id"],
            maj=iso(d.get("updated_at")) or iso(d.get("created_at")),
            jour=jour_local(d.get("created_at")), projet=d["id"],
            donnees={k: d.get(k) for k in ("name", "description", "kind", "status",
                                           "repository", "branch", "instructions")}
            | {"tags": _json(d.get("tags"), []), "cree_le": iso(d.get("created_at"))}))
    return out


def conversations(src: Sources) -> list[Fiche]:
    """Une session **sans message** n'est pas exportée : 203 des 207
    sessions de cette machine sont vides (mesuré le 2026-10-16), et autant
    de notes vides noieraient le vault."""
    with src.lire(src.hermes_db) as c:
        if not _table(c, "conversation_message") or not _table(c, "conversation_session"):
            return []
        msgs = c.execute(
            "SELECT session_id, seq, role, content, timestamp, metadata_json "
            "FROM conversation_message ORDER BY session_id, seq").fetchall()
        par_session: dict[str, list] = defaultdict(list)
        for m in msgs:
            par_session[m["session_id"]].append(m)
        if not par_session:
            return []
        marques = ",".join("?" * len(par_session))
        sessions = {r["session_id"]: dict(r) for r in c.execute(
            f"SELECT * FROM conversation_session WHERE session_id IN ({marques})",
            tuple(par_session)).fetchall()}
    out = []
    for sid, liste in par_session.items():
        s = sessions.get(sid, {})
        messages = []
        for m in liste:
            meta = _json(m["metadata_json"], {})
            messages.append({"role": m["role"], "contenu": m["content"] or "",
                             "horodatage": iso(m["timestamp"]), "modele": meta.get("model", "")})
        derniere = max((x["horodatage"] for x in messages), default="")
        maj = max(derniere, iso(s.get("updated_at")))
        titre = (s.get("title_custom") or s.get("title") or "").strip() or f"Conversation {sid}"
        cree = iso(s.get("created_at")) or (messages[0]["horodatage"] if messages else "")
        out.append(Fiche(
            hos_id=f"conv:{sid}", famille="conversations", nature="transcription",
            source_id=sid, titre=titre, maj=maj, jour=jour_local(cree),
            projet=s.get("project_id") or "",
            donnees={"messages": messages, "cree_le": cree,
                     "modeles": sorted({x["modele"] for x in messages if x["modele"]})}))
    return out


def missions(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_os_db) as c:
        if not _table(c, "missions"):
            return []
        rows = c.execute("SELECT * FROM missions").fetchall()
        runs: dict[str, list] = defaultdict(list)
        if _table(c, "runs"):
            for r in c.execute(
                    "SELECT identifiant, mission, tentative, agent, modele, runtime, statut, "
                    "cause, raison, cree_le, fini_le FROM runs WHERE mission<>'' "
                    "ORDER BY cree_le").fetchall():
                runs[r["mission"]].append(dict(r))
        journal: dict[str, dict] = {}
        if _table(c, "execution_journal"):
            for r in c.execute(
                    "SELECT mission_id, type, niveau, titre, horodatage, execution, seq "
                    "FROM execution_journal WHERE mission_id<>''").fetchall():
                j = journal.setdefault(r["mission_id"], {"types": Counter(), "erreurs": [],
                                                         "dernier": ""})
                j["types"][r["type"]] += 1
                j["dernier"] = max(j["dernier"], iso(r["horodatage"]))
                if r["niveau"] in ("error", "erreur"):
                    j["erreurs"].append({"titre": r["titre"], "horodatage": iso(r["horodatage"]),
                                         "ref": f"{r['execution']}#{r['seq']}"})
    out = []
    for r in rows:
        doc = _json(r["document"], {})
        mid = r["mission_id"]
        j = journal.get(mid, {"types": Counter(), "erreurs": [], "dernier": ""})
        rs = runs.get(mid, [])
        maj = max([iso(r["maj_le"]), iso(r["cree_le"]), iso(doc.get("completed_at")), j["dernier"],
                   *(iso(x.get("fini_le")) for x in rs)])
        contexte = doc.get("context") or {}
        titre = (r["titre"] or doc.get("title") or mid).replace("Interpreted goal:", "").strip()
        out.append(Fiche(
            hos_id=f"mission:{mid}", famille="missions", nature="synthese",
            source_id=mid, titre=titre.splitlines()[0][:120] if titre else mid, maj=maj,
            jour=jour_local(r["cree_le"]), projet=r["projet"] or contexte.get("project_id") or "",
            donnees={
                "statut": r["statut"] or doc.get("status", ""), "type": r["type"],
                "objectif": doc.get("objective") or "", "cree_le": iso(r["cree_le"]),
                "demarre_le": iso(doc.get("started_at")), "fini_le": iso(doc.get("completed_at")),
                "taches": [{"titre": n.get("title", ""), "statut": n.get("status", ""),
                            "modele": n.get("model_used") or "",
                            "resume": n.get("result_summary") or ""}
                           for n in doc.get("nodes") or []],
                "verification": (doc.get("metadata") or {}).get("verification"),
                "runs": rs, "journal_types": dict(j["types"]), "journal_erreurs": j["erreurs"],
            }))
    return out


def objectifs(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_os_db) as c:
        if not _table(c, "objectifs"):
            return []
        rows = c.execute("SELECT * FROM objectifs").fetchall()
    out = []
    for r in rows:
        doc = _json(r["document"], {})
        goal = doc.get("goal") or {}
        demande = goal.get("user_request") or ""
        out.append(Fiche(
            hos_id=f"objectif:{r['goal_id']}", famille="objectifs", nature="synthese",
            source_id=r["goal_id"], titre=(demande.strip().splitlines() or [r["goal_id"]])[0][:120],
            maj=iso(r["maj_le"]) or iso(r["cree_le"]), jour=jour_local(r["cree_le"]),
            donnees={"statut": r["statut"], "mission": r["mission_id"], "demande": demande,
                     "cree_le": iso(r["cree_le"])}))
    return out


_QUALIF_TERMINAUX = ("terminee", "incomplete", "annulee", "interrompue", "echouee")


def benchmarks(src: Sources) -> list[Fiche]:
    """Les campagnes **terminées** seulement : une campagne en cours change
    à chaque item, et la noter serait la réécrire sans cesse."""
    with src.lire(src.hermes_db) as c:
        if not _table(c, "qualif_campagne"):
            return []
        marques = ",".join("?" * len(_QUALIF_TERMINAUX))
        camps = c.execute(f"SELECT * FROM qualif_campagne WHERE statut IN ({marques})",
                          _QUALIF_TERMINAUX).fetchall()
        execs: dict[str, list] = defaultdict(list)
        if _table(c, "qualif_execution"):
            for e in c.execute(
                    "SELECT campagne_id, benchmark, mode, statut, officiel, agregat_json, raison, "
                    "debut, fin FROM qualif_execution ORDER BY debut").fetchall():
                execs[e["campagne_id"]].append(e)
    out = []
    for r in camps:
        ex = []
        for e in execs.get(r["id"], []):
            ag = _json(e["agregat_json"], {})
            ex.append({"benchmark": e["benchmark"], "mode": e["mode"], "statut": e["statut"],
                       "officiel": bool(e["officiel"]), "score": ag.get("score"),
                       "items": ag.get("items_total"), "raison": e["raison"]})
        out.append(Fiche(
            hos_id=f"qualif:{r['id']}", famille="benchmarks", nature="synthese",
            source_id=r["id"], titre=f"Qualification {r['modele']} ({r['niveau']})",
            maj=iso(r["fini_le"]) or iso(r["cree_le"]), jour=jour_local(r["cree_le"]),
            donnees={"modele": r["modele"], "niveau": r["niveau"], "statut": r["statut"],
                     "roles": _json(r["roles_json"], []), "erreur": r["erreur"],
                     "cree_le": iso(r["cree_le"]), "fini_le": iso(r["fini_le"]),
                     "executions": ex}))
    return out


def decisions_aegis(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_db) as c:
        if not _table(c, "pending_approvals"):
            return []
        rows = c.execute(
            "SELECT id, action_type, description, target_path, requesting_agent, reason, status, "
            "project_id, created_at, decided_at, portee FROM pending_approvals "
            "WHERE status<>'pending'").fetchall()
    par_jour: dict[str, list] = defaultdict(list)
    for r in rows:
        quand = iso(r["decided_at"]) or iso(r["created_at"])
        par_jour[quand[:10]].append(dict(r) | {"quand": quand})
    return [Fiche(
        hos_id=f"aegis:{jour}", famille="decisions", nature="synthese", source_id=jour,
        titre=f"Décisions Aegis du {jour}", maj=max(x["quand"] for x in lst), jour=jour,
        donnees={"decisions": sorted(lst, key=lambda x: (x["quand"], x["id"]))})
        for jour, lst in par_jour.items() if jour]


def decisions_routage(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_db) as c:
        if not _table(c, "intel_decision"):
            return []
        rows = c.execute(
            "SELECT decision_id, created_at, kind, mission_id, task_type, selected_model, "
            "success, outcome_at FROM intel_decision").fetchall()
    par_jour: dict[str, list] = defaultdict(list)
    for r in rows:
        quand = iso(r["created_at"])
        par_jour[quand[:10]].append({
            "id": r["decision_id"], "quand": quand, "genre": r["kind"],
            "mission": r["mission_id"], "type_tache": r["task_type"],
            "modele": r["selected_model"],
            "issue": None if r["success"] is None else bool(r["success"]),
            "jugee_le": iso(r["outcome_at"])})
    return [Fiche(
        hos_id=f"routage:{jour}", famille="decisions", nature="synthese", source_id=jour,
        titre=f"Décisions de routage du {jour}",
        maj=max(max(x["quand"], x["jugee_le"]) for x in lst), jour=jour,
        donnees={"decisions": sorted(lst, key=lambda x: (x["quand"], x["id"]))})
        for jour, lst in par_jour.items() if jour]


def evolution(src: Sources) -> list[Fiche]:
    with src.lire(src.hermes_db) as c:
        if not _table(c, "intel_evolution"):
            return []
        rows = c.execute("SELECT * FROM intel_evolution").fetchall()
    out = []
    for r in rows:
        d = _json(r["data_json"], {})
        out.append(Fiche(
            hos_id=f"evolution:{r['proposal_id']}", famille="evolution", nature="synthese",
            source_id=r["proposal_id"], titre=d.get("title") or r["proposal_id"],
            maj=iso(d.get("updated_at")) or iso(r["created_at"]), jour=jour_local(r["created_at"]),
            donnees={"statut": r["status"], "description": d.get("description") or "",
                     "cible": d.get("target") or "", "provenance": d.get("provenance") or "",
                     "genre": d.get("kind") or "", "cree_le": iso(r["created_at"])}))
    return out


COLLECTEURS: dict[str, Callable[[Sources], list[Fiche]]] = {
    "projets": projets,
    "conversations": conversations,
    "missions": missions,
    "objectifs": objectifs,
    "benchmarks": benchmarks,
    "decisions_aegis": decisions_aegis,
    "decisions_routage": decisions_routage,
    "evolution": evolution,
}
