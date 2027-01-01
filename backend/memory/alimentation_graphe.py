"""Ce qui remplit le graphe de connaissances (G-47, 2026-09-27).

`KnowledgeGraph` existait, `GET /memory/graph` le projetait, le Neural
Core allait l'afficher — et il était **vide** : aucune mission, aucun agent,
aucun modèle n'y écrivait. Une vue 3D d'un graphe vide ne montre rien.

Ce module ne crée **pas** de seconde mémoire. Le graphe reste une
projection :

* **au démarrage**, il est reconstruit depuis les sources de vérité qui
  existent déjà — registre des agents, catalogue llama.cpp de
  `config/models.yaml`, runtimes, workspaces enregistrés, missions
  persistées (`MagasinMissions`) ;
* **ensuite**, il suit le `SystemEventBus` : une mission créée, une tâche
  attribuée, une approbation demandée, une tâche en échec deviennent des
  nœuds et des arêtes au moment où elles arrivent.

Rien n'est inventé : un nœud n'existe que parce qu'une source l'a nommé.
Les identifiants sont stables (`mission:<id>`, `agent:<clé>`…) — un
événement rejoué ou un redémarrage réécrit le même nœud au lieu d'en
créer un second.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

from backend.memory.knowledge_graph import KnowledgeGraph
from backend.memory.memory_models import KnowledgeNode

logger = logging.getLogger("hermes_os.memory.graphe")


#: Les messages et runs antérieurs au renommage du 2026-09-27 nomment
#: encore les anciens tags : ils se rattachent au modèle sous son nom réel.
ANCIENS_TAGS = {
    "ornith-15-9b-128k": "ornith-1.5-9b-192k", "lfm25-8b-a1b-128k": "lfm2.5-8b-a1b-128k",
    "qwen38-27b-64k": "qwen3.8-27b-iq3s-64k",
    "gpt-oss-20b-64k": "gpt-oss-20b-128k", "qwen3vl-8b-64k": "qwen3-vl-4b-64k",
    "lfm25-2.6b-32k": "lfm2.5-2.6b-125k",
}


def _date(v: Any) -> Optional[datetime]:
    """Une date de source, quelle que soit sa forme ; `None` si illisible."""
    if v is None or isinstance(v, datetime):
        return v.replace(tzinfo=timezone.utc) if isinstance(v, datetime) and v.tzinfo is None else v
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v, timezone.utc)
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def _id(type_: str, cle: str) -> str:
    return f"{type_}:{cle}"


class AlimentationGraphe:
    def __init__(self, graphe: KnowledgeGraph) -> None:
        self._g = graphe
        #: Vrai pendant le traitement d'un événement du bus : ce qui naît là
        #: naît maintenant. Faux pendant une reconstruction, où « maintenant »
        #: serait faux (un redémarrage n'est pas une activité).
        self._en_direct = False

    # ── écriture idempotente ────────────────────────────────────────────
    def noeud(self, type_: str, cle: str, label: str, *, cree_le: Any = None, maj_le: Any = None,
              **props: Any) -> str:
        """`cree_le`/`maj_le` : dates de la source quand elle en a. Le nœud
        passe toujours par `add_node`, qui seul sait dire si quelque chose a
        changé (et le date, et prévient la vue) : modifier le nœud en place,
        comme avant le 2026-11-13, ne datait rien et ne prévenait personne."""
        nid = _id(type_, cle)
        existant = self._g.get_node(nid)
        nouvelles = {k: v for k, v in props.items() if v is not None}
        if existant is not None:
            proprietes = {**existant.properties, **nouvelles}
            libelle = label if label and label != cle else existant.label
        else:
            proprietes, libelle = nouvelles, label or cle
        if existant is None and cree_le is None and self._en_direct:
            cree_le = datetime.now(timezone.utc)
        self._g.add_node(KnowledgeNode(node_id=nid, node_type=type_, label=libelle, properties=proprietes,
                                       created_at=_date(cree_le), updated_at=_date(maj_le)))
        return nid

    def arete(self, source: str, cible: str, relation: str) -> None:
        # Pas de doublon : une tâche rejouée ne double pas son lien.
        for e in self._g.get_all_edges():
            if e.source_id == source and e.target_id == cible and e.relation == relation:
                return
        self._g.add_edge(source, cible, relation)

    # ── reconstruction au démarrage ─────────────────────────────────────
    def reconstruire(
        self,
        *,
        agents: Iterable[str] = (),
        role_des_agents: Optional[dict[str, str]] = None,
        modeles: Optional[dict[str, dict]] = None,
        roles: Optional[dict[str, dict]] = None,
        runtimes: Iterable[str] = (),
        projets: Iterable[Any] = (),
        missions: Iterable[Any] = (),
        routage: Optional[dict[str, list[str]]] = None,
        skills: Iterable[dict] = (),
        conversations: Iterable[dict] = (),
        benchmarks: Iterable[dict] = (),
        capacites: Iterable[dict] = (),
        interfaces: Iterable[dict] = (),
    ) -> dict[str, int]:
        for a in agents:
            self.noeud("agent", a, a)
        for r in runtimes:
            self.noeud("runtime", r, r)
        par_modele: dict[str, list[str]] = {}
        for role, cfg in (roles or {}).items():
            tag = (cfg or {}).get("model")
            if tag:
                par_modele.setdefault(tag, []).append(role)
        for tag, cfg in (modeles or {}).items():
            # Seules les entrées qui pointent un GGUF sont des modèles servis ;
            # les autres sont des anciens tags gardés pour mémoire.
            if not isinstance(cfg, dict) or not cfg.get("gguf"):
                continue
            mid = self.noeud("model", tag, tag, gguf=cfg.get("gguf"), contexte=cfg.get("context_max") or cfg.get("context"),
                             roles=par_modele.get(tag) or None)
            for rt in runtimes:
                self.arete(mid, _id("runtime", rt), "servi_par")
        # Un agent utilise le modèle de son rôle (config/agents.yaml →
        # config/models.yaml) : c'est ce lien qui relie les agents au reste.
        for a, role in (role_des_agents or {}).items():
            tag = ((roles or {}).get(role) or {}).get("model")
            if tag and self._g.get_node(_id("model", tag)) and self._g.get_node(_id("agent", a)):
                self.noeud("agent", a, a, role=role)
                self.arete(_id("agent", a), _id("model", tag), "utilise")
        for p in projets:
            self.noeud("workspace", str(p.id), p.name, chemin=getattr(p, "root_path", None),
                       validation=getattr(p, "validation_status", None))
        for m in missions:
            self._mission(m)
        self._routage(roles or {}, routage or {})
        for sk in skills:
            sid = self.noeud("skill", sk["nom"], sk["nom"], categorie=sk.get("categorie"),
                             description=(sk.get("description") or "")[:200] or None)
            if self._g.get_node(_id("runtime", "hermes-agent")):
                self.arete(sid, _id("runtime", "hermes-agent"), "fournie_par")
        for c in conversations:
            cid = self.noeud("conversation", c["id"], c.get("titre") or c["id"], messages=c.get("messages"),
                             cree_le=c.get("cree_le"), maj_le=c.get("maj_le"))
            for tag in c.get("modeles") or []:
                tag = ANCIENS_TAGS.get(tag, tag)
                if self._g.get_node(_id("model", tag)):
                    self.arete(cid, _id("model", tag), "servie_par")
        for b in benchmarks:
            tag = ANCIENS_TAGS.get(b["model"], b["model"])
            bid = self.noeud("benchmark", f"{tag}:{b['role']}", f"Banc {b['role']} · {tag}",
                             runs=b.get("runs"), termines=b.get("termines"))
            if self._g.get_node(_id("model", tag)):
                self.arete(bid, _id("model", tag), "mesure")
        for cap in capacites:
            kid = self.noeud("capacite", cap["categorie"], cap["categorie"], fournisseur=cap.get("fournisseur"),
                             statut=cap.get("statut"))
            if self._g.get_node(_id("runtime", "hermes-os")):
                self.arete(kid, _id("runtime", "hermes-os"), "rattachee_a")
        # Une porte d'entrée (§9.3 Lot E, item 29) : ce qu'elle rend
        # joignable — les rôles routables — est ce qui la relie au reste.
        for itf in interfaces:
            xid = self.noeud("interface", itf["cle"], itf["label"], chemin=itf.get("chemin"))
            for role in itf.get("roles") or []:
                if self._g.get_node(_id("role", role)):
                    self.arete(xid, _id("role", role), "expose")
        return self._g.stats()

    # ── états qui changent hors du bus du graphe ────────────────────────
    #
    # Routines, canal Telegram, mémoire longue, mémoire de l'agent, boucles
    # d'outils : leurs changements passent par l'EventHub (ou par un fichier
    # que l'agent réécrit), jamais par le `SystemEventBus` que le graphe
    # suit. Reconstruits au seul démarrage, ils auraient montré une routine
    # supprimée ou un canal révoqué comme vivants jusqu'au redémarrage :
    # exactement la sphère qui prétend un état. Ils sont donc relus à chaque
    # lecture du graphe, et **remplacés** — un élément disparu de sa source
    # quitte le graphe. `None` veut dire « source illisible » : on ne retire
    # rien sur la foi d'une lecture ratée.
    def _volatil(self, type_: str, cle: str, label: str, *, cree_le: Any = None, maj_le: Any = None,
                 **props: Any) -> str:
        # Remplacées, pas fusionnées : une erreur effacée à la source ne doit
        # pas survivre dans l'inspecteur. Par `add_node`, comme `noeud` : une
        # relecture identique ne date rien, un changement réel est daté.
        nid = _id(type_, cle)
        self._g.add_node(KnowledgeNode(node_id=nid, node_type=type_, label=label or cle,
                                       properties={k: v for k, v in props.items() if v is not None},
                                       created_at=_date(cree_le), updated_at=_date(maj_le)))
        return nid

    def _elaguer(self, prefixe: str, gardes: set[str]) -> None:
        for n in self._g.find_nodes():
            if n.node_id.startswith(prefixe) and n.node_id not in gardes:
                self._g.remove_node(n.node_id)

    def actualiser(
        self,
        *,
        routines: Optional[Iterable[dict]] = None,
        canaux: Optional[Iterable[dict]] = None,
        souvenirs: Optional[Iterable[dict]] = None,
        memoire_agent: Optional[Iterable[dict]] = None,
        boucles: Optional[Iterable[dict]] = None,
        documents: Optional[Iterable[dict]] = None,
    ) -> None:
        agent, os_ = _id("runtime", "hermes-agent"), _id("runtime", "hermes-os")
        if canaux is not None:
            gardes = set()
            for c in canaux:
                cid = self._volatil("canal", c["cle"], c["label"], etat=c.get("etat"))
                gardes.add(cid)
                if self._g.get_node(os_):
                    self.arete(cid, os_, "rattache_a")
            self._elaguer("canal:", gardes)
        if routines is not None:
            gardes = set()
            for r in routines:
                rid = self._volatil(
                    "routine", str(r["id"]), r.get("nom") or str(r["id"]),
                    horaire=r.get("horaire"), approbation=r.get("approbation"),
                    active=r.get("active"), etat=r.get("etat"), genre=r.get("genre") or None,
                    prochain=r.get("prochain"), dernier=r.get("dernier"),
                    dernier_statut=r.get("dernier_statut"), derniere_erreur=r.get("derniere_erreur"))
                gardes.add(rid)
                if self._g.get_node(agent):
                    self.arete(rid, agent, "executee_par")
                # Le briefing part vers le téléphone par Telegram (Lot E) —
                # seulement si le canal est configuré, donc présent.
                if r.get("genre") == "briefing" and self._g.get_node(_id("canal", "telegram")):
                    self.arete(rid, _id("canal", "telegram"), "diffuse_vers")
            self._elaguer("routine:", gardes)
        if souvenirs is not None:
            gardes = set()
            for s in souvenirs:
                texte = " ".join(str(s.get("contenu") or "").split())
                sid = self._volatil("memory", f"long:{s['id']}", texte[:80] or f"Souvenir {s['id']}",
                                    type=s.get("type"), origine=s.get("origine"), projet=s.get("projet") or None,
                                    cree_le=s.get("cree_le"), maj_le=s.get("maj_le"),
                                    etat=s.get("etat") or "actif")
                gardes.add(sid)
                projet = s.get("projet")
                if projet and self._g.get_node(_id("workspace", projet)):
                    self.arete(sid, _id("workspace", projet), "concerne")
                elif self._g.get_node(os_):
                    self.arete(sid, os_, "gardee_par")
            self._elaguer("memory:long:", gardes)
        if memoire_agent is not None:
            gardes = set()
            for m in memoire_agent:
                mid = self._volatil("memory", f"agent:{m['cible']}", f"Mémoire de l'agent · {m['fichier']}",
                                    entrees=m.get("entrees"), origine="hermes-agent")
                gardes.add(mid)
                if self._g.get_node(agent):
                    self.arete(mid, agent, "tenue_par")
            self._elaguer("memory:agent:", gardes)
        if boucles is not None:
            gardes = set()
            for b in boucles:
                outils = "/".join(b.get("outils") or []) or "?"
                cle = f"boucle:{b.get('session') or '-'}:{b.get('motif')}:{outils}"
                bid = self._volatil("incident", cle, f"Boucle d'outils : {outils} × {b.get('nombre')}",
                                    motif=b.get("motif"), nombre=b.get("nombre"), a=b.get("a"),
                                    effet=b.get("effet"))
                gardes.add(bid)
                if self._g.get_node(agent):
                    self.arete(bid, agent, "observee_sur")
            self._elaguer("incident:boucle:", gardes)
        if documents is not None:
            # Les documents indexés par Echo hors des coffres (README, docs
            # d'architecture…) : les notes de coffre ont déjà leur nœud `obsidian`.
            gardes = set()
            for d in documents:
                did = self._volatil("doc", f"echo:{d['cle']}", d.get("titre") or d["cle"], chemin=d["cle"],
                                    morceaux=d.get("morceaux"), projet=d.get("projet") or None,
                                    maj_le=d.get("maj_le"))
                gardes.add(did)
                projet = d.get("projet")
                if projet and self._g.get_node(_id("workspace", projet)):
                    self.arete(did, _id("workspace", projet), "dans")
            self._elaguer("doc:echo:", gardes)

    def _routage(self, roles: dict[str, dict], routage: dict[str, list[str]]) -> None:
        """Rôles → modèle, et types de tâche → rôles candidats : la table
        de routage de config/models.yaml, rendue visible."""
        for role, cfg in roles.items():
            tag = (cfg or {}).get("model")
            rid = self.noeud("role", role, role, tier=(cfg or {}).get("tier"))
            if tag and self._g.get_node(_id("model", tag)):
                self.arete(rid, _id("model", tag), "sert")
        for tache, candidats in routage.items():
            tid = self.noeud("routage", tache, tache.replace("_", " "))
            for rang, role in enumerate(candidats or []):
                if self._g.get_node(_id("role", role)):
                    self.arete(tid, _id("role", role), "prefere" if rang == 0 else "repli")

    def _mission(self, m: Any) -> None:
        statut = getattr(getattr(m, "status", None), "value", None)
        mid = self.noeud("mission", m.mission_id, m.title or m.mission_id, statut=statut,
                         cree_le=getattr(m, "created_at", None),
                         maj_le=getattr(m, "updated_at", None) or getattr(m, "completed_at", None))
        projet = getattr(getattr(m, "context", None), "project_id", "") or ""
        if projet and self._g.get_node(_id("workspace", projet)):
            self.arete(mid, _id("workspace", projet), "dans")
        for n in getattr(m, "nodes", []) or []:
            tid = self.noeud("task", f"{m.mission_id}:{n.node_id}", n.title or n.node_id,
                             statut=getattr(getattr(n, "status", None), "value", None),
                             cree_le=getattr(n, "started_at", None), maj_le=getattr(n, "completed_at", None))
            self.arete(tid, mid, "fait_partie_de")
            if n.preferred_agent:
                self.arete(tid, self.noeud("agent", n.preferred_agent, n.preferred_agent), "confiee_a")

    # ── événements ──────────────────────────────────────────────────────
    def sur_evenement(self, topic: str, p: dict[str, Any]) -> None:
        if topic == "graph.updated":
            return  # émis par le graphe lui-même : jamais de boucle
        self._en_direct = True
        try:
            self._sur_evenement(topic, p)
        finally:
            self._en_direct = False

    def _sur_evenement(self, topic: str, p: dict[str, Any]) -> None:
        mission = p.get("mission_id")
        if topic.startswith("mission.") and mission:
            etat = topic.split(".", 1)[1]
            mid = self.noeud("mission", mission, p.get("title") or mission,
                             statut=etat if etat in {"created", "started", "completed", "failed",
                                                     "cancelled", "unverified"} else None)
            noeud = p.get("node_id")
            if noeud:
                tid = self.noeud("task", f"{mission}:{noeud}", p.get("title") or noeud,
                                 statut=etat.replace("node_", ""))
                self.arete(tid, mid, "fait_partie_de")
                if etat in {"node_failed", "step_timeout"}:
                    iid = self.noeud("incident", f"{mission}:{noeud}:{etat}", f"Échec : {p.get('title') or noeud}",
                                     cause=p.get("error") or p.get("reason"))
                    self.arete(iid, tid, "concerne")
        elif topic in {"task.assigned", "task.delegated", "task.reassigned"} and mission and p.get("node_id"):
            tid = self.noeud("task", f"{mission}:{p['node_id']}", p.get("title") or p["node_id"])
            self.arete(tid, self.noeud("mission", mission, mission), "fait_partie_de")
            agent = p.get("agent_id") or p.get("to_agent")
            if agent:
                self.arete(tid, self.noeud("agent", agent, agent), "confiee_a")
        elif topic in {"project.registered", "project.validated", "project.selected"} and p.get("project_id"):
            self.noeud("workspace", p["project_id"], p.get("name") or p["project_id"],
                       chemin=p.get("root_path"), validation=p.get("validation_status"))
        elif topic.startswith("approval.") and (p.get("approval_id") or p.get("id")):
            aid = p.get("approval_id") or p.get("id")
            did = self.noeud("decision", aid, p.get("description") or p.get("action_type") or "Approbation",
                             statut=topic.split(".", 1)[1], action=p.get("action_type"))
            agent = p.get("requesting_agent")
            if agent:
                self.arete(did, self.noeud("agent", agent, agent), "demandee_par")
        elif topic == "benchmark.completed" and (p.get("model") or p.get("model_tag")):
            tag = p.get("model") or p.get("model_tag")
            bid = self.noeud("benchmark", str(p.get("run_id") or p.get("campaign_id") or tag), f"Benchmark {tag}",
                             score=p.get("score"))
            self.arete(bid, self.noeud("model", tag, tag), "mesure")
        elif topic in {"memory.created", "experience.learned"} and (p.get("memory_id") or p.get("id")):
            mem = self.noeud("memory", str(p.get("memory_id") or p.get("id")),
                             (p.get("summary") or p.get("content") or "Souvenir")[:80])
            if mission:
                self.arete(mem, self.noeud("mission", mission, mission), "appris_de")

    def abonner(self, bus: Any) -> Callable[[], None]:
        def _recevoir(event: Any) -> None:
            try:
                topic = event.type.value if hasattr(event.type, "value") else str(event.type)
                self.sur_evenement(topic, event.payload or {})
            except Exception:  # un événement mal formé ne doit pas couper le bus
                logger.debug("événement ignoré par le graphe", exc_info=True)

        bus.subscribe(_recevoir)
        return lambda: bus.unsubscribe(_recevoir)


def notes_des_coffres(graphe: KnowledgeGraph) -> dict[str, int]:
    """Les notes de chaque coffre actif, dans le graphe seulement.

    Jusqu'au 2026-11-13, une note n'entrait dans le graphe qu'avec
    l'indexation qui suit un export ayant écrit quelque chose : le graphe
    étant reconstruit en mémoire à chaque démarrage, il en contenait 0 alors
    que 2 854 étaient exportées, et le coffre personnel n'y entrait jamais.
    Ici, aucun embedding : on relit les fichiers (quelques secondes), l'index
    de recherche reste l'affaire du service Knowledge."""
    bilan: dict[str, int] = {}
    try:
        from backend.integrations.obsidian.importer import import_vault
        from backend.knowledge.vaults import RegistreVaults

        coffres = [v for v in RegistreVaults().tous() if v.actif and v.racine.is_dir()]
    except Exception:
        logger.debug("registre des coffres illisible", exc_info=True)
        return bilan
    for v in coffres:
        try:
            r = import_vault(v.racine, graphe, vault_id=v.id, genre=v.genre)
            bilan[v.nom] = r.notes_imported
        except Exception:
            logger.warning("coffre %s non projeté dans le graphe", v.nom, exc_info=True)
    logger.info("notes de coffre projetées : %s", bilan)
    return bilan


def demarrer(container: Any) -> Optional[AlimentationGraphe]:
    """Branche l'alimentation sur le graphe unique du `MemoryManager`."""
    try:
        graphe = container.get("memory_manager").graph
    except Exception:
        logger.warning("graphe de connaissances introuvable : Neural Core vide")
        return None
    alim = AlimentationGraphe(graphe)

    agents: list[str] = []
    try:
        from backend.core.agent_registry import get_agent_registry

        agents = list(get_agent_registry().list_enabled())
    except Exception:
        logger.debug("registre des agents indisponible", exc_info=True)
    role_des_agents: dict[str, str] = {}
    try:
        import yaml
        from pathlib import Path

        brut = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "agents.yaml").read_text(encoding="utf-8")) or {}
        role_des_agents = {k: v.get("role") for k, v in (brut.get("agents") or {}).items()
                           if isinstance(v, dict) and v.get("enabled") and v.get("role")}
    except Exception:
        logger.debug("config/agents.yaml illisible", exc_info=True)
    modeles, roles, roles_routage = {}, {}, {}
    try:
        from backend.core.config import load_models_config

        cfg = load_models_config()
        modeles, roles = cfg.get("llamacpp") or {}, cfg.get("roles") or {}
        roles_routage = cfg.get("routing") or {}
    except Exception:
        logger.debug("catalogue des modèles illisible", exc_info=True)
    projets: list[Any] = []
    try:
        from backend.projects.store import get_project_store

        projets = get_project_store().list()
    except Exception:
        logger.debug("workspaces illisibles", exc_info=True)
    missions: list[Any] = []
    try:
        from backend.mission.routes import _missions

        missions = _missions.historique()
    except Exception:
        logger.debug("missions illisibles", exc_info=True)

    extras = _sources_supplementaires({"routing": roles_routage})
    bilan = alim.reconstruire(**extras, agents=agents, role_des_agents=role_des_agents, modeles=modeles, roles=roles,
                              runtimes=["hermes-agent", "llama-server", "hermes-os"], projets=projets, missions=missions)
    logger.info("graphe reconstruit : %s", bilan)
    notes_des_coffres(graphe)
    # Les relations apprises par l'Intelligence (décisions, usages,
    # comparaisons mesurées) — persistées dans son magasin, projetées ici
    # comme toute autre source : le graphe reste une projection.
    try:
        from backend.model_intelligence.model_memory_adapter import project_into_graph

        logger.info("graphe : %d relation(s) d'intelligence projetée(s)", project_into_graph(graphe))
    except Exception:
        logger.debug("relations d'intelligence non projetées", exc_info=True)
    try:
        alim.abonner(container.get("system_event_bus"))
    except Exception:
        logger.warning("bus d'événements indisponible : le graphe ne suivra pas l'activité")
    return alim


def _sources_supplementaires(cfg: dict) -> dict[str, Any]:
    """Skills de Hermes Agent, conversations, bancs d'essai, capacités
    spécialisées et table de routage — chacune lue à sa source, chacune
    facultative : une source illisible manque au graphe, elle ne le vide
    pas."""
    import sqlite3
    from pathlib import Path

    out: dict[str, Any] = {"routage": (cfg or {}).get("routing") or {}}

    skills = []
    racine = Path.home() / ".hermes" / "skills"
    for f in sorted(racine.glob("*/*/SKILL.md")) if racine.is_dir() else []:
        description = ""
        try:
            for ligne in f.read_text(encoding="utf-8", errors="replace").splitlines()[1:15]:
                if ligne.startswith("description:"):
                    description = ligne.split(":", 1)[1].strip().strip('"')
                    break
        except OSError:
            pass
        skills.append({"nom": f.parent.name, "categorie": f.parent.parent.name, "description": description})
    out["skills"] = skills

    try:
        from backend.core.config import get_settings

        base = Path(get_settings().sqlite_path)
        con = sqlite3.connect(f"file:{base}?mode=ro", uri=True)
        try:
            sessions = {}
            # Toutes depuis le 2026-11-13 (60 avant) : le Neural Core montre la totalité.
            for sid, titre, cree, maj in con.execute(
                    "select session_id, title, created_at, updated_at from conversation_session order by updated_at desc"):
                sessions[sid] = {"id": sid, "titre": (titre or "").strip()[:60] or None, "modeles": set(), "messages": 0,
                                 "cree_le": cree, "maj_le": maj}
            for sid, modele in con.execute(
                    "select session_id, json_extract(metadata_json, '$.model') from conversation_message"):
                if sid in sessions:
                    sessions[sid]["messages"] += 1
                    if modele:
                        sessions[sid]["modeles"].add(modele)
            # Une conversation sans message n'a rien servi : pas de neurone.
            out["conversations"] = [dict(v, modeles=sorted(v["modeles"])) for v in sessions.values() if v["messages"]]
            out["benchmarks"] = [
                {"model": m, "role": r, "runs": n, "termines": t}
                for m, r, n, t in con.execute(
                    "select model, role, count(*), sum(status = 'completed') from benchmark_suite_run group by model, role")
            ]
        finally:
            con.close()
    except Exception:
        logger.debug("base Hermes OS illisible pour le graphe", exc_info=True)

    try:
        from backend.capabilities.registry import capability_report

        out["capacites"] = [
            {"categorie": c.category, "fournisseur": c.provider, "statut": c.status.value}
            for c in capability_report().values()
        ]
    except Exception:
        logger.debug("capacités spécialisées illisibles", exc_info=True)

    try:
        # Monté sans condition par `backend/main.py` : les rôles qu'elle
        # liste sont ceux que `GET /api/v1/openai/models` rend.
        from backend.api.routes.compatible_openai import _roles, router

        out["interfaces"] = [{"cle": "openai", "label": "API compatible OpenAI",
                              "chemin": f"/api/v1{router.prefix}", "roles": _roles()}]
    except Exception:
        logger.debug("route compatible OpenAI illisible", exc_info=True)
    return out


#: Mémoire longue projetée : toute la mémoire active. Le plafond de 60 venait
#: de la coupure à 500 nœuds de `global_graph_dto`, retirée le 2026-11-13.
SOUVENIRS_MAX = -1


def sources_volatiles() -> dict[str, Any]:
    """Chaque source lue à sa vérité, chacune facultative : une source qui
    échoue rend `None` (rien n'est retiré), jamais une liste vide (tout le
    serait)."""
    out: dict[str, Any] = {}
    try:
        from backend.services import routines_agent

        v = routines_agent.vue()
        out["routines"] = v["elements"] if v.get("disponible") else None
    except Exception:
        logger.debug("routines illisibles pour le graphe", exc_info=True)
    try:
        from backend.services import telegram

        cfg, _raison = telegram.config()
        # Seul l'état entre dans le graphe — ni jeton, ni identifiant de
        # conversation : la configuration commande le bot.
        out["canaux"] = [{"cle": "telegram", "label": "Telegram", "etat": "configuré"}] if cfg else []
    except Exception:
        logger.debug("canal Telegram illisible pour le graphe", exc_info=True)
    try:
        import sqlite3
        from pathlib import Path

        from backend.core.config import get_settings

        con = sqlite3.connect(f"file:{Path(get_settings().sqlite_path)}?mode=ro", uri=True)
        try:
            # Le chemin agent ne rend que les mémoires actives (Lot F, 32). Le graphe montre
            # aussi les périmées, marquées `etat` : des « fantômes » (refonte Mémoire), visibles
            # pour ce qui a été abandonné, jamais comptées comme ce que l'agent peut rappeler.
            out["souvenirs"] = [
                {"id": i, "type": t, "contenu": c, "origine": o, "projet": p, "cree_le": cree,
                 # La dernière fois que l'agent s'en est servi : c'est l'activité.
                 "maj_le": utilise or verifie or cree, "etat": etat or "actif"}
                for i, t, c, o, p, cree, utilise, verifie, etat in con.execute(
                    "select id, type, content, origine, project_id, created_at, utilise_le, verifie_le, etat "
                    "from memory_long order by created_at desc limit ?",
                    (SOUVENIRS_MAX,))
            ]
        finally:
            con.close()
    except Exception:
        logger.debug("mémoire longue illisible pour le graphe", exc_info=True)
    try:
        from backend.memory import memoire_agent

        out["memoire_agent"] = [
            {"cible": cible, "fichier": c["fichier"], "entrees": len(c["entrees"])}
            for cible, c in memoire_agent.lire()["cibles"].items() if c["present"]
        ]
    except Exception:
        logger.debug("mémoire de l'agent illisible pour le graphe", exc_info=True)
    try:
        from backend.agents import boucles_outils

        out["boucles"] = boucles_outils.journal()
    except Exception:
        logger.debug("journal des boucles illisible pour le graphe", exc_info=True)
    try:
        from pathlib import Path

        from backend.core.agent_registry import get_agent_registry

        lu = get_agent_registry().get("echo")._documents._collection.get(include=["metadatas"])
        documents: dict[str, dict] = {}
        for meta in lu.get("metadatas") or []:
            meta = meta or {}
            cle = meta.get("source_path") or meta.get("source")
            if not cle or meta.get("vault_id"):
                continue
            d = documents.setdefault(cle, {"cle": cle, "titre": meta.get("title") or Path(cle).name,
                                           "morceaux": 0, "projet": meta.get("project_id")})
            d["morceaux"] += 1
        for d in documents.values():
            try:
                d["maj_le"] = Path(d["cle"]).stat().st_mtime
            except OSError:
                d["maj_le"] = None
        out["documents"] = list(documents.values())
    except Exception:
        logger.debug("documents d'Echo illisibles pour le graphe", exc_info=True)
    return out


def actualiser(graphe: KnowledgeGraph) -> None:
    """Relit les états volatils dans le graphe — appelé par `GET /memory/graph`."""
    AlimentationGraphe(graphe).actualiser(**sources_volatiles())
