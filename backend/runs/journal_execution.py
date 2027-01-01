"""Le fil d'une exécution, tel qu'il s'est déroulé — et tel qu'on le relit.

## Ce qui manquait

Hermes publiait déjà ce qu'il faisait : une tâche démarre, un outil est
appelé, Aegis demande un accord, le disque contredit un succès. Mais :

* le bus système (`SystemEventBus`) ne garde qu'une fenêtre **en
  mémoire** — un redémarrage efface tout ;
* le bus durable (`EventBusImpl`) ne connaît qu'une liste fermée de
  sujets, efface au bout de sept jours, et ne se relit que par plage de
  temps : retrouver « tout ce qui concerne la mission X » y demande de
  relire toute la semaine ;
* presque aucun événement ne disait de quelle mission il parlait
  (`backend/runs/contexte_execution.py`).

Une exécution quittée puis rouverte, ou relue après un redémarrage,
n'avait donc plus d'histoire : seulement un statut et un rapport final.

## Ce que ce module est

Une **projection** : il observe les événements qui passent par le hub
(`EventHub.observer`), ne retient que ceux qu'il peut rattacher à une
exécution sur preuve, leur donne un numéro d'ordre **par exécution**, et
les écrit dans la base de Hermes, à côté des runs et des missions.

Ce n'est pas un second bus. Rien ne publie ici ; aucun abonné ne lit ici
à la place du hub. La source reste l'événement publié ; ceci en est la
mémoire indexée par exécution — ce que le registre des runs est aux
tentatives (HOS-221), et pour la même raison : la trace ne doit pas
disparaître avec le processus qui l'a produite.

## Ce qu'il n'écrit jamais

* Rien qui vienne d'un plan. Une tâche prévue n'apparaît ici qu'au
  moment où elle démarre réellement.
* Aucune pensée brute du modèle. Le résumé opérationnel d'une étape vient
  de l'événement qui la décrit, pas du flux de raisonnement.
* Aucun événement sans rattachement prouvé.

## Le numéro d'ordre

`seq` est continu par exécution, à partir de 1. C'est ce qui permet à une
vue de **savoir** qu'elle a manqué quelque chose : un trou dans la suite
se voit, un trou dans des horodatages non.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from backend.runs.contexte_execution import ContexteExecution, courant, objectif_de

logger = logging.getLogger("hermes_os.runs.journal_execution")

#: Le sujet sous lequel chaque entrée écrite est republiée, pour la vue en
#: direct. Une seule forme pour le direct et pour la relecture : la vue
#: n'a pas deux formats à comprendre, et ne peut pas montrer en direct
#: autre chose que ce qu'elle relira.
TOPIC_ENTREE = "execution.journal"

JOURNAL_EVENTS: dict[str, str] = {
    "entree": TOPIC_ENTREE,
    # Publiés par la session ACP (`hermes_agent_acp._publier_appel_outil`)
    # et par la suite d'une décision (`suite_des_accords`). Déclarés ici
    # parce que c'est ici qu'ils prennent leur sens.
    "outil_debut": "agent.tool.started",
    "outil_fin": "agent.tool.completed",
    "decision_aegis": "aegis.decision",
    # Publiés par `sessions_de_mission` (2026-10-07) : la compression native
    # demandée avant une tâche, et ce que le modèle produit pendant le tour.
    # Le début précède la fin de toute la durée de `/compress` : c'est lui
    # qui permet à l'opérateur de jouer la compaction pendant qu'elle a lieu.
    "contexte_compression_demarree": "agent.contexte.compression_demarree",
    "contexte_compresse": "agent.contexte.compresse",
    "contexte_compression_mesuree": "agent.contexte.compression_mesuree",
    "contexte_session_repartie": "agent.contexte.session_repartie",
    "progression": "agent.progression",
    # Publiés par `journal_permissions` : une écriture de l'agent soumise à
    # l'opérateur, puis accordée ou refusée — jamais plus un refus muet.
    "permission_demandee": "agent.permission.demandee",
    "permission_refusee": "agent.permission.refusee",
}

#: Plafond d'une valeur de texte dans les données d'une entrée. Une sortie
#: d'outil de 8 Mo n'a rien à faire dans un journal relu à chaque ouverture
#: de la vue ; son début dit ce qu'elle était.
TEXTE_MAX = 2000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS execution_journal (
    execution TEXT NOT NULL,
    seq INTEGER NOT NULL,
    mission_id TEXT NOT NULL DEFAULT '',
    goal_id TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL DEFAULT '',
    task_id TEXT NOT NULL DEFAULT '',
    node_id TEXT NOT NULL DEFAULT '',
    attempt INTEGER NOT NULL DEFAULT 0,
    mission_attempt INTEGER NOT NULL DEFAULT 0,
    genre TEXT NOT NULL,
    niveau TEXT NOT NULL DEFAULT 'info',
    type TEXT NOT NULL,
    titre TEXT NOT NULL DEFAULT '',
    attribution TEXT NOT NULL DEFAULT 'preuve',
    horodatage TEXT NOT NULL,
    donnees TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (execution, seq)
);
CREATE INDEX IF NOT EXISTS execution_journal_mission ON execution_journal(mission_id);
CREATE INDEX IF NOT EXISTS execution_journal_run ON execution_journal(run_id);
"""

#: Les genres que la vue sait rendre. Fermés : un genre inventé par un
#: producteur tomberait dans un trou de l'interface sans que rien le dise.
GENRES = (
    "comprehension",   # ce que Hermes a compris de la demande
    "plan",            # le plan réellement établi
    "routage",         # quel modèle/runtime a servi, et pourquoi
    "bascule",         # modèle ou runtime servi ≠ demandé
    "outil",           # un appel d'outil réel
    "modification",    # une écriture constatée
    "test",            # vérification, tests
    "aegis",           # décision de sécurité, demande d'accord
    "attente",         # en attente (accord, place, pause)
    "reprise",         # nouvelle tentative, reprise après pause/accord
    "resultat",        # une étape ou l'exécution aboutit
    "erreur",          # échec, avec cause et remède quand ils sont connus
    "cycle",           # démarrage, pause, annulation, point de reprise
)


def _court(valeur: Any) -> Any:
    """Borner les textes, récursivement, sans rien inventer."""
    if isinstance(valeur, str):
        return valeur if len(valeur) <= TEXTE_MAX else valeur[:TEXTE_MAX] + "…"
    if isinstance(valeur, dict):
        return {str(c): _court(v) for c, v in list(valeur.items())[:60]}
    if isinstance(valeur, (list, tuple)):
        return [_court(v) for v in list(valeur)[:60]]
    if isinstance(valeur, (int, float, bool)) or valeur is None:
        return valeur
    return _court(str(valeur))


# ── Classement : un événement publié → une entrée lisible ──────────

def _t(payload: dict, *cles: str) -> str:
    for cle in cles:
        valeur = payload.get(cle)
        if valeur:
            return str(valeur)
    return ""


def classer(type_: str, payload: dict) -> Optional[tuple[str, str, str]]:
    """`(genre, niveau, titre)`, ou `None` pour un événement que la vue
    n'a pas à montrer.

    Le titre est un résumé **opérationnel** écrit depuis les champs de
    l'événement — jamais une phrase qui affirmerait plus que lui.
    """
    p = payload
    titre_tache = _t(p, "title", "titre")
    if type_ == "mission.created":
        return "plan", "info", f"Plan validé — {p.get('nodes', 0)} tâche(s), {p.get('edges', 0)} dépendance(s)"
    if type_ == "mission.started":
        return "cycle", "info", f"Mission démarrée — {p.get('nodes', 0)} tâche(s)"
    if type_ == "mission.node_completed":
        return "resultat", "info", f"Tâche terminée : {titre_tache}"
    if type_ == "mission.node_failed":
        return "erreur", "error", f"Tâche en échec : {titre_tache}"
    if type_ == "mission.node_sature":
        return "attente", "warning", f"Pas de place machine pour : {titre_tache}"
    if type_ == "mission.step_timeout":
        return "erreur", "error", "Étape sans réponse dans le délai du nœud"
    if type_ == "mission.completed":
        echecs = int(p.get("failed") or 0)
        if echecs:
            return "erreur", "error", f"Mission terminée avec {echecs} tâche(s) en échec"
        return "resultat", "info", "Toutes les tâches ont abouti"
    if type_ == "mission.unverified":
        return "test", "error", "Succès annoncé contredit par le disque"
    if type_ == "mission.non_mesuree":
        return "test", "warning", "Vérification impossible — résultat non mesuré"
    if type_ == "mission.retry_suggested":
        return "reprise", "warning", f"Nouvelle tentative décidée — {_t(p, 'reason')}"
    if type_ == "mission.stagnation":
        return "erreur", "error", (
            f"Stagnation détectée — {_t(p, 'reason') or 'même cause, aucun progrès mesurable'} : "
            "intervention humaine recommandée")
    if type_ == "mission.noeud_a_revalider":
        return "reprise", "warning", (
            f"Tâche reprise après interruption, sans nouvelle vérification : {titre_tache}")
    if type_ == "mission.cancelled":
        return "cycle", "warning", "Mission annulée"
    if type_ == "mission.checkpoint":
        return "cycle", "info", f"Point de reprise posé ({_t(p, 'mecanisme') or 'instantané'})"
    if type_ == "mission.sans_filet":
        return "cycle", "warning", f"Aucun point de reprise — {_t(p, 'raison')}"

    if type_ == "execution.task_started":
        return "cycle", "info", f"Tâche démarrée : {titre_tache or _t(p, 'task_id')}"
    if type_ == "execution.routage":
        demande = _t(p, "modele_demande", "modele")
        servi = _t(p, "modele")
        runtime = _t(p, "runtime_servi", "runtime")
        contexte = (f" — contexte servi {p['contexte_servi']} (requis {p['contexte_requis']})"
                    if p.get("contexte_servi") and p.get("contexte_requis") else "")
        return "routage", "info", f"Servi par {servi or '?'} sur {runtime or '?'}" + (
            f" (demandé : {demande})" if demande and demande != servi else "") + contexte
    if type_ == "execution.bascule":
        return "bascule", "warning", _t(p, "resume") or "Modèle ou runtime différent de la demande"
    if type_ == "execution.retry":
        return "reprise", "warning", f"Nouvelle tentative n°{p.get('attempt', '?')} — {_t(p, 'cause', 'reason')}"
    if type_ == "execution.failed" and p.get("task_id"):
        return "erreur", "error", f"Échec : {_t(p, 'detail', 'reason') or 'raison non fournie'}"
    if type_ == "execution.waiting_approval":
        return "attente", "warning", "Validation humaine requise avant de continuer"
    if type_ == "execution.budget_depasse":
        return "erreur", "error", "Budget de la mission atteint — tâche non engagée"
    if type_ == "execution.reprise":
        return "reprise", "info", _t(p, "resume") or "Exécution reprise"
    if type_ == "execution.pause":
        return "cycle", "warning", _t(p, "resume") or "Exécution mise en pause"
    if type_ == "execution.interrompue":
        return "erreur", "error", _t(p, "resume") or "Exécution interrompue"

    if type_ == "agent.tool.started":
        return "outil", "info", f"Appel : {_t(p, 'name') or 'outil'}"
    if type_ == "agent.tool.completed":
        statut = _t(p, "status")
        return "outil", ("error" if statut == "failed" else "info"), (
            f"{'Échec' if statut == 'failed' else 'Terminé'} : {_t(p, 'name') or 'outil'}")
    if type_ == "agent.contexte.compression_demarree":
        return "cycle", "info", (f"Compression du contexte demandée à l'agent "
                                 f"(~{p.get('pression_estimee', '?')} jetons pour une "
                                 f"fenêtre de {p.get('fenetre', '?')})")
    if type_ == "agent.contexte.compresse":
        if p.get("abouti"):
            return "cycle", "info", (f"Contexte compressé avant la tâche "
                                     f"(~{p.get('pression_estimee', '?')} jetons pour une "
                                     f"fenêtre de {p.get('fenetre', '?')}) : {_t(p, 'resultat')}")
        return "cycle", "warning", f"Compression du contexte non aboutie : {_t(p, 'resultat') or 'sans réponse'}"
    if type_ == "agent.progression":
        quoi = "Réflexion" if p.get("genre") == "pensee" else "Rédaction"
        return "cycle", "info", (f"{quoi} en cours — {p.get('pensee_car', 0)} car. pensés, "
                                 f"{p.get('reponse_car', 0)} écrits : « {_t(p, 'extrait')[-140:]} »")
    if type_ == "agent.permission.demandee":
        return "aegis", "warning", (f"Approbation demandée pour écrire {_t(p, 'chemin')} : "
                                       f"{_t(p, 'detail')}")
    if type_ == "agent.permission.refusee":
        return "aegis", "error", f"Écriture refusée : {_t(p, 'chemin')} — {_t(p, 'detail')}"
    if type_ == "agent.tool_loop.detected":
        return "erreur", "warning", "Boucle d'outils repérée"

    if type_ in ("filesystem.write", "filesystem.create", "filesystem.move",
                 "filesystem.copy", "filesystem.delete"):
        verbe = {"filesystem.write": "Écrit", "filesystem.create": "Créé",
                 "filesystem.move": "Déplacé", "filesystem.copy": "Copié",
                 "filesystem.delete": "Supprimé"}[type_]
        return "modification", "info", f"{verbe} : {_t(p, 'path', 'destination')}"
    if type_ == "filesystem.read":
        return "outil", "info", f"Lu : {_t(p, 'path')}"
    if type_ == "filesystem.permission_denied":
        return "aegis", "warning", f"Refusé : {_t(p, 'operation')} {_t(p, 'path')} — {_t(p, 'reason')}"
    if type_ == "filesystem.verification_failed":
        return "erreur", "error", f"Écriture non confirmée sur le disque : {_t(p, 'path')}"

    if type_.startswith("verification."):
        if type_.endswith(".failed"):
            return "test", "error", f"Vérification en échec : {_t(p, 'name', 'command', 'check')}"
        if type_.endswith(".passed"):
            return "test", "info", f"Vérification réussie : {_t(p, 'name', 'command', 'check')}"
        return "test", "info", f"Vérification lancée : {_t(p, 'name', 'command', 'check')}"

    if type_ == "validation.request":
        return "aegis", "warning", (
            f"Accord requis : {_t(p, 'action_type')} {_t(p, 'target_path')}".strip())
    if type_ == "aegis.decision":
        accorde = bool(p.get("approved"))
        return "aegis", ("info" if accorde else "warning"), (
            f"Accord {'donné' if accorde else 'refusé'} : {_t(p, 'action_type')} {_t(p, 'target_path')}".strip())
    return None


# ── Le magasin ──────────────────────────────────────────────────────

class JournalExecution:
    """Écrit et relit le fil des exécutions. Sans état en mémoire."""

    def __init__(self, db: Any = None) -> None:
        self._base = db
        self._verrou = threading.RLock()
        #: Qui reçoit chaque entrée écrite — le hub, en production.
        self.diffuser: Optional[Callable[[str, dict], None]] = None
        #: Les exécutions en cours sur un projet. Sert au seul rattachement
        #: qui n'est pas une preuve directe — voir `_rattacher`.
        self.executions_du_projet: Optional[Callable[[str], list[str]]] = None

    @property
    def _db(self) -> Any:
        """La base, ouverte au premier besoin réel.

        L'observateur voit passer tous les événements du processus, dont
        l'immense majorité n'appartient à aucune exécution. Ouvrir la base
        à la construction créait `hermes_os.db` sous la racine d'état au
        premier événement venu — trouvé par `test_import_skills`, qui
        vérifie que rien ne s'écrit hors de la quarantaine.
        """
        with self._verrou:
            if self._base is None:
                from backend.storage.database_manager import DatabaseManager

                self._base = DatabaseManager()
            if not getattr(self, "_schema_pose", False):
                self._base.initialize()
                conn = self._base.get_connection()
                conn.executescript(_SCHEMA)
                self._ajouter_les_colonnes_manquantes(conn)
                conn.commit()
                self._schema_pose = True
            return self._base

    @staticmethod
    def _ajouter_les_colonnes_manquantes(conn) -> None:
        """`CREATE TABLE IF NOT EXISTS` ne touche pas une base existante.

        Même mécanisme que `runs.registre` (HOS-240) et
        `memory.db._add_missing_columns` : une base ouverte avant l'ajout de
        `mission_attempt` n'a pas la colonne, et l'`INSERT` nommé d'`_ecrire`
        y échouerait — plus aucune entrée ne s'écrirait. Additive et
        nullable (ici : `DEFAULT 0`, qui se lit « non connue », jamais
        « tentative zéro ») : les lignes déjà là restent lisibles telles
        quelles.
        """
        presentes = {ligne[1] for ligne in conn.execute(
            "PRAGMA table_info(execution_journal)")}
        for nom, type_sql in (("mission_attempt", "INTEGER NOT NULL DEFAULT 0"),):
            if nom not in presentes:
                conn.execute(
                    f"ALTER TABLE execution_journal ADD COLUMN {nom} {type_sql}")

    # ── Écriture ─────────────────────────────────────────────────────

    def consigner(self, type_: str, payload: dict,
                  contexte: Optional[ContexteExecution] = None) -> Optional[dict]:
        """Rattacher, classer, écrire, republier. Rend l'entrée, ou `None`.

        Ne lève jamais : c'est un observateur, et une trace qui ferait
        échouer ce qu'elle décrit serait pire que son absence.
        """
        try:
            if not isinstance(payload, dict):
                return None
            classe = classer(type_, payload)
            if classe is None:
                return None
            rattache = self._rattacher(payload, contexte if contexte is not None else courant())
            if rattache is None:
                return None
            execution, ids, attribution = rattache
            genre, niveau, titre = classe
            return self._ecrire(execution, ids, genre, niveau, type_, titre,
                                attribution, payload)
        except Exception:  # noqa: BLE001
            logger.warning("entrée de journal non écrite pour %s", type_, exc_info=True)
            return None

    def _rattacher(self, payload: dict, ctx: Optional[ContexteExecution]
                   ) -> Optional[tuple[str, dict, str]]:
        """Les trois preuves, dans l'ordre de `contexte_execution`.

        Une quatrième voie, plus faible, est tenue à part et **dite** :
        une opération de fichier venue par MCP ne traverse pas le fil de la
        tâche, mais porte son projet. Si une seule exécution tourne sur ce
        projet, elle est la seule qui ait pu la produire — l'entrée est
        alors marquée `attribution: "projet"`, pas `"preuve"`. S'il y en a
        deux, rien n'est rattaché.
        """
        ids = {
            "mission_id": str(payload.get("mission_id") or ""),
            "goal_id": str(payload.get("goal_id") or ""),
            "run_id": str(payload.get("run_id") or ""),
            "task_id": str(payload.get("task_id") or ""),
            "node_id": str(payload.get("node_id") or ""),
            "attempt": int(payload.get("attempt") or 0),
            # Distincte d'`attempt` — voir `ContexteExecution.mission_attempt`.
            "mission_attempt": int(payload.get("mission_attempt") or 0),
        }
        if ctx is not None:
            for cle, valeur in ctx.to_dict().items():
                if not ids.get(cle):
                    ids[cle] = valeur
        if ids["mission_id"] and not ids["goal_id"]:
            ids["goal_id"] = objectif_de(ids["mission_id"])
        execution = ids["goal_id"] or ids["mission_id"]
        if execution:
            return execution, ids, "preuve"

        projet = str(payload.get("project_id") or "")
        if projet and self.executions_du_projet is not None:
            try:
                candidates = list(dict.fromkeys(self.executions_du_projet(projet)))
            except Exception:  # noqa: BLE001
                candidates = []
            if len(candidates) == 1:
                mission = candidates[0]
                ids["mission_id"] = mission
                ids["goal_id"] = objectif_de(mission)
                return ids["goal_id"] or mission, ids, "projet"
        return None

    def _ecrire(self, execution: str, ids: dict, genre: str, niveau: str,
                type_: str, titre: str, attribution: str, payload: dict) -> dict:
        horodatage = datetime.now(timezone.utc).isoformat()
        donnees = _court(payload)
        with self._verrou:
            ligne = self._db.fetch_one(
                "SELECT COALESCE(MAX(seq), 0) AS dernier FROM execution_journal "
                "WHERE execution = ?", (execution,))
            seq = int((ligne or {}).get("dernier") or 0) + 1
            self._db.execute(
                "INSERT INTO execution_journal (execution, seq, mission_id, goal_id, "
                "run_id, task_id, node_id, attempt, mission_attempt, genre, niveau, "
                "type, titre, attribution, horodatage, donnees) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (execution, seq, ids["mission_id"], ids["goal_id"], ids["run_id"],
                 ids["task_id"], ids["node_id"], int(ids["attempt"] or 0),
                 int(ids["mission_attempt"] or 0), genre,
                 niveau, type_, titre[:500], attribution, horodatage,
                 json.dumps(donnees, ensure_ascii=False, default=str)))
        entree = {
            "execution": execution, "seq": seq, "horodatage": horodatage,
            "genre": genre, "niveau": niveau, "type": type_, "titre": titre[:500],
            "attribution": attribution, "donnees": donnees,
            **{cle: ids[cle] for cle in ("mission_id", "goal_id", "run_id",
                                         "task_id", "node_id", "attempt",
                                         "mission_attempt")},
        }
        if self.diffuser is not None:
            try:
                self.diffuser(TOPIC_ENTREE, entree)
            except Exception:  # noqa: BLE001
                logger.debug("entrée de journal non diffusée", exc_info=True)
        return entree

    # ── Lecture ──────────────────────────────────────────────────────

    def lire(self, execution: str, *, apres: int = 0, limite: int = 2000) -> list[dict]:
        lignes = self._db.fetch_all(
            "SELECT * FROM execution_journal WHERE execution = ? AND seq > ? "
            "ORDER BY seq LIMIT ?", (execution, int(apres), int(limite)))
        return [self._depuis(l) for l in lignes]

    def lire_type(self, type_: str, *, limite: int = 5000) -> list[dict]:
        """Les entrées d'un type, toutes exécutions confondues, plus récentes d'abord."""
        lignes = self._db.fetch_all(
            "SELECT * FROM execution_journal WHERE type = ? "
            "ORDER BY horodatage DESC LIMIT ?", (type_, int(limite)))
        return [self._depuis(l) for l in lignes]

    def supprimer(self, execution: str) -> None:
        with self._verrou:
            self._db.execute("DELETE FROM execution_journal WHERE execution = ?",
                             (execution,))

    def dernier_seq(self, execution: str) -> int:
        ligne = self._db.fetch_one(
            "SELECT COALESCE(MAX(seq), 0) AS dernier FROM execution_journal "
            "WHERE execution = ?", (execution,))
        return int((ligne or {}).get("dernier") or 0)

    @staticmethod
    def _depuis(ligne: dict) -> dict:
        d = dict(ligne)
        try:
            d["donnees"] = json.loads(d.get("donnees") or "{}")
        except (TypeError, ValueError):
            d["donnees"] = {}
        return d


# ── L'instance du processus ─────────────────────────────────────────

_instance: Optional[JournalExecution] = None
_verrou_instance = threading.Lock()


def journal() -> JournalExecution:
    global _instance
    with _verrou_instance:
        if _instance is None:
            _instance = JournalExecution()
        return _instance


def remplacer(nouveau: Optional[JournalExecution]) -> None:
    """Pour les tests : poser un journal sur une base jetable, ou l'oublier."""
    global _instance
    with _verrou_instance:
        _instance = nouveau


#: Ce qui n'a jamais rien à voir avec une exécution, et passe souvent :
#: ne pas même tenter de le classer.
_IGNORES = frozenset({TOPIC_ENTREE, "system.metrics", "chat.token", "stream.dropped"})


def observer(type_: str, payload: dict) -> None:
    """Le point d'entrée branché sur `EventHub` (voir `brancher`)."""
    if type_ in _IGNORES or type_.startswith("chat."):
        return
    journal().consigner(type_, payload)


def brancher(hub: Any = None) -> JournalExecution:
    """Installer la projection sur le hub du processus. Idempotent."""
    if hub is None:
        from backend.core.event_hub import get_event_hub

        hub = get_event_hub()
    instance = journal()
    instance.diffuser = hub.publish
    if instance.executions_du_projet is None:
        instance.executions_du_projet = _missions_actives_du_projet
    hub.ajouter_observateur(observer)
    return instance


def _missions_actives_du_projet(project_id: str) -> list[str]:
    from backend.mission import pilote

    return pilote.missions_actives_du_projet(project_id)


__all__ = [
    "GENRES", "JOURNAL_EVENTS", "JournalExecution", "TOPIC_ENTREE", "brancher",
    "classer", "journal", "observer", "remplacer",
]
