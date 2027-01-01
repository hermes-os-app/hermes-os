"""Sert les versions publiées, et rien d'autre, derrière le lien secret de l'auteur. Ne part jamais dans le paquet.

    python backend/maj/serveur_versions.py <dossier des versions> <fichier du secret>

Seul, sans rien importer de Hermes OS : ce programme est joignable depuis Internet (Tailscale Funnel). Deux noms possibles, la fiche et
`<version>.zip` ; tout le reste, le mauvais secret compris, reçoit la même réponse vide. Aucune écriture.

systemd tient le port et ne le lance qu'à la première demande ; sans demande pendant `REPOS_S`, il s'arrête.
"""
from __future__ import annotations

import hmac
import os
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPOS_S = 300
NOMS = re.compile(r"derniere\.json|\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,4}\.zip")


class Demande(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "HTTP", ""
    timeout = 60
    server: "Serveur"

    def do_GET(self) -> None:
        self._servir(corps=True)

    def do_HEAD(self) -> None:
        self._servir(corps=False)

    def _servir(self, *, corps: bool) -> None:
        with self.server.en_service():
            morceaux = self.path.split("?", 1)[0].strip("/").split("/")
            secret, nom = morceaux[-2:] if len(morceaux) >= 2 else ("", "")
            fichier = self.server.dossier / nom
            if not (hmac.compare_digest(secret.encode(), self.server.secret.encode()) and NOMS.fullmatch(nom) and fichier.is_file()):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            with fichier.open("rb") as f:
                taille = os.fstat(f.fileno()).st_size
                m = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
                debut = int(m[1]) if m and int(m[1]) < taille else 0
                self.send_response(206 if debut else 200)
                self.send_header("Content-Type", "application/json" if nom.endswith(".json") else "application/zip")
                self.send_header("Content-Length", str(taille - debut))
                self.send_header("Cache-Control", "no-store")
                if debut:
                    self.send_header("Content-Range", f"bytes {debut}-{taille - 1}/{taille}")
                self.end_headers()
                if corps:
                    f.seek(debut)
                    while bloc := f.read(1 << 18):
                        self.wfile.write(bloc)

    def log_message(self, format: str, *args: object) -> None:
        """L'adresse demandée porte le secret : elle ne s'écrit dans aucun journal."""


class Serveur(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, dossier: Path, secret: str, *, prise: "socket.socket | None" = None, port: int = 0) -> None:
        super().__init__(("127.0.0.1", port), Demande, bind_and_activate=prise is None)
        if prise is not None:
            self.socket.close()
            self.socket = prise
            self.server_address = prise.getsockname()
        if len(secret) < 32:
            raise SystemExit("secret absent ou trop court")
        self.dossier, self.secret = dossier, secret
        self._verrou, self._actives, self._vue = threading.Lock(), 0, time.monotonic()

    def en_service(self) -> "Serveur":
        return self

    def __enter__(self) -> "Serveur":
        with self._verrou:
            self._actives += 1
        return self

    def __exit__(self, *_: object) -> None:
        with self._verrou:
            self._actives -= 1
            self._vue = time.monotonic()

    def handle_error(self, request: object, client_address: object) -> None:
        """Un téléchargement coupé est ordinaire : le client le reprend."""

    def au_repos(self) -> bool:
        with self._verrou:
            return self._actives == 0 and time.monotonic() - self._vue > REPOS_S

    def veiller(self) -> None:
        while not self.au_repos():
            time.sleep(10)
        self.shutdown()


def main(argv: list[str]) -> int:
    prise = socket.socket(fileno=3) if os.environ.get("LISTEN_FDS") == "1" else None
    serveur = Serveur(Path(argv[0]), Path(argv[1]).read_text(encoding="ascii").strip(), prise=prise)
    if prise is None:
        print(f"port {serveur.server_address[1]}", flush=True)
    threading.Thread(target=serveur.veiller, daemon=True).start()
    serveur.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
