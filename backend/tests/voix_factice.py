"""Une voix Pocket TTS qui répond sans modèle : assez de fichiers pour être dite installée, et un faux programme."""
from __future__ import annotations

import sys
from pathlib import Path

from backend.voice import pocket_tts as pt

_PROGRAMME = """
import json, sys, wave
print(json.dumps({"ok": True, "pret": True, "clonage": False}), flush=True)
for ligne in sys.stdin:
    req = json.loads(ligne)
    with wave.open(req["sortie"], "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(b"\\0\\0" * 24000)
    print(json.dumps({"ok": True, "sortie": req["sortie"], "voix": req["voix"]}), flush=True)
"""


def poser(tmp_path: Path, monkeypatch, langue: str = "fr") -> pt._Worker:
    """Installe la voix toute faite dans la bibliothèque, comme l'installateur."""
    monkeypatch.setenv("HERMES_MODELS_DIR", str(tmp_path / "modeles"))
    dossier = tmp_path / "modeles" / "PocketTTS" / "synthese" / "languages" / pt.DOSSIER_DE_LANGUE[langue]
    (dossier / "embeddings").mkdir(parents=True)
    (dossier / "model.safetensors").write_bytes(b"poids")
    (dossier / "embeddings" / f"{pt.VOIX_TOUTE_FAITE[langue]}.safetensors").write_bytes(b"empreinte")
    script = tmp_path / "faux_pocket.py"
    script.write_text(_PROGRAMME)
    worker = pt._Worker(interpreteur=Path(sys.executable), script=script, langue=langue)
    monkeypatch.setattr(pt, "python_worker", lambda: Path(sys.executable))
    monkeypatch.setattr(pt, "_worker_anglais" if langue == "en" else "_worker", worker)
    return worker
