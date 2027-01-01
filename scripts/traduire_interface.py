"""Traduit en anglais les textes de l'interface qui ne le sont pas encore, par un modèle local (0 €, rien ne sort).

    .venv/bin/python scripts/traduire_interface.py --url http://127.0.0.1:8097 [--lots N]

Le serveur est un serveur à part, lancé pour l'occasion sur un port libre (un lanceur de `packaging/omarchy` prend `PORT FENETRE`).
Jamais celui du service : le bail vit dans son processus, un second gestionnaire arrêterait le modèle qu'il tient. Chaque lot accepté est écrit aussitôt,
donc une coupure ne coûte que le lot en cours. Un texte dont les trous `{}` ne sont pas tous rendus est refusé : traduit de
travers, il afficherait un chiffre à la place d'un autre.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
SORTIE = RACINE / "frontend/src/langues/en.json"
PAR_LOT = 60

ROLE = """You translate the French user interface of Hermes OS, a private AI assistant that runs on the user's own computer, into
natural, concise US English. Friendly, plain words, sentence case. Address the user as "you".
Many strings are fragments joined with others at display time: keep them as fragments, with the same leading and trailing punctuation.
Keep every {} placeholder, exactly as many times as in the source, in an order that keeps the meaning.
Never translate: Hermes, Hermes OS, Aegis, Jarvis, Omarchy, Tailscale, Telegram, Obsidian, ComfyUI, Krea, Blender, model names, file names, code.
Fixed terms: Foyer=Home, Dialogue=Chat, Atelier=Workshop, Arsenal=Arsenal, Mémoire=Memory, Studio=Studio, Garde=Guard,
Quotidien=Daily life, carte graphique/carte=graphics card, travail=job, tâche=task, accord=approval, rendu=render, film=film,
plan (a camera take of a film)=shot, plan (steps of a task)=plan, échec=failure, bruitage=sound effect, poser=place or set, note=grade or note,
image clé=key image, banc d'essai=benchmark, routine=routine, souvenir=memory, bail=lease, nuée=swarm, réglages=settings.
You receive a JSON object {"1": "text", ...}. Answer with one JSON object with the same keys and the translations, nothing else."""


def _json(texte: str) -> dict:
    try:
        d = json.loads(texte[texte.index("{"):texte.rindex("}") + 1])
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def accepter(source: str, rendu: object) -> bool:
    if not isinstance(rendu, str) or not rendu.strip():
        return False
    return rendu.count("{}") == source.count("{}") and len(rendu) <= 3 * len(source) + 40 and not re.search(r"```|^\s*\{\"", rendu)


def traduire(manquants: list[str], demander, *, garder, lots: int = 0) -> tuple[int, list[str]]:
    faits, refuses = 0, []
    for rang, i in enumerate(range(0, len(manquants), PAR_LOT)):
        if lots and rang >= lots:
            break
        lot = manquants[i:i + PAR_LOT]
        d = _json(demander(json.dumps({str(n): t for n, t in enumerate(lot, 1)}, ensure_ascii=False)))
        bons = {t: d[str(n)] for n, t in enumerate(lot, 1) if accepter(t, d.get(str(n)))}
        refuses += [t for t in lot if t not in bons]
        faits += len(bons)
        garder(bons)
        print(f"{min(i + PAR_LOT, len(manquants))}/{len(manquants)} · {len(refuses)} refusés", flush=True)
    return faits, refuses


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--url", required=True)
    a.add_argument("--lots", type=int, default=0)
    o = a.parse_args()
    import httpx

    brut = subprocess.run(["node", "scripts/extraire-textes.cjs", "--manquants"], cwd=RACINE / "frontend", capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")
    manquants = json.loads(brut.stdout)
    print(f"{len(manquants)} textes, par {o.url}", flush=True)

    def demander(question: str) -> str:
        r = httpx.post(o.url.rstrip("/") + "/v1/chat/completions", timeout=600, json={
            "model": "local", "temperature": 0.2, "max_tokens": 12_000, "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": ROLE}, {"role": "user", "content": question}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"] or ""

    def garder(bons: dict[str, str]) -> None:
        d = {**json.loads(SORTIE.read_text(encoding="utf-8")), **bons}
        SORTIE.write_text(json.dumps(dict(sorted(d.items())), ensure_ascii=False, indent=0) + "\n", encoding="utf-8")

    _, refuses = traduire(manquants, demander, garder=garder, lots=o.lots)
    print(f"{len(refuses)} à reprendre : relance le même appel." if refuses else "Tout est traduit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
