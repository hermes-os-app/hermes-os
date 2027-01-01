"""GLiNER2.5-Decide — le classifieur « Système 1 » du routage (2026-10-02).

Remplace Laya par défaut (`integrations/laya/client.MOTEURS`), sur mesure :
`experiments/gliner-decide/` — mêmes jeux étiquetés, mêmes messages,
« exigeant » 11/12 et 6/6 sans faux positif contre 9/12 et 4/6 pour Laya.

Tourne sous **son** interpréteur (`~/.local/share/hermes-os/gliner-venv`,
torch CPU + gliner2), jamais sous le `.venv` de Hermes OS — la règle
d'isolation de CLAUDE.md (HOS-103), comme Laya. D'où la bibliothèque
standard seule ici, en plus de `gliner2`.

    hermes-os-decide  (packaging/omarchy)  →  python serveur.py

  GET  /health   → {"status": "ready", "model": ..., "load_s": ..., "moteur": "decide"}
  POST /classify {"text": "..."} → {"probabilities": {clé: score}, "ms": ..., "moteur": "decide"}

**Le même contrat que Laya, clé pour clé** (`code_help`, `puzzle`, `web`,
`compose`, `exigeant`), pour que le client et le banc de la boucle
d'apprentissage (§9.3 Lot D, item 21) n'aient qu'un chemin. Les échelles,
elles, diffèrent : le client applique les seuils **du moteur** (0,7/0,7).

Un seul passage pour les deux questions (routage et exigence) : mesuré,
466 ms contre 684 en deux appels, à 12 threads. La quantification int8
dynamique a été essayée et rejetée — 381 ms, mais 32 décisions sur 121
changées.

Hors ligne par construction : le modèle est la copie locale de
`DECIDE_MODEL_DIR`, jamais un téléchargement au démarrage.
"""
from __future__ import annotations

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

MODEL_DIR = os.environ.get("DECIDE_MODEL_DIR",
                           os.path.expanduser("~/AI/Models/GLiNER2.5-Decide"))
#: 12 mesuré meilleur que 8 (584 ms) et que 18 (2,7 s : contention avec
#: les autres services CPU) sur cette machine.
THREADS = int(os.environ.get("DECIDE_THREADS", "12"))

#: Les intentions des questions de Laya, en libellés décrits. « other »
#: absorbe la conversation : sans lui, un « bonjour » doit bien choisir
#: un des quatre types.
#:
#: **Les noms comptent, pas seulement les descriptions** : GLiNER lit le
#: nom du libellé. Servis sous les clés de Laya (`code_help`, `web`…), les
#: scores n'étaient plus ceux du banc — la segfault passait de 0,77 à 0,66,
#: sous le seuil. Les noms sont donc ceux de `experiments/gliner-decide`,
#: et `VERS_LAYA` rend les clés du contrat en sortie.
ROUTAGE = {
    "code": "asks for help with programming, source code, a program crash or a software error",
    "reasoning": "a math, logic or word problem that must be solved by reasoning",
    "research": "needs searching the internet for recent or external information",
    "writing": "asks to compose a new piece of prose such as a letter, poem, post or article",
    "other": "small talk, a greeting, thanks, a question about the assistant, or anything else",
}
VERS_LAYA = {"code": "code_help", "reasoning": "puzzle", "research": "web", "writing": "compose"}
PROFONDEUR = {
    "long": "a good answer must be long, nuanced and thorough: a detailed explanation, analysis, comparison or advice",
    "short": "a short, quick or simple answer is enough",
}

_state: dict = {"modele": None, "load_s": None, "error": None}
_lock = Lock()  # torch CPU : une prédiction à la fois


def probabilites(modele, texte: str) -> dict[str, float]:
    """Les scores bruts, aux clés de Laya. Pur vis-à-vis du serveur : la
    mesure et les tests l'appellent tels quels."""
    tache = {"multi_label": True, "cls_threshold": 0.0}
    r = modele.classify_text(texte[:4000], {"t": {"labels": ROUTAGE, **tache},
                                            "d": {"labels": PROFONDEUR, **tache}},
                             include_confidence=True)
    routage = {x["label"]: float(x["confidence"]) for x in r["t"]}
    profondeur = {x["label"]: float(x["confidence"]) for x in r["d"]}
    sortie = {laya: round(routage.get(nom, 0.0), 4) for nom, laya in VERS_LAYA.items()}
    sortie["exigeant"] = round(profondeur.get("long", 0.0), 4)
    return sortie


def _load() -> None:
    try:
        import torch
        from gliner2 import AutoExtractor

        torch.set_num_threads(THREADS)
        debut = time.perf_counter()
        modele = AutoExtractor.from_pretrained(MODEL_DIR)
        probabilites(modele, "échauffement")
        _state["modele"] = modele
        _state["load_s"] = round(time.perf_counter() - debut, 2)
    except Exception as exc:  # rapporté par /health, jamais une boucle de plantage
        _state["error"] = f"{type(exc).__name__}: {exc}"


class _Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path != "/health":
            return self._send(404, {"error": "not found"})
        if _state["modele"] is None:
            return self._send(503, {"status": "error", "error": _state["error"],
                                    "model": MODEL_DIR, "moteur": "decide"})
        self._send(200, {"status": "ready", "model": MODEL_DIR, "load_s": _state["load_s"],
                         "moteur": "decide",
                         "questions": sorted([*VERS_LAYA.values(), "exigeant"])})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/classify":
            return self._send(404, {"error": "not found"})
        if _state["modele"] is None:
            return self._send(503, {"error": _state["error"] or "model not loaded"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            text = str(json.loads(self.rfile.read(length) or b"{}").get("text") or "")
        except (ValueError, TypeError):
            return self._send(400, {"error": "body must be JSON {\"text\": ...}"})
        if not text.strip():
            return self._send(400, {"error": "empty text"})
        debut = time.perf_counter()
        with _lock:
            probas = probabilites(_state["modele"], text)
        self._send(200, {"probabilities": probas, "moteur": "decide",
                         "ms": round((time.perf_counter() - debut) * 1000, 1)})

    def log_message(self, *_args) -> None:  # le journal ne reçoit que les erreurs
        return


def main() -> int:
    host = os.environ.get("HERMES_DECIDE_HOST", "127.0.0.1")
    port = int(os.environ.get("HERMES_DECIDE_PORT", "8099"))
    _load()
    if _state["error"]:
        print(f"Decide: chargement impossible — {_state['error']}", file=sys.stderr)
    ThreadingHTTPServer((host, port), _Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
