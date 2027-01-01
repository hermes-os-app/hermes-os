"""Les routes de la voix (HOS-173, étendu HOS-183).

Quatre verbes : lire l'état, l'écrire, parler, transcrire.

Le préambule d'origine n'en annonçait que deux et justifiait l'absence des
autres — « les faire transiter par le serveur ajouterait un aller-retour,
un format audio à négocier et une latence, pour une capacité que le client
possède déjà ». L'aller-retour et le format sont réels ; la conclusion ne
tient plus, parce que la capacité du client n'est pas la même capacité :
`fr_FR-siwis-medium` et faster-whisper ne rendent pas ce que rend une voix
système de Windows.

Les deux tournent sur CPU (`backend/voice/locale.py`) et ne disputent donc
rien au modèle qui porte les missions — c'était l'objection de fond, et
elle reposait sur une prémisse fausse.

Le choix reste à l'opérateur : la préférence `moteur` tranche, et le
navigateur demeure le repli quand le serveur ne répond pas.
"""
from __future__ import annotations

from typing import Any

import os
import tempfile
from pathlib import Path
from urllib.parse import quote

import asyncio
import json
from dataclasses import asdict
import logging
import threading
import time

from fastapi import APIRouter, Body, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from backend.voice.locale import synthese_partagee, transcription_partagee
from backend.voice.preferences import (
    EcritureImpossible, RevisionPerimee, lire, modifier, rapport,
)

router = APIRouter(prefix="/voice", tags=["voice"])
logger = logging.getLogger("hermes_os.voice")


@router.get("/state")
def etat() -> dict[str, Any]:
    """Préférences et capacités, en un appel.

    Un seul écran les affiche ensemble ; deux routes obligeraient le client
    à orchestrer deux requêtes pour un rendu atomique.
    """
    return rapport()


@router.put("/preferences")
async def enregistrer(payload: Any = Body(...)) -> dict[str, Any]:
    """Modifier les réglages — **seuls les champs envoyés changent** — et
    rendre ce qui a réellement été retenu.

    - Le retour porte les valeurs **bornées** : un client qui envoie un
      débit de 9 doit voir 2 revenir, plutôt que croire son réglage accepté.
    - `revision_attendue` (facultatif) : la révision que le client a lue. Si
      le serveur est déjà plus loin, **409** avec la révision courante — la
      modification, faite sur une version périmée, n'écrase rien.
    - Une écriture qui échoue répond **500** : l'ancienne route rendait 200
      avec les valeurs, et le prochain démarrage les perdait en silence.
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="un objet JSON est attendu")
    attendue = payload.pop("revision_attendue", None)
    if attendue is not None and (isinstance(attendue, bool) or not isinstance(attendue, int)):
        raise HTTPException(status_code=422, detail="revision_attendue doit être un entier")
    try:
        retenues = await asyncio.to_thread(modifier, payload, attendue)
    except RevisionPerimee as exc:
        raise HTTPException(status_code=409, detail={
            "message": "préférences modifiées ailleurs", "revision": exc.actuelle}) from exc
    except EcritureImpossible as exc:
        raise HTTPException(
            status_code=500, detail="préférences non enregistrées") from exc
    return {"preferences": asdict(retenues)}


#: Bornes de requête. `/speak` : ~10 minutes de lecture ; `/transcribe` : un
#: énoncé, pas une réunion — le temporaire et la mémoire en dépendent.
TEXTE_MAX = 5000
AUDIO_MAX_OCTETS = 25 * 1024 * 1024


def _choix_de_voix(contexte: str | None = None) -> Any:
    """Voix et langue de **synthèse**, résolues depuis les préférences
    persistées (jamais depuis le client) avec leur éventuel repli. `contexte`
    (nommé par l'appelant, jamais deviné) ne change que voix et débit."""
    from backend.voice import contextes
    from backend.voice.locale import partager
    from backend.voice.moteurs import choisir_synthese

    preferences, applique = contextes.appliquer(contexte, lire())
    choix = choisir_synthese(preferences)
    choix.contexte = applique
    if choix.fournisseur is not None:
        choix.fournisseur = partager(choix.fournisseur)
    return choix


def _en_tete(valeur: str) -> str:
    """Un en-tête HTTP est du latin-1 : les raisons de repli (accents, tirets
    longs) passent par le pourcent-encodage, que le client décode."""
    return quote(valeur, safe=" /:()-_.,")


@router.post("/speak")
async def parler(payload: dict = Body(...)) -> Response:
    """Synthétiser un texte en WAV, avec la voix locale.

    Le navigateur sait déjà parler ; cette route existe pour les cas où il
    ne peut pas — un navigateur sans voix installée, ou une lecture
    déclenchée côté serveur. Elle rend le WAV directement plutôt qu'un
    chemin : écrire un fichier pour le relire aussitôt ajouterait une
    écriture disque par phrase.
    """
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="un objet JSON est attendu")
    texte = str(payload.get("texte") or "").strip()
    if not texte:
        raise HTTPException(status_code=422, detail="texte vide")
    if len(texte) > TEXTE_MAX:
        # Une phrase d'Assistant tient en quelques centaines de caractères ;
        # sans borne, un seul appel occupe un cœur pendant des minutes et
        # rien ne l'annule.
        raise HTTPException(status_code=413, detail=f"texte trop long (> {TEXTE_MAX} caractères)")

    # La voix partagée, pas une instance neuve : l'Assistant parle phrase
    # par phrase, et recharger la voix à chaque phrase s'ajouterait à la
    # latence de chacune.
    # Préférences, choix de la voix et vérification des fichiers lisent le
    # disque : hors de la boucle, comme la synthèse.
    contexte = payload.get("contexte")
    try:
        choix = await asyncio.to_thread(_choix_de_voix, contexte if isinstance(contexte, str) else None)
    except Exception as exc:  # ContexteInvalide
        from backend.voice.contextes import ContexteInvalide
        if isinstance(exc, ContexteInvalide):
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise
    fournisseur = choix.fournisseur
    if fournisseur is None:
        raise HTTPException(
            status_code=503,
            detail="aucune voix locale installée — voir /voice/state")
    # Hors de la boucle : 1,6 s de CPU pour une phrase longue bloquerait
    # sinon toutes les autres requêtes, y compris l'écoute du micro.
    # Le dictionnaire ne réécrit que le texte **lu** ; l'appelant garde le sien.
    from backend.voice import prononciation
    a_lire = await asyncio.to_thread(prononciation.appliquer, texte, choix.langue)
    wav = await asyncio.to_thread(fournisseur.synthesize, a_lire, "default", choix.langue)
    # Ce que le serveur a **réellement** fait, pas ce que le client a demandé :
    # la voix qui a parlé, la langue prononcée, et tout repli avec sa raison.
    entetes = {"X-Hermes-Voix": fournisseur.get_name(), "X-Hermes-Langue": choix.langue}
    if getattr(choix, "contexte", None):
        entetes["X-Hermes-Contexte"] = choix.contexte["contexte"]
    if choix.repli:
        entetes["X-Hermes-Repli"] = _en_tete(choix.repli)
    if choix.langue_repli:
        entetes["X-Hermes-Langue-Repli"] = _en_tete(choix.langue_repli)
    return Response(content=wav, media_type="audio/wav", headers=entetes)


@router.post("/transcribe")
async def transcrire(fichier: UploadFile = File(...)) -> dict:
    """Transcrire un audio téléversé.

    `faster-whisper` lit un fichier, pas un flux : l'audio est donc écrit
    dans un temporaire puis effacé. C'est une écriture par transcription,
    assumée — la seule alternative serait de réimplémenter le décodage.
    """
    # Le Whisper partagé : une instance neuve rechargeait le modèle (9 s) à
    # chaque dictée.
    fournisseur = transcription_partagee()
    if not fournisseur.is_available():
        raise HTTPException(
            status_code=503,
            detail="transcription locale indisponible — voir /voice/state")

    # Lu par morceaux : `await fichier.read()` montait un fichier de n Go en
    # mémoire avant de pouvoir le refuser.
    morceaux: list[bytes] = []
    total = 0
    while True:
        morceau = await fichier.read(1024 * 1024)
        if not morceau:
            break
        total += len(morceau)
        if total > AUDIO_MAX_OCTETS:
            raise HTTPException(status_code=413, detail="audio trop volumineux")
        morceaux.append(morceau)
    octets = b"".join(morceaux)
    if not octets:
        raise HTTPException(status_code=422, detail="fichier vide")

    suffixe = Path(fichier.filename or "audio.wav").suffix or ".wav"
    # `mkstemp` rend un descripteur **ouvert**. Le laisser tel quel verrouille
    # le fichier sous Windows et `unlink` echoue par WinError 32 — la
    # transcription reussit, et la route rend quand meme un 500.
    descripteur, chemin = tempfile.mkstemp(suffix=suffixe)
    os.close(descripteur)
    temporaire = Path(chemin)
    try:
        await asyncio.to_thread(temporaire.write_bytes, octets)
        from backend.voice.ecoute import PAROLE_MIN_MS

        parole = await asyncio.to_thread(_parole_ms, str(temporaire))
        if parole is not None and parole < PAROLE_MIN_MS:
            # Pas de Whisper sur du silence : il invente. Mesuré le
            # 2026-10-08 — 0,36 s d'un micro effleuré sur le téléphone,
            # transcrites « Sous-titres réalisés par la communauté
            # d'Amara.org », parties en message, et un modèle chargé pour y
            # répondre. L'écoute continue avait ce filtre (ecoute.py) ;
            # l'audio téléversé, non.
            return {"texte": "", "fournisseur": fournisseur.get_name(),
                    "parole_ms": parole}
        langue = (await asyncio.to_thread(lire)).langue_dictee[:2].lower()
        texte = await asyncio.to_thread(_transcrire, str(temporaire), langue)
    finally:
        temporaire.unlink(missing_ok=True)
    return {"texte": texte, "fournisseur": fournisseur.get_name()}


def _parole_ms(chemin: str) -> float | None:
    """Millisecondes de parole selon le VAD de faster-whisper (Silero) ;
    `None` si l'audio ne se décode pas — Whisper tranchera alors seul."""
    try:
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        audio = decode_audio(chemin, sampling_rate=16000)
        morceaux = get_speech_timestamps(audio, VadOptions())
        return sum(m["end"] - m["start"] for m in morceaux) / 16.0
    except Exception:  # noqa: BLE001 — sans mesure, on ne bloque pas la dictée
        logger.debug("VAD de l'audio téléversé impossible", exc_info=True)
        return None


#: Un Whisper à la fois : deux transcriptions simultanées se disputeraient
#: les mêmes cœurs et rendraient chacune plus tard. Le sous-titre
#: provisoire cède sa place — il est sauté, jamais mis en file.
_verrou_whisper = threading.Lock()

#: Un sous-titre provisoire par seconde et demie de parole : Whisper `small`
#: relit 3 s d'audio en ~0,5 s sur ce CPU, le rythme reste tenable.
INTERVALLE_PROVISOIRE_S = 1.5


def _transcrire(audio, langue: str, *, bloquant: bool = True) -> str | None:
    if not _verrou_whisper.acquire(blocking=bloquant):
        return None
    try:
        return transcription_partagee().transcribe(audio, langue)
    finally:
        _verrou_whisper.release()


@router.websocket("/ecoute")
async def ecoute(ws: WebSocket) -> None:
    """L'écoute continue de l'Assistant (Voice 2.0, 2026-09-27).

    Entrée : trames binaires PCM 16 bits, 16 kHz, mono ; messages texte
    `{"type": "appui"|"relache"|"mode", ...}`.
    Sortie : `pret`, `debut_parole`, `provisoire`, `fin_parole`,
    `transcription`, `rien`, `eveil`, `erreur`.

    La transcription rendue, **ce module s'arrête là** : le texte repart
    par le chemin du chat (`/conversation/stream`), dans la même session,
    avec le même routage et le même journal. Un second chemin vocal vers
    l'agent — c'est ce qu'était `/voice/turn`, sans historique ni session —
    ferait diverger ce que l'opérateur dit de ce qu'il écrit.
    """
    from backend.voice.hud import FluxHud
    from backend.voice.ecoute import (
        DetecteurDEveil, Ecoute, eveil_disponible, vad_disponible,
    )

    await ws.accept()
    if ws.query_params.get("mode") == "direct":
        from backend.voice.jarvis_direct import servir

        await servir(ws)
        return
    if not vad_disponible() or not transcription_partagee().is_available():
        await ws.send_json({"type": "erreur", "detail":
                            "détection de parole ou transcription locale indisponible — voir /voice/state"})
        await ws.close()
        return

    mode = ws.query_params.get("mode", "mains_libres")
    langue = (await asyncio.to_thread(lire)).langue_dictee[:2].lower()
    eveil = DetecteurDEveil() if eveil_disponible() else None
    if mode == "eveil" and eveil is None:
        mode = "mains_libres"
    try:
        # Charger le VAD et, s'il le faut, Whisper maintenant : le premier
        # énoncé ne doit pas payer neuf secondes de chargement.
        session = await asyncio.to_thread(Ecoute, mode, eveil=eveil)
        await asyncio.to_thread(lambda: transcription_partagee()._modele())
    except Exception as exc:  # noqa: BLE001 - dit au client, pas avalé
        logger.warning("écoute impossible à ouvrir", exc_info=True)
        await ws.send_json({"type": "erreur", "detail": f"{type(exc).__name__}: {exc}"})
        await ws.close()
        return
    await ws.send_json({"type": "pret", "mode": session.mode,
                        "eveil": eveil is not None, "langue": langue})

    envoi = asyncio.Lock()
    taches: set[asyncio.Task] = set()
    dernier_provisoire = 0.0
    # Le HUD du bureau (Omakoe) suit cette écoute : visible tant qu'elle
    # écoute ou transcrit, caché dès qu'elle se ferme.
    hud = FluxHud()
    finalisations = 0

    def publier_hud() -> None:
        peak, rms, vad = session.niveau
        etat = ("transcribing" if finalisations else
                "recording" if session.ecoute_ouverte else "idle")
        hud.publier(etat, peak=peak, rms=rms, vad=vad)

    async def envoyer(message: dict) -> None:
        async with envoi:
            await ws.send_json(message)

    async def finaliser(enonce: list, tronque: bool) -> None:
        import numpy as np

        nonlocal finalisations
        audio = np.concatenate(enonce)
        debut = time.perf_counter()
        finalisations += 1
        publier_hud()
        try:
            texte = (await asyncio.to_thread(_transcrire, audio, langue) or "").strip()
        except Exception as exc:  # noqa: BLE001 — dit au client, jamais avalé
            # Sans ce message, le client avait déjà reçu `fin_parole` et
            # attendait pour toujours une `transcription` ou un `rien` : la
            # tâche levait, personne n'observait l'exception.
            logger.warning("transcription de l'énoncé impossible", exc_info=True)
            await envoyer({"type": "erreur", "detail": f"transcription impossible : {type(exc).__name__}"})
            return
        finally:
            finalisations -= 1
            publier_hud()
        ms = round((time.perf_counter() - debut) * 1000)
        if texte:
            await envoyer({"type": "transcription", "texte": texte, "tronque": tronque,
                           "duree_s": round(len(audio) / 16000, 2), "transcription_ms": ms})
        else:
            await envoyer({"type": "rien", "raison": "rien de reconnu"})

    async def provisoire(audio) -> None:
        texte = await asyncio.to_thread(_transcrire, audio, langue, bloquant=False)
        if texte:
            await envoyer({"type": "provisoire", "texte": texte.strip()})

    def lancer(coro) -> None:
        tache = asyncio.create_task(coro)
        taches.add(tache)
        tache.add_done_callback(taches.discard)

    async def traiter(evenements: list[dict]) -> None:
        for e in evenements:
            if e["type"] == "fin_parole":
                await envoyer({"type": "fin_parole", "tronque": e["tronque"]})
                lancer(finaliser(e["enonce"], e["tronque"]))
            else:
                await envoyer(e)

    try:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes"):
                await traiter(await asyncio.to_thread(session.pousser, message["bytes"]))
                publier_hud()
                maintenant = time.monotonic()
                if session.parole_entendue and \
                        maintenant - dernier_provisoire >= INTERVALLE_PROVISOIRE_S:
                    audio = session.enonce_courant()
                    if len(audio) >= 16000 * 0.8:
                        dernier_provisoire = maintenant
                        # Les 15 dernières secondes : au-delà, le sous-titre
                        # coûterait plus que ce qu'il montre.
                        lancer(provisoire(audio[-16000 * 15:]))
            elif message.get("text"):
                try:
                    commande = json.loads(message["text"])
                except ValueError:
                    continue
                genre = commande.get("type")
                if genre == "appui":
                    session.appuyer()
                elif genre == "relache":
                    await traiter(session.relacher())
                elif genre == "mode":
                    session.changer_mode(str(commande.get("mode") or ""))
                    await envoyer({"type": "pret", "mode": session.mode,
                                   "eveil": eveil is not None, "langue": langue})
    except WebSocketDisconnect:
        pass
    finally:
        for tache in taches:
            tache.cancel()
        hud.fermer()


# ── Profils vocaux, installation des moteurs (passe 2) ──────────────────

from fastapi import Form  # noqa: E402

from backend.voice import installation, pocket_tts, profils, qwen3tts, taches  # noqa: E402

#: Un refus de profil porte son message ; 404 pour un identifiant inconnu,
#: 409 pour un conflit (suppression refusée), 422 pour une entrée invalide.
def _erreur_profil(exc: Exception) -> HTTPException:
    if isinstance(exc, profils.ProfilIntrouvable):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, profils.SuppressionRefusee):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


async def _profil(fonction, *args, **kwargs) -> Any:
    try:
        return await asyncio.to_thread(fonction, *args, **kwargs)
    except profils.ProfilErreur as exc:
        raise _erreur_profil(exc) from exc
    except OSError as exc:
        logger.exception("bibliothèque de profils illisible")
        raise HTTPException(status_code=500, detail="bibliothèque de profils inaccessible") from exc


@router.get("/profils")
async def lister_profils() -> dict[str, Any]:
    return {"profils": await _profil(profils.lister)}


@router.post("/profils")
async def creer_profil(payload: dict = Body(...)) -> dict[str, Any]:
    return {"profil": await _profil(
        profils.creer, nom=payload.get("nom"), origine=str(payload.get("origine", "")),
        description=payload.get("description", ""), consentement=payload.get("consentement") is True,
        attestant=payload.get("attestant", ""), voix_predefinie=str(payload.get("voix_predefinie", "")))}


@router.get("/profils/{profil_id}")
async def lire_profil(profil_id: str) -> dict[str, Any]:
    return {"profil": await _profil(profils.lire, profil_id)}


@router.patch("/profils/{profil_id}")
async def renommer_profil(profil_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    return {"profil": await _profil(profils.renommer, profil_id, payload.get("nom"))}


@router.post("/profils/{profil_id}/defaut")
async def profil_par_defaut(profil_id: str) -> dict[str, Any]:
    return {"profil": await _profil(profils.definir_defaut, profil_id)}


@router.post("/profils/{profil_id}/dupliquer")
async def dupliquer_profil(profil_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    return {"profil": await _profil(profils.dupliquer, profil_id, payload.get("nom", ""))}


@router.delete("/profils/{profil_id}")
async def supprimer_profil(profil_id: str) -> dict[str, Any]:
    from backend.voice import contextes
    await _profil(lambda i: profils.supprimer(i, references=contextes.profils_references()), profil_id)
    return {"supprime": profil_id}


@router.post("/profils/{profil_id}/reference")
async def poser_reference(profil_id: str, fichier: UploadFile = File(...),
                          transcription: str = Form("")) -> dict[str, Any]:
    """Échantillon de référence : lu par blocs, borné **avant** d'être gardé."""
    octets = bytearray()
    while bloc := await fichier.read(1 << 20):
        octets += bloc
        if len(octets) > profils.TAILLE_MAX_OCTETS:
            raise HTTPException(status_code=413, detail="échantillon trop gros")
    return {"profil": await _profil(profils.poser_reference, profil_id, bytes(octets),
                                    transcription=transcription)}


@router.delete("/profils/{profil_id}/reference")
async def effacer_reference(profil_id: str) -> dict[str, Any]:
    return {"profil": await _profil(profils.effacer_reference, profil_id)}


@router.get("/profils/{profil_id}/reference")
async def lire_reference(profil_id: str) -> Response:
    chemin = await _profil(profils.chemin_reference, profil_id)
    if chemin is None:
        raise HTTPException(status_code=404, detail="aucune référence audio")
    return Response(content=await asyncio.to_thread(chemin.read_bytes), media_type="audio/wav")


@router.get("/profils/{profil_id}/export")
async def exporter_profil(profil_id: str) -> Response:
    archive = await _profil(profils.exporter, profil_id)
    return Response(content=archive, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="profil-{profil_id[:8]}.zip"'})


@router.post("/profils/import")
async def importer_profil(fichier: UploadFile = File(...)) -> dict[str, Any]:
    octets = await fichier.read(profils.TAILLE_ARCHIVE_MAX + 1)
    return {"profil": await _profil(profils.importer, octets)}


@router.post("/profils/{profil_id}/creation")
async def creer_la_voix(profil_id: str, payload: dict = Body(...)) -> dict[str, Any]:
    """Générer l'audio de référence avec Qwen3-TTS (tâche longue, sous bail).

    `description` → conception ; sinon clonage depuis la référence déjà posée
    (qui exige le consentement du profil). 503 si le moteur n'est pas prêt ou
    si la carte est tenue : jamais de création « quand même »."""
    p = await _profil(profils.lire, profil_id)
    texte = str(payload.get("texte") or "").strip()
    if not texte or len(texte) > TEXTE_MAX:
        raise HTTPException(status_code=422, detail="texte de démonstration requis (≤ 5000 caractères)")
    conception = p["origine"] == "description"
    if not conception and not (p.get("consentement") or {}).get("atteste"):
        raise HTTPException(status_code=422, detail="clonage sans consentement attesté")
    ref = None if conception else await _profil(profils.chemin_reference, profil_id)
    if not conception and ref is None:
        raise HTTPException(status_code=422, detail="aucun échantillon de référence posé")
    etat_m, detail = qwen3tts.statut()
    if etat_m == "dependance_manquante":
        raise HTTPException(status_code=503, detail=f"Qwen3-TTS indisponible : {detail}")

    def travail() -> dict[str, Any]:
        import tempfile
        with tempfile.TemporaryDirectory(prefix="voix-creation-") as d:
            sortie = Path(d) / "sortie.wav"
            champs = ({"jeu": "voice_design", "description": p["description"]} if conception else
                      {"jeu": "base", "reference": str(ref),
                       "transcription": (p.get("reference") or {}).get("transcription", "")})
            try:
                qwen3tts.generer("conception" if conception else "clonage", texte=texte,
                                 sortie=sortie, langue=str(payload.get("langue", "French")), **champs)
            except qwen3tts.GenerationRefusee:
                raise
            nouveau = profils.poser_reference(profil_id, sortie.read_bytes(), transcription=texte,
                                              origine_moteur="qwen3_tts")
            # Le pont : Pocket TTS tire de cet audio l'empreinte avec laquelle il parlera. Sa panne (moteur absent,
            # poids de clonage refusés) ne défait pas la création : le rendu le dit, la référence reste.
            rendu = pocket_tts.preparer_rendu(profil_id)["rendus"][pocket_tts.MOTEUR]
            return {"profil_id": nouveau["id"], "duree_s": nouveau["reference"]["duree_s"],
                    "rendu_pocket_tts": rendu["statut"], "detail_rendu": rendu["detail"]}

    return {"tache": taches.lancer("creation", travail, profil_id=profil_id)}


@router.post("/profils/{profil_id}/rendus/pocket_tts")
async def preparer_rendu_pocket(profil_id: str) -> dict[str, Any]:
    """(Re)tirer l'empreinte de voix du profil pour Pocket TTS, depuis sa référence audio.

    Tâche longue (chargement du modèle puis lecture de l'échantillon) : suivre par `GET /taches/{id}`. Refus 404
    si le profil n'existe pas, 422 sans référence — avant de lancer quoi que ce soit."""
    p = await _profil(profils.lire, profil_id)
    if not p.get("reference"):
        raise HTTPException(status_code=422, detail="aucun échantillon de référence posé")
    return {"tache": taches.lancer(
        "rendu", lambda: pocket_tts.preparer_rendu(profil_id)["rendus"][pocket_tts.MOTEUR], profil_id=profil_id)}


@router.get("/taches/{tache_id}")
async def lire_tache(tache_id: str) -> dict[str, Any]:
    t = await asyncio.to_thread(taches.lire, tache_id)
    if t is None:
        raise HTTPException(status_code=404, detail="tâche introuvable")
    return {"tache": t}


@router.get("/moteurs/{moteur_id}/installation")
async def etat_installation(moteur_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(installation.lire_etat, moteur_id)
    except installation.InstallationRefusee as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/moteurs/{moteur_id}/installation")
async def installer_moteur(moteur_id: str, payload: dict = Body(default={})) -> dict[str, Any]:
    """Lancer l'installation (poids seulement) ; suivre par GET. Refus 409 si
    non autorisé, non épinglé sans accord, disque insuffisant ou déjà en cours —
    les refus sont levés **avant** le fil, donc visibles tout de suite."""
    accord = payload.get("accepter_non_epingle") is True
    try:
        m = await asyncio.to_thread(installation._moteur, moteur_id)
    except installation.InstallationRefusee as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not m.get("installable"):
        raise HTTPException(status_code=409, detail=f"{m.get('nom', moteur_id)} n'est pas autorisé à l'installation")
    if not installation.epingle(m) and not accord:
        raise HTTPException(status_code=409, detail="non épinglé : confirmez avec accepter_non_epingle")
    if installation._en_cours:
        raise HTTPException(status_code=409, detail=f"une installation est déjà en cours ({installation._en_cours})")
    return {"tache": taches.lancer("installation", lambda: installation.installer(
        moteur_id, accepter_non_epingle=accord), moteur=moteur_id)}


@router.delete("/moteurs/{moteur_id}/installation")
async def annuler_installation(moteur_id: str) -> dict[str, Any]:
    return {"annulation_demandee": installation.annuler()}


# ── Passe 3 : dictionnaire, contextes, laboratoire A/B, diagnostics ─────

from backend.voice import contextes as _contextes  # noqa: E402
from backend.voice import prononciation  # noqa: E402


@router.get("/prononciation")
async def lire_prononciation() -> dict[str, Any]:
    return await asyncio.to_thread(prononciation.lire)


@router.put("/prononciation")
async def ecrire_prononciation(payload: dict = Body(...)) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(
            prononciation.enregistrer, payload.get("regles"),
            revision_attendue=payload.get("revision_attendue"))
    except prononciation.RegleInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="dictionnaire non enregistré") from exc


@router.get("/contextes")
async def lire_contextes() -> dict[str, Any]:
    return {"noms": list(_contextes.CONTEXTES), "contextes": await asyncio.to_thread(_contextes.lire)}


@router.put("/contextes")
async def ecrire_contextes(payload: dict = Body(...)) -> dict[str, Any]:
    try:
        return {"contextes": await asyncio.to_thread(_contextes.enregistrer, payload.get("contextes"))}
    except profils.ProfilErreur as exc:
        raise _erreur_profil(exc) from exc
    except _contextes.ContexteInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="contextes non enregistrés") from exc


@router.get("/reglages-moteurs")
async def lire_reglages_moteurs() -> dict[str, Any]:
    """Les curseurs de chaque moteur (bornes, défauts, aide) et les valeurs effectives."""
    from backend.voice import reglages_moteurs

    return {"schema": reglages_moteurs.schema(), "valeurs": await asyncio.to_thread(reglages_moteurs.lire)}


@router.put("/reglages-moteurs/{moteur}")
async def ecrire_reglages_moteur(moteur: str, payload: dict = Body(...)) -> dict[str, Any]:
    from backend.voice import reglages_moteurs

    try:
        if payload.get("reinitialiser"):
            return {"valeurs": await asyncio.to_thread(reglages_moteurs.reinitialiser, moteur)}
        return {"valeurs": await asyncio.to_thread(reglages_moteurs.enregistrer, moteur, payload.get("valeurs"))}
    except reglages_moteurs.ReglageInvalide as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="réglages non enregistrés") from exc


def _synthese_mesuree(texte: str, voix: str, debit: float, langue: str) -> dict[str, Any]:
    """Une synthèse **chronométrée** par une voix nommée : durée audio, temps
    de génération, facteur temps réel (RTF = génération / audio). Le premier
    appel d'une voix paie son chargement ; `charge_inclus` le dit."""
    import base64
    import io
    import time
    import wave

    from backend.voice import locale
    from backend.voice.moteurs import etat_de

    if etat_de(voix) is None:
        raise ValueError(f"voix inconnue : {voix}")
    f = locale.partager(locale.construire_synthese(voix, debit))
    if not f.is_available():
        raise RuntimeError(f"{voix} indisponible")
    froid = not getattr(f, "_charge_deja_mesure", False)
    debut = time.perf_counter()
    wav = f.synthesize(texte, "default", langue)
    ecoule = time.perf_counter() - debut
    f._charge_deja_mesure = True  # l'instance est partagée : le prochain appel est « à chaud »
    with wave.open(io.BytesIO(wav)) as w:
        duree = w.getnframes() / w.getframerate()
    return {"voix": voix, "debit": debit, "duree_audio_s": round(duree, 2),
            "generation_s": round(ecoule, 3), "rtf": round(ecoule / duree, 3) if duree else None,
            "charge_inclus": froid, "taille_octets": len(wav),
            "audio_base64": base64.b64encode(wav).decode()}


@router.post("/labo")
async def labo_ab(payload: dict = Body(...)) -> dict[str, Any]:
    """Comparer deux voix sur le même texte — **l'une après l'autre**, jamais
    en parallèle (deux modèles lourds ensemble fausseraient les temps et la
    mémoire). Rien n'est écrit sur disque : l'audio revient dans la réponse.
    Les notes d'écoute restent à l'opérateur ; ici, seulement les mesures."""
    texte = str(payload.get("texte") or "").strip()
    if not texte or len(texte) > 600:
        raise HTTPException(status_code=422, detail="texte requis (≤ 600 caractères)")
    langue = (await asyncio.to_thread(lire)).langue_synthese[:2].lower()
    sorties = {}
    for cote in ("a", "b"):
        c = payload.get(cote)
        if not isinstance(c, dict) or not isinstance(c.get("voix"), str):
            raise HTTPException(status_code=422, detail=f"voix « {cote} » manquante")
        debit = c.get("debit", 1.0)
        if isinstance(debit, bool) or not isinstance(debit, (int, float)) or not 0.5 <= debit <= 2.0:
            raise HTTPException(status_code=422, detail="débit entre 0,5 et 2")
    # Les deux côtés sont jugés avant la première synthèse : une demande incomplète chargeait une voix pour rien.
    for cote in ("a", "b"):
        c = payload[cote]
        try:
            sorties[cote] = await asyncio.to_thread(_synthese_mesuree, texte, c["voix"], float(c.get("debit", 1.0)), langue)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 — le côté en échec est nommé
            raise HTTPException(status_code=503, detail=f"voix {cote} : {exc}") from exc
    return sorties


NON_MESURE = "non mesuré"


def _diagnostic(moteur_id: str) -> dict[str, Any]:
    """Le diagnostic d'un moteur, étape par étape. Une étape qu'on n'a pas
    pu jouer est « non mesuré » — jamais un OK par défaut."""
    from backend.voice.moteurs import etats_creation, etats_synthese

    etat_m = next((e for e in [*etats_synthese(), *etats_creation()] if e.id == moteur_id), None)
    if etat_m is None:
        raise KeyError(moteur_id)
    etapes: dict[str, Any] = {
        "presence": {"resultat": etat_m.statut != "indisponible", "detail": etat_m.detail},
        "statut": {"resultat": etat_m.statut, "detail": etat_m.detail},
        "initialisation": NON_MESURE, "synthese_essai": NON_MESURE, "latence_s": NON_MESURE,
    }
    if etat_m.statut == "disponible" and etat_m.genre == "synthese" and moteur_id == "pocket_tts":
        from backend.voice import locale
        voix = next(iter(__import__("backend.voice.preferences", fromlist=["x"]).voix_serveur()), None)
        if voix:
            try:
                m = _synthese_mesuree("Essai de la voix.", voix["id"], 1.0, "fr")
                etapes["initialisation"] = {"resultat": True, "detail": "chargement inclus" if m["charge_inclus"] else "déjà chargé"}
                etapes["synthese_essai"] = {"resultat": m["taille_octets"] > 44, "detail": f"{m['duree_audio_s']} s d'audio"}
                etapes["latence_s"] = m["generation_s"]
            except Exception as exc:  # noqa: BLE001
                etapes["synthese_essai"] = {"resultat": False, "detail": f"{type(exc).__name__}: {exc}"}
    return {"moteur": moteur_id, "nom": etat_m.nom, "etapes": etapes}


@router.get("/diagnostics/{moteur_id}")
async def diagnostic_moteur(moteur_id: str) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(_diagnostic, moteur_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="moteur inconnu") from None


# ── Le catalogue de voix de Kyutai (2027-01-01) ─────────────────────────────

async def _au_catalogue(faire: Any, *args: str) -> Any:
    from backend.voice.catalogue_voix import Refus

    try:
        return await asyncio.to_thread(faire, *args)
    except Refus as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — réseau, disque ou moteur : la raison va à l'écran
        raise HTTPException(status_code=503, detail=f"la voix n'a pas pu arriver ou parler : {exc}") from exc


@router.get("/catalogue")
async def catalogue_des_voix() -> dict[str, Any]:
    from backend.voice import catalogue_voix

    return await _au_catalogue(catalogue_voix.lister)


@router.post("/catalogue/{langue}/installation")
async def installer_une_langue(langue: str) -> dict[str, Any]:
    from backend.voice import catalogue_voix

    return {"tache": await _au_catalogue(catalogue_voix.installer_langue, langue)}


@router.post("/catalogue/{langue}/{nom}")
async def ajouter_une_voix(langue: str, nom: str) -> dict[str, Any]:
    from backend.voice import catalogue_voix

    return await _au_catalogue(catalogue_voix.ajouter, langue, nom)


@router.delete("/catalogue/{langue}/{nom}")
async def retirer_une_voix(langue: str, nom: str) -> dict[str, Any]:
    from backend.voice import catalogue_voix

    return await _au_catalogue(catalogue_voix.retirer, langue, nom)


@router.post("/catalogue/{langue}/{nom}/ecoute")
async def ecouter_une_voix(langue: str, nom: str) -> Response:
    from backend.voice import catalogue_voix

    return Response(await _au_catalogue(catalogue_voix.ecouter, langue, nom), media_type="audio/wav")
