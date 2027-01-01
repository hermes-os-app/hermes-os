"""Autorité d'exécution canonique — `ExecutionLease` (§9.1, 2026-09-28).

## La question que personne ne posait

Quatre composants se partageaient la décision d'exécution, chacun
répondant à une question différente : `AdaptiveRouter`/`ModelRouter`
(quel modèle), l'arbitrage RAL (quel runtime), `ModelRuntimeBroker` (quel
réglage servi), `ResourceManager` (combien de tâches tiennent). Aucun ne
répondait à la seule qui compte au moment de lancer : **ai-je le droit
d'occuper la carte, maintenant, avec ce modèle ?**

Mesuré dans le code le 2026-09-28 :

- seul le chemin Mission prenait un `ModelLease` ; l'Assistant, le
  reranker, l'OCR, Studio, le décomposeur de plans, les agents du registre
  démarraient une inférence sans rien retenir ;
- `LlamaServerManager.ensure` bascule le processus unique dès qu'on lui
  demande un autre profil, **sans savoir si quelqu'un s'en sert** : un tour
  de chat sur un autre rôle tuait le modèle d'une mission en pleine
  inférence, et la mission voyait « connexion perdue » ;
- une mission dont le modèle était déjà résident (laissé par le chat)
  demandait sa pleine empreinte au compteur physique qui la portait déjà :
  refus certain, attente, puis échec — alors que rien n'avait à charger.

## Ce que ce module est, et ce qu'il n'est pas

Une **composition**, pas un cinquième décideur (HOS-242/243/244) :

    décision de modèle (déjà prise)   ← ModelRouter, AdaptiveRouter+arbitrer, ou l'appelant
      └─ réglage servi                ← ModelRuntimeBroker (moteur, KV, fenêtre servie)
           └─ réservation             ← ResourceManager, seule vérité de capacité (HOS-259)
                └─ ExecutionLease     ← ici : le tout, plus le droit sur llama-server

Il ne choisit jamais de modèle, ne lit jamais la carte, ne calcule aucune
capacité. Ce qu'il ajoute, et que personne ne tenait : le **registre des
baux actifs**, qui interdit de basculer llama-server sous un bail vivant,
et qui sait qu'un modèle déjà résident n'a rien à réserver de plus.

## « Clos quand plus aucun chemin ne démarre sans bail »

Les deux clients de moteur (`LlamaCppClient`, `OllamaClient`) passent par
`sous_bail` avant toute inférence. Un appel déjà couvert par un bail
explicite le partage ; un appel qui n'en a pas en reçoit un **implicite**,
compté par source. Les implicites ne sont pas une faute — c'est le filet —
mais leur compteur (`/api/v1/system/execution-leases`) dit quels chemins
n'ont pas encore déclaré leur décision. Hermes Agent (sous-processus) est
couvert par le bail explicite que `RealTaskExecutor` prend pour lui.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading
import time
import uuid
from collections import Counter, deque
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any, AsyncIterator, Callable, Iterator, Optional

logger = logging.getLogger("hermes_os.runtime.execution_lease")

_GIO = 1024 ** 3

#: Moteurs qui n'occupent pas la carte : rien à réserver, rien à basculer.
_HORS_CARTE = frozenset({"openrouter", "cloud"})


class BailRefuse(RuntimeError):
    """Le bail n'a pas pu être accordé : la carte ou llama-server est tenu,
    et l'attente a expiré. Le message dit par qui — un refus anonyme
    renverrait l'opérateur chercher la cause dans les journaux."""


class BailOccupe(BailRefuse):
    """Refus **transitoire** : llama-server sert un autre profil sous un
    bail vivant. Le modèle demandé tiendrait ; il n'a simplement pas son
    tour. Distinct d'un refus de réservation (la carte ne le porterait
    pas), parce que la bonne réponse diffère : attendre, pas changer de
    modèle (`task_executor`, 2026-10-07)."""

    def __init__(self, message: str, *, tenant_source: str = "") -> None:
        super().__init__(message)
        self.tenant_source = tenant_source


@dataclass(frozen=True)
class ExecutionLease:
    """Tout ce qu'une exécution a obtenu, en un seul objet relisible.

    `reservation` dit **pourquoi** `allocation_id` est vide quand il l'est —
    un vide non qualifié se lirait « rien retenu » là où le modèle est
    peut-être résident, partagé ou hors carte :

    - ``réservée``  : une allocation `ResourceManager` porte ce bail ;
    - ``résident``  : llama-server sert déjà ce profil, le compteur physique
      porte ses octets — les réserver une seconde fois ferait refuser ce
      qui tient ;
    - ``partagée``  : un autre bail actif tient le même profil ;
    - ``hors_carte``: moteur distant, la carte n'est pas concernée ;
    - ``non_estimée``: aucune empreinte déclarée pour ce tag — l'admission
      est un no-op, exactement comme avant ce module, mais c'est dit ;
    - ``sans_gestionnaire`` : aucun `ResourceManager` configuré (tests,
      outils hors backend) ;
    - ``refusée_servie`` : la politique d'admission a dit non, et
      l'appelant a demandé d'être servi quand même (``si_refus="servir"``) —
      le chat et le filet implicite, qui tournaient sans aucune admission
      avant ce module. Le bail tient toujours llama-server ; le refus est
      compté et visible, jamais avalé ;
    - ``en_admission`` : le bail est inscrit (il tient déjà llama-server)
      et sa réservation est en cours.
    """

    lease_id: str
    source: str
    model: str
    runtime_id: str
    task_type: str = ""
    role: str = ""
    num_ctx: Optional[int] = None
    served_context: Optional[int] = None
    decideur: str = "appelant"
    raison: str = ""
    politique: dict[str, Any] = field(default_factory=dict)
    reservation: str = "sans_gestionnaire"
    allocation_id: Optional[str] = None
    resource_bytes: Optional[int] = None
    reglage: dict[str, Any] = field(default_factory=dict)
    reasoning_effort: Optional[str] = None
    reasoning_budget_tokens: Optional[int] = None
    implicite: bool = False
    accorde_a: float = 0.0
    attente_s: float = 0.0
    #: Le `ModelLease` du courtier — gardé pour sa libération, pas exposé.
    model_lease: Any = field(default=None, repr=False, compare=False)

    @property
    def cle(self) -> tuple[str, str, Optional[int]]:
        return (self.runtime_id, self.model, self.served_context)

    @property
    def admitted(self) -> bool:
        return self.allocation_id is not None

    def to_dict(self) -> dict[str, Any]:
        data = {k: v for k, v in asdict(self).items() if k != "model_lease"}
        data["cle"] = list(self.cle)
        return data


# ── empreinte déclarée ──────────────────────────────────────────────────

def empreintes_par_tag(roles: Optional[dict[str, Any]] = None) -> dict[str, float]:
    """Le **pire cas** déclaré de chaque tag (A-18), maximum des rôles qui
    le partagent. Extrait de `service_registry._make_task_executor`, qui le
    calculait pour lui seul : l'Assistant et les baux implicites ont besoin
    du même chiffre, et deux copies divergent au premier rôle ajouté.

    `vram_gb_max` d'abord : `/v1` ne transporte pas `num_ctx`, l'admission
    ne sait donc pas quelle fenêtre sera servie (CLAUDE.md, A-18/HOS-261).
    """
    catalogue: dict[str, Any] = {}
    if roles is None:
        from backend.core.config import load_models_config

        config = load_models_config() or {}
        roles = config.get("roles", {})
        catalogue = config.get("llamacpp") or {}
    empreintes: dict[str, float] = {}
    for role in (roles or {}).values():
        if isinstance(role, dict) and role.get("model") and role.get("vram_gb"):
            tag = role["model"]
            pire = float(role.get("vram_gb_max") or role["vram_gb"])
            empreintes[tag] = max(pire, empreintes.get(tag, 0.0))
    # Un modèle llama.cpp est chargé au plafond de son tag (`resolve_profile`, 2026-10-22), et le
    # `vram_gb` du catalogue est mesuré à ce plafond. Le chiffre d'un rôle à fenêtre réduite le
    # sous-estime désormais (`resume_fond` : 0,0 déclaré pour lfm2.5-2.6b, 5,8 Gio chargé à 128 000).
    for tag, entree in (catalogue or {}).items():
        if isinstance(entree, dict) and entree.get("vram_gb"):
            empreintes[tag] = max(float(entree["vram_gb"]), empreintes.get(tag, 0.0))
    return empreintes


# ── observation et éviction de llama-server ────────────────────────────

def _profil_resident() -> Optional[tuple[str, int]]:
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    profil = get_llamacpp_server_manager().current_profile
    return (profil.tag, int(profil.context)) if profil is not None else None


def vram_liberable_octets(
    resident: Optional[Callable[[], Optional[tuple[str, int]]]] = None,
    empreintes: Optional[dict[str, float]] = None,
) -> int:
    """Ce que basculer llama-server rendrait à la carte : l'empreinte
    déclarée du profil qu'il sert, 0 s'il ne sert rien.

    llama-server ne sert qu'un modèle, et l'admission l'arrête avant de
    réserver un autre profil (`_reserver`). Un routeur qui lit la VRAM
    libre *avec* ce modèle résident raisonne donc sur une carte plus
    pleine qu'elle ne le sera. Mesuré le 2026-10-07 : après la description
    des images jointes, le modèle vision (13,41 Gio) restait résident, le
    routeur voyait ~2 Gio libres, et toute la mission « site vitrine »
    partait sur lfm2.5-2.6b — qui a affirmé avoir créé quatre fichiers
    dont aucun n'existait.

    Une estimation (le besoin déclaré, A-18), comparée aux besoins déclarés
    des candidats : la même arithmétique des deux côtés. L'admission, elle,
    reste juge, sur le compteur physique après éviction.
    """
    try:
        profil = (resident or _profil_resident)()
    except Exception:  # noqa: BLE001 — sans profil lisible, rien à rendre
        return 0
    if profil is None:
        return 0
    empreinte = (empreintes if empreintes is not None else empreintes_par_tag()).get(profil[0])
    return int(empreinte * 1024 ** 3) if empreinte else 0


def _executer(coro_factory: Callable[[], Any]) -> Any:
    """Exécute une coroutine depuis du code synchrone, qu'une boucle tourne
    ou non dans ce fil — `accorder` est appelé depuis le fil d'un
    exécuteur comme depuis `asyncio.to_thread`."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    resultat: dict[str, Any] = {}

    def _fil() -> None:
        try:
            resultat["valeur"] = asyncio.run(coro_factory())
        except BaseException as exc:  # pragma: no cover - relayé ci-dessous
            resultat["erreur"] = exc

    fil = threading.Thread(target=_fil, name="bail-eviction", daemon=True)
    fil.start()
    fil.join()
    if "erreur" in resultat:
        raise resultat["erreur"]
    return resultat.get("valeur")


def _arreter_llama_server() -> None:
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager

    manager = get_llamacpp_server_manager()
    _executer(manager.stop)


# ── l'ordonnanceur ─────────────────────────────────────────────────────

#: Le bail explicite de la requête en cours — posé par `porter`, lu par
#: `sous_bail`. Sans lui, un appel servi sous son propre bail mais avec une
#: fenêtre calculée autrement se verrait en conflit avec lui-même.
_bail_courant: contextvars.ContextVar[Optional[ExecutionLease]] = contextvars.ContextVar(
    "hermes_bail_courant", default=None)


#: Vrai pendant qu'une demande tapée par l'opérateur réserve la carte. Une variable de contexte et non la `source` : le chat du
#: Studio passe par un bail implicite, qui porte le nom du client et pas celui de l'écran.
_DEMANDE_DE_L_OPERATEUR: contextvars.ContextVar[bool] = contextvars.ContextVar("demande_de_l_operateur", default=False)


@contextmanager
def pour_l_operateur() -> Iterator[None]:
    """L'opérateur attend devant l'écran : une conversation vocale silencieuse lui rend la carte.

    Nuit du 2026-12-30 : Jarvis écoutait encore sur le téléphone, micro ouvert et muet, et le chat a été refusé deux fois en moins
    d'un dixième de seconde. « La voix gagne » vaut quand quelqu'un parle."""
    jeton = _DEMANDE_DE_L_OPERATEUR.set(True)
    try:
        yield
    finally:
        _DEMANDE_DE_L_OPERATEUR.reset(jeton)


class CanonicalExecutionScheduler:
    """Le point d'entrée unique qui rend un `ExecutionLease` (§9.1)."""

    #: Historique relisible depuis le Runtime Center, borné.
    RECENTS = 50
    #: Ce qu'on laisse à la carte pour se vider après avoir arrêté llama-server.
    CARTE_QUI_SE_VIDE_S = 5.0

    def __init__(
        self,
        resource_manager: Any = None,
        *,
        empreinte_gb: Optional[Callable[[str], Optional[float]]] = None,
        resident: Optional[Callable[[], Optional[tuple[str, int]]]] = None,
        evincer: Optional[Callable[[], None]] = None,
        attente_s: float = 30.0,
        sondage_s: float = 0.5,
    ) -> None:
        from backend.runtime.model_runtime_broker import ModelRuntimeBroker

        self._resource_manager = resource_manager
        self._broker = ModelRuntimeBroker(resource_manager=resource_manager)
        self._empreinte_gb = empreinte_gb
        self._resident = resident or _profil_resident
        self._evincer = evincer or _arreter_llama_server
        #: Ceux qui occupent la carte sans y faire tourner d'inférence et peuvent rendre leur place sur refus (la voix
        #: quand personne n'écoute). Chacun rend `True` s'il a libéré quelque chose.
        self.cedants: list[Callable[[], bool]] = []
        #: Jarvis ouvert mais silencieux : il raccroche pour l'opérateur (`pour_l_operateur`), jamais pour un travail de fond.
        self.raccrocheurs: list[Callable[[], bool]] = []
        self._attente_s = attente_s
        self._sondage_s = sondage_s
        self._cond = threading.Condition()
        self._actifs: dict[str, ExecutionLease] = {}
        #: Les baux prêtés le temps d'un outil (`ceder`), ou à la voix (`preter_a_la_voix`, réservation rendue).
        self._cedes: dict[str, ExecutionLease] = {}
        #: Depuis quand Jarvis attend la carte (décision Q13 : la voix passe avant la Factory) ; `None` sinon.
        self._voix_demandee_depuis: Optional[float] = None
        self._recents: deque[dict[str, Any]] = deque(maxlen=self.RECENTS)
        self._refus: deque[dict[str, Any]] = deque(maxlen=20)
        #: Les demandes qui attendent que llama-server se libère : elles n'ont pas encore de bail, l'écran les nomme.
        self._en_attente: dict[str, dict[str, Any]] = {}
        self._par_source: Counter[str] = Counter()
        self._par_reservation: Counter[str] = Counter()
        self._evictions = 0
        #: Dernier accord ou dernière libération d'un bail llama.cpp — ce que
        #: le déchargement après inactivité lit (`dechargement_inactif.py`).
        self._derniere_activite_llamacpp = time.monotonic()

    @property
    def resource_manager(self) -> Any:
        return self._resource_manager

    # ── lecture ────────────────────────────────────────────────────────

    def _empreinte(self, model: str) -> Optional[float]:
        if self._empreinte_gb is not None:
            try:
                return self._empreinte_gb(model)
            except Exception:
                logger.debug("empreinte illisible pour %s", model, exc_info=True)
                return None
        return empreintes_par_tag().get(model)

    def _resident_sur(self) -> Optional[tuple[str, int]]:
        try:
            return self._resident()
        except Exception:
            logger.debug("profil résident illisible", exc_info=True)
            return None

    def cle_pour(self, model: str, num_ctx: Optional[int],
                 runtime_id: Optional[str] = None) -> tuple[str, str, Optional[int]]:
        """La clé qu'un bail sur ce modèle porterait — moteur et fenêtre
        servie résolus par le courtier, jamais recalculés ici."""
        lease = self._broker.lease_for_task(model=model, num_ctx=num_ctx,
                                            runtime_id=runtime_id)
        servi = lease.served_context if lease.served_context is not None else num_ctx
        return (lease.runtime_id, model, servi)

    def couvre(self, cle: tuple[str, str, Optional[int]]) -> bool:
        with self._cond:
            return any(b.cle == cle for b in self._actifs.values())

    def tient(self, model: str) -> list[ExecutionLease]:
        """Les baux actifs qui tiennent ce tag, quel que soit le profil."""
        with self._cond:
            return [b for b in self._actifs.values() if b.model == model]

    def llama_server_tenu(self) -> Optional[ExecutionLease]:
        with self._cond:
            return next((b for b in self._actifs.values()
                         if b.runtime_id == "llamacpp"), None)

    def _conflit(self, cle: tuple[str, str, Optional[int]]) -> Optional[ExecutionLease]:
        """Un bail actif qui tient llama-server sur un **autre** profil.

        llama-server est un processus unique (`-np 1`, `-sm none`) : le
        servir sur un autre profil, c'est arrêter celui qui tourne. Ollama
        charge plusieurs modèles côte à côte — sa limite est la VRAM, que
        la réservation tranche déjà.
        """
        if cle[0] != "llamacpp":
            return None
        return next((b for b in self._actifs.values()
                     if b.runtime_id == "llamacpp" and b.cle != cle), None)

    def _voix_ecoute(self) -> bool:
        with self._cond:
            return any(b.source == "jarvis_voix" for b in self._actifs.values())

    # ── accorder / libérer ─────────────────────────────────────────────

    def accorder(
        self,
        *,
        source: str,
        model: str = "",
        num_ctx: Optional[int] = None,
        task_type: str = "",
        decision: Any = None,
        decideur: str = "appelant",
        raison: str = "",
        politique: Optional[dict[str, Any]] = None,
        runtime_id: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        reasoning_budget_tokens: Optional[int] = None,
        resource_bytes: Optional[int] = None,
        model_lease: Any = None,
        reserver: Optional[Callable[[Any], Any]] = None,
        attente_s: Optional[float] = None,
        implicite: bool = False,
        si_refus: str = "refuser",
    ) -> ExecutionLease:
        """Rend un bail, ou lève `BailRefuse`. Bloquant : depuis du code
        asynchrone, passer par `accorder_async`.

        ``decision`` (une `RoutingDecision`) est reprise telle quelle quand
        l'appelant en a une — rôle, raison, réglage de raisonnement ne sont
        jamais redéduits ; ``model_lease``, un `ModelLease` déjà construit
        par l'appelant, l'est de même.

        ``reserver`` remplace l'étape de réservation par celle de
        l'appelant — `RealTaskExecutor` y garde son attente d'admission et
        son éviction HOS-072. Il reçoit le `ModelLease`, rend le `ModelLease`
        admis, ou ``None`` s'il n'y a rien à réserver. Il n'est appelé que
        si une réservation neuve est nécessaire : ni pour un profil déjà
        résident, ni pour un profil qu'un autre bail tient déjà.
        ``si_refus`` : ``"refuser"`` (défaut, missions) lève `BailRefuse`
        quand la réservation est refusée ; ``"servir"`` rend un bail
        ``refusée_servie``. Mesuré le 2026-09-28 : 0,30 Gio occupés au repos
        laissaient 14,09 Gio sous l'ancien seuil de 90 %, moins que
        `standard` (14,21) — imposer l'admission au chat l'aurait rendu
        inutilisable alors qu'il tient physiquement sur la carte. Le seuil
        est passé à 95 %, puis à la carte entière le 2026-12-27 (décisions de
        l'opérateur) ; le chat reste servi sur refus, parce que l'occupation au repos varie.
        """
        debut = time.monotonic()
        delai = self._attente_s if attente_s is None else attente_s
        if model_lease is not None:
            model = model_lease.decision.model
            num_ctx = model_lease.decision.num_ctx
        elif decision is not None:
            model_lease = self._broker.from_decision(
                decision, request_source=source, runtime_id=runtime_id)
            model = decision.model
            num_ctx = decision.num_ctx
        else:
            model_lease = self._broker.lease_for_task(
                model=model, task_type=task_type, num_ctx=num_ctx,
                request_source=source, reasoning_effort=reasoning_effort,
                reasoning_budget_tokens=reasoning_budget_tokens,
                runtime_id=runtime_id)
        rd = model_lease.decision
        bail = ExecutionLease(
            lease_id=uuid.uuid4().hex[:12],
            source=source, model=model, runtime_id=model_lease.runtime_id,
            task_type=task_type or rd.task_type or "",
            role=rd.role or "", num_ctx=num_ctx,
            # La fenêtre servie quand le catalogue la connaît ; sinon la
            # demandée — deux fenêtres différentes restent deux profils.
            served_context=(model_lease.served_context
                            if model_lease.served_context is not None else num_ctx),
            decideur=decideur, raison=raison or rd.reason or "",
            politique=dict(politique or {}),
            reglage={k: getattr(model_lease, k) for k in (
                "ctk", "ctv", "device", "flash_attn", "gpu_layers", "slots")
                if getattr(model_lease, k) is not None},
            reasoning_effort=model_lease.reasoning_effort,
            reasoning_budget_tokens=model_lease.reasoning_budget_tokens,
            implicite=implicite, model_lease=model_lease,
            reservation="en_admission",
        )

        # Avant tout le reste : pendant une réservation du Studio, un travail de fond ne prend pas la carte, même libre.
        from backend.runtime.planning_carte import refus_de_fond

        promise = "" if bail.runtime_id in _HORS_CARTE else refus_de_fond(source)
        if promise:
            self._noter_refus(bail, promise)
            raise BailOccupe(f"{model or source} : {promise}", tenant_source="studio:réservation")

        # 1. Le droit sur llama-server — attendre qu'aucun bail ne tienne
        #    un autre profil, puis s'inscrire **sous le même verrou** pour
        #    qu'aucune admission concurrente ne passe le même contrôle.
        with self._cond:
            fin, demande_a = debut + delai, time.time()
            while True:
                tenant = self._conflit(bail.cle)
                if tenant is None:
                    self._en_attente.pop(bail.lease_id, None)
                    break
                self._en_attente[bail.lease_id] = {"source": source, "tenant": tenant.source, "depuis": demande_a}
                reste = fin - time.monotonic()
                if reste <= 0:
                    self._en_attente.pop(bail.lease_id, None)
                    self._noter_refus(bail, f"llama-server tenu par {tenant.source} "
                                            f"({tenant.model}, bail {tenant.lease_id})")
                    raise BailOccupe(
                        f"{model} : llama-server sert {tenant.model} pour "
                        f"« {tenant.source} » (bail {tenant.lease_id}) — le "
                        f"basculer interromprait cette exécution ; attente de "
                        f"{delai:.0f} s expirée", tenant_source=tenant.source)
                self._cond.wait(timeout=min(reste, self._sondage_s * 4))
            partage = any(b.cle == bail.cle for b in self._actifs.values())
            self._actifs[bail.lease_id] = bail
            if bail.runtime_id == "llamacpp":
                self._derniere_activite_llamacpp = time.monotonic()

        # 2. La réservation — hors verrou : elle peut attendre la carte.
        try:
            # Servi de toute façon sur refus : attendre la carte ne ferait
            # que retarder la réponse — une seule tentative.
            fin_reservation = time.monotonic() if si_refus == "servir" else debut + delai
            bail = self._reserver(bail, partage=partage, resource_bytes=resource_bytes,
                                  reserver=reserver, fin=fin_reservation)
        except BailRefuse as exc:
            # « Servir quand même » suppose un modèle qui tient physiquement. Pas à côté de la voix : un lourd
            # déborderait sans erreur, dix fois plus lent, et ferait bégayer Omni (D4).
            if si_refus != "servir" or self._conflit(bail.cle) is not None or self._voix_ecoute():
                with self._cond:
                    self._actifs.pop(bail.lease_id, None)
                    self._cond.notify_all()
                if self._voix_ecoute() and _DEMANDE_DE_L_OPERATEUR.get():
                    raise BailRefuse("Hermes est en pleine conversation vocale et garde la carte. Attends la fin de sa réponse ou ferme-le, "
                                     "puis renvoie ton message.") from exc
                raise
            from dataclasses import replace as _remplacer

            logger.warning("bail %s servi sans réservation : %s", bail.lease_id, exc)
            with self._cond:
                if self._refus:
                    self._refus[0]["servi_quand_meme"] = True
            bail = _remplacer(bail, reservation="refusée_servie")
        except BaseException:
            with self._cond:
                self._actifs.pop(bail.lease_id, None)
                self._cond.notify_all()
            raise

        from dataclasses import replace

        bail = replace(bail, accorde_a=time.time(),
                       attente_s=round(time.monotonic() - debut, 3))
        with self._cond:
            self._actifs[bail.lease_id] = bail
            self._par_source[bail.source] += 1
            self._par_reservation[bail.reservation] += 1
            self._recents.appendleft(bail.to_dict())
        logger.info("bail %s accordé : %s/%s pour %s (%s)", bail.lease_id,
                    bail.runtime_id, bail.model, bail.source, bail.reservation)
        return bail

    def _reserver(self, bail: ExecutionLease, *, partage: bool,
                  resource_bytes: Optional[int],
                  reserver: Optional[Callable[[Any], Any]],
                  fin: float) -> ExecutionLease:
        from dataclasses import replace

        from backend.runtime.model_runtime_broker import ModelAdmissionError

        if bail.runtime_id in _HORS_CARTE:
            return replace(bail, reservation="hors_carte")
        if partage:
            return replace(bail, reservation="partagée")
        if bail.runtime_id == "llamacpp" and bail.served_context is not None:
            resident = self._resident_sur()
            if resident == (bail.model, bail.served_context):
                return replace(bail, reservation="résident")
            if resident is not None:
                # llama-server porte un autre profil, que personne ne tient
                # (le conflit a été écarté plus haut). Il s'arrêtera de
                # toute façon pour servir celui-ci : l'arrêter *avant* de
                # réserver, c'est libérer pour de vrai puis laisser le
                # compteur physique le constater — pas déduire ses octets
                # d'une estimation, ni réserver par-dessus un modèle qui
                # partira dans la seconde.
                from backend.runtime.llamacpp_catalog import list_catalog_tags, tags_sur_le_disque

                if bail.model in list_catalog_tags() and bail.model not in tags_sur_le_disque():  # rien à servir : l'autre se rechargerait pour rien (2026-12-28)
                    raise BailRefuse(f"{bail.model} n'est pas installé sur ce PC")
                logger.info("bail %s : arrêt de llama-server (%s, sans bail) "
                            "avant de servir %s", bail.lease_id, resident[0], bail.model)
                self._evincer()
                with self._cond:
                    self._evictions += 1
                # La carte se vide après la mort du processus, et son compteur se relit toutes les 2 s : une demande
                # « servie de toute façon » n'essayait qu'une fois et se voyait refuser la place qu'elle venait de libérer
                # (2026-12-28 : 11,85 Gio demandés, 3,85 libres, deux secondes après l'arrêt de Qwen4).
                fin = max(fin, time.monotonic() + self.CARTE_QUI_SE_VIDE_S)

        if reserver is not None:
            admis = reserver(bail.model_lease)
            if admis is None or getattr(admis, "allocation_id", None) is None:
                return replace(bail, reservation="non_estimée")
            return replace(bail, reservation="réservée",
                           allocation_id=admis.allocation_id,
                           resource_bytes=getattr(admis, "resource_bytes", None),
                           model_lease=admis)

        if self._resource_manager is None:
            return replace(bail, reservation="sans_gestionnaire")
        octets = resource_bytes
        if octets is None:
            gio = self._empreinte(bail.model)
            octets = int(gio * _GIO) if gio and gio > 0 else None
        if not octets:
            return replace(bail, reservation="non_estimée")

        while True:
            try:
                admis = self._broker.acquire(bail.model_lease, resource_bytes=octets)
            except ModelAdmissionError as exc:
                if bail.source not in ("jarvis_voix", "jarvis_cerveau") and any(cedant() for cedant in self.cedants):
                    fin = max(fin, time.monotonic() + self.CARTE_QUI_SE_VIDE_S)  # même retard du compteur que ci-dessus
                    continue
                if _DEMANDE_DE_L_OPERATEUR.get() and any([raccrocher() for raccrocher in list(self.raccrocheurs)]):
                    fin = max(fin, time.monotonic() + self.CARTE_QUI_SE_VIDE_S)
                    continue
                if time.monotonic() >= fin:
                    self._noter_refus(bail, str(exc))
                    raise BailRefuse(f"réservation refusée pour {bail.model!r} "
                                     f"({octets / _GIO:.2f} Gio) : {exc}") from exc
                time.sleep(self._sondage_s)
                continue
            return replace(bail, reservation="réservée",
                           allocation_id=admis.allocation_id,
                           resource_bytes=octets, model_lease=admis)

    def constater_charge(self, bail: Optional[ExecutionLease]) -> None:
        """Voir `ResourceManager.constater`. Sans gestionnaire ni réservation, il n'y a rien à constater."""
        if bail is None or bail.allocation_id is None or self._resource_manager is None:
            return
        self._resource_manager.constater(bail.allocation_id)

    def ceder(self, bail: ExecutionLease) -> None:
        """Le tenant prête llama-server le temps d'un outil. Il ne génère rien pendant
        ce temps ; seul `relais_agent.cession_du_tour` a le droit d'appeler ceci."""
        with self._cond:
            if self._actifs.pop(bail.lease_id, None) is not None:
                self._cedes[bail.lease_id] = bail
            self._cond.notify_all()

    def reprendre(self, bail: ExecutionLease, delai: float = 300.0) -> bool:
        """Rend llama-server au tenant. `False` si le tour a fini entre-temps : son
        bail a été libéré et ne doit pas renaître."""
        with self._cond:
            fin = time.monotonic() + delai
            while self._cedes.get(bail.lease_id) is bail and self._conflit(bail.cle) is not None:
                reste = fin - time.monotonic()
                if reste <= 0:
                    break
                self._cond.wait(timeout=min(reste, 1.0))
            if self._cedes.pop(bail.lease_id, None) is None:
                return False
            self._actifs[bail.lease_id] = bail
            return True

    # ── la voix d'abord (Factory v4, Q13) ──────────────────────────────

    def demander_la_carte_pour_la_voix(self, actif: bool) -> None:
        """Jarvis attend la carte (`True`) ou n'en a plus besoin (`False`). Un travail de la Factory la lui prête à la
        fin de son appel en cours (`relais_agent`), et la reprend quand ceci repasse à `False`."""
        with self._cond:
            self._voix_demandee_depuis = (self._voix_demandee_depuis or time.monotonic()) if actif else None
            self._cond.notify_all()

    def voix_demandee(self) -> bool:
        with self._cond:
            return self._voix_demandee_depuis is not None

    def carte_pretee_a_la_voix(self) -> bool:
        with self._cond:
            return any(b.reservation == "prêtée_à_la_voix" for b in self._cedes.values())

    def preter_a_la_voix(self, bail: ExecutionLease) -> None:
        """Le tenant rend sa réservation et llama-server s'arrête : la VRAM revient à la voix. Seul
        `relais_agent._ceder_la_carte_si_la_voix_attend` appelle ceci, entre deux appels du tenant.

        `ceder` ne suffisait pas : un bail cédé garde sa réservation, et Omni restait refusé faute de VRAM."""
        from dataclasses import replace as _remplacer

        with self._cond:
            courant = self._actifs.pop(bail.lease_id, None) or self._cedes.get(bail.lease_id) or bail
            self._cedes[bail.lease_id] = _remplacer(courant, allocation_id=None, reservation="prêtée_à_la_voix")
            self._cond.notify_all()
        try:
            if courant.allocation_id is not None and courant.model_lease is not None:
                self._broker.release(courant.model_lease)
        except Exception:  # pragma: no cover - gestionnaire disparu
            logger.debug("réservation de %s non rendue", bail.lease_id, exc_info=True)
        logger.info("bail %s (%s, %s) prêté à la voix : llama-server s'arrête", bail.lease_id, bail.source, bail.model)
        self._evincer()

    def reprendre_apres_la_voix(self, bail: ExecutionLease, delai: float = 30.0) -> Optional[ExecutionLease]:
        """Réserve de nouveau pour le tenant et le remet actif. `None` si son tour a fini pendant le prêt. Lève
        `BailRefuse` si la carte n'est pas libre dans `delai` (la voix encore en veille qui ne cède pas)."""
        with self._cond:
            prete = self._cedes.get(bail.lease_id)
        if prete is None:
            return None
        nouveau = self._reserver(prete, partage=False, resource_bytes=prete.resource_bytes, reserver=None,
                                 fin=time.monotonic() + delai)
        with self._cond:
            if self._cedes.pop(bail.lease_id, None) is None:
                rendu = None
            else:
                self._actifs[bail.lease_id] = nouveau
                rendu = nouveau
            self._cond.notify_all()
        if rendu is None and nouveau.allocation_id is not None and nouveau.model_lease is not None:
            self._broker.release(nouveau.model_lease)
        return rendu

    def liberer(self, bail: Optional[ExecutionLease]) -> None:
        """Ne lève jamais : une libération ratée ne doit pas masquer
        l'erreur qui a mené jusqu'ici."""
        if bail is None:
            return
        # Un bail repris après un prêt à la voix porte une nouvelle réservation : celle que tient l'ordonnanceur, pas
        # celle de l'objet que garde l'exécuteur.
        with self._cond:
            bail = self._actifs.get(bail.lease_id) or self._cedes.get(bail.lease_id) or bail
        try:
            if bail.allocation_id is not None and bail.model_lease is not None:
                self._broker.release(bail.model_lease)
        except Exception:  # pragma: no cover - gestionnaire disparu
            logger.debug("libération de %s impossible", bail.lease_id, exc_info=True)
        finally:
            with self._cond:
                self._cedes.pop(bail.lease_id, None)
                if self._actifs.pop(bail.lease_id, None) is not None and bail.runtime_id == "llamacpp":
                    self._derniere_activite_llamacpp = time.monotonic()
                self._cond.notify_all()

    def llama_server_inactif_depuis_s(self) -> Optional[float]:
        """Secondes depuis le dernier bail llama.cpp rendu ; `None` tant
        qu'un bail le tient."""
        with self._cond:
            if any(b.runtime_id == "llamacpp" for b in self._actifs.values()):
                return None
            return time.monotonic() - self._derniere_activite_llamacpp

    async def accorder_async(self, **kwargs: Any) -> ExecutionLease:
        return await asyncio.to_thread(self.accorder, **kwargs)

    @contextmanager
    def bail(self, **kwargs: Any) -> Iterator[ExecutionLease]:
        lease = self.accorder(**kwargs)
        try:
            yield lease
        finally:
            self.liberer(lease)

    # ── observabilité ──────────────────────────────────────────────────

    def _noter_refus(self, bail: ExecutionLease, raison: str) -> None:
        with self._cond:
            self._refus.appendleft({"source": bail.source, "model": bail.model,
                                    "raison": raison, "a": time.time()})

    def etat(self) -> dict[str, Any]:
        with self._cond:
            actifs = [b.to_dict() for b in self._actifs.values()]
            implicites = {s: n for s, n in self._par_source.items()
                          if s.startswith("implicite:")}
            return {
                "actifs": actifs,
                "en_attente": list(self._en_attente.values()),
                "recents": list(self._recents),
                "refus": list(self._refus),
                "par_source": dict(self._par_source),
                "par_reservation": dict(self._par_reservation),
                "implicites": implicites,
                "evictions": self._evictions,
                "gestionnaire": self._resource_manager is not None,
                "autorite": {
                    "modele": "décideur de l'appelant (ModelRouter, AdaptiveRouter+arbitrer)",
                    "reglage": "ModelRuntimeBroker",
                    "capacite": "ResourceManager",
                    "bail": "CanonicalExecutionScheduler",
                },
            }


# ── singleton de processus ─────────────────────────────────────────────

_ordonnanceur: Optional[CanonicalExecutionScheduler] = None
_verrou_singleton = threading.Lock()


def get_execution_scheduler() -> CanonicalExecutionScheduler:
    global _ordonnanceur
    with _verrou_singleton:
        if _ordonnanceur is None:
            _ordonnanceur = CanonicalExecutionScheduler()
        return _ordonnanceur


def configurer_ordonnanceur(resource_manager: Any, **kwargs: Any) -> CanonicalExecutionScheduler:
    """Appelé au démarrage avec le `ResourceManager` du conteneur — le même
    objet que l'exécuteur de missions reçoit, donc une seule vérité."""
    global _ordonnanceur
    with _verrou_singleton:
        _ordonnanceur = CanonicalExecutionScheduler(resource_manager, **kwargs)
        return _ordonnanceur


#: La vraie fonction, pour les tests qui vérifient le branchement de
#: démarrage — la suite neutralise `configurer_ordonnanceur` (conftest.py).
_configurer_ordonnanceur_reel = configurer_ordonnanceur


def reset_execution_scheduler_for_tests() -> None:
    global _ordonnanceur
    with _verrou_singleton:
        _ordonnanceur = None


# ── porter un bail à travers une coroutine, et le filet des moteurs ────

async def porter(bail: Optional[ExecutionLease], coro: Any) -> Any:
    """Exécute `coro` avec `bail` pour bail courant. Nécessaire quand la
    coroutine tourne sur une autre boucle que celle qui a obtenu le bail
    (`RealTaskExecutor._run_coro`) : les variables de contexte ne
    traversent pas `run_coroutine_threadsafe`."""
    jeton = _bail_courant.set(bail)
    try:
        return await coro
    finally:
        _bail_courant.reset(jeton)


def bail_courant() -> Optional[ExecutionLease]:
    return _bail_courant.get()


@asynccontextmanager
async def sous_bail(model: Optional[str], *, num_ctx: Optional[int], source: str,
                    runtime_id: str) -> AsyncIterator[Optional[ExecutionLease]]:
    """Le filet : aucune inférence ne part d'un client de moteur sans bail.

    Couvert si la requête porte déjà un bail sur ce modèle (`porter`), ou
    si un bail actif tient exactement ce profil. Sinon, un bail
    **implicite** est pris pour la durée de l'appel et compté sous
    ``implicite:<source>`` — c'est ce compteur qui dit quel chemin n'a pas
    encore déclaré sa décision.
    """
    if not model:
        yield None
        return
    ordo = get_execution_scheduler()
    courant = _bail_courant.get()
    if courant is not None and courant.model == model:
        yield courant
        return
    cle = ordo.cle_pour(model, num_ctx, runtime_id)
    if ordo.couvre(cle):
        yield None
        return
    bail = await ordo.accorder_async(model=model, num_ctx=num_ctx,
                                     source=f"implicite:{source}",
                                     runtime_id=runtime_id, implicite=True,
                                     si_refus="servir")
    jeton = _bail_courant.set(bail)
    try:
        yield bail
    finally:
        try:
            _bail_courant.reset(jeton)
        except ValueError:
            # Générateur fermé depuis une autre tâche (déconnexion du
            # client) : le contexte d'origine n'existe plus, rien à rétablir.
            pass
        ordo.liberer(bail)
