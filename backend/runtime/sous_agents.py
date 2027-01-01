"""Les sous-agents de Hermes Agent, servis par LFM3 sur le processeur (2026-12-24, choix de l'opérateur).

`delegate_task` crée un sous-agent qui hérite de tous les outils de son parent : une centaine de schémas, relus par un modèle qui n'a pas
la carte. Sur un processeur, c'est la lecture qui coûte. Ce relais ne garde que les outils d'une petite tâche (lire, chercher, consulter
le web, lancer une commande) et passe le reste tel quel. Il ne choisit pas à la place de l'agent : il borne ce qu'un sous-agent peut
faire, comme `disabled_toolsets` borne déjà le parent. Aucun outil d'écriture : un modèle de 1,7 milliard de paramètres rapporte, le
grand modèle écrit.

Rien ici ne touche la carte, donc aucun bail. Le service dort derrière sa socket (`hermes-os-resume.socket`) et se réveille au premier
appel.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any

#: Le « jeton » du chemin `/relais-agent/{jeton}/…` : pas un secret, la porte reste la boucle locale.
CLE = "sous-agents"
OUTILS = frozenset({"read_file", "search_files", "terminal", "web_search", "web_extract"})
SORTIE_MAX = 4096
#: Mesurée sur LFM3-1.7B (`experiments/sous-agents-lfm3`, 9 tâches × 5 essais, 2026-12-25) : 31/45 sans elle, 40/45 avec.
#: Sans chemin donné, il répondait qu'il n'avait pas accès aux fichiers, ou cherchait la phrase entière.
CONSIGNE = ("Un chemin est donné : lis-le directement avec read_file. Aucun chemin : appelle search_files avec un seul mot "
            "court de la question, sans accent et au singulier ; si rien ne sort, essaie un autre mot. Tu as toujours accès "
            "aux fichiers par ces outils.")
#: Le même banc commençait par ces deux phrases.
ROLE = ("Tu es un sous-agent. Trouve l'information avec tes outils, puis réponds en une phrase. "
        "Ne devine jamais : si elle n'y est pas, dis-le.")
#: Ce qu'on garde du message système de l'agent : où travailler, et quel jour on est.
_A_GARDER = re.compile(r"^(?:WORKSPACE PATH:\n.+|Conversation started: .+)$", re.M)
_OUTILS_FICHIERS = frozenset({"read_file", "search_files"})
DELAI_S = 1800.0
#: Une place sur le serveur : un second appel attend ici plutôt que d'écraser le cache de lecture du premier.
_place = asyncio.Semaphore(1)


def _systeme_court(messages: list[Any], fichiers: bool) -> list[Any]:
    """Le message système de l'agent, ramené à ce qu'a mesuré le banc.

    Il pesait 3 300 jetons sur 5 000 : ses règles générales et les conventions du dossier (`CLAUDE.md`), écrites pour un grand
    modèle. Le processeur les relisait à chaque délégation, 33 à 37 s avant le premier geste (2026-12-25). La demande et son
    contexte arrivent dans le message suivant, intact."""
    premier = messages[0] if messages else None
    systeme = isinstance(premier, dict) and premier.get("role") == "system"
    contenu = premier.get("content") if systeme else ""
    if isinstance(contenu, list):
        contenu = "\n".join(str(b.get("text") or "") for b in contenu if isinstance(b, dict))
    texte = "\n\n".join([ROLE + (f" {CONSIGNE}" if fichiers else ""), *_A_GARDER.findall(contenu or "")])
    return [{"role": "system", "content": texte}, *(messages[1:] if systeme else messages)]


def alleger(corps: dict[str, Any]) -> dict[str, Any]:
    outils = corps.get("tools")
    if isinstance(outils, list):
        gardes = [o for o in outils if ((o or {}).get("function") or {}).get("name") in OUTILS]
        corps = {**corps, "tools": gardes}
        if not gardes:
            corps.pop("tools")
            corps.pop("tool_choice", None)
        if gardes and isinstance(corps.get("messages"), list):
            noms = {o["function"]["name"] for o in gardes}
            corps["messages"] = _systeme_court(corps["messages"], _OUTILS_FICHIERS <= noms)
    demande = corps.get("max_tokens") or corps.get("max_completion_tokens") or SORTIE_MAX
    corps = {k: v for k, v in corps.items() if k not in ("max_completion_tokens", "reasoning_effort", "reasoning")}
    # Les réglages de la fiche de LFM3 : à température plus haute, ses appels d'outils se déforment.
    return {**corps, "max_tokens": min(int(demande), SORTIE_MAX), "temperature": 0.1, "top_k": 50, "repeat_penalty": 1.1}


async def relayer(chemin: str, methode: str, corps_brut: bytes, client_hote: str):
    import httpx
    from starlette.responses import JSONResponse, Response, StreamingResponse

    from backend.conversation.resume_fond import url_de_base

    if client_hote not in ("127.0.0.1", "::1", "localhost"):
        return JSONResponse({"error": "relais réservé à la boucle locale"}, status_code=403)
    url = f"{url_de_base()}/{chemin.lstrip('/')}"
    corps = None
    if methode == "POST" and chemin.rstrip("/").endswith("chat/completions"):
        try:
            corps = json.loads(corps_brut or b"{}")
        except ValueError:
            return JSONResponse({"error": "corps illisible"}, status_code=400)
    try:
        if not isinstance(corps, dict):
            async with httpx.AsyncClient(timeout=180.0) as client:
                r = await client.request(methode, url, content=corps_brut, headers={"content-type": "application/json"})
            return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))
        corps = alleger(corps)
        if not corps.get("stream"):
            async with _place, httpx.AsyncClient(timeout=DELAI_S) as client:
                r = await client.post(url, json=corps)
            return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type"))
    except httpx.HTTPError as exc:
        return JSONResponse({"error": f"modèle des sous-agents injoignable : {type(exc).__name__}"}, status_code=503)

    async def flux():
        async with _place, httpx.AsyncClient(timeout=DELAI_S) as client:
            try:
                async with client.stream("POST", url, json=corps) as r:
                    if r.status_code != 200:
                        texte = (await r.aread()).decode(errors="replace")[:500]
                        yield f"data: {json.dumps({'error': {'message': texte, 'code': r.status_code}})}\n\n".encode()
                        return
                    async for morceau in r.aiter_raw():
                        yield morceau
            except httpx.HTTPError as exc:
                yield f"data: {json.dumps({'error': {'message': f'{type(exc).__name__}', 'code': 503}})}\n\n".encode()

    return StreamingResponse(flux(), media_type="text/event-stream")
