"""Le modèle qui comprend et rédige pour Jarvis, à côté d'Omni qui écoute (banc du 2026-11-05, `docs/MODELES.md`).

Omni aiguillait 33 phrases sur 59 : il garde l'oreille et la vue, et ce module
parle au serveur principal. Pas de boucle d'outils ici : une lecture du sens, puis une rédaction, sur ce que Hermes OS a
déjà rassemblé. Tout ce qui demande d'agir part vers Hermes Agent, par le Contrôleur.

Il a son processus et son bail (`ServeurCerveau`), à côté du pool des sous-agents : partager un serveur avec un run d'agent
fait attendre la parole (12 à 27 s, mesuré).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

import httpx

from backend.connectors.llamacpp_client import format_impose
from backend.jarvis import comprendre, erreurs, foyer, gestes, maison
from backend.jarvis.reglages import reglages
from backend.runtime.reglages_modele import sans_reflexion

logger = logging.getLogger("hermes_os.voice")

INTENTIONS = ("discuter", "web", "travail", "carnet", "foyer", "maison", "agir", "etat", "annuler", "rien")
RECETTES = ("aucune", "recherche", "analyse_projet", "tache_courte")
DELAI_AIGUILLAGE_S = 8.0
SLOT_CONVERSATION, SLOT_AIGUILLAGE = 0, 1

#: Deux schémas : l'intention seule rend quelques jetons, et la requête recopiée coûtait 0,6 s à chaque phrase pour ne servir
#: qu'aux travaux.
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["intention"], "properties": {
    "intention": {"type": "string", "enum": list(INTENTIONS)}}}
SCHEMA_TRAVAIL = {"type": "object", "additionalProperties": False, "required": ["recette", "requete"], "properties": {
    "recette": {"type": "string", "enum": [r for r in RECETTES if r != "aucune"]},
    "requete": {"type": "string"}}}


class CerveauIndisponible(RuntimeError):
    """Le modèle n'a pas pu être servi : la conversation retombe sur Omni, en le disant."""


@dataclass(frozen=True)
class Decision:
    intention: str
    recette: str = "aucune"
    requete: str = ""
    #: Faux : le modèle n'a pas répondu à temps, l'intention est un repli.
    sure: bool = True




class Cerveau:
    """Le bail est celui de `ServeurCerveau`, tenu tant que Jarvis est ouvert : pas de bail par appel."""

    def __init__(self, *, serveur: Any = None, client: Any = None):
        self._serveur = serveur
        self._client = client

    @property
    def serveur(self) -> Any:
        if self._serveur is None:
            from backend.voice.omni import serveur_cerveau

            self._serveur = serveur_cerveau()
        return self._serveur

    @property
    def pret(self) -> bool:
        return self.serveur.charge

    @property
    def _url(self) -> str:
        return f"{self.serveur.gestionnaire.base_url}/v1/chat/completions"

    def _http(self) -> Any:
        return self._client or httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0))

    async def prechauffer(self, messages: list[dict[str, str]]) -> None:
        """La fiche se lit une fois, à l'ouverture : sinon le premier mot la paye, 7 s à 390 jetons par seconde."""
        if not self.pret:
            raise CerveauIndisponible("rédacteur non chargé")
        try:
            r = await self._http().post(self._url, json={
                "messages": messages, "max_tokens": 1, "cache_prompt": True, "id_slot": SLOT_CONVERSATION,
                "chat_template_kwargs": {"enable_thinking": False}})
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise CerveauIndisponible(repr(exc)) from exc

    async def _json(self, consigne: str, contenu: str, schema: dict[str, Any], jetons: int = 160) -> dict[str, Any]:
        corps = {"messages": [{"role": "system", "content": consigne}, {"role": "user", "content": contenu}],
                 "temperature": 0, "max_tokens": jetons, "cache_prompt": True, "chat_template_kwargs": {"enable_thinking": False},
                 "id_slot": SLOT_AIGUILLAGE,
                 "response_format": {"type": "json_schema", "json_schema": {"name": "tour", "strict": True, "schema": schema}}}
        r = await self._http().post(self._url, json=corps, timeout=DELAI_AIGUILLAGE_S)
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"].get("content") or "{}")

    async def question(self, messages: list[dict[str, str]], schema: Optional[dict[str, Any]] = None) -> str:
        """Une question entière, sans outil, hors de la conversation : un brouillon de mail, un tri."""
        corps: dict[str, Any] = {"messages": messages, "temperature": 0.3, "max_tokens": 1500, "cache_prompt": True, "id_slot": SLOT_AIGUILLAGE,
                                 "chat_template_kwargs": {"enable_thinking": False}, **format_impose(schema)}
        try:
            r = await self._http().post(self._url, json=corps)
            r.raise_for_status()
            choix = r.json()["choices"][0]
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            raise CerveauIndisponible(repr(exc)) from exc
        if choix.get("finish_reason") == "length":
            raise CerveauIndisponible("réponse coupée avant la fin")
        return str(choix["message"].get("content") or "")

    async def aiguiller(self, phrase: str, dernier_echange: str,
                        avant_travail: Optional[Callable[[], Awaitable[None]]] = None) -> Decision:
        """Jamais d'exception : dans le doute, on discute. Un aiguillage perdu ne doit pas coûter la réponse.

        Nommer le travail demande une seconde passe, longue, et la rédaction lancée en parallèle tourne pour rien :
        `avant_travail` la coupe et prévient avant d'attendre."""
        contenu = (f"Dernier échange : {dernier_echange}\n" if dernier_echange else "") + f"Phrase entendue : {phrase}"
        if not self.pret:
            return Decision("discuter", requete=phrase)
        try:
            consigne = str(reglages()["cerveau"]["aiguilleur"]).strip() + erreurs.consigne()
            intention = (await self._json(consigne, contenu, SCHEMA)).get("intention")
            if intention == "travail":
                if avant_travail is not None:
                    await avant_travail()
                brut = await self._json(str(reglages()["cerveau"]["objet_du_travail"]).strip(), contenu, SCHEMA_TRAVAIL)
                return Decision("travail", brut.get("recette") or "tache_courte", str(brut.get("requete") or phrase))
            return Decision(intention if intention in INTENTIONS else "discuter", requete=phrase)
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            logger.warning("aiguillage impossible, la phrase reste une conversation : %r", exc)
            return Decision("discuter", requete=phrase, sure=False)

    async def demandes(self, phrase: str, dernier_echange: str) -> tuple[list[dict[str, str]], str]:
        """Ce que la phrase demande au carnet, et ce qu'elle demande en plus. Vide si le modèle n'a pas répondu."""
        contenu = (f"Dernier échange : {dernier_echange}\n" if dernier_echange else "") + f"Phrase entendue : {phrase}"
        try:
            return comprendre.propres(await self._json(str(reglages()["cerveau"]["carnet"]).strip(), contenu, comprendre.SCHEMA, 500))
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            logger.warning("demande au carnet illisible : %r", exc)
            return [], ""

    async def sujet(self, phrase: str) -> str:
        """De quelle partie de Hermes OS on demande l'état."""
        try:
            sujet = (await self._json(str(reglages()["cerveau"]["maison"]).strip(), f"Phrase entendue : {phrase}", maison.SCHEMA)).get("sujet")
            return sujet if sujet in maison.SUJETS else "tout"
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            logger.warning("sujet illisible : %r", exc)
            return "tout"

    async def foyer(self, phrase: str, dernier_echange: str) -> Optional[dict[str, str]]:
        """Ce qu'il cherche dans ses affaires à lui : le sujet, les mots utiles et le jour. `None` si le modèle n'a pas répondu."""
        contenu = (f"Dernier échange : {dernier_echange}\n" if dernier_echange else "") + f"Phrase entendue : {phrase}"
        try:
            return await self._json(str(reglages()["cerveau"]["foyer"]).strip(), contenu, foyer.SCHEMA)
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            logger.warning("demande au foyer illisible : %r", exc)
            return None

    async def geste(self, phrase: str, dernier_echange: str, reperes: str) -> dict[str, Any]:
        """L'action du catalogue que la phrase demande. Vide si le modèle n'a pas répondu : rien ne part."""
        contenu = (f"{reperes}\n\n" + (f"Dernier échange : {dernier_echange}\n" if dernier_echange else "") + f"Phrase entendue : {phrase}")
        try:
            return await self._json(f"{str(reglages()['cerveau']['agir']).strip()}\n\n{gestes.notice()}", contenu, gestes.SCHEMA, 260)
        except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
            logger.warning("geste illisible : %r", exc)
            return {}

    async def rediger(self, messages: list[dict[str, str]]) -> AsyncIterator[str]:
        if not self.pret:
            raise CerveauIndisponible("rédacteur non chargé")
        regles = reglages()["cerveau"]
        corps = {"messages": messages, "stream": True, "max_tokens": int(regles["max_jetons"]), "cache_prompt": True,
                 "id_slot": SLOT_CONVERSATION, "chat_template_kwargs": {"enable_thinking": False},
                 **sans_reflexion(str(regles.get("modele") or "")), **dict(regles.get("echantillonnage") or {})}
        try:
            async with self._http().stream("POST", self._url, json=corps) as r:
                if r.status_code != 200:
                    raise CerveauIndisponible(f"HTTP {r.status_code}")
                async for ligne in r.aiter_lines():
                    if not ligne.startswith("data: ") or ligne.endswith("[DONE]"):
                        continue
                    for choix in json.loads(ligne[6:]).get("choices") or []:
                        if bout := (choix.get("delta") or {}).get("content"):
                            yield bout
        except httpx.HTTPError as exc:
            raise CerveauIndisponible(repr(exc)) from exc


_instance: Optional[Cerveau] = None


def cerveau() -> Cerveau:
    global _instance
    if _instance is None:
        _instance = Cerveau()
    return _instance


def reset_pour_tests(remplacant: Optional[Cerveau] = None) -> None:
    global _instance
    _instance = remplacant
