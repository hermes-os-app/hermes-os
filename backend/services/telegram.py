"""Le briefing sur le téléphone de l'opérateur, par son bot Telegram.

Demandé par l'opérateur le 2026-10-01, en connaissance de cause : le texte
du briefing passe par les serveurs de Telegram, sans chiffrement de bout
en bout pour un bot.

**Pourquoi pas la livraison Telegram de Hermes Agent.** Elle passe par les
adaptateurs de `hermes gateway`, qui doit alors tourner en permanence — et
la gateway porte aussi le ticker de l'agent, qui ferait passer les routines
hors bail (l'écart que `backend.diagnostic` signale). Hermes OS envoie donc
lui-même, après avoir vérifié le briefing sur le disque.

**Ce qui part passe par le pare-feu** (`pare_feu.examiner`) dans la
fonction même qui émet — l'audit statique des sorties
(`frontieres_donnees`) ne reconnaît que cette forme. Un identifiant dans
le texte : rien ne part. Un texte caviardé : le texte part sans l'audio,
qui dirait, lui, ce que le caviardage a retiré.

**Le jeton ne doit jamais atteindre un journal.** Il est dans l'URL de
l'API Bot ; `httpx` journalise chaque URL en INFO (visible dans le
journal du backend). D'où `urllib`, qui ne journalise rien, et des
erreurs passées par `redact` avant d'être rapportées.

Configuration, hors dépôt, `0600` : `~/.config/hermes-os/telegram.json`,
`{"token": "…", "chat_id": 123}`. Absente ou incomplète : rien n'est
envoyé, et le briefing le dit (`telegram.raison`).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Optional

from backend.core.ecriture_atomique import ecrire_texte

logger = logging.getLogger("hermes_os.services.telegram")

API = "https://api.telegram.org"
#: Limite de `sendMessage`.
LIMITE_TEXTE = 4096


def chemin_config() -> Path:
    explicite = os.environ.get("HERMES_TELEGRAM_CONFIG", "").strip()
    if explicite:
        return Path(explicite)
    base = os.environ.get("XDG_CONFIG_HOME", "").strip() or str(Path.home() / ".config")
    return Path(base) / "hermes-os" / "telegram.json"


def config(chemin: Optional[Path] = None) -> tuple[Optional[dict], str]:
    """`(config, raison)`. Une config lisible par d'autres est refusée :
    le jeton commande le bot, quiconque le lit parle en son nom."""
    chemin = chemin or chemin_config()
    if not chemin.exists():
        return None, "Telegram non configuré"
    # Windows n'a pas ces droits : tout fichier s'y lit « 666 », et aucun réglage n'y serait accepté.
    if os.name != "nt" and chemin.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return None, f"{chemin} lisible par d'autres que l'opérateur (chmod 600)"
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "configuration Telegram illisible"
    if not brut.get("token") or not brut.get("chat_id"):
        return None, "jeton ou identifiant de conversation manquant"
    return brut, ""


def _appeler(token: str, methode: str, *, donnees: Optional[bytes] = None,
             entetes: Optional[dict] = None, timeout: float = 30) -> dict:
    """Un appel à l'API Bot. Le succès est `ok: true` dans la réponse,
    pas un code HTTP 200. L'erreur rapportée ne contient jamais l'URL."""
    from backend.core.audit_log import redact

    requete = urllib.request.Request(f"{API}/bot{token}/{methode}", data=donnees,
                                     headers=entetes or {})
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as r:  # noqa: S310 - hôte constant
            reponse = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            reponse = json.loads(exc.read().decode("utf-8"))
        except (OSError, ValueError):
            reponse = {"ok": False, "description": f"HTTP {exc.code}"}
    except (OSError, ValueError) as exc:
        reponse = {"ok": False, "description": redact(str(exc).replace(token, "[REDACTED]"))}
    return reponse


def _multipart(champs: dict[str, str], fichier: tuple[str, str, bytes, str]) -> tuple[bytes, str]:
    borne = uuid.uuid4().hex
    corps = bytearray()
    for nom, valeur in champs.items():
        corps += (f"--{borne}\r\nContent-Disposition: form-data; name=\"{nom}\"\r\n\r\n"
                  f"{valeur}\r\n").encode()
    nom, nom_fichier, contenu, type_ = fichier
    corps += (f"--{borne}\r\nContent-Disposition: form-data; name=\"{nom}\"; "
              f"filename=\"{nom_fichier}\"\r\nContent-Type: {type_}\r\n\r\n").encode()
    corps += contenu + f"\r\n--{borne}--\r\n".encode()
    return bytes(corps), f"multipart/form-data; boundary={borne}"


def en_ogg(wav: Path) -> Optional[bytes]:
    """Un message vocal Telegram est de l'Opus en OGG ; le WAV de Pocket TTS
    (6,5 Mo pour 74 s) devient ~0,9 Mo. Sans ffmpeg : pas d'audio.

    96 kb/s : à 32, l'opérateur entendait un léger bruit de fond sous la voix (2026-12-30). Entre 5 et 8 kHz, l'erreur de
    compression n'était que 5 dB sous la voix ; elle passe à 22 dB. Dix minutes font 7 Mo, loin des 50 de Telegram."""
    if not shutil.which("ffmpeg"):
        return None
    with tempfile.TemporaryDirectory() as dossier:
        sortie = Path(dossier) / "briefing.ogg"
        r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(wav),
                            "-c:a", "libopus", "-b:a", "96k", str(sortie)],
                           capture_output=True, timeout=60, check=False)
        if r.returncode != 0 or not sortie.exists() or sortie.stat().st_size == 0:
            return None
        return sortie.read_bytes()


def decouper(texte: str, limite: int = LIMITE_TEXTE) -> list[str]:
    """Le texte en messages d'au plus `limite` caractères, coupés entre deux
    paragraphes, à défaut entre deux phrases, en dernier recours net.

    2026-10-16 : le briefing était tronqué à 4 096 caractères, la limite
    d'un message Telegram — inaperçu tant qu'il en faisait 250 mots,
    rédhibitoire depuis que l'opérateur l'a voulu complet, sa longueur
    suivant l'actualité."""
    texte = texte.strip()
    parties: list[str] = []
    while len(texte) > limite:
        coupe = texte.rfind("\n\n", 0, limite)
        if coupe < limite // 2:
            coupe = max(texte.rfind(". ", 0, limite - 1) + 1, texte.rfind("\n", 0, limite))
        if coupe < limite // 2:
            coupe = limite
        parties.append(texte[:coupe].strip())
        texte = texte[coupe:].strip()
    if texte:
        parties.append(texte)
    return parties


def envoyer_briefing(texte: str, ogg: Optional[bytes], cfg: dict) -> dict:
    """Texte puis message vocal. Rend ce qui est **parti**, lu dans les
    réponses de l'API, jamais supposé."""
    from backend.security import pare_feu

    decision = pare_feu.examiner([{"role": "briefing", "content": texte}])
    if not decision.envoyable:
        return {"envoye": False, "raison": f"pare-feu : {decision.raison}"}
    parties = decouper(decision.messages[0]["content"])
    token, chat = str(cfg["token"]), str(cfg["chat_id"])
    resultat: dict[str, Any] = {"envoye": False, "audio": False}
    for i, partie in enumerate(parties):
        texte_r = _appeler(token, "sendMessage",
                           donnees=json.dumps({"chat_id": chat, "text": partie}).encode(),
                           entetes={"Content-Type": "application/json"})
        if not texte_r.get("ok"):
            # Une suite manquante se dit : « envoyé » ne vaut que pour un
            # briefing parti en entier.
            resultat["raison"] = str(texte_r.get("description") or "refus de l'API")
            if i:
                resultat["parties_envoyees"] = f"{i}/{len(parties)}"
            return resultat
        if i == 0:
            resultat["message_id"] = (texte_r.get("result") or {}).get("message_id")
    resultat["envoye"] = True
    if len(parties) > 1:
        resultat["parties"] = len(parties)
    if decision.verdict is not pare_feu.Verdict.AUTORISE:
        resultat["raison_audio"] = "texte caviardé : l'audio dirait ce qui a été retiré"
        return resultat
    if not ogg:
        resultat["raison_audio"] = "conversion en OGG impossible (ffmpeg)"
        return resultat
    corps, type_ = _multipart({"chat_id": chat},
                              ("voice", "briefing.ogg", ogg, "audio/ogg"))
    voix = _appeler(token, "sendVoice", donnees=corps, entetes={"Content-Type": type_},
                    timeout=60)
    resultat["audio"] = bool(voix.get("ok"))
    if not voix.get("ok"):
        resultat["raison_audio"] = str(voix.get("description") or "refus de l'API")
    return resultat


def envoyer(texte: str, wav: Optional[Path], *, cle: str = "", titre: str = "") -> dict:
    """Le point d'entrée du briefing. Best-effort : un échec est rapporté,
    jamais levé — le briefing local reste prêt. `cle` nomme ce message-là : parti une fois, il ne repart pas."""
    from backend.services import envois_coupes

    cfg, raison = config()
    if cfg is None:
        return {"envoye": False, "raison": raison}
    try:
        ogg = en_ogg(wav) if wav else None
        return envois_coupes.une_fois(
            cle, {"titre": titre or texte.strip()[:80], "texte": texte, "fichier": str(wav) if wav else ""},
            lambda: envoyer_briefing(texte, ogg, cfg))
    except Exception as exc:  # noqa: BLE001 - jamais au prix du briefing local
        from backend.core.audit_log import redact

        logger.warning("envoi Telegram impossible : %s", redact(str(exc)))
        return {"envoye": False, "raison": redact(str(exc))}


#: Limite de l'API Bot pour un document envoyé par un bot (sendDocument).
LIMITE_DOCUMENT_OCTETS = 50 * 1024 * 1024


def envoyer_fichier(chemin: Path, legende: str = "", *, cle: str = "") -> dict:
    """Un rendu tel quel, en document (2026-12-11) : l'opérateur juge sur le fichier natif, jamais sur une copie que
    Telegram aurait recompressée en « vidéo ». Au-delà de 50 Mo, rien ne part et rien n'est compressé sans son accord."""
    cfg, raison = config()
    if cfg is None:
        return {"envoye": False, "raison": raison}
    taille = chemin.stat().st_size
    if taille > LIMITE_DOCUMENT_OCTETS:
        return {"envoye": False, "raison": f"trop gros pour Telegram : {taille / 1048576:.0f} Mo (limite 50 Mo)",
                "trop_gros": True}
    from backend.security import pare_feu

    decision = pare_feu.examiner([{"role": "studio", "content": legende or chemin.name}])
    if not decision.envoyable:
        return {"envoye": False, "raison": f"pare-feu : {decision.raison}"}
    corps, type_ = _multipart(
        {"chat_id": str(cfg["chat_id"]), "caption": decision.messages[0]["content"][:1024],
         "disable_content_type_detection": "true"},
        ("document", chemin.name, chemin.read_bytes(), "application/octet-stream"))

    def partir() -> dict:
        r = _appeler(str(cfg["token"]), "sendDocument", donnees=corps, entetes={"Content-Type": type_}, timeout=300)
        if not r.get("ok"):
            return {"envoye": False, "raison": str(r.get("description") or "refus de l'API")}
        return {"envoye": True, "octets": taille}

    from backend.services import envois_coupes

    return envois_coupes.une_fois(cle, {"genre": "document", "titre": chemin.name, "texte": legende, "fichier": str(chemin)}, partir)


def lier(chemin: Optional[Path] = None) -> Optional[int]:
    """Lit le dernier `/start` reçu par le bot et garde son `chat_id`.
    Seule lecture des messages entrants : le bot n'écoute rien d'autre."""
    chemin = chemin or chemin_config()
    brut = json.loads(chemin.read_text(encoding="utf-8"))
    r = _appeler(str(brut["token"]), "getUpdates")
    chats = [u["message"]["chat"]["id"] for u in r.get("result") or []
             if (u.get("message") or {}).get("chat", {}).get("type") == "private"
             and str((u.get("message") or {}).get("text", "")).startswith("/start")]
    if not chats:
        return None
    brut["chat_id"] = chats[-1]
    ecrire_texte(chemin, json.dumps(brut))
    chemin.chmod(0o600)
    return chats[-1]


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--lier"]:
        ident = lier()
        print(f"conversation liée : {ident}" if ident else
              "aucun /start reçu : envoie /start au bot, puis relance")
        sys.exit(0 if ident else 1)
    print("usage : python -m backend.services.telegram --lier")
    sys.exit(2)
