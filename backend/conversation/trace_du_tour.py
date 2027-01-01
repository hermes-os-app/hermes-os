"""Ce qu'un tour laisse voir : gestes, accords, mesures et inspection (sorti de `routes.py` le 2026-12-28)."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from backend.conversation import preuve_des_dires as _preuve_des_dires
from .contexte_du_tour import _contexte_projet_du_tour

logger = logging.getLogger("hermes_os.conversation.trace_du_tour")


#: Le flux de jetons de l'Assistant, publié jeton par jeton (HOS-181).
#:
#: Venu de `api/routes/chat.py`, retiré le 2026-09-28 faute d'appelant : il en
#: était le seul éditeur, alors que l'Assistant passe ici. La figure de
#: l'opérateur du Cockpit guette `chat.token` pour sa posture « réflexion » —
#: elle ne l'avait donc jamais reçu d'une vraie conversation.
CHAT_EVENTS: dict[str, str] = {
    "token": "chat.token",
}


def _mesure_du_relais(avant: tuple[int, int, int], apres: tuple[int, int, int],
                      minuteur: Any) -> dict[str, Any]:
    """Ce que llama-server a compté pendant le tour, et le débit qui en suit.

    Jusqu'ici le chat notait des **morceaux de flux** comme des jetons :
    « 3 jetons à 6,9 tok/s », « 202 jetons en 911 s, 0,2 tok/s » au journal
    d'audit — un tour d'agent produit l'essentiel de ses jetons en appels
    d'outils et en réflexion, qu'aucun morceau ne porte. Le débit est celui
    du tour, outils compris : le nommer autrement serait faux.
    """
    from backend.execution.objectif_et_mesure import _mesure_du_tour

    mesure = dict(_mesure_du_tour(avant, apres))
    duree_s = (getattr(minuteur, "duration_ms", 0) or 0) / 1000
    if mesure.get("completion_tokens") and duree_s > 0:
        mesure["debit_tok_s"] = round(mesure["completion_tokens"] / duree_s, 1)
    return mesure


def _inspection_directe(model_messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                        project_id: str) -> dict[str, Any]:
    """Ce que le chemin direct a réellement envoyé au modèle ce tour —
    compté sur `model_messages`, pas estimé ailleurs."""
    systemes = [m for m in model_messages if m.get("role") == "system"]
    return {
        "chemin": "direct",
        "projet": project_id or None,
        "envoye": {
            "consignes_systeme_car": len(systemes[0].get("content", "")) if systemes else 0,
            # Le bloc de résumé (ou d'annonce de troncature) est le second
            # message système, quand il existe (`build_model_messages`).
            "resume_injecte": len(systemes) > 1,
            "messages_historique": sum(1 for m in model_messages if m.get("role") in ("user", "assistant")),
            "caracteres": sum(len(m.get("content", "")) for m in model_messages),
        },
        "outils_offerts": [((t.get("function") or {}).get("name") or "") for t in tools],
        # Chemin direct : rien de la mémoire n'est injecté, elle n'est
        # atteinte que par un outil `memory_*`. Le harnais Hermes Agent,
        # lui, reçoit le contexte compilé (`connaissances_injectees`).
        "memoire": "chemin direct : par outil seulement (memory_*), rien d'injecté",
        # Le contexte de l'espace projet, recalculé ici exactement comme
        # `build_model_messages` l'a fait (même fonction, mêmes données).
        "projet_injecte": _contexte_projet_du_tour(project_id)[1] or None,
    }


def _noms_des_competences() -> list[str]:
    from backend.skills import registre

    return [c.nom for c in registre.lire()]


def _inspection_harnais(message: str, rattrapage: str, amorce: str, project_id: str) -> dict[str, Any]:
    """Ce que Hermes OS envoie à la session d'agent — et ce qu'il ne voit pas."""
    return {
        "chemin": "harnais",
        "projet": project_id or None,
        "envoye": {
            "message_car": len(message),
            "rattrapage_car": len(rattrapage),
            "consignes_session_car": len(amorce),
        },
        # L'agent tient son propre historique, sa compression et sa mémoire :
        # Hermes OS ne les observe pas, et ne prétend pas les connaître.
        "non_observable": "historique, compression et mémoire de la session d'agent",
    }


_CARTE = re.compile(r'"carte"\s*:\s*(\{[^{}]*\})')


class _TraceDuTour:
    """Les outils appelés et les accords Aegis d'un tour, gardés avec la
    réponse : sa provenance, relisible après rechargement."""

    def __init__(self) -> None:
        self.outils: list[str] = []
        self.accords: list[dict[str, str]] = []
        #: Les consignes ajoutées par l'opérateur pendant ce tour, reçues par l'agent.
        self.consignes: list[str] = []
        #: Les chemins qu'un outil d'écriture terminé dit avoir touchés.
        self.ecrits: list[str] = []
        self.fichiers: list[dict[str, Any]] = []
        #: Le début du tour : un fichier dont la date de modification est
        #: antérieure n'a pas été écrit par ce tour, quoi qu'en dise l'outil.
        self.debut = time.time()
        self.questions: list[dict[str, Any]] = []
        #: Où commence la réponse, une fois le dernier outil rendu : avant, l'agent raconte ce qu'il fait. Compté comme
        #: JavaScript compte (UTF-16), puisque c'est l'écran qui coupe.
        self.debut_final = 0
        self._ecrits_car = 0
        #: Comment la dernière commande a échoué ; vide dès qu'une suivante réussit.
        self.panne = ""
        #: Les cartes montrées sous la réponse (travail lancé, mini-application) : sans elles, une conversation rouverte les perdait.
        self.cartes: list[dict[str, str]] = []

    def noter(self, kind: str, donnees: Any, texte: str = "") -> None:
        if kind == "content":
            self._ecrits_car += len(texte.encode("utf-16-le", "surrogatepass")) // 2
        elif kind == "tool_calls":
            self.debut_final = self._ecrits_car
        if kind == "tool_result" and isinstance(donnees, list):
            for fin in donnees:
                panne = _preuve_des_dires.issue_de_commande(str((fin or {}).get("result") or ""))
                if panne is not None:
                    self.panne = panne
                nom = str((fin or {}).get("name") or "").lower()
                args = (fin or {}).get("arguments") or {}
                if nom.endswith("cockpit_do"):
                    self._garder_la_carte(str((fin or {}).get("result") or ""))
                chemin = next((args.get(k) for k in ("path", "file_path", "target")
                               if isinstance(args.get(k), str) and args.get(k)), "")
                # Une écriture Omarchy nomme un chemin relatif à sa racine :
                # la cible réelle est sur la machine, hors de tout workspace.
                from backend.conversation.accords_omarchy import cible_attendue

                omarchy = cible_attendue(nom, args)
                if omarchy and omarchy[0] == "chemin":
                    chemin = omarchy[1]
                if chemin and _ECRITURE.search(nom) and chemin not in self.ecrits:
                    self.ecrits.append(chemin)
        elif kind == "tool_calls" and isinstance(donnees, list):
            for appel in donnees:
                nom = ((appel or {}).get("function") or {}).get("name") or (appel or {}).get("name")
                if nom:
                    self.outils.append(str(nom))
        elif kind == "consigne" and isinstance(donnees, list) and donnees:
            self.consignes.append(str((donnees[0] or {}).get("texte") or ""))
        elif kind == "question_answered" and isinstance(donnees, list) and donnees:
            # Gardée avec la réponse : après un rechargement, on doit relire ce qui a été choisi.
            self.questions.append({k: (donnees[0] or {}).get(k) for k in ("id", "question", "reponse", "issue")})
        elif kind in _GENRES_ACCORD and isinstance(donnees, list) and donnees:
            charge = donnees[0] or {}
            ident = str(charge.get("approval_id") or "")
            if kind == "approval_required":
                self.accords.append({"approval_id": ident, "action": str(charge.get("action") or ""),
                                     "cible": str(charge.get("cible") or ""), "issue": "pending"})
            else:
                for accord in self.accords:
                    if accord["approval_id"] == ident:
                        accord["issue"] = str(charge.get("issue") or "")

    def _garder_la_carte(self, resultat: str) -> None:
        """Le petit objet `carte` seul, comme `cartesDe` à l'écran : le reste du résultat peut être réemballé ou coupé."""
        m = _CARTE.search(resultat.replace('\\"', '"'))
        try:
            carte = json.loads(m.group(1)) if m else None
        except ValueError:
            return
        if isinstance(carte, dict) and carte.get("id") and carte.get("genre"):
            propre = {k: str(v)[:300] for k, v in carte.items()}
            self.cartes = [c for c in self.cartes if (c["genre"], c["id"]) != (propre["genre"], propre["id"])][-19:] + [propre]

    def verifier_sur_disque(self, racine: str) -> list[dict[str, Any]]:
        """Chaque écriture annoncée, relue sur le disque : existe-t-elle, et
        quelle taille a-t-elle ? La leçon des missions — cinq défauts ont
        produit `success` au-dessus d'un workspace vide — appliquée au chat,
        qui jusqu'ici croyait le résultat de l'outil. Taille et existence
        seulement : le contenu se relit par Aegis (`/fichier`)."""
        self.fichiers = []
        try:
            self._relire(racine)
        except Exception:  # noqa: BLE001 - appelé dans un `finally` : ne jamais le casser
            logger.warning("vérification sur disque des écritures du tour impossible", exc_info=True)
        return self.fichiers

    def _relire(self, racine: str) -> None:
        from backend.tools.workspace_chat_tools import hors_du_workspace, resolve_in_project

        for brut in self.ecrits:
            relatif = brut
            if relatif == "/workspace" or relatif.startswith("/workspace/"):
                relatif = relatif[len("/workspace"):].lstrip("/") or "."
            resolu = resolve_in_project(racine, relatif) if racine else ""
            hote = not racine or bool(hors_du_workspace(racine, relatif, resolu))
            if hote:
                # Hors du workspace — Omarchy, ou un chemin de la machine
                # que l'agent a cru écrire depuis son conteneur (où il
                # atterrit dans le vide). Relu sur la machine elle-même :
                # métadonnées seulement, le contenu se relit par Aegis.
                resolu = os.path.expanduser(brut)
                if not os.path.isabs(resolu):
                    self.fichiers.append({"chemin": brut, "existe": None, "hote": True,
                                          "raison": "chemin relatif hors du workspace"})
                    continue
            try:
                etat = os.stat(resolu)
                self.fichiers.append({"chemin": brut, "existe": True, "octets": etat.st_size,
                                      "modifie": etat.st_mtime >= self.debut - 1,
                                      **({"hote": True} if hote else {})})
            except OSError:
                self.fichiers.append({"chemin": brut, "existe": False,
                                      **({"hote": True} if hote else {})})

    def metadata(self) -> dict[str, Any]:
        return {**({"outils": self.outils} if self.outils else {}),
                **({"accords": self.accords} if self.accords else {}),
                **({"cartes": self.cartes} if self.cartes else {}),
                **({"consignes": self.consignes} if self.consignes else {}),
                **({"questions": self.questions} if self.questions else {}),
                **({"debut_final": self.debut_final} if 0 < self.debut_final < self._ecrits_car else {}),
                **({"fichiers": self.fichiers} if self.fichiers else {})}


#: Les outils qui écrivent, des deux chemins : `workspace_write`, et ceux
#: de l'agent par ACP (`write_file`, `patch`… dont le nom est un titre).
_ECRITURE = re.compile(r"write|patch|edit|apply|append|create|écri")


@dataclass
class _Annonce:
    """Un événement d'accord venu d'un outil du chemin direct, sous la même
    forme que les morceaux de `respond_events` (`kind`/`text`/`tool_calls`)."""

    kind: str
    text: str
    tool_calls: Any = None


async def _fusionner(source: AsyncIterator[Any], annonces: asyncio.Queue) -> AsyncIterator[Any]:
    """Les morceaux du modèle **et** les annonces d'accord, dans l'ordre où
    ils arrivent.

    Un outil qui attend l'opérateur bloque la génération : sans cette
    fusion, son annonce ne sortirait qu'une fois l'attente finie — c'est-à-
    dire jamais à temps pour qu'on puisse y répondre."""
    fin = object()
    file: asyncio.Queue = asyncio.Queue()

    async def pomper() -> None:
        try:
            async for morceau in source:
                await file.put(morceau)
        except BaseException as exc:  # noqa: BLE001 - relevée chez le lecteur
            await file.put(("__erreur__", exc))
        finally:
            await file.put(fin)

    async def relayer() -> None:
        while True:
            await file.put(await annonces.get())

    pompe = asyncio.create_task(pomper())
    relais = asyncio.create_task(relayer())
    try:
        while True:
            element = await file.get()
            if element is fin:
                break
            if isinstance(element, tuple) and element and element[0] == "__erreur__":
                raise element[1]
            yield element
        # Les annonces arrivées pendant les derniers morceaux.
        while not annonces.empty():
            yield annonces.get_nowait()
    finally:
        relais.cancel()
        if not pompe.done():
            pompe.cancel()


#: Les événements d'accord (2026-10-08) : une action suspendue par Aegis,
#: puis tranchée. Une charge unique, pas une liste.
_GENRES_ACCORD = ("approval_required", "approval_resolved")


#: Les charges structurées qui ne sont pas des appels d'outils : une seule
#: entrée, sous la clé qui dit ce qu'elle porte.
_CHARGES_UNIQUES = {"approval_required": "approval", "approval_resolved": "approval",
                    "tool_loop": "boucle", "acces_dossier": "dossiers", "consigne": "consigne",
                    "question_asked": "question", "question_answered": "question"}


def _charge_du_morceau(kind: str, donnees: Any) -> tuple[str, Any]:
    """Sous quelle clé du fil voyage la charge structurée d'un morceau.

    `tool_calls` pour un appel d'outil (G-43/G-44), `commands` pour les
    slash commands de l'agent (HOS-138 bis), `approval` pour une action
    qu'Aegis suspend (`annonce_accord`), `boucle` pour une boucle d'outils
    repérée — chaque clé dit ce qu'elle porte."""
    if kind == "commands":
        return "commands", donnees
    if kind in _CHARGES_UNIQUES:
        return _CHARGES_UNIQUES[kind], (donnees[0] if isinstance(donnees, list) and donnees else donnees)
    return "tool_calls", donnees
