"""Le seul fichier qui tourne dans l'environnement Qwen3-TTS.

Même frontière que `studio/_chatterbox_worker.py` : un environnement Python
séparé (torch ROCm), jamais confondu avec `.venv`. Un processus **par
création** : il charge le modèle, synthétise, écrit un WAV, meurt. Rien ne
reste résident — Qwen3-TTS crée des voix, il ne parle pas au quotidien.

Requête JSON sur stdin, une réponse JSON (dernière ligne de stdout) :
  {"operation": "conception", "poids": <dossier>, "texte", "description",
   "langue", "sortie": <chemin .wav>}
  {"operation": "clonage", "poids", "texte", "reference": <wav>,
   "transcription", "langue", "sortie"}
  → {"ok": true, "sortie", "duree_s", "echantillonnage", "temps_s"}
    ou {"ok": false, "erreur": "…"}

**Non vérifié** : les noms de l'API `qwen_tts` ci-dessous suivent la fiche
publique du modèle et n'ont jamais tourné sur cette machine (aucun torch
ROCm installé au 2026-10-15). Toute divergence sortira ici en `ok: false`
avec son message, jamais en faux succès — et c'est la mesure sur carte qui
dira si ce worker fonctionne, pas ce fichier.
"""
from __future__ import annotations

import json
import sys
import time


def _repondre(**champs) -> None:
    print(json.dumps(champs, ensure_ascii=False), flush=True)


def main() -> None:
    try:
        req = json.loads(sys.stdin.read())
        debut = time.monotonic()
        import soundfile as sf
        import torch
        from qwen_tts import Qwen3TTSModel

        appareil = req.get("appareil") or ("cuda" if torch.cuda.is_available() else "cpu")
        if appareil == "cpu":
            # Mesuré pour la narration de la chaîne (2026-11-21) : float32 sur 12 fils, ≈ 20 s la phrase, plus vite que
            # la carte en bf16 sous ROCm.
            torch.set_num_threads(int(req.get("fils") or 12))
            modele = Qwen3TTSModel.from_pretrained(req["poids"], device_map="cpu", dtype=torch.float32)
        else:
            modele = Qwen3TTSModel.from_pretrained(req["poids"], device_map=appareil)
        if req["operation"] == "conception":
            audios, fs = modele.generate_voice_design(
                text=req["texte"], language=req.get("langue", "French"),
                instruct=req["description"])
        elif req["operation"] == "clonage":
            audios, fs = modele.generate_voice_clone(
                text=req["texte"], language=req.get("langue", "French"),
                ref_audio=req["reference"], ref_text=req.get("transcription", ""))
        else:
            _repondre(ok=False, erreur=f"opération inconnue : {req['operation']}")
            return
        sf.write(req["sortie"], audios[0], fs)
        _repondre(ok=True, sortie=req["sortie"], duree_s=round(len(audios[0]) / fs, 2),
                  echantillonnage=fs, temps_s=round(time.monotonic() - debut, 2), appareil=appareil)
    except BaseException as e:  # noqa: BLE001 — tout échec doit sortir en JSON
        _repondre(ok=False, erreur=f"{type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
