"""Le seul fichier qui tourne dans l'environnement Pocket TTS (Kyutai).

Même frontière que `_qwen3tts_worker.py` : un environnement Python séparé
(`venvs/pocket-tts`, torch CPU), jamais confondu avec `.venv`. À la différence
de Qwen3-TTS, ce processus est **résident** : Pocket TTS est le moteur du chat
vocal, qui parle phrase par phrase, et recharger le modèle à chaque phrase
ajouterait ce chargement à la latence de chacune. 0 de VRAM, CPU seulement.

Protocole : une ligne JSON par requête sur stdin, une ligne JSON par réponse
sur stdout (jamais autre chose sur stdout : les journaux des bibliothèques
vont sur stderr).

  {"operation": "exporter", "reference": <wav>, "sortie": <.safetensors>}
      → l'empreinte de voix d'un échantillon (le rendu d'un profil)
  {"operation": "synthetiser", "voix": <.safetensors>, "texte", "sortie": <wav>}
      → {"ok": true, "sortie", "duree_s", "echantillonnage", "temps_s"}
  {"operation": "quitter"}
  → ou {"ok": false, "erreur": "…"}

Environnement : `HERMES_POCKET_POIDS` = dossier `poids/` installé. Les poids
sont lus **là**, pas dans le cache Hugging Face : le moteur ne doit pas
retélécharger ce que l'installateur a déjà contrôlé (voir `installation.py`).

**Non vérifié sans les poids de clonage** : `exporter` exige le modèle avec
clonage (dépôt `kyutai/pocket-tts`, accès sur conditions). Sans lui, la
bibliothèque retombe sur le modèle sans clonage : `synthetiser` marche avec une
empreinte déjà exportée, `exporter` répond `ok: false` — jamais un faux succès.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

# `french_24l` : même langue, 24 couches au lieu de 6 (672 Mo contre 219). Le choix se fait par l'environnement pour
# comparer les deux variantes sur les mêmes voix ; sans variable, la variante installée par défaut.
LANGUE = os.environ.get("HERMES_POCKET_LANGUE", "french")


def _repondre(**champs) -> None:
    sys.stdout.write(json.dumps(champs, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _fichier(poids: Path, jeu: str, nom: str) -> Path | None:
    p = poids / jeu / "languages" / LANGUE / nom
    return p if p.is_file() else None


def _config(poids: Path, dossier: Path) -> Path:
    """La configuration française de la bibliothèque, dont les adresses `hf://` pointent les fichiers installés."""
    import pocket_tts

    texte = (Path(pocket_tts.__file__).parent / "config" / f"{LANGUE}.yaml").read_text(encoding="utf-8")
    clonage = _fichier(poids, "clonage", "model.safetensors")
    synthese = _fichier(poids, "synthese", "model.safetensors")
    jeton = _fichier(poids, "synthese", "tokenizer.json") or _fichier(poids, "clonage", "tokenizer.json")
    if not (clonage or synthese) or not jeton:
        raise FileNotFoundError(f"poids Pocket TTS absents de {poids}")
    # `download_if_necessary` rend un chemin local tel quel, sans vérifier qu'il existe : un chemin absent ne
    # déclencherait donc pas le repli de la bibliothèque sur le modèle sans clonage, mais une FileNotFoundError au
    # chargement. Sans poids de clonage on pointe donc le modèle sans clonage, et `_charger` retire le clonage.
    texte = re.sub(r"(?m)^weights_path:.*$", f"weights_path: {(clonage or synthese).as_posix()}", texte)
    texte = re.sub(r"(?m)^weights_path_without_voice_cloning:.*$",
                   f"weights_path_without_voice_cloning: {(synthese or clonage).as_posix()}", texte)
    texte = re.sub(r"(?m)^(\s*tokenizer_path:).*$", rf"\1 {jeton.as_posix()}", texte)
    sortie = dossier / f"{LANGUE}.yaml"
    sortie.write_text(texte, encoding="utf-8")
    return sortie


def _charger():
    from pocket_tts import TTSModel

    poids = Path(os.environ["HERMES_POCKET_POIDS"])
    with tempfile.TemporaryDirectory(prefix="pocket-tts-") as d:
        # Réglages d'échantillonnage fixés au chargement (voir `reglages_moteurs`) ; absents = défauts de la bibliothèque.
        options = {}
        if os.environ.get("HERMES_POCKET_TEMP"):
            options["temp"] = float(os.environ["HERMES_POCKET_TEMP"])
        if os.environ.get("HERMES_POCKET_EOS"):
            options["eos_threshold"] = float(os.environ["HERMES_POCKET_EOS"])
        if os.environ.get("HERMES_POCKET_PAS"):
            options["sampler_decode_steps"] = int(os.environ["HERMES_POCKET_PAS"])
        modele = TTSModel.load_model(config=_config(poids, Path(d)), **options)
    if _fichier(poids, "clonage", "model.safetensors") is None:
        # Le modèle sans clonage n'a pas l'encodeur : `exporter` doit le dire, pas planter dedans.
        modele.has_voice_cloning = False
    return modele


def _traiter(modele, req: dict) -> dict:
    import scipy.io.wavfile
    from pocket_tts import export_model_state

    debut = time.monotonic()
    operation = req.get("operation")
    if operation == "exporter":
        if not modele.has_voice_cloning:
            return {"ok": False, "erreur": "poids de clonage absents (dépôt kyutai/pocket-tts, accès sur conditions)"}
        etat = modele.get_state_for_audio_prompt(Path(req["reference"]), truncate=True)
        export_model_state(etat, req["sortie"])
        return {"ok": True, "sortie": req["sortie"], "temps_s": round(time.monotonic() - debut, 2)}
    if operation == "synthetiser":
        etat = modele.get_state_for_audio_prompt(req["voix"])
        audio = modele.generate_audio(etat, req["texte"])
        import numpy as np

        # PCM 16 bits : les lecteurs du chat n'ont pas à deviner un WAV flottant.
        pcm = (np.clip(audio.detach().cpu().numpy(), -1.0, 1.0) * 32767).astype(np.int16)
        scipy.io.wavfile.write(req["sortie"], modele.sample_rate, pcm)
        duree = audio.shape[-1] / modele.sample_rate
        return {"ok": True, "sortie": req["sortie"], "duree_s": round(duree, 2),
                "echantillonnage": modele.sample_rate, "temps_s": round(time.monotonic() - debut, 2)}
    return {"ok": False, "erreur": f"opération inconnue : {operation}"}


def main() -> None:
    try:
        modele = _charger()
    except BaseException as e:  # noqa: BLE001 — tout échec de chargement doit sortir en JSON
        _repondre(ok=False, erreur=f"chargement : {type(e).__name__}: {e}", fatal=True)
        return
    _repondre(ok=True, pret=True, clonage=bool(modele.has_voice_cloning))
    for ligne in sys.stdin:
        if not ligne.strip():
            continue
        try:
            req = json.loads(ligne)
            if req.get("operation") == "quitter":
                return
            _repondre(**_traiter(modele, req))
        except BaseException as e:  # noqa: BLE001
            _repondre(ok=False, erreur=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
