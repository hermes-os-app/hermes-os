"""Le moteur du banc : une file de mesures, une seule à la fois, sous bail.

- *tri* : neuf épreuves faciles, pour écarter un modèle cassé ;
- *role* : la note d'un ou plusieurs modèles sur les compétences d'un rôle ;
- *profil* : tout ce qui manque encore à un modèle, essai des outils de l'agent compris ; c'est ce que lance « les bancs de cette nuit » ;
- *duel* : deux modèles sur les mêmes épreuves, jusqu'à un écart établi ou `DUEL_MAX`.

Le bail se rend dès que quelqu'un attend la carte, même au milieu d'une épreuve : le chat passe, le banc la rejoue ensuite. Une mesure de nuit ne
tourne qu'entre `NUIT` et s'arrête à temps pour le briefing ; elle reprend la nuit suivante, les réponses déjà données étant gardées.
Lancée par « les bancs de cette nuit », elle ne vaut que pour cette nuit-là (`jusqu_a`) : l'opérateur décide de chaque nuit.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any, Callable, Optional

from backend.benchmark_suite.echelle import cas
from backend.benchmark_suite.echelle import memoire as mem
from backend.benchmark_suite.echelle.conseil import conseiller
from backend.benchmark_suite.echelle.epreuve import NIVEAUX, Epreuve, identifiant
from backend.benchmark_suite.echelle.jouer import Passage, delai, jouer
from backend.benchmark_suite.echelle.memoire import Memoire, moteur_de, reglage_de
from backend.benchmark_suite.echelle.mesure import noter, prochain, verdict_duel
from backend.benchmark_suite.echelle.roles import COMPETENCES, ROLES, TRI, engendrer

logger = logging.getLogger("hermes_os.benchmark_suite.echelle")

EVENEMENTS = {"debut": "banc.mesure.started", "epreuve": "banc.epreuve", "fin": "banc.mesure.completed"}
#: (début, fin) en heures. Le briefing part à 5 h : la carte est rendue une demi-heure avant.
NUIT = (0.0, 4.5)
DUEL_LOT = 10
#: Épreuves vues de chaque côté du niveau d'un modèle. Rapide : 11 épreuves par compétence, erreur 0,56 niveau ; fine : 17, erreur 0,41
#: (1 500 modèles simulés). La fine reprend les réponses de la rapide : classer tout le monde vite, puis préciser les prétendants.
RAPIDE, FINE = 2, 6
DUEL_MAX = 80
#: Ce que demandent les épreuves d'outils et de code.
FENETRE_MINIMALE = 32768
#: Une épreuve commencée doit pouvoir finir avant la fin de la nuit.
MARGE_NUIT_S = 600.0
#: Lancés le soir, les bancs de nuit partent tout de suite : l'opérateur va se coucher. Lancés en journée, ils attendent minuit.
SOIR = 20.0
#: Essais de l'agent réel avec ses outils : un seul ne dit rien, les premiers verdicts changeaient d'un essai à l'autre.
ESSAIS_AGENT = 3
#: Laissé à celui qui attend pour prendre le bail rendu (son sondage est de 0,5 s).
RESPIRATION_S = 2.0


#: Un serveur qui tombe trois fois de suite sur la même épreuve n'est plus un accident.
PANNES_MAX = 2


NUIT_FINIE = "la nuit est finie ; ce qui est mesuré est gardé"


class ArretDemande(Exception):
    pass


class FinDeNuit(Exception):
    pass


def _verrou_de_file() -> Any:
    """Un seul processus déroule la file. Un script qui importe le backend créait sinon un second moteur, qui remettait dans la file la
    mesure que le vrai service était en train de faire (même piège que les campagnes de qualification)."""
    import fcntl

    from backend.core import etat

    f = open(etat.chemin("banc", "file.lock"), "w", encoding="utf-8")  # noqa: SIM115 - gardé ouvert : le fermer rendrait le verrou
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


@lru_cache(maxsize=None)
def _fenetres(competence: str) -> dict[int, int]:
    # La fenêtre demandée ne dépend que du niveau ; le raisonnement de niveau 5 met dix secondes à s'engendrer, on ne le tire pas ici.
    from backend.benchmark_suite.echelle import contexte

    if competence == "contexte":
        return {n: contexte.fenetre(n) for n in NIVEAUX}
    return {n: FENETRE_MINIMALE for n in NIVEAUX}


def dans_la_nuit(t: Optional[float] = None, marge_s: float = 0.0) -> bool:
    d = datetime.fromtimestamp((t or time.time()) + marge_s)
    return NUIT[0] <= d.hour + d.minute / 60 < NUIT[1]


def cette_nuit(t: Optional[float] = None) -> tuple[float, float]:
    """(début, fin) de la nuit qui vient, ou de celle en cours."""
    d = datetime.fromtimestamp(t or time.time())
    h = d.hour + d.minute / 60
    fin = d.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=0 if h < NUIT[1] else 1, hours=NUIT[1])
    debut = d if h >= SOIR or h < NUIT[1] else fin - timedelta(hours=NUIT[1])
    return debut.timestamp(), fin.timestamp()


def peut_tourner(options: dict[str, Any], t: Optional[float] = None) -> bool:
    """Une mesure de nuit a-t-elle le droit de commencer une épreuve maintenant ?"""
    if not options.get("nuit"):
        return True
    if options.get("jusqu_a"):
        return (options.get("des") or 0) <= (t or time.time()) < options["jusqu_a"] - MARGE_NUIT_S
    return dans_la_nuit(t, marge_s=MARGE_NUIT_S)


def _essai_agent(tag: str) -> bool:
    """Une vraie tâche de Hermes Agent sur le modèle déjà servi, verdict lu sur le disque et gardé."""
    from backend.core.config import get_settings
    from backend.model_intelligence.agentic_probe import probe, save_result
    from backend.ral.adapters.hermes_agent_cli import HermesAgentCliConfig

    r = probe(tag, config=HermesAgentCliConfig(model=tag, base_url=f"http://127.0.0.1:{get_settings().llamacpp_port}/v1", timeout_seconds=300))
    save_result(r)
    return bool(r.success)


def _verdict_agent(tag: str) -> Optional[bool]:
    from backend.model_intelligence.agentic_probe import measured_success_for

    return measured_success_for(tag)


def _sert_l_atelier(tag: str) -> bool:
    from backend.factory import modeles

    return any(r["model"] == tag for r in modeles.vue())


def _fabriquer(tag: str) -> Any:
    from backend.benchmark_suite.qualif import cibles
    from backend.benchmark_suite.qualif.executeurs import ExecuteurDirect, Reglage

    cible = cibles.cible(tag)
    if cible is None:
        raise KeyError(f"modèle inconnu de cette machine : {tag}")
    # -1 = réflexion sans limite, pour llama-server comme pour Strata. Sans le dire, Strata coupe celle d'Inkling à 2 048 jetons : le
    # 2026-12-26, ses deux raisonnements ratés s'arrêtaient au même jeton, 2 073, quand les autres modèles pensaient jusqu'au bout.
    # Aucune température envoyée : le serveur applique celle du catalogue ou de la fiche du modèle, comme pour une
    # mission. À 0, Bonsai et Qwen4 tournaient en rond jusqu'au plafond : 7 de ces 12 échecs passent à la température
    # servie, pour une réussite perdue sur 8 (2026-12-26).
    return ExecuteurDirect(cible, int(cibles.contexte_servi(tag) or 32768), Reglage(temperature=None, reasoning_budget_tokens=-1))


async def _bail(ex: Any, raison: str) -> Any:
    from backend.benchmark_suite.qualif.campagne import prendre_bail

    return await prendre_bail(ex.cible, ex.num_ctx, raison, 1800.0)


def _rendre(bail: Any) -> None:
    from backend.benchmark_suite.qualif.campagne import rendre_bail

    rendre_bail(bail)


def _voix_ouverte() -> bool:
    from backend.embeddings.client import voix_ouverte

    return voix_ouverte()


def _quelqu_un_attend() -> bool:
    """Le chat fait la queue pour la carte. La voix, elle, ne la fait pas : ses modèles tiennent à côté du banc, et Jarvis répondait en
    six à dix secondes au lieu de trois (2026-12-25). Une conversation à voix haute suspend donc la mesure."""
    from backend.runtime.execution_lease import get_execution_scheduler

    return _voix_ouverte() or bool(get_execution_scheduler().etat().get("en_attente"))


def _un_autre_s_en_sert(tag: str) -> bool:
    """Le même modèle sert quelqu'un d'autre. Un bail sur le même modèle se partage sans faire la queue : rien n'attend, donc rien ne
    faisait céder le banc. Le 2026-12-26, le briefing a attendu Gyro quinze minutes derrière une épreuve, et a perdu sa veille."""
    from backend.runtime.execution_lease import get_execution_scheduler

    return any(b.source != "qualification" for b in get_execution_scheduler().tient(tag))


def capacites(tag: str) -> dict[str, Any]:
    """Ce qu'il faut savoir d'un modèle avant de lui choisir des épreuves."""
    from backend.benchmark_suite.qualif import cibles
    from backend.benchmark_suite.qualif.modele import TypeModele

    c = cibles.cible(tag)
    if c is None:
        return {}
    return {"fenetre": int(cibles.contexte_servi(tag) or 0), "vram_gb": c.runtime.get("vram_gb"),
            "generatif": c.type in (TypeModele.GENERATIF, TypeModele.GENERATIF_VISION), "vision": bool(c.runtime.get("mmproj") or c.runtime.get("images")),
            "vitesse_catalogue": (c.runtime.get("vitesse") or {}).get("code")}


class MoteurBanc:
    def __init__(self, memoire: Optional[Memoire] = None, *, fabriquer: Callable[[str], Any] = _fabriquer,
                 bail: Callable[..., Any] = _bail, rendre: Callable[[Any], None] = _rendre,
                 attend: Callable[[], bool] = _quelqu_un_attend, voix: Callable[[], bool] = _voix_ouverte,
                 autre: Callable[[str], bool] = _un_autre_s_en_sert, reglage: Callable[[str], str] = reglage_de,
                 version: Callable[[str], str] = moteur_de,
                 capacites: Callable[[str], dict[str, Any]] = capacites, publier: Optional[Callable[..., None]] = None,
                 occupe: Optional[Callable[[], bool]] = None, seul: Callable[[], Any] = lambda: _verrou_de_file(),
                 essai_agent: Callable[[str], bool] = _essai_agent, verdict_agent: Callable[[str], Optional[bool]] = _verdict_agent,
                 demarrer_la_file: bool = True) -> None:
        self.memoire = memoire or Memoire()
        self._voix, self._autre = voix, autre
        self._essai_agent, self._verdict_agent = essai_agent, verdict_agent
        self._fabriquer, self._prendre, self._rendre, self._attend = fabriquer, bail, rendre, attend
        self._reglage, self.capacites, self._publier_fn, self._occupe = reglage, capacites, publier, occupe or _ancien_banc_actif
        self._version_de = version
        self._verrou = threading.Lock()
        self._active: Optional[dict[str, Any]] = None
        self._arret = threading.Event()
        self._reveil = threading.Event()
        self._fil: Optional[threading.Thread] = None
        self._seul, self._jeton = seul, None
        if demarrer_la_file and (self.memoire.passes(1, mem.EN_ATTENTE) or self.memoire.passes(1, mem.EN_COURS)):
            self._lancer_le_fil()

    # --- demandes -----------------------------------------------------------------------------------------------------------------

    def demander(self, genre: str, modeles: list[str], role: str = "", *, nuit: bool = False, serie: int = 0, rapide: bool = False,
                 nuit_de: Optional[tuple[float, float]] = None) -> str:
        if genre not in ("tri", "role", "duel", "profil"):
            raise ValueError(f"genre de mesure inconnu : {genre}")
        modeles = list(dict.fromkeys(modeles))
        if genre in ("role", "duel") and role not in ROLES:
            raise ValueError(f"le rôle {role or '(aucun)'} ne se mesure pas ici")
        if not modeles or (genre == "duel" and len(modeles) != 2):
            raise ValueError("un duel oppose deux modèles différents" if genre == "duel" else "choisir au moins un modèle")
        for m in modeles:
            c = self.capacites(m)
            if not c:
                raise ValueError(f"modèle inconnu de cette machine : {m}")
            if not c["generatif"]:
                raise ValueError(f"{m} ne converse pas : ce banc ne le mesure pas")
            if c["fenetre"] < FENETRE_MINIMALE:
                raise ValueError(f"{m} sert {c['fenetre']} jetons : il en faut {FENETRE_MINIMALE} pour les épreuves d'outils")
            if genre in ("role", "duel") and "vision" in ROLES[role] and not c["vision"]:
                raise ValueError(f"{m} ne lit pas les images")
        for p in self.memoire.passes(100, mem.EN_ATTENTE):
            if (p["genre"], p["role"], p["modeles"]) == (genre, role, modeles):
                raise ValueError("cette mesure est déjà dans la file")
        pid = self.memoire.demander(genre, role, modeles, {"nuit": nuit, "serie": serie, **({"rapide": True} if rapide else {}),
                                                               **({"des": nuit_de[0], "jusqu_a": nuit_de[1]} if nuit_de else {})})
        # Réveiller d'abord : un fil sur le point de s'arrêter voit la demande au lieu de la manquer.
        self._reveil.set()
        self._lancer_le_fil()
        return pid

    def demander_nuit(self, modeles: list[str]) -> list[str]:
        """Les bancs de cette nuit : un profil par modèle, le plus lent en dernier. Redemandés, ils remplacent ceux qui attendaient."""
        voulus = list(dict.fromkeys(modeles))
        if not voulus:
            raise ValueError("choisir au moins un modèle")
        caps = {m: self.capacites(m) for m in voulus}
        for m, c in caps.items():
            if not c or not c["generatif"] or c["fenetre"] < FENETRE_MINIMALE:
                raise ValueError(f"{m} ne se mesure pas ici")
        for p in self.memoire.passes(200, mem.EN_ATTENTE):
            if p["genre"] == "profil" and p["options"].get("jusqu_a"):
                self.arreter(p["id"])
        nuit = cette_nuit()
        return [self.demander("profil", [m], nuit=True, rapide=True, nuit_de=nuit)
                for m in sorted(voulus, key=lambda m: -(caps[m].get("vitesse_catalogue") or 0))]

    def arreter(self, pid: str) -> bool:
        with self._verrou:
            if self._active and self._active["id"] == pid:
                self._arret.set()
                return True
        p = self.memoire.passe(pid)
        if p and p["statut"] == mem.EN_ATTENTE:
            self.memoire.modifier(pid, statut=mem.ARRETEE, message="retirée de la file", fini_le=time.time())
            return True
        return False

    def active(self) -> Optional[dict[str, Any]]:
        with self._verrou:
            return dict(self._active) if self._active else None

    # --- la file ------------------------------------------------------------------------------------------------------------------

    def _lancer_le_fil(self) -> None:
        with self._verrou:
            if self._fil is None or not self._fil.is_alive():
                self._fil = threading.Thread(target=self._tourner, name="hermes-banc", daemon=True)
                self._fil.start()

    def _suivante(self) -> Optional[dict[str, Any]]:
        file = []
        for p in sorted(self.memoire.passes(200, mem.EN_ATTENTE), key=lambda p: p["cree_le"]):
            if p["options"].get("jusqu_a") and time.time() >= p["options"]["jusqu_a"] - MARGE_NUIT_S:
                self.memoire.modifier(p["id"], statut=mem.ARRETEE, message=NUIT_FINIE, fini_le=time.time())
            else:
                file.append(p)
        jour = [p for p in file if not p["options"].get("nuit")]
        return jour[0] if jour else next((p for p in file if peut_tourner(p["options"])), None)

    def _tourner(self) -> None:
        while True:
            self._reveil.clear()
            try:
                if self._jeton is None:
                    self._jeton = self._seul()
                    if self._jeton is None:
                        self._reveil.wait(60.0)
                        continue
                    self.memoire.reprendre_apres_arret()
                p = self._suivante()
                if p is not None and not self._occupe():
                    asyncio.run(self.executer(p["id"]))
                    continue
                if p is None and not self.memoire.passes(1, mem.EN_ATTENTE):
                    # Le fil s'arrête avec la file ; `demander` le relance.
                    with self._verrou:
                        if not self._reveil.is_set():
                            self._fil = None
                            return
            except Exception:  # noqa: BLE001 - une panne de base ne doit pas tuer la file
                logger.exception("file du banc")
            self._reveil.wait(60.0)

    async def executer(self, pid: str) -> None:
        p = self.memoire.passe(pid)
        if p is None:
            return
        self._arret.clear()
        with self._verrou:
            self._active = {"id": pid, "genre": p["genre"], "role": p["role"], "modeles": p["modeles"], "debut": time.time(),
                            "modele": "", "epreuve": "", "faites": 0, "gardees": 0}
        self.memoire.modifier(pid, statut=mem.EN_COURS, commence_le=p["commence_le"] or time.time(), message="")
        self._publier("debut", {"id": pid, "genre": p["genre"], "role": p["role"], "modeles": p["modeles"]})
        statut, message = mem.TERMINEE, ""
        tenue = _Tenue(self, p["options"])
        try:
            await {"tri": self._tri, "role": self._role, "duel": self._duel, "profil": self._profil}[p["genre"]](p, tenue)
        except ArretDemande:
            statut, message = mem.ARRETEE, "arrêtée ; ce qui est mesuré est gardé"
        except FinDeNuit:
            statut, message = (mem.ARRETEE, NUIT_FINIE) if p["options"].get("jusqu_a") else (mem.EN_ATTENTE, "suite la nuit prochaine")
        except Exception as exc:  # noqa: BLE001 - la panne se dit dans la mesure, elle ne remonte pas dans le fil
            logger.exception("mesure %s", pid)
            statut, message = mem.ECHOUEE, f"{type(exc).__name__} : {exc}"[:500]
        finally:
            await tenue.fermer()
            self.memoire.modifier(pid, statut=statut, message=message, resultat=self.resultat(p),
                                  fini_le=None if statut == mem.EN_ATTENTE else time.time())
            with self._verrou:
                self._active = None
            self._publier("fin", {"id": pid, "genre": p["genre"], "role": p["role"], "modeles": p["modeles"], "model": ", ".join(p["modeles"]), "statut": statut,
                                  "message": message})

    # --- les trois mesures ----------------------------------------------------------------------------------------------------------

    async def _tri(self, p: dict[str, Any], tenue: "_Tenue") -> None:
        for m in p["modeles"]:
            for c, n, g in TRI:
                await tenue.epreuve(m, c, n, g)

    async def _role(self, p: dict[str, Any], tenue: "_Tenue") -> None:
        await self._mesurer(p, tenue, ROLES[p["role"]])

    def competences_de(self, modele: str) -> tuple[str, ...]:
        """Ce qu'il y a à mesurer d'un modèle. Celui qui ne sert qu'à regarder des images ne passe pas l'heure des six autres."""
        from backend.core.config import load_models_config

        siens = {r for r, s in ((load_models_config() or {}).get("roles") or {}).items() if isinstance(s, dict) and s.get("model") == modele}
        if siens and siens <= {"vision", "perception"}:
            return ("vision",)
        return tuple(c for c in COMPETENCES if c != "vision" or self.capacites(modele).get("vision"))

    async def _profil(self, p: dict[str, Any], tenue: "_Tenue") -> None:
        for m in p["modeles"]:
            comps = self.competences_de(m)
            # Un modèle de vision qui tient une étape de l'Atelier passe aussi l'essai d'agent : sans verdict, un autre le remplaçait sans
            # rien dire (relecture d'interface du 2026-12-31).
            if (comps != ("vision",) or _sert_l_atelier(m)) and self._verdict_agent(m) is None:
                await tenue.agent(m)
            await self._mesurer({**p, "modeles": [m]}, tenue, comps)

    async def _mesurer(self, p: dict[str, Any], tenue: "_Tenue", competences: tuple[str, ...]) -> None:
        serie = int(p["options"].get("serie") or 0)
        for m in p["modeles"]:
            for c in competences:
                if c in ("relecture", "vision"):
                    await asyncio.to_thread(self._rejuger, m, c)
                h = self.historique(m, c, serie)
                haut = self._niveau_max(m, c)
                while (n := prochain(h, fin=RAPIDE if p["options"].get("rapide") else FINE, haut=haut)) is not None:
                    r = await tenue.epreuve(m, c, n, serie + len(h.get(n, [])))
                    h.setdefault(n, []).append(r)
            for k in self.memoire.cas():
                e = cas.epreuve(k)
                await tenue.passer(m, e.id, lambda e=e: e, "Cas réel")

    def _rejuger(self, modele: str, competence: str) -> None:
        """Un juge corrigé vaut aussi pour les échecs gardés : l'énoncé n'a pas changé et la réponse est là, une heure de carte
        évitée. Avant la montée, qui lit l'historique et ne repasse pas par une épreuve déjà jouée."""
        reglage = self._reglage(modele)
        for r in self.memoire.reponses(reglage=reglage, competences=[competence]):
            if r["reussi"] or (entiere := self.memoire.reponse(reglage, r["epreuve"])) is None:
                continue
            if engendrer(competence, r["niveau"], r["graine"]).juger(entiere["texte"], None).reussi:
                self.memoire.garder(**{k: v for k, v in entiere.items() if k != "le"} | {"reussi": True, "raison": ""})

    async def _duel(self, p: dict[str, Any], tenue: "_Tenue") -> None:
        """Des lots de dix épreuves, choisies là où les deux modèles sont le plus près d'une réussite sur deux : ailleurs, les deux
        réussissent ou les deux échouent, et l'épreuve n'apprend rien. Un lot sur deux commence par le second modèle, pour ne
        charger chacun qu'une fois par lot."""
        serie, (a, b) = int(p["options"].get("serie") or 0), p["modeles"]
        paires: list[tuple[bool, bool]] = []
        faites: dict[tuple[str, int], int] = {}
        par_comp: dict[str, list[tuple[float, bool]]] = {c: [] for c in ROLES[p["role"]]}
        k = 0
        while len(paires) < DUEL_MAX:
            lot = []
            for i in range(DUEL_LOT):
                c = list(par_comp)[(k * DUEL_LOT + i) % len(par_comp)]
                note = noter(par_comp[c])
                vise = round(note[0] if note else 3) + (i // len(par_comp)) % 2
                haut = min(self._niveau_max(m, c) for m in (a, b))
                n = max(1, min(haut, vise))
                lot.append((c, n, serie + faites.get((c, n), 0)))
                faites[c, n] = faites.get((c, n), 0) + 1
            rendu: dict[str, list[bool]] = {}
            for m in ((a, b) if k % 2 == 0 else (b, a)):
                rendu[m] = [await tenue.epreuve(m, *e) for e in lot]
            for (c, n, _), x, y in zip(lot, rendu[a], rendu[b]):
                paires.append((x, y))
                par_comp[c] += [(n, x), (n, y)]
            k += 1
            v = verdict_duel(paires)
            self.memoire.modifier(p["id"], resultat={"duel": v})
            p["duel"] = v
            if v["gagnant"] is not None:
                return

    # --- lecture ------------------------------------------------------------------------------------------------------------------

    def _niveau_max(self, modele: str, competence: str) -> int:
        """Un modèle à petite fenêtre ne joue pas les longs dossiers. Sa note les compte perdus (`fiche`) : sa limite, c'est sa fenêtre."""
        f = self.capacites(modele).get("fenetre") or 0
        return max([n for n, besoin in _fenetres(competence).items() if besoin <= f] or [0])

    def historique(self, modele: str, competence: str, serie: int = 0) -> dict[int, list[bool]]:
        """Réponses gardées de la série, par niveau, dans l'ordre des graines et sans trou."""
        return self._par_niveau(self.memoire.reponses(reglage=self._reglage(modele), competences=[competence]), serie)

    @staticmethod
    def _par_niveau(reponses: list[dict[str, Any]], serie: int = 0) -> dict[int, list[bool]]:
        par: dict[int, dict[int, bool]] = {}
        for r in reponses:
            if serie <= r["graine"] < serie + 1000:
                par.setdefault(r["niveau"], {})[r["graine"] - serie] = r["reussi"]
        sortie: dict[int, list[bool]] = {}
        for n, d in par.items():
            suite = []
            while len(suite) in d:
                suite.append(d[len(suite)])
            if suite:
                sortie[n] = suite
        return sortie

    def _version(self, modele: str) -> str:
        """La version du moteur qui sert ce modèle, ou rien : elle informe, elle n'empêche ni de mesurer ni de lire."""
        try:
            return self._version_de(modele)
        except Exception:  # noqa: BLE001 - modèle retiré du catalogue ou moteur absent
            return ""

    def fiche(self, modele: str, competences: tuple[str, ...], serie: Optional[int] = None,
              toutes: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        """La note d'un modèle sur des compétences, avec son réglage actuel ; à défaut, sa dernière note sous un ancien réglage."""
        siennes = [r for r in toutes if r["modele"] == modele] if toutes is not None else self.memoire.reponses(modele=modele)
        lignes = [r for r in siennes if r["competence"] in competences]
        if serie is not None:
            lignes = [r for r in lignes if serie <= r["graine"] < serie + 1000]
        try:
            actuel = self._reglage(modele)
        except Exception:  # noqa: BLE001 - modèle retiré du catalogue : son historique reste lisible
            actuel = ""
        bonnes = [r for r in lignes if r["reglage"] == actuel]
        ancien = not bonnes and bool(lignes)
        if ancien:
            bonnes = [r for r in lignes if r["reglage"] == lignes[-1]["reglage"]]
        versions, servie = sorted({r["moteur"] for r in bonnes if r["moteur"]}), self._version(modele)
        detail = {}
        for c in competences:
            r_c = [r for r in bonnes if r["competence"] == c]
            hors = [(n, False) for n in range(self._niveau_max(modele, c) + 1, 6) for _ in range(2)] if r_c else []
            note = noter([(r["niveau"], r["reussi"]) for r in r_c] + hors)
            niveaux: dict[int, list[int]] = {}
            for r in r_c:
                x = niveaux.setdefault(r["niveau"], [0, 0])
                x[0] += r["reussi"]
                x[1] += 1
            detail[c] = {"note": note[0] if note else None, "erreur": note[1] if note else None, "essais": len(r_c), "niveaux": niveaux,
                         "coupees": sum(r["fin"] != "finie" for r in r_c), "duree_s": round(sum(r["duree_s"] for r in r_c), 1)}
        reels = [r["reussi"] for r in siennes if r["competence"] == "cas" and r["reglage"] == actuel]
        notes = [(d["note"], d["erreur"]) for d in detail.values() if d["note"] is not None]
        vit = sorted(r["vitesse"] for r in bonnes if r["vitesse"])
        complet = len(notes) == len(competences)
        capacites = self.capacites(modele)
        return {"modele": modele, "note": round(sum(n for n, _ in notes) / len(notes), 2) if complet else None,
                "erreur": round(sum(e * e for _, e in notes) ** 0.5 / len(notes), 2) if complet else None,
                "competences": detail, # Les réponses d'avant le 2026-12-27 n'ont pas la vitesse de Strata : celle du catalogue, plutôt que rien.
                "vitesse": vit[len(vit) // 2] if vit else capacites.get("vitesse_catalogue"),
                "duree_moyenne_s": round(sum(r["duree_s"] for r in bonnes) / len(bonnes), 1) if bonnes else None,
                "le": max((r["le"] for r in bonnes), default=None), "a_remesurer": ancien,
                # Mesuré ailleurs que sur la version servie : la note tient, l'écran prévient (2026-12-29).
                "versions": versions, "version_servie": servie, "autre_version": bool(servie and any(x != servie for x in versions)),
                "cas": [sum(reels), len(reels)], **capacites}

    def resultat(self, p: dict[str, Any]) -> dict[str, Any]:
        serie = int(p["options"].get("serie") or 0)
        if p["genre"] == "tri":
            sortie = {}
            for m in p["modeles"]:
                vus = [self.memoire.reponse(self._reglage(m), identifiant(*t)) for t in TRI]
                sortie[m] = {"reussies": sum(bool(v and v["reussi"]) for v in vus), "jouees": sum(v is not None for v in vus), "total": len(TRI)}
            return {"tri": sortie}
        fiches = [self.fiche(m, ROLES[p["role"]] if p["role"] else self.competences_de(m), serie) for m in p["modeles"]]
        return {"fiches": fiches, **({"duel": p["duel"]} if p.get("duel") else {})}

    def vue(self) -> dict[str, Any]:
        """L'onglet : chaque rôle avec son titulaire, sa note, et les autres modèles déjà mesurés sur les mêmes compétences."""
        from backend.benchmark_suite.qualif import cibles
        from backend.core.config import load_models_config

        cfg = load_models_config() or {}
        toutes = self.memoire.reponses()
        connus = {c.tag for c in cibles.modeles()}
        mesurables = sorted(t for t in connus if (c := self.capacites(t)) and c["generatif"] and c["fenetre"] >= FENETRE_MINIMALE)
        mesures = [t for t in mesurables if any(r["modele"] == t for r in toutes)]
        fiches: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}

        def fiche(m: str, comps: tuple[str, ...]) -> dict[str, Any]:
            if (m, comps) not in fiches:
                fiches[m, comps] = self.fiche(m, comps, toutes=toutes)
            return fiches[m, comps]

        from backend.runtime.role_overrides import proposable

        catalogue, bruts = cfg.get("llamacpp") or {}, cfg.get("roles") or {}

        def tient(role: str, m: str) -> bool:
            s = bruts.get(role)
            return proposable(role, s if isinstance(s, dict) else {}, m, catalogue.get(m) or {})

        agent = {m: self._verdict_agent(m) for m in mesurables}
        # Chaque compétence notée seule : une passe interrompue montre déjà ce qu'elle sait.
        profils = []
        for m in mesures:
            f = fiche(m, tuple(COMPETENCES))
            notes = {c: d["note"] for c, d in f["competences"].items() if d["note"] is not None}
            if notes:
                profils.append({k: f[k] for k in ("modele", "competences", "vitesse", "duree_moyenne_s", "a_remesurer",
                                                       "versions", "version_servie", "autre_version")}
                               | {"moyenne": round(sum(notes.values()) / len(notes), 2)})
        roles = []
        for role, comps in ROLES.items():
            brut = (cfg.get("roles") or {}).get(role) or {}
            tag = brut.get("model") if isinstance(brut, dict) else brut
            if not tag:
                continue
            service = bool(isinstance(brut, dict) and brut.get("resident_service"))
            # Un service à part tourne sur le processeur : lui opposer les modèles de la carte proposait Mistral pour les résumés de fond.
            classes = [] if service else sorted((f for m in mesures if m != tag and tient(role, m) and (f := fiche(m, comps))["note"] is not None),
                                                key=lambda f: -f["note"])
            titulaire = fiche(tag, comps) if tag in connus else {"modele": tag}
            roles.append({"role": role, "competences": list(comps), "titulaire": titulaire, "candidats": classes,
                          "conseil": conseiller(role, titulaire, classes, service=service, agent=agent)})
        return {"roles": roles, "competences": {k: v[0] for k, v in COMPETENCES.items()}, "modeles": mesurables, "active": self.active(),
                "profils": sorted(profils, key=lambda p: -p["moyenne"]),
                "passes": self.memoire.passes(40), "cas": self.memoire.cas(), "nuit": list(NUIT), "agent": agent,
                "reste": {m: self._reste(m, toutes) for m in mesurables if (catalogue.get(m) or {}).get("reserve_a") != []}}

    def _reste(self, modele: str, toutes: list[dict[str, Any]]) -> list[str]:
        """Les compétences qu'une nuit rapide aurait encore à mesurer sous le réglage actuel."""
        try:
            actuel = self._reglage(modele)
        except Exception:  # noqa: BLE001 - un fichier absent : rien à mesurer ici
            return []
        siennes = [r for r in toutes if r["reglage"] == actuel]
        return [c for c in self.competences_de(modele)
                if prochain(self._par_niveau([r for r in siennes if r["competence"] == c]), fin=RAPIDE, haut=self._niveau_max(modele, c)) is not None]

    def _publier(self, cle: str, charge: dict[str, Any]) -> None:
        try:
            if self._publier_fn is not None:
                self._publier_fn(EVENEMENTS[cle], charge)
                return
            from backend.core.event_hub import get_event_hub

            get_event_hub().publish(EVENEMENTS[cle], charge)
        except Exception:  # noqa: BLE001 - une mesure ne tombe pas pour un bus
            pass


class _Tenue:
    """Le modèle chargé en ce moment, son bail et son client. Change de modèle quand l'épreuve suivante en demande un autre."""

    def __init__(self, moteur: MoteurBanc, options: dict[str, Any]) -> None:
        self.m, self.options = moteur, options
        self.tag, self.ex, self.bail = "", None, None

    async def fermer(self) -> None:
        ex, self.ex, bail, self.bail, self.tag = self.ex, None, self.bail, None, ""
        try:
            if ex is not None:
                await ex.fermer()
        finally:
            if bail is not None:
                self.m._rendre(bail)

    async def _ouvrir(self, tag: str) -> None:
        await self.fermer()
        while self.m._autre(tag):
            if self.m._arret.is_set():
                raise ArretDemande
            await asyncio.sleep(1.0)
        ex = self.m._fabriquer(tag)
        # L'attente du bail peut durer une demi-heure : « Arrêter » n'y avait aucun effet (2026-12-26).
        demande = asyncio.ensure_future(self.m._prendre(ex, f"banc : {tag}"))
        while not demande.done():
            await asyncio.wait({demande}, timeout=1.0)
            if not demande.done() and (self.m._arret.is_set() or not peut_tourner(self.options)):
                demande.cancel()
                recu = (await asyncio.gather(demande, return_exceptions=True))[0]
                if recu is not None and not isinstance(recu, BaseException):
                    self.m._rendre(recu)  # accordé pendant l'annulation : le garder bloquerait la carte
                raise ArretDemande if self.m._arret.is_set() else FinDeNuit
        self.bail = demande.result()
        self.tag, self.ex = tag, ex
        from backend.runtime.execution_lease import porter

        await porter(self.bail, ex.preparer())

    async def epreuve(self, tag: str, competence: str, niveau: int, graine: int) -> bool:
        return await self.passer(tag, identifiant(competence, niveau, graine), lambda: engendrer(competence, niveau, graine),
                                 f"{COMPETENCES[competence][0]}, niveau {niveau}")

    async def agent(self, tag: str) -> None:
        """Le modèle avec les vrais outils de Hermes Agent. Un essai ne se coupe pas : la carte se rend entre deux."""
        m = self.m
        for i in range(ESSAIS_AGENT):
            if m._arret.is_set():
                raise ArretDemande
            if not peut_tourner(self.options):
                raise FinDeNuit
            if self.bail is not None and self._ceder(tag):
                await self._respirer()
            if self.tag != tag or self.ex is None:
                await self._ouvrir(tag)
            with m._verrou:
                if m._active:
                    m._active.update(modele=tag, epreuve=f"Outils de l'agent, essai {i + 1} sur {ESSAIS_AGENT}")
            try:
                await asyncio.to_thread(m._essai_agent, tag)
            except Exception as exc:  # noqa: BLE001 - une panne de l'agent n'est pas un refus du modèle : rien n'est gardé, les notes suivent
                logger.warning("essai de l'agent avec %s : %s", tag, exc)
                return

    async def passer(self, tag: str, eid: str, faire: Callable[[], Epreuve], titre: str) -> bool:
        m = self.m
        if m._arret.is_set():
            raise ArretDemande
        if not peut_tourner(self.options):
            raise FinDeNuit
        reglage = m._reglage(tag)
        deja = m.memoire.reponse(reglage, eid)
        # Un « pas fini » sous un délai plus court que celui d'aujourd'hui ne dit rien du modèle : on rejoue.
        if deja and deja["fin"] == "trop_long" and deja["duree_s"] < delai(deja["competence"] == "outils", deja["niveau"]):
            deja = None
        with m._verrou:
            if m._active:
                m._active.update(modele=tag, epreuve=titre)
                m._active["gardees" if deja else "faites"] += 1
        if deja:
            return bool(deja["reussi"])
        e, r = await self._passer(tag, faire)
        m.memoire.garder(reglage=reglage, epreuve=e.id, modele=tag, competence=e.competence, niveau=e.niveau, graine=e.graine,
                         reussi=r.verdict.reussi, fin=r.fin, raison=r.verdict.raison[:2000], texte=r.texte, jetons=r.jetons,
                         vitesse=r.vitesse, tours=r.tours, duree_s=r.duree_s, moteur=m._version(tag))
        m._publier("epreuve", {"modele": tag, "epreuve": e.id, "reussi": r.verdict.reussi, "duree_s": r.duree_s})
        return r.verdict.reussi

    async def _passer(self, tag: str, faire: Callable[[], Epreuve]) -> tuple[Epreuve, Passage]:
        """Joue l'épreuve, et la rejoue si la carte a dû être rendue ou si le serveur est tombé : ni l'un ni l'autre n'est une réponse
        du modèle. Une épreuve d'outils dure jusqu'à un quart d'heure, le chat n'attend pas jusque-là."""
        from backend.runtime.execution_lease import porter

        pannes = 0
        while True:
            e = await asyncio.to_thread(faire)  # neuve à chaque essai : le monde des outils garde les actes du précédent
            if self.bail is not None and self._ceder(tag):
                await self._respirer()
            if self.tag != tag or self.ex is None:
                await self._ouvrir(tag)
            tache = asyncio.ensure_future(porter(self.bail, jouer(self.ex, e)))
            cede = False
            while not tache.done():
                await asyncio.wait({tache}, timeout=1.0)
                cede = not tache.done() and self._ceder(tag)
                if not tache.done() and (cede or self.m._arret.is_set()):
                    tache.cancel()
                    await asyncio.gather(tache, return_exceptions=True)
                    if self.m._arret.is_set():
                        raise ArretDemande
                    break
            if cede:
                await self._respirer()
                continue
            try:
                return e, tache.result()
            except Exception as exc:  # noqa: BLE001 - la voix peut reprendre la carte, et le serveur avec
                pannes += 1
                if pannes > PANNES_MAX:
                    raise
                logger.warning("épreuve rejouée, le serveur de %s a lâché : %s", tag, exc)
                await self._respirer()

    def _ceder(self, tag: str) -> bool:
        return self.m._attend() or self.m._autre(tag)

    async def _respirer(self) -> None:
        await self.fermer()
        await asyncio.sleep(RESPIRATION_S)
        while self.m._voix() and not self.m._arret.is_set():
            await asyncio.sleep(1.0)
        if self.m._arret.is_set():
            raise ArretDemande


def _ancien_banc_actif() -> bool:
    try:
        from backend.benchmark_suite.qualif.campagne import get_moteur

        return get_moteur().active() is not None
    except Exception:  # noqa: BLE001
        return False


_moteur: Optional[MoteurBanc] = None
_creation = threading.Lock()


def get_moteur_banc() -> MoteurBanc:
    global _moteur
    with _creation:
        if _moteur is None:
            _moteur = MoteurBanc()
        return _moteur
