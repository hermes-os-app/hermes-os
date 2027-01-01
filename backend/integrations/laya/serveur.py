"""Laya System 1 — a tiny local HTTP service (2026-09-26, mega-prompt §2).

Runs under Laya's **own** interpreter (`~/.local/share/hermes-os/laya-venv`,
torch CPU + laya), never under Hermes OS's `.venv`: the same isolation rule
CLAUDE.md gives for Hermes Agent after HOS-103 (one environment's
dependencies silently re-syncing another's). Hence stdlib only here besides
`laya` — this file is started by that interpreter, not imported by the
backend.

    hermes-os-laya  (packaging/omarchy)  →  python serveur.py

  GET  /health  → {"status": "ready", "model": ..., "load_s": ...}
  POST /classify {"text": "..."} → {"probabilities": {question: p_yes}, "ms": ...}

Only yes/no questions are asked. Measured on 77 labelled FR/EN requests
(backend/tests/test_task_type_resolver.py): a single 11-way choice was
wrong with high confidence ("Quels plugins Omarchy…" → research at 0.96),
while typed yes/no questions at a 0.9 threshold added a correct decision
with no false positive — Laya is a safety net behind the explicit rules,
not the classifier.

Offline by construction (HF_HUB_OFFLINE): the checkpoint is the local
copy in LAYA_MODEL_DIR, never a download at start-up.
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

#: Each question maps to one routing task type on the Hermes OS side
#: (backend/integrations/laya/client.py). English instructions: Laya's
#: questions are the model's input, the message itself stays in any language.
QUESTIONS = {
    "code_help": {"type": "noul", "instructions":
                  "Is `body` asking for help with programming, source code, a program crash or a software error?"},
    "puzzle": {"type": "noul", "instructions":
               "Is `body` a math, logic or word problem that must be solved by reasoning?"},
    "web": {"type": "noul", "instructions":
            "Does answering `body` require searching the internet for recent or external information?"},
    "compose": {"type": "noul", "instructions":
                "Does `body` ask to compose a new piece of prose such as a letter, poem, post or article?"},
    # 2026-09-28 : le niveau de qualité, pas un type de tâche. Trois
    # formulations mesurées sur 30 demandes étiquetées (+14 de contrôle) ;
    # celle-ci sépare le mieux (« oui » médian 0,89, « non » médian 0,07).
    # Ajoutée aux quatre autres, elle ne change aucune de leurs réponses
    # (écart max 0,0000 sur 111 messages) et coûte 44 ms.
    "exigeant": {"type": "noul", "instructions":
                 "Would a good answer to `body` need to be long, nuanced and thorough, "
                 "such as a detailed explanation, analysis, comparison or advice?"},
}

MODEL_DIR = os.environ.get("LAYA_MODEL_DIR", os.path.expanduser("~/AI/Models/Laya"))
_state: dict = {"agent": None, "load_s": None, "error": None}
_lock = Lock()  # torch CPU inference: one prediction at a time


def _load() -> None:
    try:
        import laya

        started = time.perf_counter()
        _state["agent"] = laya.load(MODEL_DIR, device="cpu")
        _state["load_s"] = round(time.perf_counter() - started, 2)
    except Exception as exc:  # reported by /health, never a crash loop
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
        if _state["agent"] is None:
            return self._send(503, {"status": "error", "error": _state["error"], "model": MODEL_DIR})
        self._send(200, {"status": "ready", "model": MODEL_DIR, "load_s": _state["load_s"],
                         "questions": sorted(QUESTIONS)})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/classify":
            return self._send(404, {"error": "not found"})
        if _state["agent"] is None:
            return self._send(503, {"error": _state["error"] or "model not loaded"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            text = str(json.loads(self.rfile.read(length) or b"{}").get("text") or "")
        except (ValueError, TypeError):
            return self._send(400, {"error": "body must be JSON {\"text\": ...}"})
        if not text.strip():
            return self._send(400, {"error": "empty text"})
        started = time.perf_counter()
        with _lock:
            answers = _state["agent"].predict({"body": text[:4000]}, QUESTIONS)["answers"]
        self._send(200, {
            "probabilities": {k: float(v["noul"]) for k, v in answers.items()},
            "ms": round((time.perf_counter() - started) * 1000, 1),
        })

    def log_message(self, *_args) -> None:  # the journal gets errors only
        return


def main() -> int:
    host = os.environ.get("HERMES_LAYA_HOST", "127.0.0.1")
    port = int(os.environ.get("HERMES_LAYA_PORT", "8097"))
    _load()
    if _state["error"]:
        print(f"Laya: chargement impossible — {_state['error']}", file=sys.stderr)
    ThreadingHTTPServer((host, port), _Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
