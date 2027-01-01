"""Commandes de contrôle de Hermes Mobile (§9.3b Lot B).

« Mets la mission en pause » n'a pas besoin d'un modèle pour être compris,
et ne doit surtout pas dépendre de lui pour être exécuté. Ce module est une
liste **fermée** de commandes typées ; il reconnaît la phrase par règles,
comme `conversation/actions_proposees.py`, et une phrase qu'il ne reconnaît
pas part à la conversation, où l'agent répond avec ses propres outils.

## Ce que ce module ne peut pas faire

Il n'a **aucun droit propre**. Exécuter une commande, c'est appeler la
route que le Cockpit appelle déjà, *dans le même processus*, avec le jeton
de l'appareil qui l'a demandée : la garde rejuge la portée, et derrière la
route, Aegis, le bail et les gardes de workspace jugent comme d'habitude.
Une commande ne peut donc jamais faire plus que l'appareil, et l'appareil
jamais plus que ce que sa matrice lui ouvre.

Le modèle ne l'atteint pas : aucun outil de l'agent ne mène ici, et la
reconnaissance n'emploie aucun modèle.

## Confirmer ce qui modifie

Une commande qui modifie (créer, lancer, suspendre, annuler, accorder)
devient une **proposition** : l'opérateur voit exactement ce qui sera fait
— mission visée, modèle choisi — et confirme. Une transcription vocale qui
a mal entendu « reprends » pour « arrête » ne coûte alors qu'un refus. La
proposition est liée à l'appareil, sert une fois et vit cinq minutes.
"""
from __future__ import annotations

import re
import threading
import time
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Optional

from backend.mobile.noms import etat, pluriel

#: (méthode, chemin, corps) -> (statut HTTP, corps JSON)
Appel = Callable[[str, str, Optional[dict]], Awaitable[tuple[int, Any]]]

V1 = "/api/v1"
DUREE_PROPOSITION_S = 300.0
MAX_PROPOSITIONS = 64


def _modeles_charges(noms: list[str]) -> str:
    return ("Modèles chargés : " if len(noms) > 1 else "Modèle chargé : ") + ", ".join(noms)


_ACTIVES_MISSION = ("running", "paused", "ready", "validated", "created")
#: États de la Factory (`factory/etats.py`) où un travail avance, attend ou dort :
#: ceux où suspendre, reprendre ou annuler ont un sens. Un travail fini n'en a aucun.
_TRAVAIL_ACTIF = ("RECEIVED", "TRIAGED", "SPECIFIED", "PLANNED", "BUILDING", "VERIFYING",
                  "REVIEWING", "NEEDS_REPAIR", "AUDITING")
_TRAVAIL_VIVANT = _TRAVAIL_ACTIF + ("PAUSED", "BLOCKED", "WAITING_APPROVAL")
_TRAVAIL_TOUS = _TRAVAIL_VIVANT + ("COMPLETED", "FAILED", "CANCELLED")


@dataclass(frozen=True)
class Commande:
    nom: str
    portee: str
    mutante: bool
    description: str
    exemple: str


CATALOGUE: dict[str, Commande] = {c.nom: c for c in (
    Commande("system.status", "runtime_read", False,
             "État de Hermes OS : modèle chargé, missions et objectifs en cours",
             "Où en est Hermes ?"),
    Commande("runtime.models", "runtime_read", False,
             "Modèles chargés en ce moment", "Quel modèle est chargé ?"),
    Commande("runtime.status", "runtime_read", False,
             "Baux d'exécution et services", "Qui tient la carte ?"),
    Commande("mission.create", "missions", True,
             "Créer une mission à partir d'un objectif",
             "Lance une mission pour analyser mon projet"),
    Commande("travail.create", "missions", True,
             "Confier un travail à la Factory (l'Atelier)",
             "Lance un travail pour écrire un script de sauvegarde"),
    Commande("jarvis.tache", "missions", True,
             "Lancer une tâche de fond de Hermes, en lecture seule", "Analyse mon projet GestStock"),
    Commande("jarvis.annuler", "missions", True, "Annuler la tâche de fond de Hermes", "Annule la recherche"),
    Commande("project.create", "missions", True,
             "Créer un projet neuf sous ~/Projects", "Nouveau projet : Jardin"),
    Commande("mission.start", "missions", True, "Démarrer une mission", "Démarre la mission"),
    Commande("mission.pause", "missions", True, "Suspendre une mission", "Mets la mission en pause"),
    Commande("mission.resume", "missions", True, "Reprendre une mission", "Reprends la mission"),
    Commande("mission.cancel", "missions", True, "Annuler une mission", "Annule la mission"),
    Commande("mission.status", "missions", False, "Progression d'une mission",
             "Où en est la mission ?"),
    Commande("travail.pause", "autonomous", True, "Suspendre le travail de l'Atelier",
             "Mets le travail en pause"),
    Commande("travail.resume", "autonomous", True, "Reprendre le travail de l'Atelier",
             "Reprends le travail"),
    Commande("travail.cancel", "autonomous", True, "Annuler le travail de l'Atelier",
             "Annule le travail"),
    Commande("travail.status", "autonomous", False, "État du travail de l'Atelier",
             "Où en est le travail ?"),
    Commande("benchmark.start", "benchmarks", True, "Lancer une suite de référence",
             "Lance le benchmark ToolCall-15"),
    Commande("benchmark.cancel", "benchmarks", True, "Annuler le banc en cours",
             "Arrête le benchmark"),
    Commande("benchmark.status", "benchmarks", False, "Banc en cours", "Où en est le benchmark ?"),
    Commande("approval.list", "approvals", False, "Demandes d'accord en attente",
             "Y a-t-il des approbations ?"),
    Commande("approval.accept", "approvals", True,
             "Accorder une demande — action exacte, usage unique", "Accorde la demande"),
    Commande("approval.reject", "approvals", True, "Refuser une demande", "Refuse la demande"),
    # Un geste du catalogue du chat, choisi par le modèle de Jarvis (`jarvis/gestes.py`) : même barrière que les pages du Cockpit.
    Commande("cockpit.agir", "complet", True, "Agir dans Hermes OS à la voix", "Suspends la routine du briefing"),
)}

#: Les suites de référence, telles qu'on les dit à voix haute.
_SUITES = {
    "toolcall15": ("toolcall15", "toolcall 15", "tool call 15", "toolcall quinze",
                   "tool call quinze", "toolcall"),
    "doc_qa": ("doc qa", "docqa", "doc q a", "questions documents"),
    "tau2_airline": ("tau2", "tau 2", "tau deux", "airline", "tau2 airline"),
    "terminal_bench": ("terminal bench", "terminalbench", "terminal"),
}


def normaliser(texte: str) -> str:
    """Minuscules, sans accents ni ponctuation, espaces simples — Whisper
    rend « Mets-la en pause. » comme « mets la en pause »."""
    t = unicodedata.normalize("NFKD", texte or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[’'`]", " ", t)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


@dataclass(frozen=True)
class Interpretation:
    commande: str
    arguments: dict[str, Any]


_HERMES = r"^(?:(?:dis |ok |hey |he )?hermes )?(?:est ce que tu peux |peux tu |tu peux )?"
_MISSION = r"(?:la |cette |ma |une )?mission"
_TRAVAIL = r"(?:le |ce |mon |un )?travail"
_BANC = r"(?:le |un |la )?(?:benchmark|banc|bench|suite)"
_PRONOM = r"(?:la |le |l )"
#: « Annule-la », « reprends-la » : le pronom seul, en fin de phrase — sinon
#: « arrête le benchmark » se lirait « arrête-le » et viserait la mission.
_PRONOM_SEUL = r"(?:la|le|l)(?: maintenant| s il te plait| stp)?$"

_REGLES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (nom, re.compile(_HERMES + motif)) for nom, motif in (
        # Créer : l'objectif suit « pour », « qui », « : ».
        ("mission.create",
         r"(?:lance|cree|cre|demarre|ouvre|fais|prepare) (?:moi )?(?:une |un )?(?:nouvelle )?"
         r"mission (?:pour |afin d |qui |de |d |sur )(?P<objectif>.+)$"),
        ("travail.create",
         r"(?:confie|lance|cree|ouvre) (?:moi )?(?:un |le )?(?:nouveau )?travail "
         r"(?:pour |afin d |qui |de |d |sur )(?P<objectif>.+)$"),
        ("mission.pause",
         rf"(?:mets? {_PRONOM}?(?:{_MISSION} )?en pause|(?:pause|suspends?) {_MISSION}"
         rf"|suspends? {_PRONOM_SEUL}|mets {_PRONOM}en pause)"),
        ("mission.resume", rf"(?:reprends?|relance|continue) (?:{_PRONOM_SEUL}|{_MISSION})"),
        ("mission.cancel", rf"(?:annule|arrete|stoppe|abandonne) (?:{_PRONOM_SEUL}|{_MISSION})"),
        ("mission.start", rf"(?:demarre|lance|commence|execute) (?:{_PRONOM_SEUL}|{_MISSION}$|{_MISSION} )"),
        ("mission.status",
         rf"(?:ou en est|ou en sommes nous avec|quel est l etat de|etat de|progression de) {_MISSION}"),
        ("travail.pause", rf"(?:mets? {_TRAVAIL} en pause|(?:pause|suspends?) {_TRAVAIL})"),
        ("travail.resume", rf"(?:reprends?|relance|continue) {_TRAVAIL}"),
        ("travail.cancel", rf"(?:annule|arrete|stoppe|abandonne) {_TRAVAIL}"),
        ("travail.status", rf"(?:ou en est|quel est l etat de|etat de) {_TRAVAIL}"),
        ("benchmark.cancel", rf"(?:annule|arrete|stoppe) {_BANC}"),
        ("benchmark.status", rf"(?:ou en est|quel est l etat d?u?|etat du?) {_BANC}"),
        ("benchmark.start",
         rf"(?:lance|demarre|execute|fais tourner|passe) {_BANC}\s*(?:de )?(?P<suite>.+)$"),
        ("approval.accept", r"(?:accorde|approuve|accepte|autorise) (?:la |cette )?(?:demande|action|approbation)"),
        ("approval.reject", r"(?:refuse|rejette|decline) (?:la |cette )?(?:demande|action|approbation)"),
        ("approval.list",
         r"(?:(?:y a t il|il y a|est ce qu il y a|quelles sont les|liste les) "
         r"(?:des )?(?:approbations|demandes|accords)|approbations en attente)"),
        ("runtime.models",
         r"(?:quel(?:s|le|les)? (?:est le |sont les )?modeles? (?:est |sont )?"
         r"(?:actuellement |en ce moment )?(?:charge|actif|en memoire|utilise)"
         r"|quel modele tourne|modele charge)"),
        ("runtime.status", r"(?:qui tient la carte|etat du runtime|etat des runtimes|quels services)"),
        ("system.status",
         r"(?:ou en est hermes|etat du systeme|etat de hermes|statut|comment va hermes"
         r"|tout va bien|status systeme)"),
    )
)


def _suite_dite(fragment: str) -> tuple[Optional[str], str]:
    """(suite, reste après le nom de la suite)."""
    f = normaliser(fragment)
    for suite, noms in _SUITES.items():
        for nom in sorted(noms, key=len, reverse=True):
            if f.startswith(nom):
                return suite, f[len(nom):].strip()
    return None, f


def interpreter(texte: str) -> Optional[Interpretation]:
    """La commande reconnue, ou `None` — auquel cas la phrase va à la
    conversation, sans perte : l'agent répond comme d'habitude."""
    t = normaliser(texte)
    if not t:
        return None
    for nom, motif in _REGLES:
        m = motif.search(t)
        if not m:
            continue
        args: dict[str, Any] = {}
        groupes = m.groupdict()
        if "objectif" in groupes:
            # L'objectif est repris du texte d'origine, accents compris :
            # c'est lui que le planificateur lira.
            objectif = _objectif_original(texte, groupes["objectif"])
            if len(objectif) < 3:
                continue
            args["objectif"] = objectif
        if nom == "benchmark.start":
            suite, reste = _suite_dite(groupes.get("suite") or "")
            if suite is None:
                continue
            args["suite"] = suite
            modele = re.sub(r"^(?:sur|avec|pour) (?:le modele )?", "", reste).strip()
            if modele:
                args["modele_dit"] = modele
        return Interpretation(nom, args)
    return None


def _objectif_original(texte: str, normalise: str) -> str:
    """Retrouver, dans le texte dicté, la fin qui correspond à l'objectif
    normalisé — en gardant accents et majuscules (« LifeQuest »)."""
    mots = normalise.split()
    if not mots:
        return ""
    brut = (texte or "").strip()
    # Le suffixe le plus long du texte brut dont la forme normalisée est
    # l'objectif : on part du début pour ne rien perdre de l'objectif.
    for i in range(len(brut)):
        if (i == 0 or not brut[i - 1].isalnum()) and normaliser(brut[i:]) == normalise:
            return brut[i:].strip().rstrip(".!?").strip()
    return normalise


# ── Propositions ───────────────────────────────────────────────────────

@dataclass
class Proposition:
    id: str
    appareil_id: str
    commande: str
    arguments: dict[str, Any]
    libelle: str
    expire_a: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("appareil_id")
        return d


@dataclass
class _Memoire:
    """Ce à quoi « la », « elle », « la mission » renvoient pour un appareil :
    la dernière mission, le dernier travail, le dernier banc nommés."""
    mission_id: str = ""
    travail_id: str = ""
    run_id: str = ""
    approval_id: str = ""


@dataclass
class Resultat:
    ok: bool
    message: str
    commande: str
    donnees: dict[str, Any] = field(default_factory=dict)
    proposition: Optional[dict[str, Any]] = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class ErreurCommande(Exception):
    pass


def _projets_proches(dit: str, projets: list[dict[str, Any]], phrase: str = "") -> list[dict[str, Any]]:
    """Un nom dicté arrive déformé (« Hope dossier test », « MSOS dossier test », mesuré le 2026-11-04). Le nom exact
    d'abord ; sinon le plus proche : la proposition dit alors le vrai nom, et rien ne part sans confirmation. Le modèle
    coupe parfois le nom : la phrase entière sert de second essai, par fenêtres de la longueur du nom."""
    from difflib import SequenceMatcher

    noms = [normaliser(str(p.get("name") or "")) for p in projets]
    exacts = [p for p, n in zip(projets, noms) if dit and dit == n]
    if exacts or not (dit or phrase):
        return exacts

    def note(nom: str) -> float:
        taille = len(nom.split())
        mots = phrase.split()
        fenetres = [dit] + [" ".join(mots[i:i + t]) for t in {taille, max(1, taille - 1)}
                            for i in range(max(1, len(mots) - t + 1))]
        # Sans les blancs : « Banrelais » pour « banc relais », le 2026-11-04, un mot de moins et une lettre perdue.
        colle = nom.replace(" ", "")
        return max(SequenceMatcher(None, f.replace(" ", ""), colle).ratio() for f in fenetres if f) if any(fenetres) else 0.0

    score, i = max(((note(n), -i) for i, n in enumerate(noms)), default=(0.0, 0))
    return [projets[-i]] if score >= 0.7 else []


class Pilote:
    def __init__(self, *, horloge: Callable[[], float] = time.monotonic):
        self._horloge = horloge
        self._lock = threading.Lock()
        self._propositions: dict[str, Proposition] = {}
        self._memoires: dict[str, _Memoire] = {}

    def _memoire(self, appareil_id: str) -> _Memoire:
        with self._lock:
            return self._memoires.setdefault(appareil_id, _Memoire())

    # ── Résolution des cibles ──────────────────────────────────────────

    @staticmethod
    async def _interrompues(appel: Appel) -> set[str]:
        """Les missions et objectifs dont le statut dit « en cours » mais que
        rien ne fait plus avancer — après un redémarrage, typiquement.

        Mesuré le 2026-10-08 : trois missions `running` et un objectif
        `executing` sans aucun bail, classés « interrompus » par la
        situation du Cockpit. Lire le statut brut faisait annoncer « 3
        missions en cours », et « mets la mission en pause » aurait visé un
        fantôme. La situation (`/cockpit/overview`) est la seule à le
        savoir ; sans elle (portée absente), on ne filtre rien plutôt que
        de deviner."""
        code, corps = await appel("GET", f"{V1}/cockpit/overview?recentes=0", None)
        if code != 200 or not isinstance(corps, dict):
            return set()
        ids: set[str] = set()
        for ligne in (corps.get("travail") or {}).get("interrompues") or []:
            ids.update(i for i in (ligne.get("mission_id"), ligne.get("goal_id")) if i)
        return ids

    async def _mission_visee(self, appel: Appel, appareil_id: str,
                             args: dict[str, Any], *, statuts: tuple[str, ...],
                             interrompues_admises: bool = False) -> dict:
        if args.get("mission_id"):
            code, corps = await appel("GET", f"{V1}/missions/{args['mission_id']}", None)
            if code == 200 and isinstance(corps, dict) and corps.get("mission_id"):
                return corps
            raise ErreurCommande("mission introuvable")
        code, corps = await appel("GET", f"{V1}/missions", None)
        missions = (corps or {}).get("missions", []) if code == 200 else []
        if not interrompues_admises:
            fantomes = await self._interrompues(appel)
            missions = [m for m in missions if m.get("mission_id") not in fantomes]
        memoire = self._memoire(appareil_id)
        connue = next((m for m in missions if m.get("mission_id") == memoire.mission_id), None)
        if connue and connue.get("status") in statuts:
            return connue
        # La plus récente dans un état où la commande a un sens. La liste
        # suit l'ordre de création (dict Python) : la dernière est la plus
        # récente.
        candidates = [m for m in missions if m.get("status") in statuts]
        if not candidates:
            raise ErreurCommande("aucune mission dans un état où cette commande a un sens")
        return candidates[-1]

    async def _travail_vise(self, appel: Appel, appareil_id: str,
                            args: dict[str, Any], *, statuts: tuple[str, ...]) -> dict:
        if args.get("travail_id"):
            code, corps = await appel("GET", f"{V1}/factory/travaux/{args['travail_id']}", None)
            if code == 200 and isinstance(corps, dict) and corps.get("id"):
                return corps
            raise ErreurCommande("travail introuvable")
        code, corps = await appel("GET", f"{V1}/factory/travaux", None)
        travaux = corps if code == 200 and isinstance(corps, list) else []
        memoire = self._memoire(appareil_id)
        connu = next((t for t in travaux if t.get("id") == memoire.travail_id), None)
        if connu and connu.get("statut") in statuts:
            return connu
        candidats = [t for t in travaux if t.get("statut") in statuts]
        if not candidats:
            raise ErreurCommande("aucun travail dans un état où cette commande a un sens")
        # La Factory rend les plus récents d'abord.
        return candidats[0]

    async def _modele_du_banc(self, appel: Appel, dit: str) -> str:
        code, corps = await appel("GET", f"{V1}/models/benchmark-suite/roles", None)
        flotte = (corps or {}).get("fleet") or [] if code == 200 else []
        tags = [f.get("tag") or f.get("model") or f.get("name") or "" if isinstance(f, dict)
                else str(f) for f in flotte]
        tags = [t for t in tags if t]
        if dit:
            cle = normaliser(dit).replace(" ", "")
            trouves = [t for t in tags if cle and cle in normaliser(t).replace(" ", "")]
            if len(trouves) == 1:
                return trouves[0]
            if len(trouves) > 1:
                raise ErreurCommande("plusieurs modèles correspondent : " + ", ".join(trouves[:5]))
            raise ErreurCommande(f"modèle « {dit} » inconnu de la flotte")
        code, corps = await appel("GET", f"{V1}/runtime/resources/loaded-models", None)
        charges = [m.get("name") for m in (corps or {}).get("models", []) if m.get("name")] \
            if code == 200 else []
        if len(charges) == 1:
            return charges[0]
        raise ErreurCommande("précise le modèle : « lance le benchmark ToolCall-15 sur … »")

    # ── Proposer ───────────────────────────────────────────────────────

    async def proposer(self, appel: Appel, appareil_id: str, portees: tuple[str, ...],
                       interpretation: Interpretation) -> Resultat:
        """Une commande lue devient soit un résultat (lecture), soit une
        proposition à confirmer (modification), cibles déjà résolues."""
        commande = CATALOGUE[interpretation.commande]
        if commande.portee not in portees:
            return Resultat(False, f"Cet appareil n'a pas la portée « {commande.portee} ».",
                            commande.nom)
        if not commande.mutante:
            return await self.executer(appel, appareil_id, portees,
                                       commande.nom, interpretation.arguments)
        try:
            args, libelle = await self._preparer(appel, appareil_id, commande.nom,
                                                 dict(interpretation.arguments))
        except ErreurCommande as exc:
            return Resultat(False, str(exc).capitalize() + ".", commande.nom)
        proposition = Proposition(uuid.uuid4().hex, appareil_id, commande.nom, args, libelle,
                                  self._horloge() + DUREE_PROPOSITION_S)
        with self._lock:
            maintenant = self._horloge()
            self._propositions = {k: p for k, p in self._propositions.items()
                                  if p.expire_a > maintenant}
            self._propositions[proposition.id] = proposition
            while len(self._propositions) > MAX_PROPOSITIONS:
                self._propositions.pop(next(iter(self._propositions)))
        return Resultat(True, libelle + " — confirmer ?", commande.nom,
                        proposition=proposition.as_dict())

    async def _projet_vise(self, appel: Appel, projet_id: str) -> dict[str, Any]:
        """Un projet actif **et validé** : le seul que l'admission d'Aegis
        accordera à la mission (mission/routes.py, `_check_mission_security`).
        Un projet non valide se refuse ici, avant la confirmation."""
        code, projet = await appel("GET", f"{V1}/projects/{projet_id}", None)
        if code != 200 or not isinstance(projet, dict):
            raise ErreurCommande("projet introuvable")
        if projet.get("status") != "active" or projet.get("validation_status") != "valid":
            raise ErreurCommande(f"le projet « {projet.get('name')} » n'est pas validé — "
                                 "revalide-le sur l'ordinateur, dans Projets")
        return projet

    async def _preparer(self, appel: Appel, appareil_id: str, nom: str,
                        args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        if nom == "cockpit.agir":
            from backend.jarvis import gestes
            from backend.mcp_server.cockpit import ActionRefusee

            action, params = str(args.get("action") or ""), dict(args.get("params") or {})
            try:
                return {"action": action, "params": params}, gestes.decrire(action, params, str(args.get("reperes") or ""))
            except ActionRefusee as exc:
                raise ErreurCommande(str(exc)) from exc
        if nom == "project.create":
            from backend.projects.espace import NOM_DE_DOSSIER

            nom_projet = str(args.get("nom") or "").strip()
            if not NOM_DE_DOSSIER.match(nom_projet) or ".." in nom_projet:
                raise ErreurCommande("nom de projet invalide : lettres, chiffres, espaces, "
                                     "« - », « _ » ou « . »")
            return {"nom": nom_projet}, f"Créer le projet « {nom_projet} » (~/Projects/{nom_projet})"
        if nom == "jarvis.tache":
            return await self._preparer_tache(appel, args)
        if nom == "jarvis.annuler":
            from backend.jarvis.controleur import controleur

            t = controleur().en_vie()
            if t is None:
                raise ErreurCommande("aucune mission en cours")
            return {"tache_id": t.id}, f"Annuler : {t.objectif}"
        if nom == "travail.create":
            objectif = str(args.get("objectif") or "").strip()
            if not objectif:
                raise ErreurCommande("objectif vide")
            # Un travail de la Factory écrit dans le workspace d'un projet validé : sans projet il n'a nulle part
            # où écrire, et la Factory refuse. On le dit avant la confirmation plutôt qu'après l'échec.
            if not args.get("projet_id"):
                raise ErreurCommande("un travail s'écrit dans un projet : choisis le projet")
            projet = await self._projet_vise(appel, str(args["projet_id"]))
            return ({"objectif": objectif, "projet_id": projet["id"], "chemin": projet["root_path"]},
                    f"Confier le travail « {objectif} » à la Factory, dans le projet « {projet['name']} »")
        if nom == "mission.create":
            objectif = str(args.get("objectif") or "").strip()
            if not objectif:
                raise ErreurCommande("objectif vide")
            prepare: dict[str, Any] = {"objectif": objectif}
            if args.get("projet_id"):
                projet = await self._projet_vise(appel, str(args["projet_id"]))
                prepare.update(projet_id=projet["id"], chemin=projet["root_path"])
                ou = f" dans le projet « {projet['name']} »"
            else:
                # Le dire avant la confirmation, pas après coup : sans projet,
                # l'agent n'a aucun outil de fichier (service_registry.py,
                # `_workspace_project_for`) et ne peut rendre que du texte.
                ou = " sans projet — réponse en texte seulement, aucun fichier écrit"
            return prepare, f"Créer la mission « {objectif} »{ou}"
        if nom.startswith("mission."):
            verbe = nom.split(".")[1]
            statuts = {"start": ("created", "validated", "ready"),
                       "pause": ("running",),
                       "resume": ("paused",),
                       "cancel": ("running", "paused", "ready", "validated", "created")}[verbe]
            # Annuler un fantôme est légitime (c'est le nettoyer) ; le
            # suspendre ou le reprendre n'aurait aucun sens.
            m = await self._mission_visee(appel, appareil_id, args, statuts=statuts,
                                          interrompues_admises=verbe == "cancel")
            texte = {"start": "Démarrer", "pause": "Mettre en pause",
                     "resume": "Reprendre", "cancel": "Annuler"}[verbe]
            return {"mission_id": m["mission_id"]}, f"{texte} la mission « {m.get('title') or m['mission_id'][:8]} »"
        if nom.startswith("travail."):
            verbe = nom.split(".")[1]
            statuts = {"pause": _TRAVAIL_ACTIF, "resume": ("PAUSED",),
                       "cancel": _TRAVAIL_VIVANT}[verbe]
            t = await self._travail_vise(appel, appareil_id, args, statuts=statuts)
            texte = {"pause": "Mettre en pause", "resume": "Reprendre", "cancel": "Annuler"}[verbe]
            return {"travail_id": t["id"]}, f"{texte} le travail « {(t.get('titre') or t['id'])[:80]} »"
        if nom == "benchmark.start":
            modele = await self._modele_du_banc(appel, args.get("modele_dit") or "")
            return {"suite": args["suite"], "modele": modele}, \
                f"Lancer {args['suite']} sur {modele}"
        if nom == "benchmark.cancel":
            code, corps = await appel("GET", f"{V1}/models/benchmark-suite/active", None)
            actif = (corps or {}).get("active") if code == 200 else None
            run_id = actif.get("run_id") if isinstance(actif, dict) else actif
            if not run_id:
                raise ErreurCommande("aucun banc en cours")
            return {"run_id": run_id}, f"Annuler le banc {str(run_id)[:8]}"
        if nom in ("approval.accept", "approval.reject"):
            approval_id = args.get("approval_id") or ""
            if not approval_id:
                code, corps = await appel("GET", f"{V1}/security/approvals?status=pending", None)
                attente = corps if code == 200 and isinstance(corps, list) else []
                if len(attente) != 1:
                    raise ErreurCommande(
                        "aucune demande en attente" if not attente else
                        f"{len(attente)} demandes en attente : choisis-la dans la liste")
                approval_id = attente[0].get("approval_id") or attente[0].get("id")
                description = attente[0].get("description") or attente[0].get("action_type") or ""
            else:
                description = ""
            verbe = "Accorder (cette action, une fois)" if nom == "approval.accept" else "Refuser"
            return {"approval_id": approval_id}, f"{verbe} : {description or approval_id}"
        raise ErreurCommande(f"commande {nom} sans préparation")

    async def _preparer_tache(self, appel: Appel, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        from backend.jarvis.reglages import recettes

        recette = recettes().get(str(args.get("recette") or ""))
        objectif = str(args.get("objectif") or "").strip()
        if recette is None or not objectif:
            raise ErreurCommande("recette inconnue ou objectif vide")
        prepare = {"recette": args["recette"], "objectif": objectif, "chemin": "", "projet_id": ""}
        libelle = f"{recette['libelle']} : {objectif}"
        dit = normaliser(str(args.get("projet") or ""))
        souple = recette.get("projet_si_nomme")
        if not recette.get("projet_requis") and not dit and not souple:
            return prepare, libelle
        code, corps = await appel("GET", f"{V1}/projects", None)
        projets = corps.get("projects", corps) if isinstance(corps, dict) else corps
        connus = projets if code == 200 and isinstance(projets, list) else []
        vises = _projets_proches(dit, connus, normaliser(str(args.get("phrase") or "")))
        if souple and len(vises) != 1:
            return prepare, libelle
        if len(vises) != 1:
            noms = ", ".join(str(p.get("name")) for p in connus[:5]) or "aucun"
            raise ErreurCommande(f"je ne trouve pas ce projet. Projets connus : {noms}")
        projet = await self._projet_vise(appel, vises[0]["id"])
        prepare.update(chemin=projet["root_path"], projet_id=projet["id"])
        return prepare, f"{libelle}, sur le projet {projet['name']}"

    def prendre(self, proposition_id: str, appareil_id: str) -> Proposition:
        with self._lock:
            p = self._propositions.get(proposition_id)
            # Un autre appareil ne confirme pas ce que celui-ci a demandé.
            if p is None or p.appareil_id != appareil_id:
                raise ErreurCommande("proposition inconnue ou déjà utilisée")
            del self._propositions[proposition_id]
        if self._horloge() > p.expire_a:
            raise ErreurCommande("proposition expirée")
        return p

    # ── Exécuter ───────────────────────────────────────────────────────

    async def executer(self, appel: Appel, appareil_id: str, portees: tuple[str, ...],
                       nom: str, args: dict[str, Any]) -> Resultat:
        commande = CATALOGUE.get(nom)
        if commande is None:
            return Resultat(False, f"Commande inconnue : {nom}.", nom)
        if commande.portee not in portees:
            return Resultat(False, f"Cet appareil n'a pas la portée « {commande.portee} ».", nom)
        try:
            return await self._executer(appel, appareil_id, nom, args)
        except ErreurCommande as exc:
            return Resultat(False, str(exc).capitalize() + ".", nom)

    async def _executer(self, appel: Appel, appareil_id: str, nom: str,
                        args: dict[str, Any]) -> Resultat:
        memoire = self._memoire(appareil_id)

        def refus(code: int, corps: Any) -> ErreurCommande:
            detail = corps.get("detail") or corps.get("error") if isinstance(corps, dict) else None
            return ErreurCommande(f"refusé ({code}) : {detail or corps}")

        if nom == "system.status":
            return await self._etat_systeme(appel, nom)
        if nom in ("jarvis.tache", "jarvis.annuler"):
            return await self._executer_tache(nom, args)
        if nom == "cockpit.agir":
            from backend.jarvis import gestes

            fait, dit = await gestes.faire(str(args.get("action") or ""), dict(args.get("params") or {}))
            return Resultat(fait, gestes.dit_fait(str(args.get("action") or ""), dit) if fait else f"Ça n'a pas marché : {dit}.", nom)
        if nom == "runtime.models":
            code, corps = await appel("GET", f"{V1}/runtime/resources/loaded-models", None)
            if code != 200:
                raise refus(code, corps)
            noms = [m.get("name") for m in corps.get("models", []) if m.get("name")]
            from backend.jarvis.reglages import reglages
            from backend.voice.omni import serveur_cerveau, serveur_voix

            # La route les compte depuis le 2026-12-23 ; relu ici pour un modèle qu'elle nommerait autrement, sans doublon.
            for gerant, cle in ((serveur_voix, "omni"), (serveur_cerveau, "cerveau")):
                if gerant().charge and str(reglages()[cle]["modele"]) not in noms:
                    noms.append(str(reglages()[cle]["modele"]))
            # « Aucun » seul se lisait comme une panne quand un message
            # suivant obtenait quand même une réponse : un rôle charge son
            # modèle à la demande (llama-server, un modèle à la fois).
            message = ((_modeles_charges(noms)) if noms else
                       "Aucun modèle sur la carte pour l'instant : le prochain message "
                       "chargera celui de son rôle.")
            return Resultat(True, message, nom, {"models": corps.get("models", [])})
        if nom == "runtime.status":
            code, corps = await appel("GET", f"{V1}/system/execution-leases", None)
            if code != 200:
                raise refus(code, corps)
            baux = corps.get("actifs") or []
            message = (f"{pluriel(len(baux), 'travail utilise', 'travaux utilisent')} la carte." if baux
                       else "Personne n'utilise la carte.")
            return Resultat(True, message, nom, corps if isinstance(corps, dict) else {})

        if nom == "project.create":
            # Exécuté en interne par l'appelant (mobile/routes.py, `PROJET`),
            # comme `DECISION` pour un accord.
            code, corps = await appel("PROJET", str(args.get("nom") or ""), None)
            if code != 200 or not isinstance(corps, dict) or not corps.get("projet_id"):
                raise refus(code, corps)
            return Resultat(True, f"Projet « {corps['nom']} » créé et validé ({corps['chemin']}).",
                            nom, corps)
        if nom == "travail.create":
            objectif = str(args.get("objectif") or "").strip()
            if not objectif or not args.get("projet_id"):
                raise ErreurCommande("objectif ou projet manquant")
            code, corps = await appel("POST", f"{V1}/factory/travaux/depuis-phrase",
                                      {"phrase": objectif, "projet_id": args["projet_id"], "demarrer": True})
            if code != 200 or not isinstance(corps, dict) or not corps.get("id"):
                raise refus(code, corps)
            return Resultat(True, "Travail confié à l'Atelier : tu peux le suivre là-bas.", nom, corps)
        if nom == "mission.create":
            objectif = str(args.get("objectif") or "").strip()
            if not objectif:
                raise ErreurCommande("objectif vide")
            titre = objectif if len(objectif) <= 80 else objectif[:77] + "…"
            charge: dict[str, Any] = {"title": titre, "description": objectif, "objective": objectif}
            if args.get("projet_id"):
                # Les deux liens, comme le Cockpit : `project_id` pour les
                # outils de fichier, `local_path` pour l'admission d'Aegis.
                charge.update(project_id=args["projet_id"], local_path=args.get("chemin") or "")
            code, corps = await appel("POST", f"{V1}/missions", charge)
            if code != 200 or not isinstance(corps, dict) or not corps.get("mission_id"):
                raise refus(code, corps)
            memoire.mission_id = corps["mission_id"]
            n = corps.get("nodes") or 0
            return Resultat(True, f"Mission créée. {pluriel(n, 'tâche')}. "
                                  "En attente de démarrage.", nom, corps)
        if nom == "mission.status":
            m = await self._mission_visee(appel, appareil_id, args, statuts=_ACTIVES_MISSION + (
                "completed", "failed", "cancelled"))
            code, corps = await appel("GET", f"{V1}/missions/{m['mission_id']}/progress", None)
            p = corps if code == 200 and isinstance(corps, dict) else {}
            memoire.mission_id = m["mission_id"]
            message = (f"Mission « {m.get('title')} » : {etat(m.get('status'))}, "
                       f"{p.get('completed', 0)} sur {pluriel(p.get('total', m.get('nodes', 0)) or 0, 'tâche')}"
                       + (f", {p['failed']} en échec" if p.get("failed") else "") + ".")
            return Resultat(True, message, nom, {"mission": m, "progress": p})
        if nom in ("mission.start", "mission.pause", "mission.resume", "mission.cancel"):
            mission_id = str(args.get("mission_id") or "")
            if not mission_id:
                raise ErreurCommande("mission non précisée")
            verbe = nom.split(".")[1]
            # `detache` : la marche continue sous le pilote de mission ; un
            # téléphone ne tient pas une requête ouverte pendant des minutes.
            suffixe = "?detache=true" if verbe == "start" else ""
            code, corps = await appel("POST", f"{V1}/missions/{mission_id}/{verbe}{suffixe}", None)
            if code != 200 or (isinstance(corps, dict) and corps.get("error")):
                raise refus(code, corps)
            memoire.mission_id = mission_id
            texte = {"start": "Mission démarrée", "pause": "Mission en pause",
                     "resume": "Mission reprise", "cancel": "Mission annulée"}[verbe]
            return Resultat(True, f"{texte}.", nom,
                            corps if isinstance(corps, dict) else {})

        if nom == "travail.status":
            t = await self._travail_vise(appel, appareil_id, args, statuts=_TRAVAIL_TOUS)
            memoire.travail_id = t["id"]
            return Resultat(True, f"Travail « {(t.get('titre') or '')[:80]} » : {etat(t.get('statut'))}.",
                            nom, {"travail": t})
        if nom in ("travail.pause", "travail.resume", "travail.cancel"):
            travail_id = str(args.get("travail_id") or "")
            if not travail_id:
                raise ErreurCommande("travail non précisé")
            verbe = {"pause": "pause", "resume": "reprendre", "cancel": "annuler"}[nom.split(".")[1]]
            code, corps = await appel("POST", f"{V1}/factory/travaux/{travail_id}/{verbe}", None)
            if code != 200:
                raise refus(code, corps)
            memoire.travail_id = travail_id
            texte = {"pause": "Travail mis en pause", "reprendre": "Travail repris",
                     "annuler": "Travail annulé"}[verbe]
            return Resultat(True, texte + ".", nom, corps if isinstance(corps, dict) else {})

        if nom == "benchmark.start":
            code, corps = await appel("POST", f"{V1}/models/benchmark-suite/reconnues/runs",
                                      {"suite": args.get("suite"), "model": args.get("modele")})
            if code != 200 or not isinstance(corps, dict) or not corps.get("success"):
                raise refus(code, corps)
            memoire.run_id = corps.get("run_id", "")
            return Resultat(True, f"Banc {args.get('suite')} lancé sur {args.get('modele')}.",
                            nom, corps)
        if nom == "benchmark.status":
            code, corps = await appel("GET", f"{V1}/models/benchmark-suite/active", None)
            if code != 200:
                raise refus(code, corps)
            actif = corps.get("active")
            return Resultat(True, "Aucun banc en cours." if not actif else
                            f"Banc en cours : {actif if isinstance(actif, str) else actif.get('run_id')}.",
                            nom, corps)
        if nom == "benchmark.cancel":
            run_id = str(args.get("run_id") or "")
            code, corps = await appel("POST", f"{V1}/models/benchmark-suite/runs/{run_id}/cancel", None)
            if code != 200 or not isinstance(corps, dict) or not corps.get("success"):
                raise refus(code, corps)
            return Resultat(True, "Banc annulé.", nom, corps)

        if nom == "approval.list":
            code, corps = await appel("GET", f"{V1}/security/approvals?status=pending", None)
            if code != 200:
                raise refus(code, corps)
            attente = corps if isinstance(corps, list) else []
            if len(attente) == 1:
                memoire.approval_id = attente[0].get("approval_id") or attente[0].get("id") or ""
            message = ("Aucune demande en attente." if not attente else
                       f"{pluriel(len(attente), 'demande')} en attente.")
            return Resultat(True, message, nom, {"approvals": attente})
        if nom in ("approval.accept", "approval.reject"):
            approval_id = str(args.get("approval_id") or "")
            if not approval_id:
                raise ErreurCommande("demande non précisée")
            # Le seul appel que la matrice de l'appareil n'ouvrirait pas : la
            # route de décision accepte aussi une portée `arborescence`. La
            # méthode `DECISION` la rappelle (`routes.py`) avec un corps où
            # la portée est **forcée** à `action` — un accord exact, à usage
            # unique — et seulement après le contrôle de portée `approvals`.
            code, corps = await appel("DECISION", approval_id,
                                      {"approved": nom == "approval.accept"})
            if code != 200:
                raise refus(code, corps)
            return Resultat(True, "Demande accordée, pour cette action seulement."
                            if nom == "approval.accept" else "Demande refusée.", nom,
                            corps if isinstance(corps, dict) else {})
        raise ErreurCommande(f"commande {nom} non exécutable")

    @staticmethod
    async def _executer_tache(nom: str, args: dict[str, Any]) -> Resultat:
        from backend.jarvis.controleur import ErreurTache, controleur
        from backend.jarvis.reglages import recettes

        c = controleur()
        if nom == "jarvis.annuler":
            ok = await c.annuler(str(args.get("tache_id") or ""))
            return Resultat(ok, "J'annule la mission." if ok else "Cette mission est déjà finie.", nom)
        try:
            t = c.creer(args["recette"], args["objectif"], workspace=args.get("chemin", ""),
                        projet_id=args.get("projet_id", ""))
        except ErreurTache as exc:
            raise ErreurCommande(str(exc)) from exc
        file_avant = c.en_vie() is not None
        c.lancer(t)
        duree = recettes()[t.recette].get("duree")
        return Resultat(True, ("Une mission tourne déjà : celle-ci partira ensuite." if file_avant else
                               f"C'est parti{f', compte {duree}' if duree else ''}. "
                               "Tu peux continuer à me parler pendant que je travaille."),
                        nom, {"tache_id": t.id})

    async def _etat_systeme(self, appel: Appel, nom: str) -> Resultat:
        """La situation du Cockpit (`/cockpit/overview`) plutôt que les
        statuts bruts : elle seule distingue ce qui avance de ce qui a été
        interrompu (voir `_interrompues`)."""
        morceaux: list[str] = []
        donnees: dict[str, Any] = {}
        code, corps = await appel("GET", f"{V1}/runtime/resources/loaded-models", None)
        if code == 200:
            noms = [m.get("name") for m in corps.get("models", []) if m.get("name")]
            donnees["models"] = corps.get("models", [])
            morceaux.append(_modeles_charges(noms) if noms else "Aucun modèle chargé")
        code, corps = await appel("GET", f"{V1}/cockpit/overview?recentes=0", None)
        if code == 200 and isinstance(corps, dict):
            compte = corps.get("compte") or {}
            actives, interrompues = compte.get("actives", 0), compte.get("interrompues", 0)
            donnees["compte"] = compte
            morceaux.append(f"{pluriel(actives, 'travail', 'travaux')} en cours" if actives else "rien ne tourne")
            if interrompues:
                morceaux.append(f"{pluriel(interrompues, 'interrompu')}, à reprendre ou à annuler")
        code, corps = await appel("GET", f"{V1}/security/approvals?status=pending", None)
        if code == 200 and isinstance(corps, list) and corps:
            donnees["approvals"] = len(corps)
            morceaux.append(f"{pluriel(len(corps), 'accord')} à donner ou à refuser")
        if not morceaux:
            return Resultat(False, "État indisponible pour cet appareil.", nom)
        return Resultat(True, ". ".join(m[0].upper() + m[1:] for m in morceaux) + ".", nom, donnees)

_pilote: Optional[Pilote] = None


def pilote() -> Pilote:
    global _pilote
    if _pilote is None:
        _pilote = Pilote()
    return _pilote
