"""Un essai par brique, dans le vrai Hermes OS. Chacun rend une phrase de preuve, ou lève ce qui n'a pas marché.

Une réponse HTTP 200 ne prouve rien : chaque essai regarde le contenu.
"""
from __future__ import annotations

import asyncio
import base64
import io
import re
import sys
import time
import unicodedata
from typing import Optional

from backend.installation.commandes import InstallationEchouee


#: Sous Windows, le relais ouvre le port d'un modèle au plus 20 s après l'arrivée de ses fichiers (`installer/a_la_demande.py`).
OUVERTURE_S = 60.0


def _exiger(condition: object, dit: str) -> None:
    if not condition:
        raise InstallationEchouee(dit)


async def _poster(port: int, chemin: str, corps: dict) -> dict:
    import httpx

    fin = time.monotonic() + OUVERTURE_S
    async with httpx.AsyncClient(timeout=240) as c:  # le premier appel réveille le modèle
        while True:
            try:
                r = await c.post(f"http://127.0.0.1:{port}{chemin}", json=corps)
                break
            except httpx.ConnectError:
                if time.monotonic() > fin:
                    raise InstallationEchouee(f"son service n'écoute pas sur le port {port}") from None
                await asyncio.sleep(2)
        r.raise_for_status()
        return r.json()


async def embedding() -> str:
    d = await _poster(8095, "/v1/embeddings", {"input": ["Le chat dort sur le canapé", "Un félin sommeille dans le salon", "Le cours du pétrole a baissé"]})
    a, b, c = (x["embedding"] for x in d["data"])

    def proche(u, v):
        return sum(x * y for x, y in zip(u, v)) / (sum(x * x for x in u) * sum(y * y for y in v)) ** 0.5

    _exiger(proche(a, b) > proche(a, c) + 0.05, "il ne rapproche pas deux phrases de même sens")
    return "il rapproche deux phrases de même sens et écarte la troisième"


async def reranker() -> str:
    from backend.memory.reranker import rerank

    r = await rerank("Comment réinitialiser mon mot de passe ?", [
        "La recette demande trois œufs.", "Pour changer de mot de passe, ouvrez Compte puis Sécurité.", "Le train part à 8 h 12."])
    _exiger(r and r[0]["index"] == 1, "il ne met pas le bon passage en tête")
    return "il met le bon passage en tête"


def _image(texte: str = "") -> str:
    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (640, 240), "white")
    d = ImageDraw.Draw(im)
    if texte:
        d.text((40, 80), texte, fill="black", font=ImageFont.load_default(size=64))
    else:
        d.ellipse((230, 30, 410, 210), fill=(220, 0, 0))
    tampon = io.BytesIO()
    im.save(tampon, "PNG")
    return base64.b64encode(tampon.getvalue()).decode()


async def ocr() -> str:
    from backend.core.agent_registry import get_agent_registry

    _, flux = await get_agent_registry().get("hermes_ocr").extract([_image("HERMES 2468")])
    lu = "".join([m async for m in flux])
    _exiger("2468" in lu and "hermes" in lu.lower(), f"il a lu « {lu[:80]} » au lieu de « HERMES 2468 »")
    return "il a lu « HERMES 2468 » sur une image"


async def vision() -> str:
    from backend.core.agent_registry import get_agent_registry

    _, flux = await get_agent_registry().get("hermes_eyes").analyze([_image()], prompt="De quelle couleur est le disque ? Un mot.")
    vu = "".join([m async for m in flux])
    _exiger(re.search(r"rouge|red", vu, re.I), f"il a vu « {vu[:80]} » au lieu d'un disque rouge")
    return "il a reconnu un disque rouge"


async def resume() -> str:
    d = await _poster(8096, "/v1/chat/completions", {"temperature": 0, "max_tokens": 120, "messages": [
        {"role": "user", "content": "Résume en une phrase : la réunion de mardi est déplacée à jeudi 15 h, car Paul est absent."}]})
    dit = d["choices"][0]["message"]["content"]
    _exiger("jeudi" in dit.lower(), f"son résumé oublie l'essentiel : « {dit[:120]} »")
    return "il a résumé un message sans perdre la date"


#: La demande, et la clé qui doit l'emporter (`backend/integrations/decide/serveur.py`, `VERS_LAYA`).
PHRASES_DE_DECIDE = (("Mon programme Python plante avec une segmentation fault, aide-moi à le corriger", "code_help"),
                     ("Cherche sur internet les dernières nouvelles de la mission Artemis", "web"),
                     ("Écris un poème sur l'automne", "compose"))


async def decide() -> str:
    for phrase, attendu in PHRASES_DE_DECIDE:
        p = (await _poster(8099, "/classify", {"text": phrase}))["probabilities"]
        obtenu = max((k for k in p if k != "exigeant"), key=p.get)
        _exiger(obtenu == attendu, f"« {phrase} » classé « {obtenu} » au lieu de « {attendu} »")
    return "il a classé trois demandes sur trois"


PHRASES_DITES = {"fr": "Bonjour, le ciel est bleu ce matin.", "en": "Good morning, the sky is blue today."}


def _mots(texte: str) -> set[str]:
    plat = "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")
    return set(re.findall(r"\w+", plat))


async def voix() -> str:
    """Les deux d'un coup : l'une dit, l'autre écrit ce qu'elle entend."""
    from backend.voice.pocket_tts import langue_par_defaut

    langue = langue_par_defaut()
    phrase = PHRASES_DITES[langue]

    def aller_retour() -> str:
        import wave

        import numpy as np

        from backend.voice.oreille import transcrire
        from backend.voice.locale import synthese_choisie
        from backend.voice.parole import _reechantillonner

        with wave.open(io.BytesIO(synthese_choisie().synthesize(phrase, "default", langue)), "rb") as w:
            source, pcm = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
        a_24k = _reechantillonner(pcm, source)
        x = np.arange(0, len(a_24k), 24000 / 16000)
        return transcrire(np.interp(x, np.arange(len(a_24k)), a_24k).clip(-32768, 32767).astype("<i2").tobytes(), langue=langue).texte

    # La voix change un peu à chaque lecture, et Whisper s'y trompe une fois sur huit (« le célèbre » pour « le ciel est bleu ») : un seul
    # essai affichait « échec » sur un PC où tout marchait (Ubuntu neuf, 2027-01-01). Une voix cassée, elle, rate les trois.
    for _ in range(3):
        entendu = await asyncio.to_thread(aller_retour)
        if len(_mots(entendu) & _mots(phrase)) >= 5:
            return "une phrase dite à voix haute a été réécrite correctement"
    raise InstallationEchouee(f"elle a dit « {phrase} », il a entendu « {entendu[:80]} »")


async def debit(tag: str) -> Optional[float]:
    """Une question juste, puis une réponse assez longue pour chronométrer. `None` : le serveur ne dit pas sa vitesse."""
    from backend.connectors.llamacpp_client import LlamaCppClient

    await dialogue(tag)
    client = LlamaCppClient()
    try:
        r = await client.chat([{"role": "user", "content": "Explique en dix lignes ce qu'est une éclipse."}], model=tag, think=False)
    finally:
        await client.aclose()
    lu = ((r.metadata.get("usage") or {}).get("timings") or {}).get("predicted_per_second")
    return float(lu) if lu else None


async def dialogue(tag: str) -> str:
    from backend.connectors.llamacpp_client import LlamaCppClient

    client = LlamaCppClient()
    try:
        r = await client.chat([{"role": "user", "content": "Combien font 17 + 25 ? Réponds par le nombre seul."}], model=tag, think=False)
    finally:
        await client.aclose()
    _exiger("42" in r.content, f"à « 17 + 25 », il a répondu « {r.content.strip()[:80] or 'rien'} »")
    return "il a répondu juste à une question"


async def mission(tag: str, noter=lambda m: None) -> str:
    """La sonde agentique : l'agent doit écrire un vrai fichier, trois fois. Son verdict est celui que l'Atelier exige du modèle."""
    from backend.connectors.llamacpp_client import LlamaCppClient
    from backend.installation.commandes import executer
    from backend.model_intelligence.agentic_probe import measured_success_for
    from backend.runtime.llamacpp_server import get_llamacpp_server_manager
    from installer.systeme import RACINE

    # La sonde charge le sien sur un port à elle : rien d'autre ne doit rester sur la carte. Le résident n'est pas toujours `tag` : l'essai
    # de la vision venait d'en charger un autre, et la mission échouait faute de place (2026-12-25).
    serveur = get_llamacpp_server_manager()
    if serveur.current_profile is not None:
        client = LlamaCppClient()
        try:
            await client.unload_model(serveur.current_profile.tag)
        finally:
            await client.aclose()
        _exiger(serveur.current_profile is None, "la carte est occupée par une réponse en cours : réessaie quand elle est finie")
    empeches: list[str] = []

    def suivre(ligne: str) -> None:
        if "sonde impossible" in ligne:
            empeches.append(ligne.split("Error: ", 1)[-1].rstrip(") "))
        noter(ligne)

    await asyncio.to_thread(executer, [sys.executable, str(RACINE / "scripts" / "sonder_modeles.py"), tag], suivre)
    # Rien n'a été mesuré : le dire, au lieu de reprocher à l'agent des essais qui n'ont pas eu lieu.
    _exiger(len(empeches) < 3, f"la mission d'essai n'a pas pu partir : {empeches[-1] if empeches else ''}")
    _exiger(measured_success_for(tag), "l'agent n'a pas réussi à écrire le fichier demandé dans la majorité des essais")
    return "l'agent a écrit le fichier demandé, vérifié sur le disque"
