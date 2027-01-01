"""Le contexte « de base » d'un modèle : consignes et outils de l'agent, déjà lus, gardés sur le disque.

Mesuré le 2026-12-23 sur Tiel : « Bonjour » dans une conversation neuve attendait 76 s, dont 42 s à relire les 19 092
jetons de consignes et de schémas d'outils que l'agent envoie avant toute question. Ces jetons sont les mêmes d'une
conversation à l'autre, mais le contexte
que llama-server retrouvait était celui de la conversation **précédente** : cinq fois plus long que la partie commune,
et Tiel ne sait pas revenir en arrière dans un contexte. Tout repartait de zéro.

On garde donc, en plus du dernier contexte (`llamacpp_server`, slot sur le disque), un contexte arrêté juste avant la date
du jour, que l'agent écrit tout à la fin de ses consignes. Une conversation neuve le restaure et ne lit plus que la date, la
fiche d'environnement (373 jetons) et sa question. Arrêtée après la date, la base mourait chaque nuit : 60 s d'attente au
premier message du 2026-12-24, dont 33 à relire 18 179 jetons presque tous identiques à ceux de la veille.

Rien ici ne lance ni n'arrête le serveur, et l'appelant tient déjà le bail : c'est du travail que l'appel allait faire
de toute façon, rangé dans un autre ordre.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import date
from typing import Any, Optional

import httpx

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.runtime.contexte_de_base")

REPERE = "HERMESOSREPERE"
#: Les consignes d'une conversation sans projet et celles d'un projet diffèrent : deux bases par modèle suffisent.
BASES_PAR_MODELE = 2
PREPARATION = "preparation"
#: Les rôles de la Factory alternent sur le même serveur, chacun avec ses outils : restaurer une base pour l'un
#: effacerait le long contexte d'un autre, que le cache du serveur sait garder.
SESSIONS_SANS_BASE = ("travail:",)
#: En dessous, relire coûte moins que restaurer (Tiel lit ~450 jetons par seconde, une restauration prend 0,3 s).
CARACTERES_MIN = 8000
#: Une base inutile vaut mieux qu'une question qui attend : au-delà, l'appel part sans elle.
DELAI_LECTURE_S = 180.0

#: Coupé juste avant ces mots : le saut de ligne qui précède reste dans la base, et le découpage en jetons est le même des
#: deux côtés (vérifié sur Tiel : les 17 819 jetons de la base ouvrent les 18 192 du texte entier).
DATE_AGENT = "Conversation started: "
_JOURS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MOIS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
_DATE = re.compile(re.escape(DATE_AGENT) + r"\w+, \w+ \d{2}, \d{4}")


def a_la_date_du_jour(texte: str) -> str:
    """Les consignes gardées portent la date de leur dernier usage ; posées d'avance telles quelles, elles ne serviraient plus
    dès le lendemain. Le format est celui de l'agent (`%A, %B %d, %Y`), en anglais quelle que soit la langue du système."""
    j = date.today()
    return _DATE.sub(f"{DATE_AGENT}{_JOURS[j.weekday()]}, {_MOIS[j.month - 1]} {j.day:02d}, {j.year}", texte)


def _consignes(corps: dict[str, Any]) -> Optional[dict[str, Any]]:
    """La partie du corps qui ne dépend pas de la question, ou rien : un appel annexe de l'agent (titre, résumé) n'a
    pas d'outils, et sa base ne servirait à personne."""
    messages = corps.get("messages") or []
    if not corps.get("tools") or not messages or messages[0].get("role") != "system":
        return None
    gardes = {k: corps[k] for k in ("model", "tools", "chat_template_kwargs", "tool_choice", "parallel_tool_calls",
                                    "reasoning_format") if k in corps}
    return {**gardes, "messages": [messages[0]]}


class ContexteDeBase:
    """Attaché à un `LlamaServerManager`.

    `contenu` dit quelle session occupe le slot ; `_vues`, celles que ce serveur a servies et sait retrouver seul, dans son
    slot ou dans son cache en mémoire vive (`CACHE_RAM_MIO`). Les reposer sur la base leur ferait perdre leur historique lu."""

    def __init__(self, manager: Any) -> None:
        self._manager = manager
        self._contenu = ""
        self._vues: set[str] = set()
        self._lues: set[str] = set()  # Strata : les bases que ce serveur a déjà lues depuis son chargement
        self._devancee = ""  # l'empreinte de la base posée d'avance, tant qu'aucun appel n'est passé dessus

    @property
    def contenu(self) -> str:
        return self._contenu

    @contenu.setter
    def contenu(self, session: str) -> None:
        """Un serveur vient de charger : il ne connaît que ce que son slot contient."""
        self._devancee = ""
        self._lues = set()
        self._contenu = session
        self._vues = {session} if session else set()

    # -- noms sur le disque -------------------------------------------

    def _racine(self, profile: Any) -> str:
        return self._manager.nom_du_slot(profile).removesuffix(".bin") + "-base"

    def _bases(self, profile: Any) -> list[Any]:
        dossier = self._manager._dossier_slots
        return sorted(dossier.glob(self._racine(profile) + "-*.bin"), key=lambda f: f.stat().st_mtime, reverse=True)

    def oublier(self, profile: Any) -> None:
        for f in self._bases(profile):
            f.unlink(missing_ok=True)

    # -- à qui est le slot --------------------------------------------

    def noter_sauvegarde(self, fichier: Any) -> None:
        """À côté du contexte sauvegardé, le nom de la session à qui il appartient : après une bascule, la conversation
        qui reprend le retrouve, une autre sait qu'il ne lui sert à rien."""
        try:
            fichier.with_suffix(".session").write_text(self.contenu, encoding="utf-8")
        except OSError:
            logger.debug("propriétaire du slot non noté", exc_info=True)

    def relire_sauvegarde(self, fichier: Any) -> None:
        try:
            self.contenu = fichier.with_suffix(".session").read_text(encoding="utf-8")
        except OSError:
            self.contenu = ""

    # -- le texte des consignes, tel que le modèle le lit --------------

    async def _prefixe(self, client: httpx.AsyncClient, consignes: dict[str, Any]) -> str:
        corps = {**consignes, "messages": [*consignes["messages"], {"role": "user", "content": REPERE}]}
        r = await client.post(f"{self._manager.base_url}/apply-template", json=corps)
        if r.status_code != 200:
            return ""
        texte = str(r.json().get("prompt") or "")
        ici = texte.find(REPERE)
        # Coupé avant la balise qui ouvre la question : une coupure ailleurs changerait le découpage en jetons.
        balise = texte.rfind("<", 0, ici) if ici > 0 else -1
        if balise < 0 or ici - balise > 80:
            return ""
        date = texte.rfind(DATE_AGENT, 0, balise)
        prefixe = texte[:date if date > 0 else balise]
        return prefixe if len(prefixe) >= CARACTERES_MIN else ""

    # -- usage --------------------------------------------------------

    async def poser(self, corps: dict[str, Any], session: str) -> str:
        """Met le slot au point de départ de `session` avant son appel. Rend ce qui a été fait, `""` si rien.

        Ne lève jamais : une base manquée coûte la relecture d'avant, rien de plus."""
        manager = self._manager
        profile = manager.current_profile
        if profile is None or not manager._slot_persistant(profile):
            return ""
        consignes = _consignes(corps)
        if consignes is None or session.startswith(SESSIONS_SANS_BASE):
            return ""
        if session in self._vues:
            self._contenu = session
            return ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(DELAI_LECTURE_S, connect=5.0)) as client:
                fait = await self._poser(client, profile, consignes)
        except (httpx.HTTPError, OSError, ValueError, KeyError):
            logger.warning("contexte de base non posé pour %s", session, exc_info=True)
            return ""
        if fait == "restaure":
            self._vues.discard(self._contenu)  # son contexte vient d'être recouvert, sans passer par le cache du serveur
        self._contenu = session
        self._vues.add(session)
        return fait

    async def _poser(self, client: httpx.AsyncClient, profile: Any, consignes: dict[str, Any]) -> str:
        manager = self._manager
        if profile.lanceur:
            return await self._poser_strata(client, profile, consignes)
        prefixe = await self._prefixe(client, consignes)
        if not prefixe:
            return ""
        empreinte = hashlib.sha256(prefixe.encode()).hexdigest()[:10]
        deja, self._devancee = self._devancee == empreinte, empreinte
        if deja and self._contenu == PREPARATION:
            return "devancee"
        fichier = manager._dossier_slots / f"{self._racine(profile)}-{empreinte}.bin"
        if fichier.is_file():
            reponse = await manager._action_slot("restore", fichier.name)
            if reponse is not None:
                fichier.touch()
                logger.info("contexte de base de %s restauré : %s jetons", profile.tag, reponse.get("n_restored"))
                return "restaure"
            fichier.unlink(missing_ok=True)
        r = await client.post(f"{manager.base_url}/completion",
                              json={"prompt": prefixe, "n_predict": 0, "cache_prompt": True})
        if r.status_code != 200:
            logger.warning("contexte de base de %s non lu (%s) : %s", profile.tag, r.status_code, r.text[:200])
            return ""
        reponse = await manager._action_slot("save", fichier.name)
        if reponse is None or not reponse.get("n_saved"):
            fichier.unlink(missing_ok=True)
            return ""
        for ancienne in self._bases(profile)[BASES_PAR_MODELE:]:
            ancienne.unlink(missing_ok=True)
        self._garder_les_consignes(profile, consignes)
        logger.info("contexte de base de %s gardé : %s jetons", profile.tag, reponse.get("n_saved"))
        return "lu"

    async def _poser_strata(self, client: httpx.AsyncClient, profile: Any, consignes: dict[str, Any]) -> str:
        """Sous Strata, une fois par chargement. Tant qu'il tourne, il garde ses propres points de reprise : une conversation neuve
        y retrouve les consignes en 0,3 s, et poser la base par-dessus effacerait ceux des autres (mesuré le 2026-12-26 : 8,8 s au
        lieu de 0,7 pour reprendre la précédente). Mais ces points ne vont pas dans le fichier, seul l'état final y va : il doit donc
        s'arrêter juste au bout des consignes. D'où une demande sans question, un seul jeton, forcé à être la balise qui ouvrira la
        question suivante."""
        manager = self._manager
        empreinte = hashlib.sha256(json.dumps(consignes, sort_keys=True).encode()).hexdigest()[:10]
        if empreinte in self._lues:
            return ""
        if len(json.dumps(consignes)) < CARACTERES_MIN:
            return ""
        fichier = manager._dossier_slots / f"{self._racine(profile)}-{empreinte}.bin"
        if fichier.is_file():
            reponse = await manager._action_slot("restore", fichier.name)
            if reponse is not None:
                fichier.touch()
                self._lues.add(empreinte)
                logger.info("contexte de base de %s restauré : %s jetons", profile.tag, reponse.get("n_restored"))
                return "restaure"
            fichier.unlink(missing_ok=True)
        balise = (await client.post(f"{manager.base_url}/tokenize", json={"content": "<|im_start|>"})).json().get("tokens") or []
        if len(balise) != 1:
            return ""
        r = await client.post(f"{manager.base_url}/v1/chat/completions", json={
            **consignes, "stream": False, "add_generation_prompt": False, "max_tokens": 1, "temperature": 0,
            "logit_bias": {str(balise[0]): 100}})
        if r.status_code != 200:
            logger.warning("contexte de base de %s non lu (%s) : %s", profile.tag, r.status_code, r.text[:200])
            return ""
        self._lues.add(empreinte)
        reponse = await manager._action_slot("save", fichier.name)
        if reponse is None or not reponse.get("n_saved"):
            fichier.unlink(missing_ok=True)
            return ""
        for ancienne in self._bases(profile)[BASES_PAR_MODELE:]:
            ancienne.unlink(missing_ok=True)
        self._garder_les_consignes(profile, consignes)
        logger.info("contexte de base de %s gardé : %s jetons", profile.tag, reponse.get("n_saved"))
        return "lu"

    def _garder_les_consignes(self, profile: Any, consignes: dict[str, Any]) -> None:
        fichier = self._manager._dossier_slots / f"{self._racine(profile)}.json"
        ecrire_texte(fichier, json.dumps(consignes, ensure_ascii=False))
        fichier.chmod(0o600)

    async def devancer(self) -> str:
        """Pose la base avant la première question, d'après les dernières consignes connues de ce modèle."""
        profile = self._manager.current_profile
        if profile is None or self._manager._dossier_slots is None:
            return ""
        fichier = self._manager._dossier_slots / f"{self._racine(profile)}.json"
        try:
            consignes = json.loads(fichier.read_text(encoding="utf-8"))
            premier = consignes["messages"][0]
            if isinstance(premier.get("content"), str):
                premier["content"] = a_la_date_du_jour(premier["content"])
        except (OSError, ValueError, LookupError, TypeError):
            return ""
        return await self.poser(consignes, PREPARATION)
