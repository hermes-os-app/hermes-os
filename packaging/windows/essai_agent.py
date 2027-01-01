"""L'agent travaille-t-il vraiment ? Une session ouverte par le chemin de l'application, un faux modèle local, un fichier écrit.

    .venv\\Scripts\\python packaging\\windows\\essai_agent.py

Constater que l'agent est installé ne suffisait pas : le 2026-12-24, l'essai Windows était vert alors qu'aucune session n'aurait pu
s'ouvrir, faute de PyYAML dans une installation neuve. Aucun modèle n'est chargé : la réponse est fixe, seul le chemin est jugé.

Répondre ne suffit pas non plus : une version de l'agent dont les outils ne partent plus sait encore dire bonjour. Le faux modèle demande
donc d'écrire un fichier, et c'est le disque qui est lu, pas la réponse (2026-12-30).
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
REPONSE = "Bonjour depuis le faux modele"
#: Un nom à cet essai seul : il s'écrit dans le vrai dossier du chat sans projet, le seul que la garde ouvre sans projet validé.
OUTIL, FICHIER, CONTENU = "write_file", f"essai-hermes-{uuid.uuid4().hex[:8]}.txt", "ecrit par un vrai outil\n"


class FauxModele(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    #: Ce que l'outil a répondu : la raison d'un fichier absent (Docker arrêté, chemin refusé) n'est écrite que là.
    retour = ""

    def log_message(self, *_: object) -> None:
        pass

    def _rendre(self, corps: bytes, genre: str = "application/json") -> None:
        self.send_response(200)
        self.send_header("Content-Type", genre)
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self) -> None:  # noqa: N802
        self._rendre(json.dumps({"object": "list", "data": [{"id": "essai", "object": "model", "context_length": 131072}]}).encode())

    def do_POST(self) -> None:  # noqa: N802
        demande = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        base = {"id": "essai", "created": int(time.time()), "model": demande.get("model") or "essai"}
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        if not demande.get("stream"):
            self._rendre(json.dumps({**base, "object": "chat.completion", "usage": usage, "choices": [
                {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": REPONSE}}]}).encode())
            return
        offerts = {(o.get("function") or {}).get("name") for o in demande.get("tools") or []}
        # Une fois l'outil revenu, le tour se termine : sans cela, l'agent écrirait le même fichier sans fin.
        retours = [m.get("content") for m in demande.get("messages") or [] if m.get("role") == "tool"]
        demander = OUTIL in offerts and not retours
        if retours:
            FauxModele.retour = str(retours[-1])
        # Un chemin relatif : le même mot vaut dans le terminal isolé (`/workspace`) et sur une machine sans Docker.
        appel = {"index": 0, "id": "appel_1", "type": "function", "function": {
            "name": OUTIL, "arguments": json.dumps({"path": FICHIER, "content": CONTENU})}}
        delta = {"role": "assistant", "content": None, "tool_calls": [appel]} if demander else {"role": "assistant", "content": REPONSE}
        morceaux = [{"choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if demander else "stop"}], "usage": usage}]
        lignes = [f"data: {json.dumps({**base, 'object': 'chat.completion.chunk', **m})}\n\n" for m in morceaux]
        self._rendre(("".join(lignes) + "data: [DONE]\n\n").encode(), "text/event-stream")


async def essayer(adresse: str, racine: str | None = None) -> tuple[str, bool]:
    """`(réponse, le fichier demandé est sur le disque)`."""
    from backend.conversation.harnais import espace_sans_projet
    from backend.ral.adapters.hermes_agent_acp import HermesAgentACP

    agent = HermesAgentACP(racine)
    agent.point_d_acces = adresse
    dossier = espace_sans_projet()
    fichier = Path(dossier) / FICHIER
    try:
        await agent.ouvrir(dossier)
        tour = await agent.tour(f"Écris le fichier {FICHIER}, puis dis bonjour.", delai=180)
        ecrit = fichier.is_file() and fichier.read_text(encoding="utf-8").strip() == CONTENU.strip()
        return tour.texte or f"tour vide : {tour.erreur}", ecrit
    except Exception:
        # La trace d'ici ne dit que « flux fermé » : la raison est dans ce que l'agent a écrit avant de s'arrêter.
        if agent._session is not None:  # noqa: SLF001
            print("dernières lignes de l'agent :\n" + agent._session.derniers_signes(40).replace(" | ", "\n"), flush=True)  # noqa: SLF001
        raise
    finally:
        await agent.fermer()
        fichier.unlink(missing_ok=True)


def docker_repond() -> bool:
    """Ses outils de fichiers travaillent dans un conteneur : sans Docker, l'agent ne les propose pas, et c'est voulu."""
    docker = shutil.which("docker")
    try:
        return bool(docker) and subprocess.run([docker, "info"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def main() -> int:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxModele)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    try:
        texte, ecrit = asyncio.run(essayer(f"http://127.0.0.1:{serveur.server_port}/v1", sys.argv[1] if len(sys.argv) > 1 else None))
    finally:
        serveur.shutdown()
    print(f"réponse de l'agent : {texte[:400]}")
    if not ecrit and not FauxModele.retour and not docker_repond():
        # L'installation silencieuse ne pose pas Docker : l'essai était rouge pour un outil que personne n'avait promis (2026-12-31).
        print("fichier demandé : pas essayé, Docker ne répond pas sur cette machine")
        return 0 if REPONSE in texte else 1
    print("fichier demandé : " + ("écrit sur le disque" if ecrit else f"absent, l'outil a répondu : {FauxModele.retour[:250] or 'rien, il n’a pas été appelé'}"))
    return 0 if REPONSE in texte and ecrit else 1


if __name__ == "__main__":
    raise SystemExit(main())
