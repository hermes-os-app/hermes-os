"""`KnowledgeService` : capture, export, état — une passe à la fois.

Une passe lit chaque famille de sources, ne traite que ce qui a changé
depuis son curseur (plus les notes restées en erreur), écrit les notes
qui ont changé, puis les agrégats (journal du jour, accueil). Elle est :

- **idempotente** : une note dont le rendu n'a pas changé n'est pas
  réécrite (comparaison d'empreintes, pas de dates) ;
- **reprenable** : le curseur avance après chaque note. Une passe
  interrompue reprend où elle s'était arrêtée, et son job est marqué
  `interrompu` au démarrage suivant ;
- **simulable** : `simulation=True` compte ce qui serait écrit sans
  toucher ni au vault, ni aux curseurs, ni aux notes du journal.

Elle ne supprime jamais rien : ni source, ni note.

Le déclenchement est double : un observateur d'EventHub marque une
famille « sale » à chaque événement qui la concerne, et une boucle de
fond regroupe ces marques ; une passe complète de rattrapage tourne à
intervalle fixe, parce que certaines sources n'émettent aucun événement
(aucun « message ajouté » n'existe pour les conversations — audit du
2026-10-16).
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable

from backend.knowledge import rendu
from backend.knowledge.collecteurs import (COLLECTEURS, FAMILLES_NON_CAPTUREES, Fiche,
                                           Sources)
from backend.knowledge.ecriture import EcritureRefusee, ecrire_note, lire_octets
from backend.knowledge.journal import JournalExport
from backend.knowledge.vaults import RegistreVaults

logger = logging.getLogger(__name__)

CHEMIN_ACCUEIL = "00 - Accueil/Hermes OS.md"

#: Préfixe d'événement → familles à réexporter. Une famille sans
#: événement (conversations) n'est vue que par le rattrapage périodique.
EVENEMENTS = (
    ("mission.", ("missions", "decisions_routage")),
    ("execution.", ("missions", "decisions_routage")),
    ("intelligence.", ("decisions_routage", "evolution")),
    ("evolution.", ("evolution",)),
    ("approval.", ("decisions_aegis",)),
    ("validation.", ("decisions_aegis",)),
    ("project.", ("projets",)),
    ("qualification.campagne.completed", ("benchmarks",)),
)

_STATUT_DE_ISSUE = {"ecrite": "a_jour", "inchangee": "a_jour", "conflit": "conflit",
                    "supprimee": "ignoree"}


def chemin_jour(jour: str) -> str:
    return f"{rendu.DOSSIERS['journal']}/{jour[:4]}/{jour}.md"


#: Le retard maximal de l'index sur les notes : au-delà, il passe même pendant un travail (cœurs E, et il cède entre deux lots).
INDEX_RETARD_MAX_S = 6 * 3600.0


#: Le temps sans inférence qui fait d'une machine une machine au repos : un rôle de la Factory enchaîne sur le suivant bien avant.
REPOS_S = 300.0


def machine_au_repos() -> bool:
    """Ni voix, ni travail Factory, ni modèle tenu depuis `REPOS_S`."""
    from backend.embeddings.client import indexation_cedee
    from backend.runtime.execution_lease import get_execution_scheduler

    inactif = get_execution_scheduler().llama_server_inactif_depuis_s()
    return not indexation_cedee() and inactif is not None and inactif >= REPOS_S


class PasseEnCours(RuntimeError):
    """Une passe tourne déjà : une seule à la fois."""


class KnowledgeService:
    def __init__(self, *, registre: RegistreVaults | None = None,
                 journal: JournalExport | None = None, sources: Sources | None = None,
                 apres_export: Callable[[dict], None] | None = None) -> None:
        self.registre = registre or RegistreVaults()
        self.journal = journal or JournalExport()
        self.sources = sources or Sources.par_defaut()
        self.apres_export = apres_export
        #: La machine est-elle au repos ? Absent : l'indexation suit l'export, comme avant.
        self.repos: Callable[[], bool] | None = None
        self._index_du: tuple[float, dict] | None = None
        #: Nombre de notes et date de la plus récente, par coffre personnel, à la dernière indexation demandée.
        self._coffres_vus: dict[str, tuple[int, int]] | None = None
        #: Le `KnowledgeGraph` du processus, posé au démarrage : la jambe
        #: « graphe » de la recherche et la provenance du Neural Core.
        self.graphe = None
        self._verrou = threading.Lock()
        self._sales: set[str] = set()
        self._annulation = threading.Event()
        self._tache: asyncio.Task | None = None
        self.job_courant: str | None = None

    # -- déclenchement ---------------------------------------------------
    def observer(self, genre: str, _charge: dict) -> None:
        """Observateur synchrone d'EventHub : ne fait que marquer. Rien de
        lent dans le fil du publieur."""
        for prefixe, familles in EVENEMENTS:
            if genre.startswith(prefixe):
                self._sales.update(familles)

    def annuler(self) -> bool:
        if self.job_courant is None:
            return False
        self._annulation.set()
        return True

    # -- passe -------------------------------------------------------------
    def passe(self, *, genre: str = "export", simulation: bool = False,
              familles: Iterable[str] | None = None, depuis_zero: bool = False) -> dict:
        if not self._verrou.acquire(blocking=False):
            raise PasseEnCours("une passe d'export tourne déjà")
        try:
            self._annulation.clear()
            choisies = [f for f in (familles or COLLECTEURS) if f in COLLECTEURS]
            job = self.journal.ouvrir_job(genre, simulation)
            self.job_courant = job
            compteurs: Counter = Counter()
            statut, erreur = "termine", ""
            try:
                vault = self.registre.hermes()
                attribues: dict[str, str] = {}
                jours: set[str] = set()
                for famille in choisies:
                    if self._annulation.is_set():
                        statut = "annule"
                        break
                    self._passe_famille(famille, vault, simulation, depuis_zero, compteurs,
                                        attribues, jours, job)
                if statut != "annule" and not self._annulation.is_set():
                    self._agregats(vault, simulation, jours, compteurs)
                elif self._annulation.is_set():
                    statut = "annule"
            except Exception as exc:  # le job dit pourquoi, le service survit
                logger.exception("passe d'export en échec")
                statut, erreur = "echoue", f"{type(exc).__name__}: {exc}"
            resultat = dict(compteurs)
            self.journal.fermer_job(job, statut, resultat, erreur)
            self.job_courant = None
            bilan = self.journal.job(job) or {}
        finally:
            self._verrou.release()
        # Hors du verrou : l'indexation qui suit (`ingerer`) le prend à son
        # tour. Les notes écrites deviennent ainsi retrouvables.
        if (statut == "termine" and not simulation and self.apres_export
                and (compteurs["ecrites"] or compteurs["agregats_ecrits"])):
            self._index_du = self._index_du or (time.monotonic(), bilan)
            self._indexer_si_permis()
        return bilan

    def _guetter_les_coffres(self) -> None:
        """L'export ne réveille l'index que pour les notes de Hermes OS. Le coffre de l'opérateur, affiché « actif », n'avait
        aucune note dans l'index deux mois après son branchement (relevé le 2026-12-24) : c'est lui qu'on guette ici."""
        from backend.integrations.obsidian.importer import _iter_notes

        vus: dict[str, tuple[int, int]] = {}
        for v in self.registre.personnels():
            if v.actif and v.racine.is_dir():
                dates = [p.stat().st_mtime_ns for p in _iter_notes(v.racine.resolve())]
                vus[v.id] = (len(dates), max(dates, default=0))
        if vus != (self._coffres_vus or {}):
            self._coffres_vus = vus
            self._index_du = self._index_du or (time.monotonic(), {})

    def _indexer_si_permis(self) -> None:
        """L'indexation attend que la machine soit au repos : elle n'a personne en face, un travail ou une voix si. Une routine à
        heure fixe tomberait sur une campagne de nuit ; ici elle tombe sur le premier creux, et jamais plus de `INDEX_RETARD_MAX_S`."""
        if self._index_du is None or self.apres_export is None:
            return
        debut, bilan = self._index_du
        if not (self.repos is None or self.repos() or time.monotonic() - debut >= INDEX_RETARD_MAX_S):
            return
        self._index_du = None
        try:
            self.apres_export(bilan)
        except Exception:  # pragma: no cover - l'indexation a son propre bilan
            logger.exception("traitement après export en échec")

    # -- ingestion : vaults → index et graphe ------------------------------
    def ingerer(self, vaults: Iterable[str] | None = None, *, echo=None) -> dict:
        """Chaque vault actif (ou ceux demandés) vers l'index documentaire
        et le graphe : frontmatter, tags, liens, provenance, portée.
        Incrémental (`memory/synchro.py`) : une note inchangée n'est pas
        ré-embarquée. Une seule passe (export ou ingestion) à la fois."""
        from backend.embeddings.client import de_fond
        from backend.integrations.obsidian.importer import import_vault
        from backend.memory.knowledge_graph import KnowledgeGraph

        if not self._verrou.acquire(blocking=False):
            raise PasseEnCours("une passe tourne déjà")
        try:
            demandes = set(vaults or ())
            job = self.journal.ouvrir_job("ingestion", False)
            self.job_courant = job
            compteurs: Counter = Counter()
            par_vault: dict[str, dict] = {}
            statut, erreur = "termine", ""
            try:
                if echo is None:
                    from backend.core.agent_registry import get_agent_registry

                    echo = get_agent_registry().get("echo")
                graphe = self.graphe if self.graphe is not None else KnowledgeGraph()
                for v in self.registre.tous():
                    if (demandes and v.id not in demandes) or not v.actif:
                        continue
                    if not v.racine.is_dir():
                        par_vault[v.id] = {"nom": v.nom, "absent": True}
                        continue
                    with de_fond():
                        r = import_vault(
                            v.racine, graphe,
                            indexer=lambda i, t, m: echo.index_document(i, t, m),
                            synchro=echo.synchro, supprimer=echo.supprimer_document,
                            vault_id=v.id, genre=v.genre)
                    par_vault[v.id] = {"nom": v.nom, "genre": v.genre, **r.__dict__}
                    compteurs["notes"] += r.notes_imported
                    compteurs["indexees"] += r.notes_indexed
                    compteurs["inchangees"] += r.notes_unchanged
                    compteurs["retirees"] += r.notes_removed
                    compteurs["echecs"] += r.notes_not_indexed
                    if r.interrupted:
                        statut, erreur = "interrompu", "service d'embedding injoignable"
                        break
                if statut == "termine" and not demandes:
                    compteurs["documentation"] = self._indexer_la_documentation(echo)
            except Exception as exc:
                logger.exception("ingestion en échec")
                statut, erreur = "echoue", f"{type(exc).__name__}: {exc}"
            resultat = {**dict(compteurs), "vaults": par_vault}
            self.journal.fermer_job(job, statut, resultat, erreur)
            self.job_courant = None
            return self.journal.job(job) or {}
        finally:
            self._verrou.release()

    def _indexer_la_documentation(self, echo) -> int:
        """La documentation livrée avec Hermes OS, et le retrait des dossiers qui n'existent plus.

        Regroupée le 2026-12-23, elle laissait dans l'index 29 fichiers effacés : Hermes répondait avec des textes de
        septembre. Un dossier n'est retiré que si son parent est là : un disque débranché n'efface rien."""
        from backend.embeddings.client import de_fond
        from backend.memory.synchro import element_de_fichier

        for nom in echo.synchro.sources():
            if not nom.startswith("dossier:"):
                continue
            chemin = Path(nom.split(":", 3)[-1])
            if chemin.is_absolute() and not chemin.exists() and chemin.parent.is_dir():
                echo.synchro.synchroniser(nom, [], indexer=lambda *_: 0, supprimer=echo.supprimer_document)
                echo.synchro.oublier(nom)
        racine = Path(__file__).resolve().parents[2]
        fichiers = [racine / n for n in ("README.md", "ARCHITECTURE.md", "ROADMAP.md")] + sorted((racine / "docs").glob("*.md"))
        elements = [element_de_fichier(f, f"hermes-os/{f.name}",
                                       {"source": f"hermes-os/{f.name}", "source_path": str(f), "format": "markdown",
                                        "title": f"Hermes OS, {f.stem.lower()}"}) for f in fichiers if f.is_file()]
        with de_fond():
            bilan = echo.synchro.synchroniser("documentation:hermes-os", elements, indexer=echo.index_document,
                                              supprimer=echo.supprimer_document)
        # Importés un par un en septembre, trois fichiers n'avaient aucune source à qui les réclamer. Rien n'est retiré tant que
        # la documentation actuelle n'est pas entièrement entrée.
        if not bilan.interrompue:
            for document in echo.documents_sous(racine.as_posix()) - {e.element_id for e in elements}:
                echo.supprimer_document(document)
        return bilan.ajoutes + bilan.modifies

    def occupe(self) -> bool:
        return self._verrou.locked()

    def _lien(self, attribues: dict[str, str]):
        def lien(hos_id: str, texte: str) -> str:
            if hos_id.startswith("jour:"):
                chemin = chemin_jour(hos_id[5:])
            else:
                note = self.journal.note(hos_id) or {}
                chemin = attribues.get(hos_id) or note.get("chemin")
                # L'alias lisible est le titre de la note visée, pas son
                # identifiant (un projet se lit par son nom).
                texte = rendu.titre_court(note.get("titre") or "") or texte
            if not chemin:
                return texte
            return f"[[{chemin[:-3]}|{texte.replace('|', '/').replace(']', ')')}]]"
        return lien

    def _chemin_pour(self, fiche: Fiche, attribues: dict[str, str]) -> str:
        existante = self.journal.note(fiche.hos_id)
        if existante:
            return existante["chemin"]
        if fiche.hos_id in attribues:
            return attribues[fiche.hos_id]
        base = f"{rendu.dossier_pour(fiche)}/{rendu.nom_de_fichier(fiche.titre, fiche.source_id)}"
        chemin, n = base, 2
        while self.journal.chemin_pris(chemin, fiche.hos_id) or chemin in attribues.values():
            chemin = base[:-3] + f" {n}.md"
            n += 1
        return chemin

    def _passe_famille(self, famille: str, vault, simulation: bool, depuis_zero: bool,
                       compteurs: Counter, attribues: dict, jours: set, job: str) -> None:
        curseur = "" if depuis_zero else self.journal.curseur(famille)
        en_erreur = {n["hos_id"] for n in self.journal.notes(statut="erreur", limite=100_000)}
        fiches = sorted(COLLECTEURS[famille](self.sources), key=lambda f: f.cle_curseur)
        compteurs["fiches_lues"] += len(fiches)
        for fiche in fiches:
            if self._annulation.is_set():
                return
            if fiche.cle_curseur <= curseur and fiche.hos_id not in en_erreur:
                continue
            existante = self.journal.note(fiche.hos_id)
            if existante and existante["statut"] == "ignoree":
                compteurs["ignorees"] += 1
            else:
                self._traiter(fiche, vault, simulation, existante, compteurs, attribues, jours)
            if not simulation:
                self.journal.poser_curseur(famille, fiche.cle_curseur)
                self.journal.compter_job(job, dict(compteurs))

    def _traiter(self, fiche: Fiche, vault, simulation: bool, existante: dict | None,
                 compteurs: Counter, attribues: dict, jours: set) -> None:
        chemin = self._chemin_pour(fiche, attribues)
        attribues[fiche.hos_id] = chemin
        try:
            contenu = rendu.rendre(fiche, self._lien(attribues))
            issue = ecrire_note(vault, chemin, contenu, simulation=simulation,
                                empreinte_ecrite=(existante or {}).get("empreinte_ecrite"))
            statut, err = _STATUT_DE_ISSUE[issue.statut], ""
            compteurs[{"ecrite": "ecrites", "inchangee": "inchangees", "conflit": "conflits",
                       "supprimee": "supprimees_a_la_main"}[issue.statut]] += 1
            empreinte = issue.empreinte
            if issue.statut == "ecrite" and fiche.jour:
                jours.add(fiche.jour)
        except (EcritureRefusee, OSError, ValueError, KeyError, TypeError) as exc:
            statut, err = "erreur", f"{type(exc).__name__}: {exc}"
            empreinte = (existante or {}).get("empreinte_ecrite")
            compteurs["erreurs"] += 1
            logger.warning("note %s non écrite : %s", fiche.hos_id, err)
        if not simulation:
            self.journal.enregistrer_note(
                hos_id=fiche.hos_id, famille=fiche.famille, nature=fiche.nature,
                source_id=fiche.source_id, titre=fiche.titre, chemin=chemin,
                projet=fiche.projet, jour=fiche.jour, version=rendu.VERSION_RENDU,
                empreinte_ecrite=empreinte, statut=statut, erreur=err, maj_source=fiche.maj)

    def _ecrire_agregat(self, vault, hos_id: str, famille: str, titre: str, chemin: str,
                        contenu: str, jour: str, simulation: bool, compteurs: Counter) -> None:
        existante = self.journal.note(hos_id)
        if existante and existante["statut"] == "ignoree":
            return
        try:
            issue = ecrire_note(vault, chemin, contenu, simulation=simulation,
                                empreinte_ecrite=(existante or {}).get("empreinte_ecrite"))
        except (EcritureRefusee, OSError) as exc:
            compteurs["erreurs"] += 1
            if not simulation:
                self.journal.enregistrer_note(
                    hos_id=hos_id, famille=famille, nature="synthese", source_id=jour or hos_id,
                    titre=titre, chemin=chemin, projet="", jour=jour, version=rendu.VERSION_RENDU,
                    empreinte_ecrite=(existante or {}).get("empreinte_ecrite"), statut="erreur",
                    erreur=f"{type(exc).__name__}: {exc}", maj_source=jour)
            return
        if issue.statut == "ecrite":
            compteurs["agregats_ecrits"] += 1
        elif issue.statut == "conflit":
            compteurs["conflits"] += 1
        if not simulation:
            self.journal.enregistrer_note(
                hos_id=hos_id, famille=famille, nature="synthese", source_id=jour or hos_id,
                titre=titre, chemin=chemin, projet="", jour=jour, version=rendu.VERSION_RENDU,
                empreinte_ecrite=issue.empreinte, statut=_STATUT_DE_ISSUE[issue.statut],
                maj_source=jour)

    def _agregats(self, vault, simulation: bool, jours: set, compteurs: Counter) -> None:
        lien = self._lien({})
        for jour in sorted(jours):
            notes = [n for n in self.journal.notes(jour=jour, limite=100_000)
                     if n["famille"] not in ("journal", "accueil")]
            if not notes:
                continue
            self._ecrire_agregat(vault, f"jour:{jour}", "journal", f"Journal du {jour}",
                                 chemin_jour(jour), rendu.rendre_jour(jour, notes, lien), jour,
                                 simulation, compteurs)
        par_famille = {k: v for k, v in self.journal.compter()["par_famille"].items()
                       if k not in ("accueil",)}
        if par_famille or not simulation:
            self._ecrire_agregat(vault, "accueil", "accueil", "Hermes OS — mémoire durable",
                                 CHEMIN_ACCUEIL,
                                 rendu.rendre_accueil(par_famille, FAMILLES_NON_CAPTUREES), "",
                                 simulation, compteurs)
        if not simulation:
            for nom, texte in rendu.GABARITS.items():
                chemin = f"{rendu.DOSSIERS['systeme']}/{nom}"
                try:
                    if lire_octets(vault, chemin) is None:
                        ecrire_note(vault, chemin, texte, empreinte_ecrite=None)
                except (EcritureRefusee, OSError):
                    logger.warning("gabarit %s non écrit", chemin)

    # -- résolution de conflit --------------------------------------------
    def resoudre_conflit(self, hos_id: str, choix: str) -> dict:
        """`garder` : la note devient celle de l'opérateur, Hermes OS ne
        l'écrit plus. `prendre` : le rendu de Hermes OS la remplace.
        `reactiver` : une note gardée ou supprimée redevient gérée. Le
        fichier `.hos-nouveau.md` est retiré quand il y en a un."""
        from backend.knowledge.ecriture import SUFFIXE_CONFLIT, empreinte, forcer_note

        note = self.journal.note(hos_id)
        if not note or note["statut"] not in ("conflit", "ignoree"):
            raise KeyError(hos_id)
        vault = self.registre.hermes()
        cote = note["chemin"][:-3] + SUFFIXE_CONFLIT
        if choix == "prendre":
            rendu_hos = lire_octets(vault, cote)
            if rendu_hos is None:
                raise KeyError(f"{hos_id} : aucun rendu en attente")
            issue = forcer_note(vault, note["chemin"], rendu_hos.decode("utf-8"))
            nouvelle = issue.empreinte
        elif choix == "garder":
            present = lire_octets(vault, note["chemin"])
            nouvelle = empreinte(present) if present is not None else None
            p = vault.racine / cote
            if p.is_file() and not p.is_symlink():
                p.unlink()
        elif choix == "reactiver":
            nouvelle = None
        else:
            raise ValueError(choix)
        if choix == "reactiver":
            # Statut `erreur` : la passe suivante la reprend malgré le
            # curseur, et la recrée puisqu'aucune empreinte n'est attendue.
            note.update(empreinte_ecrite=None, statut="erreur",
                        erreur="réactivée par l'opérateur")
        elif choix == "garder":
            # La note appartient désormais à l'opérateur : Hermes OS ne
            # l'écrit plus du tout (adopter son empreinte suffirait à la
            # réécrire au prochain changement de source).
            note.update(empreinte_ecrite=nouvelle, statut="ignoree",
                        erreur="gardée par l'opérateur")
        else:
            note.update(empreinte_ecrite=nouvelle, statut="a_jour", erreur="")
        note.pop("maj_le", None)
        self.journal.enregistrer_note(**note)
        return self.journal.note(hos_id) or {}

    # -- état ----------------------------------------------------------------
    def etat(self) -> dict:
        return {
            "vaults": [v.vers_dict() for v in self.registre.tous()],
            "vaults_decouverts": self.registre.decouverts(),
            "notes": self.journal.compter(),
            "curseurs": self.journal.curseurs(),
            "jobs": self.journal.jobs(10),
            "job_courant": self.job_courant,
            "familles": sorted(COLLECTEURS),
            "familles_non_capturees": FAMILLES_NON_CAPTUREES,
        }

    # -- boucle de fond ----------------------------------------------------
    def demarrer(self, *, intervalle_s: float = 300.0, regroupement_s: float = 10.0) -> None:
        n = self.journal.reconcilier()
        if n:
            logger.info("knowledge : %d job(s) d'export marqués interrompus", n)
        if intervalle_s <= 0:
            return
        self._tache = asyncio.get_running_loop().create_task(
            self._boucle(intervalle_s, regroupement_s), name="knowledge-export")

    async def arreter(self) -> None:
        if self._tache:
            self._annulation.set()
            self._tache.cancel()
            try:
                await self._tache
            except (asyncio.CancelledError, Exception):
                pass
            self._tache = None

    async def _boucle(self, intervalle_s: float, regroupement_s: float) -> None:
        depuis_complete = intervalle_s  # première passe complète au démarrage
        while True:
            await asyncio.sleep(regroupement_s)
            depuis_complete += regroupement_s
            if self._index_du is not None:
                await asyncio.to_thread(self._indexer_si_permis)
            familles: list[str] | None
            if depuis_complete >= intervalle_s:
                familles, depuis_complete = None, 0.0
                self._sales.clear()
                try:
                    await asyncio.to_thread(self._guetter_les_coffres)
                except OSError:  # un coffre sur un disque débranché ne prive pas des exports
                    logger.warning("coffre personnel illisible", exc_info=True)
            elif self._sales:
                familles = sorted(self._sales)
                self._sales.clear()
            else:
                continue
            try:
                await asyncio.to_thread(self.passe, familles=familles)
            except PasseEnCours:
                self._sales.update(familles or COLLECTEURS)
            except Exception:  # pragma: no cover - la passe journalise déjà
                logger.exception("boucle knowledge")
