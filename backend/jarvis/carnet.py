"""Le carnet de Jarvis : notes, listes, agenda, rappels, souvenirs et options, sur le PC, hors du dépôt.

Un fichier JSON écrit de façon atomique : quelques centaines d'entrées, un seul écrivain, et un opérateur qui peut l'ouvrir.
Les rappels vivent ici et pas sur le téléphone : ils doivent survivre à un écran fermé et à un redémarrage (D22).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Optional

from backend import historique
from backend.jarvis import dates
from backend.core import proprietaire
from backend.jarvis.reglages import combinaisons, reglages

logger = logging.getLogger(__name__)

OPTIONS = {"prenom": "", "ville_meteo": "", "silence_debut": "22:00", "silence_fin": "07:00", "mot_eveil": False,
           "assistant": True, "voix_fond": True, "combinaison": "rapide", "bilan_du_soir": "21:00", "alerte_mails": True}
_LISTE_DEFAUT = "courses"
AVANCE_AGENDA_S = 3600.0


class Carnet:
    def __init__(self) -> None:
        from backend.core import etat

        self._fichier = etat.chemin("jarvis", "carnet.json")
        self._verrou = threading.RLock()
        self.d: dict[str, Any] = {"notes": [], "listes": {}, "agenda": [], "rappels": [], "souvenirs": [], "memos": [], "sante": [],
                                 "anniversaires": [], "routines": {}, "annonces": {}, "options": {}}
        try:
            self.d.update(json.loads(self._fichier.read_text(encoding="utf-8")))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            logger.exception("carnet illisible, conservé de côté")
            self._fichier.replace(self._fichier.with_suffix(f".{int(time.time())}.illisible"))
        for cle in ("repas", "placard", "favoris"):
            self.d.setdefault(cle, [])
        self.d.setdefault("achats", {})
        if anciens := self.d.pop("menus", None):
            # Avant le 2026-12-30, un jour n'avait qu'un dîner, rangé par date. L'original reste de côté pour un retour en arrière.
            self.d["menus_avant"] = anciens
            self.d["repas"] += [{"id": f"{j}:diner", "jour": j, "moment": "diner", **m,
                                 "ingredients": [{"nom": n, "quantite": ""} for n in m.get("ingredients") or []]} for j, m in anciens.items()]
        self._vu = historique.etat_du_carnet(self.d)

    def _ecrire(self, *, trace: bool = True) -> None:
        """`trace=False` : ce que l'heure fait seule (un rappel échu) n'est pas un changement à annuler."""
        provisoire = self._fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps(self.d, ensure_ascii=False, indent=1), encoding="utf-8")
        provisoire.replace(self._fichier)
        avant, self._vu = self._vu, historique.etat_du_carnet(self.d)
        if trace:
            try:
                historique.noter_le_carnet(avant, self._vu)
            except OSError:
                logger.warning("historique du carnet non écrit", exc_info=True)

    def _entree(self, **champs: Any) -> dict[str, Any]:
        return {"id": uuid.uuid4().hex[:12], "cree_a": time.time(), **champs}

    # ── notes, souvenirs ─────────────────────────────────────────────

    def noter(self, texte: str) -> dict[str, Any]:
        with self._verrou:
            e = self._entree(texte=texte)
            self.d["notes"].append(e)
            self._ecrire()
            return e

    def retenir(self, texte: str) -> dict[str, Any]:
        with self._verrou:
            e = self._entree(texte=texte)
            self.d["souvenirs"].append(e)
            self._ecrire()
            return e

    def corriger(self, ident: str, texte: str) -> bool:
        with self._verrou:
            for e in self.d["souvenirs"] + self.d["notes"]:
                if e["id"] == ident:
                    e["texte"] = texte
                    self._ecrire()
                    return True
            return False

    def oublier(self, fragment: str) -> Optional[dict[str, Any]]:
        with self._verrou:
            for e in reversed(self.d["souvenirs"]):
                if fragment.lower() in e["texte"].lower():
                    self.retirer(e["id"])
                    return e
            return None

    # ── listes ───────────────────────────────────────────────────────

    def articles(self, nom: str = _LISTE_DEFAUT) -> list[dict[str, Any]]:
        return list(self.d["listes"].get(nom, []))

    def a_acheter(self, nom: str = _LISTE_DEFAUT) -> list[dict[str, Any]]:
        """Sans ce qui est déjà coché à l'écran : Jarvis ne lit pas à voix haute ce qui est dans le chariot."""
        return [a for a in self.articles(nom) if not a.get("fait")]

    def retirer_article(self, texte: str, nom: str = _LISTE_DEFAUT) -> bool:
        with self._verrou:
            liste = self.d["listes"].get(nom, [])
            reste = [a for a in liste if texte.lower() not in a["texte"].lower()]
            if len(reste) == len(liste):
                return False
            self.d["listes"][nom] = reste
            self._ecrire()
            return True

    def vider_liste(self, nom: str = _LISTE_DEFAUT) -> int:
        with self._verrou:
            n = len(self.d["listes"].get(nom, []))
            self.d["listes"][nom] = []
            self._ecrire()
            return n

    # ── agenda, rappels ──────────────────────────────────────────────

    def ajouter_evenement(self, titre: str, debut: float) -> dict[str, Any]:
        with self._verrou:
            # Redit deux fois, un rendez-vous apparaissait deux fois : la seconde phrase confirme, elle n'en crée pas un autre.
            for e in self.d["agenda"]:
                if e["debut"] == debut and e["titre"].replace("-", " ").lower() == titre.replace("-", " ").lower():
                    return e
            e = self._entree(titre=titre, debut=debut)
            self.d["agenda"].append(e)
            self._ecrire()
            return e

    def evenements(self, debut: float, fin: float) -> list[dict[str, Any]]:
        """Les siens et ceux des agendas extérieurs reliés : la page, Jarvis, les menus et le point du matin lisent tous ici."""
        from backend.quotidien import agendas

        return sorted([*(e for e in self.d["agenda"] if debut <= e["debut"] < fin), *agendas.entre(debut, fin)], key=lambda e: e["debut"])

    def ajouter_rappel(self, texte: str, echeance: float, genre: str = "rappel", *, repete: str = "") -> dict[str, Any]:
        with self._verrou:
            e = self._entree(texte=texte, echeance=echeance, genre=genre, **({"repete": repete} if repete else {}))
            self.d["rappels"].append(e)
            self._ecrire()
            return e

    def rappels(self, genre: str = "") -> list[dict[str, Any]]:
        return sorted((r for r in self.d["rappels"] if not genre or r["genre"] == genre), key=lambda r: r["echeance"])

    def echus(self, maintenant: float) -> list[dict[str, Any]]:
        with self._verrou:
            echus = [dict(r) for r in self.d["rappels"] if r["echeance"] <= maintenant]
            if echus:
                for r in self.d["rappels"]:
                    # Un rappel qui revient sonne une fois au retour d'un PC éteint, pas une fois par jour manqué.
                    while r.get("repete") and r["echeance"] <= maintenant:
                        r["echeance"] = dates.suivante(datetime.fromtimestamp(r["echeance"]), r["repete"]).timestamp()
                self.d["rappels"] = [r for r in self.d["rappels"] if r["echeance"] > maintenant]
                self._ecrire(trace=False)
            return echus

    def deplacer(self, ident: str, moment: float, *, repete: Optional[str] = None) -> bool:
        """Un autre moment pour un rappel ou un rendez-vous ; `repete` à `None` garde le rythme."""
        with self._verrou:
            for e, cle in [(e, "echeance") for e in self.d["rappels"]] + [(e, "debut") for e in self.d["agenda"]]:
                if e["id"] == ident:
                    e[cle] = moment
                    e.pop("annonce", None)
                    if repete is not None and cle == "echeance":
                        e["repete"] = repete
                    self._ecrire()
                    return True
            return False

    def renommer(self, ident: str, texte: str) -> bool:
        with self._verrou:
            for e, cle in [(e, "texte") for k in ("rappels", "notes", "souvenirs") for e in self.d[k]] + [(e, "titre") for e in self.d["agenda"]]:
                if e["id"] == ident:
                    e[cle] = texte
                    self._ecrire()
                    return True
            return False

    # ── mémos, journal de santé ──────────────────────────────────────

    def ajouter(self, rubrique: str, texte: str) -> dict[str, Any]:
        with self._verrou:
            e = self._entree(texte=texte)
            self.d[rubrique].append(e)
            self._ecrire()
            return e

    # ── anniversaires ────────────────────────────────────────────────

    def ajouter_anniversaire(self, nom: str, jour: int, mois: int) -> dict[str, Any]:
        with self._verrou:
            cle = nom.casefold()
            self.d["anniversaires"] = [a for a in self.d["anniversaires"] if a["nom"].casefold() != cle]
            e = self._entree(nom=nom, jour=jour, mois=mois)
            self.d["anniversaires"].append(e)
            self._ecrire()
            return e

    def anniversaires_du(self, d: datetime) -> list[dict[str, Any]]:
        return [a for a in self.d["anniversaires"] if (a["jour"], a["mois"]) == (d.day, d.month)]

    def prochains_anniversaires(self, maintenant: datetime) -> list[tuple[int, dict[str, Any]]]:
        """(jours restants, anniversaire), du plus proche au plus lointain. Le 29 février tombe le 1er mars d'une année
        ordinaire : un anniversaire ne disparaît pas trois années sur quatre."""
        aujourdhui = maintenant.replace(hour=0, minute=0, second=0, microsecond=0)

        def prochaine(a: dict[str, Any]) -> datetime:
            for annee in (aujourdhui.year, aujourdhui.year + 1):
                try:
                    d = aujourdhui.replace(year=annee, month=a["mois"], day=a["jour"])
                except ValueError:
                    d = aujourdhui.replace(year=annee, month=3, day=1)
                if d >= aujourdhui:
                    return d
            return aujourdhui.replace(year=aujourdhui.year + 2, month=3, day=1)

        return sorted((((prochaine(a) - aujourdhui).days, a) for a in self.d["anniversaires"]), key=lambda x: x[0])

    # ── routines parlées ─────────────────────────────────────────────

    def ecrire_routine(self, nom: str, etapes: list[str]) -> None:
        with self._verrou:
            self.d["routines"][nom] = etapes
            self._ecrire()

    def retirer_routine(self, nom: str) -> bool:
        with self._verrou:
            present = self.d["routines"].pop(nom, None) is not None
            if present:
                self._ecrire()
            return present

    # ── ce que Jarvis dit sans qu'on le lui demande ──────────────────

    def annonces(self, maintenant: datetime) -> list[str]:
        """Ce qui est à annoncer maintenant, une seule fois : le carnet se souvient de ce qu'il a dit, un redémarrage du
        backend ne répète rien. Rien pendant le silence : ce qui tombe la nuit attend la fin du silence."""
        if self.en_silence(maintenant):
            return []
        with self._verrou:
            dites: list[str] = []
            change = False
            jour = maintenant.strftime("%Y-%m-%d")
            if self.d["annonces"].get("anniversaires") != jour:
                self.d["annonces"]["anniversaires"] = jour
                change = True
                for quand, d in (("Aujourd'hui", maintenant), ("Demain", maintenant + timedelta(days=1))):
                    dites += [f"{quand}, c'est l'anniversaire de {a['nom']}." for a in self.anniversaires_du(d)]
            # Une fois par soir, dans l'heure qui suit : allumé à 23 h, le PC n'annonce pas un bilan de 21 h.
            soir = str(self.options()["bilan_du_soir"])
            if soir and self.d["annonces"].get("bilan") != jour and soir <= maintenant.strftime("%H:%M") < f"{int(soir[:2]) + 1:02d}{soir[2:]}":
                from backend.jarvis.bilan import ANNONCE

                self.d["annonces"]["bilan"] = jour
                change = True
                dites.append(ANNONCE)
            limite = maintenant.timestamp() + AVANCE_AGENDA_S
            for e in self.d["agenda"]:
                if not e.get("annonce") and maintenant.timestamp() < e["debut"] <= limite:
                    e["annonce"] = True
                    change = True
                    # Ajouté moins d'une heure avant : l'opérateur vient de le dire, inutile de le lui répéter.
                    if e["cree_a"] <= e["debut"] - AVANCE_AGENDA_S:
                        dites.append(f"Dans moins d'une heure : {e['titre']}.")
            if change:
                self._ecrire()
            return dites

    # ── commun ───────────────────────────────────────────────────────

    def remettre(self, avant: dict[str, Any], apres: dict[str, Any]) -> None:
        """Défait un changement de l'historique. Refuse si l'une des entrées a rechangé depuis : ce serait perdre le plus récent."""
        with self._verrou:
            actuel = historique.etat_du_carnet(self.d)
            if any((list(actuel[i]) if i in actuel else None) != (list(v) if v else None) for i, v in apres.items()):
                raise ValueError("cela a encore changé depuis : l'annuler effacerait le plus récent")
            for ident, voulu in avant.items():
                for rubrique in (voulu or apres[ident])[:1]:
                    liste = (self.d["listes"].setdefault(rubrique.split(":", 1)[1], []) if rubrique.startswith("listes:")
                             else self.d[rubrique])
                    place = next((n for n, e in enumerate(liste) if e.get("id") == ident), None)
                    if voulu is None:
                        liste.pop(place) if place is not None else None
                    elif place is None:
                        liste.append(voulu[1])
                    else:
                        liste[place] = voulu[1]
            self._ecrire(trace=False)

    def retirer(self, ident: str) -> bool:
        """L'« Annuler » de toute carte : ce que Jarvis a créé sans confirmation se défait d'un toucher (D13)."""
        with self._verrou:
            for cle in ("notes", "agenda", "rappels", "souvenirs", "memos", "sante", "anniversaires", "repas", "placard", "favoris"):
                avant = len(self.d[cle])
                self.d[cle] = [e for e in self.d[cle] if e["id"] != ident]
                if len(self.d[cle]) != avant:
                    if cle == "repas":
                        from backend.quotidien import courses

                        courses.delier(self, ident)
                    self._ecrire()
                    return True
            for nom, liste in self.d["listes"].items():
                reste = [a for a in liste if a["id"] != ident]
                if len(reste) != len(liste):
                    self.d["listes"][nom] = reste
                    self._ecrire()
                    return True
            return False

    def options(self) -> dict[str, Any]:
        return {**OPTIONS, **self.d["options"]}

    def regler(self, valeurs: dict[str, Any]) -> dict[str, Any]:
        with self._verrou:
            for cle, valeur in valeurs.items():
                if cle not in OPTIONS or type(valeur) is not type(OPTIONS[cle]):
                    raise ValueError(f"option inconnue ou de mauvais type : {cle}")
                if cle == "bilan_du_soir" and valeur and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", valeur):
                    raise ValueError("heure attendue sous la forme 21:00, ou rien pour couper le bilan")
                if cle == "combinaison" and valeur not in combinaisons():
                    raise ValueError(f"combinaison inconnue : {valeur}")
                self.d["options"][cle] = proprietaire.valide(valeur) if cle == "prenom" else valeur
            self._ecrire()
            if "prenom" in valeurs:
                reglages.cache_clear()
            return self.options()

    def en_silence(self, maintenant: datetime) -> bool:
        o = self.options()
        heure, debut, fin = maintenant.strftime("%H:%M"), o["silence_debut"], o["silence_fin"]
        return debut <= heure or heure < fin if debut > fin else debut <= heure < fin

    def public(self) -> dict[str, Any]:
        return {**self.d, "options": self.options()}


_carnet: Optional[Carnet] = None


def carnet() -> Carnet:
    global _carnet
    if _carnet is None:
        _carnet = Carnet()
    return _carnet


def remplacer(nouveau: Optional[Carnet]) -> None:
    global _carnet
    _carnet = nouveau


JARVIS_EVENTS = {"rappel_echu": "jarvis.rappel.echu"}


async def _rappel_de_la_memoire(maintenant: datetime) -> None:
    """Un rappel de la mémoire par jour (refonte Mémoire) : voix et téléphone par le même événement que les annonces,
    Telegram en repli. Jamais pendant le silence ; une erreur ici ne coupe pas les rappels du carnet."""
    if carnet().en_silence(maintenant):
        return
    try:
        from backend.core.agent_registry import get_agent_registry
        from backend.core.event_hub import get_event_hub
        from backend.memory import rappel_du_jour

        echo = get_agent_registry().get("echo")
        with echo._session_factory() as session:
            texte = await asyncio.to_thread(rappel_du_jour.choisir, session, maintenant)
        if texte:
            get_event_hub().publish(JARVIS_EVENTS["rappel_echu"], {"id": "", "texte": texte, "genre": "annonce"})
            from backend.services import telegram

            await asyncio.to_thread(telegram.envoyer, texte, None)
    except Exception:  # noqa: BLE001
        logger.debug("rappel de la mémoire impossible", exc_info=True)


async def boucle_rappels() -> None:
    """L'échéance part sur le bus : la notification et la voix l'y lisent, chacune de son côté."""
    from backend.core.event_hub import get_event_hub

    while True:
        await asyncio.sleep(1.0)
        try:
            for r in carnet().echus(time.time()):
                get_event_hub().publish(JARVIS_EVENTS["rappel_echu"], {"id": r["id"], "texte": r["texte"],
                                                               "genre": r["genre"]})
            for texte in carnet().annonces(datetime.now()):
                get_event_hub().publish(JARVIS_EVENTS["rappel_echu"], {"id": "", "texte": texte, "genre": "annonce"})
            await _rappel_de_la_memoire(datetime.now())
        except Exception:  # noqa: BLE001 — un rappel en échec ne doit pas arrêter les suivants
            logger.exception("rappels en échec")
