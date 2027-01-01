"""Les voix du Studio : Drama 3, sur la carte, par audio.cpp (2026-12-17).

## Pourquoi un seul moteur, et pourquoi sur la carte

Jusqu'ici le Studio lisait avec les voix du chat (Supertonic, Piper), un clone Qwen3-TTS et ZONOS3 : tous sur le
processeur, tous plats dès qu'un texte demande du jeu. L'opérateur a comparé à l'écoute sur « Prométhée » et n'a gardé que
Drama 3 : il suit des consignes écrites entre crochets dans la réplique (« [tender, moved] », « [inhales] ») et clone un
timbre depuis quelques secondes d'enregistrement.

Le prix : il remplit presque la carte. Une voix off ne tourne donc plus pendant un rendu, et la demande est refusée avec
sa raison plutôt que lancée en débordant.

## Une voix est un dossier

`Bibliotheque/voix/drama/<nom>/` contient `reference.wav`, `reference.txt` (ce qui y est dit, mot pour mot) et
`voix.json` (`nom`, `langue`). Ajouter une voix ne touche pas au code.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Callable, Optional

from backend.security.sous_processus import environnement_minimal, executer_groupe
from backend.studio import emplacements

PREFIXE = "drama/"
NOM_VOIX = re.compile(r"^drama/([a-z0-9][a-z0-9\-]{0,40})$")

BINAIRE = Path(os.environ.get("HERMES_AUDIOCPP", os.path.expanduser("~/AI/Apps/audio.cpp-0.9.8-portable/audiocpp_cli")))
POIDS = Path(os.environ.get("HERMES_DRAMA3_POIDS", os.path.expanduser(
    "~/AI/Models/voix-studio/drama-3/drama-3-backbone-8bit-experts-Q3_K_S.gguf")))

#: Couches d'experts laissées au processeur : le réglage qui fait tenir le modèle sous la marge d'admission.
COUCHES_PROCESSEUR = 20
#: La référence s'encode par morceaux : d'un bloc, elle ajoute un pic d'une seconde à 14,9 Gio, au-dessus de la marge
#: d'admission, quel que soit le réglage précédent (référence de 27 s, 2026-12-17).
MORCEAU_REFERENCE = 512 * 430
#: Pic mesuré : 12,92 Gio (14,97 à 12 couches, pour la même vitesse), arrondi au-dessus.
BESOIN_OCTETS = int(13.2 * 2**30)
#: Un banc rend la carte en quelques secondes, un rendu du Studio peut la tenir plus longtemps.
ATTENTE_MAX_S = 1800.0

#: La fenêtre porte la référence, sa transcription et la voix produite.
FENETRE = 3072
#: Au-delà, le modèle répète des phrases entières (tirade de 45 s, 2026-12-17) : une réplique se coupe.
SYLLABES_MAXI = 120
CHARGEMENT_S, PAR_PRISE_S = 240.0, 60.0


class Drama3Refuse(RuntimeError):
    """Rien n'a été lancé : moteur ou voix absents, carte prise, réplique trop longue."""


def dossier_voix() -> Path:
    return Path(os.environ.get("HERMES_STUDIO_VOIX_DRAMA", emplacements.sous("Bibliotheque", "voix", "drama")))


def voix_connues() -> list[dict[str, str]]:
    """Les voix utilisables, lues sur le disque : un dossier incomplet n'est pas proposé."""
    racine = dossier_voix()
    trouvees = []
    for d in sorted(racine.iterdir()) if racine.is_dir() else []:
        identifiant = PREFIXE + d.name
        if not NOM_VOIX.match(identifiant) or not all((d / f).is_file() for f in ("reference.wav", "reference.txt")):
            continue
        try:
            fiche = json.loads((d / "voix.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        trouvees.append({"id": identifiant, "nom": str(fiche.get("nom") or d.name), "langue": str(fiche.get("langue") or "fr")})
    return trouvees


def fiche(voix: str) -> dict[str, str]:
    for v in voix_connues():
        if v["id"] == voix:
            return v
    connues = ", ".join(v["id"] for v in voix_connues()) or "aucune"
    raise Drama3Refuse(f"voix inconnue du Studio : {voix!r} (connues : {connues})")


def sans_consignes(texte: str) -> str:
    """Ce qui doit s'entendre : la réplique sans ses consignes de jeu entre crochets."""
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", " ", texte)).strip()


def _reserver(attente_max_s: float = 0.0) -> AbstractContextManager:
    from backend.studio.arbitrage import carte_reservee
    from backend.studio.comfyui import ComfyUI

    # ComfyUI garde ses poids après un rendu ; il n'est relancé que si la place manque, et jamais pendant un rendu.
    return carte_reservee(BESOIN_OCTETS, attente_max_s=attente_max_s, sonde_residents=lambda: ["comfyui"], decharge=lambda _: ComfyUI().liberer())


def attendre_la_carte() -> AbstractContextManager:
    """Pour un travail que personne ne regarde (le briefing) : attendre son tour. Sa demande en file fait aussi céder un banc."""
    return _reserver(ATTENTE_MAX_S)


def generer(lignes: list[dict[str, Any]], *, voix: str, reserver: Optional[Callable[[], AbstractContextManager]] = None) -> dict[str, Any]:
    """Une prise par ligne (`texte`, `graine`, `sortie`), en un seul chargement du modèle."""
    fiche(voix)
    if not BINAIRE.is_file() or not POIDS.is_file():
        raise Drama3Refuse(f"Drama 3 n'est pas installé ({BINAIRE if not BINAIRE.is_file() else POIDS} introuvable)")
    ref = dossier_voix() / voix.removeprefix(PREFIXE)
    transcription = (ref / "reference.txt").read_text(encoding="utf-8").strip()
    with (reserver or _reserver)() as occupation:
        if not occupation.obtenu or occupation.liberation_douteuse:
            raise Drama3Refuse("la carte est prise, relance la voix off quand elle sera libre : " + occupation.detail)
        with tempfile.TemporaryDirectory(prefix="drama3-") as tmp:
            demandes = [{"id": f"p{i:04d}", "text": l["texte"], "voice_ref": str(ref / "reference.wav"),
                         "reference_text": transcription, "seed": int(l["graine"]), "max_tokens": int(l["jetons"])}
                        for i, l in enumerate(lignes)]
            (Path(tmp) / "demandes.json").write_text(json.dumps({"requests": demandes}, ensure_ascii=False), encoding="utf-8")
            r = executer_groupe(
                [str(BINAIRE), "--family", "fish_drama3", "--task", "clon", "--backend", "vulkan", "--threads", "10",
                 "--model", str(POIDS), "--moe-cpu-expert-layers", str(COUCHES_PROCESSEUR),
                 "--session-option", f"fish_drama3.context_length={FENETRE}",
                 "--session-option", "fish_drama3.codec_encoder_f32_accumulation=true",
                 "--session-option", f"fish_drama3.codec_encoder_chunk_samples={MORCEAU_REFERENCE}",
                 "--request-sequence", str(Path(tmp) / "demandes.json"), "--out-dir", tmp],
                timeout=CHARGEMENT_S + PAR_PRISE_S * len(lignes), capture_output=True, text=True, cwd=tmp,
                env=environnement_minimal())
            # Le disque fait foi : un code de sortie nul avec une prise absente reste un échec de cette prise.
            prises = []
            for d, l in zip(demandes, lignes):
                produit = Path(tmp) / f"{d['id']}.wav"
                if produit.is_file() and produit.stat().st_size > 44:
                    Path(l["sortie"]).write_bytes(produit.read_bytes())
                    prises.append({"sortie": l["sortie"]})
            if not prises:
                raise Drama3Refuse(f"Drama 3 n'a rien produit (code {r.returncode}) : {(r.stderr or r.stdout or '').strip()[-400:]}")
    return {"prises": prises}
