"""Le moteur des campagnes de qualification.

Une campagne à la fois, et jamais en même temps qu'un run de la batterie
S1-S8 ou d'une suite reconnue : les deux moteurs se consultent avant de
démarrer. La carte et llama-server ne se partagent pas entre deux mesures.

Chaque exécution (un benchmark × un mode) prend un **bail d'exécution**
explicite sur le modèle avant de toucher llama-server. Si une mission
tient le serveur sur un autre profil, le bail attend puis est refusé : la
campagne n'arrête jamais un modèle qu'une mission utilise (§9.1). Le
refus devient une exécution `bloquee`, avec le nom du détenteur.

Budgets : par item (le délai de l'adaptateur), par benchmark (catalogue
ou surcharge locale), par campagne. Un budget épuisé laisse les items non
joués en `budget_epuise` et l'exécution `incomplete` — jamais un échec.
Annulation : l'item en cours est interrompu (sa session d'agent fermée,
son bail rendu), les suivants marqués `annule`.

Rien ici ne note ni ne décide d'un rôle : les adaptateurs notent,
l'attribution (attribution.py) décide.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any, Callable, Optional

from backend.benchmark_suite.qualif import cibles as cibles_mod
from backend.benchmark_suite.qualif import local
from backend.benchmark_suite.qualif.adaptateurs import adaptateur as fabriquer_adaptateur
from backend.benchmark_suite.qualif.adaptateurs.base import (
    AdaptateurIndisponible, ContexteExecution, Item,
)
from backend.benchmark_suite.qualif.definitions import Catalogue, catalogue as catalogue_depot
from backend.benchmark_suite.qualif.executeurs import ExecuteurIndisponible, Reglage
from backend.benchmark_suite.qualif.modele import (
    PROTOCOLE_VERSION, IssueItem, ModeExecution, ModeleCible, Niveau, ResultatItem,
    StatutCampagne, StatutExecution, empreinte,
)
from backend.benchmark_suite.qualif.plan import ExecutionPrevue, Plan, planifier
from backend.benchmark_suite.qualif.store import StoreQualification

logger = logging.getLogger("hermes_os.benchmark_suite.qualif.campagne")

#: Publiés sur l'EventHub (liste blanche : event_wiring les enregistre).
QUALIFICATION_EVENTS: dict[str, str] = {
    "campagne_demarree": "qualification.campagne.started",
    "execution_demarree": "qualification.execution.started",
    "item": "qualification.item",
    "execution_terminee": "qualification.execution.completed",
    "campagne_terminee": "qualification.campagne.completed",
    "preparation": "qualification.preparation",
}


class CampagneDejaEnCours(RuntimeError):
    pass


def plafond_generation(num_ctx: int) -> int:
    """Le plafond de génération par défaut, dérivé de la fenêtre servie.

    Une constante de 4096 coupait le raisonnement avant la réponse :
    2026-10-14, lfm2.5-2.6b en Quick IFBench, 7 items sur 20 tronqués à
    exactement 4096 jetons, dont 4 sans un caractère de réponse. Le plafond
    mesurait alors le réglage, pas le modèle. Un quart de la fenêtre laisse
    la place à la consigne la plus longue d'un benchmark à réponse courte ;
    16384 borne le temps par item, que le budget de l'item tranche de toute
    façon (un timeout n'est pas un échec non plus)."""
    return max(1024, min(16384, num_ctx // 4))


def fabriquer_executeur(mode: ModeExecution, cible: ModeleCible, num_ctx: int,
                        options: dict[str, Any]) -> Any:
    from backend.benchmark_suite.qualif.executeurs import (
        ExecuteurAgent, ExecuteurClassifieur, ExecuteurDirect)

    if mode == ModeExecution.CLASSIFIEUR_NATIF:
        return ExecuteurClassifieur(cible)
    if mode == ModeExecution.HERMES_AGENT:
        return ExecuteurAgent(cible, num_ctx, chemin=str(options.get("chemin_agent") or "acp"))
    # Direct et harnais tiers : le harnais tiers parle lui-même au
    # llama-server que l'exécuteur direct a mis en service.
    return ExecuteurDirect(cible, num_ctx, Reglage(
        temperature=float(options.get("temperature") or 0.0), think=options.get("think"),
        max_tokens=int(options.get("max_tokens") or plafond_generation(num_ctx)),
        reasoning_effort=options.get("reasoning_effort"),
        reasoning_budget_tokens=options.get("reasoning_budget_tokens")))


async def prendre_bail(cible: ModeleCible, num_ctx: int, raison: str, attente_s: float) -> Any:
    from backend.runtime.execution_lease import get_execution_scheduler

    return await get_execution_scheduler().accorder_async(
        source="qualification", model=cible.tag, num_ctx=num_ctx, runtime_id="llamacpp",
        decideur="operateur (campagne de qualification)", raison=raison,
        attente_s=attente_s, si_refus="refuser")


def rendre_bail(bail: Any) -> None:
    if bail is None:
        return
    from backend.runtime.execution_lease import get_execution_scheduler

    get_execution_scheduler().liberer(bail)


def _bail_dict(bail: Any) -> dict[str, Any]:
    if bail is None:
        return {}
    try:
        from backend.runtime.execution_lease import get_execution_scheduler

        partage = [b.lease_id for b in get_execution_scheduler().tient(bail.model)
                   if b.lease_id != bail.lease_id]
    except Exception:  # noqa: BLE001
        partage = []
    return {"lease_id": getattr(bail, "lease_id", None), "model": getattr(bail, "model", None),
            "num_ctx": getattr(bail, "num_ctx", None),
            # Un autre bail sur le même profil (un tour de chat) : les
            # durées mesurées ne sont alors pas exclusives — dit, pas supposé.
            "partage_avec": partage}


def _legacy_actif() -> bool:
    try:
        from backend.benchmark_suite.echelle.moteur import get_moteur_banc

        if get_moteur_banc().active() is not None:
            return True
    except Exception:  # noqa: BLE001 - un banc absent n'empêche pas l'autre
        pass
    try:
        from backend.benchmark_suite.engine import get_benchmark_engine

        return get_benchmark_engine().active() is not None
    except Exception:  # noqa: BLE001
        return False


class MoteurQualification:
    def __init__(self, store: Optional[StoreQualification] = None, *,
                 catalogue: Optional[Catalogue] = None,
                 executeur: Callable[..., Any] = fabriquer_executeur,
                 bail: Callable[..., Any] = prendre_bail,
                 liberer: Callable[[Any], None] = rendre_bail,
                 publier: Optional[Callable[[str, dict[str, Any]], None]] = None,
                 resoudre_cible: Callable[[str], Optional[ModeleCible]] = cibles_mod.cible,
                 contexte: Callable[[str], Optional[int]] = cibles_mod.contexte_servi,
                 legacy_actif: Callable[[], bool] = _legacy_actif,
                 tags_llamacpp: Optional[Callable[[], set[str]]] = None) -> None:
        self._store = store or StoreQualification()
        self._catalogue = catalogue
        self._executeur = executeur
        self._bail = bail
        self._liberer = liberer
        self._publier_fn = publier
        self._resoudre = resoudre_cible
        self._contexte = contexte
        self._legacy_actif = legacy_actif
        self._tags = tags_llamacpp
        self._verrou = threading.Lock()
        self._active: Optional[dict[str, Any]] = None
        self._annul: Optional[asyncio.Event] = None
        self._tache_item: Optional[asyncio.Future] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._verrou_loop = threading.Lock()
        self._exec_courant: Any = None
        n = self._store.marquer_interrompues()
        if n:
            logger.warning("%d campagne(s)/exécution(s) de qualification marquées interrompues", n)

    @property
    def store(self) -> StoreQualification:
        return self._store

    @property
    def catalogue(self) -> Catalogue:
        return self._catalogue or catalogue_depot()

    # ── boucle propre ────────────────────────────────────────────────

    def _boucle(self) -> asyncio.AbstractEventLoop:
        with self._verrou_loop:
            if self._loop is not None and not self._loop.is_closed():
                return self._loop
            pret = threading.Event()

            def tourner() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                pret.set()
                loop.run_forever()

            threading.Thread(target=tourner, name="hermes-qualification", daemon=True).start()
            pret.wait(timeout=10)
            assert self._loop is not None
            return self._loop

    def _publier(self, cle: str, charge: dict[str, Any]) -> None:
        try:
            if self._publier_fn is not None:
                self._publier_fn(QUALIFICATION_EVENTS[cle], charge)
                return
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish(QUALIFICATION_EVENTS[cle], charge)
        except Exception:  # noqa: BLE001 - une campagne ne tombe pas pour un bus
            pass

    # ── cycle de vie ─────────────────────────────────────────────────

    def active(self) -> Optional[dict[str, Any]]:
        with self._verrou:
            return dict(self._active) if self._active else None

    def plan(self, modele: str, niveau: Niveau, *, roles: Optional[list[str]] = None,
             modes: Optional[list[ModeExecution]] = None, harnais_pret: Optional[bool] = None,
             budget_campagne_s: Optional[float] = None,
             benchmarks: Optional[list[str]] = None) -> Plan:
        cible = self._resoudre(modele)
        if cible is None:
            raise KeyError(f"modèle inconnu de cette machine : {modele!r}")
        return planifier(self.catalogue, cible, niveau, roles=roles, modes=modes, store=self._store,
                         harnais_pret=harnais_pret, budget_campagne_s=budget_campagne_s,
                         tags_llamacpp=self._tags() if self._tags else None, benchmarks=benchmarks)

    def demarrer(self, modele: str, niveau: Niveau, *, roles: Optional[list[str]] = None,
                 modes: Optional[list[ModeExecution]] = None,
                 options: Optional[dict[str, Any]] = None, origine: str = "operateur",
                 harnais_pret: Optional[bool] = None,
                 benchmarks: Optional[list[str]] = None) -> str:
        options = dict(options or {})
        cible = self._resoudre(modele)
        if cible is None:
            raise KeyError(f"modèle inconnu de cette machine : {modele!r}")
        with self._verrou:
            if self._active is not None:
                raise CampagneDejaEnCours(f"campagne {self._active['campagne_id']} en cours")
            if self._legacy_actif():
                raise CampagneDejaEnCours("un run de la batterie historique ou d'une suite "
                                          "reconnue tient déjà la carte")
            plan = planifier(self.catalogue, cible, niveau, roles=roles, modes=modes,
                             store=self._store, harnais_pret=harnais_pret,
                             budget_campagne_s=options.get("budget_campagne_s"),
                             tags_llamacpp=self._tags() if self._tags else None, benchmarks=benchmarks)
            cid = self._store.creer_campagne(
                modele=modele, niveau=niveau.value, roles=plan.roles,
                modes=[m.value for m in modes or []], plan=plan.as_dict(), options=options,
                protocole=PROTOCOLE_VERSION, catalogue_empreinte=self.catalogue.empreinte,
                origine=origine)
            # Ce qui ne sera pas joué est écrit tout de suite, avec sa raison :
            # l'historique dit pourquoi un rôle n'a pas de preuve.
            for p in plan.executions:
                if not p.jouable:
                    statut = (StatutExecution.NON_APPLICABLE
                              if p.disponibilite["statut"] == "non_applicable"
                              else StatutExecution.BLOQUEE)
                    self._store.creer_execution(
                        campagne_id=cid, modele=modele, benchmark=p.benchmark,
                        benchmark_version=self.catalogue.benchmark(p.benchmark).version,
                        mode=p.mode.value, niveau=niveau.value, officiel=p.officiel,
                        licence=self.catalogue.benchmark(p.benchmark).licence,
                        raison=self._raison(p), statut=statut,
                        erreur="; ".join(p.disponibilite["raisons"]))
            loop = self._boucle()
            self._annul = asyncio.Event()
            self._active = {"campagne_id": cid, "modele": modele, "niveau": niveau.value,
                            "debut": time.time(), "execution": None, "item": None,
                            "faites": 0, "a_faire": len(plan.jouables)}
            annul = self._annul
        asyncio.run_coroutine_threadsafe(self._campagne(cid, plan, cible, options, annul), loop)
        return cid

    def annuler(self, cid: str) -> bool:
        with self._verrou:
            if not self._active or self._active["campagne_id"] != cid or self._annul is None:
                return False
            annul, tache, loop = self._annul, self._tache_item, self._loop
        if loop is not None:
            loop.call_soon_threadsafe(annul.set)
            if tache is not None:
                loop.call_soon_threadsafe(tache.cancel)
        return True

    @staticmethod
    def _raison(p: ExecutionPrevue) -> str:
        return "; ".join(sorted({f"{x['role']}:{x['cle']}" for x in p.exigences}))

    # ── exécution ────────────────────────────────────────────────────

    async def _campagne(self, cid: str, plan: Plan, cible: ModeleCible, options: dict[str, Any],
                        annul: asyncio.Event) -> None:
        debut = time.monotonic()
        statuts: list[StatutExecution] = []
        from backend.runtime.planning_carte import laisser_passer

        statut_final = StatutCampagne.TERMINEE
        erreur = ""
        self._publier("campagne_demarree", {"campagne_id": cid, "modele": cible.tag,
                                            "niveau": plan.niveau.value,
                                            "executions": [p.cle for p in plan.jouables]})
        try:
            for p in plan.jouables:
                if p.mode != ModeExecution.CLASSIFIEUR_NATIF:
                    debut += await laisser_passer(f"Une campagne de qualification ({cible.tag})", arret=annul.is_set)
                if annul.is_set():
                    break
                reste = plan.budget_campagne_s - (time.monotonic() - debut)
                if plan.budget_campagne_s and reste <= 0:
                    statuts.append(StatutExecution.INCOMPLETE)
                    break
                statuts.append(await self._execution(cid, p, cible, options, annul,
                                                     lambda: plan.budget_campagne_s - (
                                                         time.monotonic() - debut)
                                                     if plan.budget_campagne_s else float("inf")))
                with self._verrou:
                    if self._active:
                        self._active["faites"] += 1
            if annul.is_set():
                statut_final = StatutCampagne.ANNULEE
            elif not plan.jouables:
                # Rien de jouable n'est pas « terminé » : les raisons sont
                # dans les exécutions bloquées écrites au démarrage.
                statut_final, erreur = StatutCampagne.INCOMPLETE, "aucune exécution jouable"
            elif len(statuts) < len(plan.jouables) or any(
                    s != StatutExecution.TERMINEE for s in statuts):
                statut_final = StatutCampagne.INCOMPLETE
        except Exception as exc:  # noqa: BLE001 - consigné, jamais propagé
            logger.exception("campagne %s", cid)
            statut_final, erreur = StatutCampagne.ECHOUEE, f"{type(exc).__name__}: {exc}"
        finally:
            try:
                self._store.clore_campagne(cid, statut_final, erreur)
            except Exception:  # noqa: BLE001
                logger.exception("clôture de campagne %s", cid)
            self._publier("campagne_terminee", {"campagne_id": cid, "statut": statut_final.value,
                                                "executions": [s.value for s in statuts]})
            with self._verrou:
                self._active = None
                self._annul = None
                self._tache_item = None

    async def _execution(self, cid: str, p: ExecutionPrevue, cible: ModeleCible,
                         options: dict[str, Any], annul: asyncio.Event,
                         reste_campagne: Callable[[], float]) -> StatutExecution:
        bench = self.catalogue.benchmark(p.benchmark)
        eid = self._store.creer_execution(
            campagne_id=cid, modele=cible.tag, benchmark=bench.id, benchmark_version=bench.version,
            mode=p.mode.value, niveau=p.niveau.value, officiel=p.officiel, licence=bench.licence,
            raison=self._raison(p))
        with self._verrou:
            if self._active:
                self._active["execution"] = {"id": eid, "benchmark": bench.id, "mode": p.mode.value}
        self._publier("execution_demarree", {"campagne_id": cid, "execution_id": eid,
                                             "benchmark": bench.id, "mode": p.mode.value})
        debut = time.monotonic()
        num_ctx = int(options.get("num_ctx") or self._contexte(cible.tag) or 32768)
        bail = None
        executeur = None
        statut, agregat, erreur = StatutExecution.TERMINEE, {}, ""
        try:
            if p.mode != ModeExecution.CLASSIFIEUR_NATIF:
                try:
                    bail = await self._bail(cible, num_ctx, f"{bench.id}@{p.mode.value}",
                                            float(options.get("attente_bail_s") or 600))
                except Exception as exc:  # noqa: BLE001 - BailRefuse : quelqu'un tient la carte
                    raise AdaptateurIndisponible(f"bail refusé : {exc}") from exc
            from backend.runtime.execution_lease import porter

            statut, agregat, erreur = await porter(bail, self._jouer(
                eid, bench, p, cible, num_ctx, options, annul, debut, reste_campagne, bail,
                lambda e: setattr(self, "_exec_courant", e)))
        except (AdaptateurIndisponible, ExecuteurIndisponible) as exc:
            statut, erreur = StatutExecution.BLOQUEE, str(exc)
        except asyncio.CancelledError:
            statut, erreur = StatutExecution.ANNULEE, "annulée par l'opérateur"
        except Exception as exc:  # noqa: BLE001 - le runner, pas le modèle
            logger.exception("exécution %s", eid)
            statut, erreur = StatutExecution.ERREUR_RUNNER, f"{type(exc).__name__}: {exc}"
        finally:
            executeur = getattr(self, "_exec_courant", None)
            self._exec_courant = None
            if executeur is not None:
                try:
                    await executeur.fermer()
                except Exception:  # noqa: BLE001
                    pass
            self._liberer(bail)
            try:
                self._store.clore_execution(eid, statut, agregat=agregat, erreur=erreur)
            except Exception:  # noqa: BLE001
                logger.exception("clôture d'exécution %s", eid)
            self._publier("execution_terminee", {
                "campagne_id": cid, "execution_id": eid, "benchmark": bench.id,
                "mode": p.mode.value, "statut": statut.value, "erreur": erreur,
                "score": (agregat or {}).get("score")})
        return statut

    async def _jouer(self, eid: str, bench: Any, p: ExecutionPrevue, cible: ModeleCible,
                     num_ctx: int, options: dict[str, Any], annul: asyncio.Event, debut: float,
                     reste_campagne: Callable[[], float], bail: Any,
                     memoriser: Callable[[Any], None]) -> tuple[StatutExecution, dict, str]:
        executeur = self._executeur(p.mode, cible, num_ctx, options)
        memoriser(executeur)
        runtime = await executeur.preparer()
        adapt = fabriquer_adaptateur(bench.adaptateur)
        budget = p.budget_s or float("inf")

        def reste() -> float:
            return min(budget - (time.monotonic() - debut), reste_campagne())

        dossier = local.dossier_artefacts(eid)
        dossier.mkdir(parents=True, exist_ok=True)
        ctx = ContexteExecution(
            benchmark=bench, niveau=p.niveau, mode=p.mode, cible=cible, executeur=executeur,
            dossier=dossier, annule=annul.is_set, reste_s=reste,
            options={**options, "delai_item_s": p.budget_item_s or None})
        ctx.runner = await adapt.preparer(ctx) or {}
        items = adapt.items(ctx)
        self._store.poser_preparation(
            eid, runtime=runtime or getattr(executeur, "runtime", {}), runner=ctx.runner,
            items_empreinte=empreinte([i.id for i in items]), items_prevus=len(items),
            bail=_bail_dict(bail))
        if adapt.par_lot(ctx):
            resultats = await self._lot(adapt, items, ctx, annul, reste)
        else:
            resultats = []
            for n, item in enumerate(items):
                if annul.is_set():
                    resultats += [_hors_jeu(i, IssueItem.ANNULE, "campagne annulée") for i in items[n:]]
                    break
                if reste() <= 0:
                    resultats += [_hors_jeu(i, IssueItem.BUDGET_EPUISE, "budget épuisé")
                                  for i in items[n:]]
                    break
                r = await self._item(adapt, item, ctx, annul, reste)
                resultats.append(r)
                self._store.ecrire_items(eid, [r])
                with self._verrou:
                    if self._active:
                        self._active["item"] = {"index": n + 1, "total": len(items), "id": item.id}
                self._publier("item", {"execution_id": eid, "index": n + 1, "total": len(items),
                                       "item_id": item.id, "issue": r.issue.value})
        if not annul.is_set():
            resultats = await adapt.evaluer(items, resultats, ctx)
        self._store.ecrire_items(eid, resultats)
        agregat = adapt.agreger(resultats, ctx)
        agregat["sous_ensemble_officiel"] = p.officiel
        manquants = sum(1 for r in resultats if r.issue in (IssueItem.ANNULE, IssueItem.BUDGET_EPUISE))
        if annul.is_set():
            return StatutExecution.ANNULEE, agregat, "annulée par l'opérateur"
        if manquants or len(resultats) < len(items):
            return StatutExecution.INCOMPLETE, agregat, f"{manquants} item(s) non joué(s)"
        return StatutExecution.TERMINEE, agregat, ""

    async def _item(self, adapt: Any, item: Item, ctx: ContexteExecution, annul: asyncio.Event,
                    reste: Callable[[], float]) -> ResultatItem:
        delai = max(1.0, min(ctx.delai_item_s, reste()))
        tache = asyncio.ensure_future(adapt.generer(item, ctx))
        with self._verrou:
            self._tache_item = tache
        debut = time.monotonic()
        try:
            return await asyncio.wait_for(tache, delai)
        except asyncio.TimeoutError:
            return _hors_jeu(item, IssueItem.TIMEOUT, f"délai de {delai:.0f} s dépassé",
                             duree=time.monotonic() - debut)
        except asyncio.CancelledError:
            if annul.is_set():
                return _hors_jeu(item, IssueItem.ANNULE, "annulé en cours d'item",
                                 duree=time.monotonic() - debut)
            raise
        except Exception as exc:  # noqa: BLE001 - une panne d'item ≠ une mauvaise réponse
            return _hors_jeu(item, IssueItem.ERREUR_EXECUTION, f"{type(exc).__name__}: {exc}",
                             duree=time.monotonic() - debut)
        finally:
            with self._verrou:
                self._tache_item = None

    async def _lot(self, adapt: Any, items: list[Item], ctx: ContexteExecution,
                   annul: asyncio.Event, reste: Callable[[], float]) -> list[ResultatItem]:
        tache = asyncio.ensure_future(adapt.executer_lot(items, ctx))
        with self._verrou:
            self._tache_item = tache
        try:
            delai = reste()
            return await asyncio.wait_for(tache, None if delai == float("inf") else max(1.0, delai))
        except asyncio.TimeoutError:
            return [_hors_jeu(i, IssueItem.BUDGET_EPUISE, "budget épuisé pendant le lot") for i in items]
        except asyncio.CancelledError:
            if annul.is_set():
                return [_hors_jeu(i, IssueItem.ANNULE, "annulé") for i in items]
            raise
        except (AdaptateurIndisponible, ExecuteurIndisponible):
            raise
        except Exception as exc:  # noqa: BLE001
            return [_hors_jeu(i, IssueItem.ERREUR_EXECUTION, f"{type(exc).__name__}: {exc}")
                    for i in items]
        finally:
            with self._verrou:
                self._tache_item = None


def _hors_jeu(item: Item, issue: IssueItem, erreur: str, duree: Optional[float] = None) -> ResultatItem:
    return ResultatItem(item_id=item.id, categorie=item.categorie, issue=issue, erreur=erreur,
                        duree_s=duree)


_moteur: Optional[MoteurQualification] = None
_verrou_moteur = threading.Lock()


def get_moteur() -> MoteurQualification:
    global _moteur
    with _verrou_moteur:
        if _moteur is None:
            _moteur = MoteurQualification()
        return _moteur


def campagne_active() -> bool:
    """Pour le moteur historique : ne pas démarrer pendant une campagne.
    Ne crée pas le moteur s'il n'existe pas encore."""
    m = _moteur
    return m is not None and m.active() is not None
