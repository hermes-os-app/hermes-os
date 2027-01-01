"""Proxy de sortie du terminal isolé : CONNECT seulement, liste blanche, journal.

Tourne dans un conteneur relié au réseau interne du terminal ET au bridge ; le
terminal, lui, n'a que le réseau interne (aucune route directe). Pas
d'interception TLS : le chiffrement reste de bout en bout, le proxy ne voit que
le nom de l'hôte demandé.

Trois refus, tous journalisés avec leur raison :
- hôte absent de la liste blanche (relue à chaque connexion : un domaine
  ajouté depuis l'interface vaut tout de suite, sans redémarrage) ;
- port hors de la liste (443 par défaut) ;
- hôte autorisé qui se résout vers une adresse privée, de boucle locale ou
  link-local (rebinding DNS / SSRF vers l'hôte ou le réseau local).

Bibliothèque standard seulement : l'image est celle du terminal.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
import sys
import time

LISTE = os.environ.get("SORTIE_LISTE", "/etc/sortie/liste.json")
JOURNAL = os.environ.get("SORTIE_JOURNAL", "/var/sortie/journal.jsonl")
PORT = int(os.environ.get("SORTIE_PORT", "3128"))
JOURNAL_MAX_OCTETS = 5 * 1024 * 1024

_cache: dict = {"mtime": None, "valeur": {"domaines": [], "ports": [443]}}


def charger_liste(chemin: str = LISTE) -> dict:
    """La liste blanche courante ; illisible = tout refuser (jamais tout permettre)."""
    try:
        mtime = os.stat(chemin).st_mtime
        if _cache["mtime"] != mtime:
            with open(chemin, encoding="utf-8") as f:
                brut = json.load(f)
            _cache["valeur"] = {
                "domaines": [str(d).strip().lower().rstrip(".") for d in brut.get("domaines", []) if str(d).strip()],
                "ports": [int(p) for p in brut.get("ports", [443])],
            }
            _cache["mtime"] = mtime
    except (OSError, ValueError, TypeError):
        _cache["valeur"] = {"domaines": [], "ports": []}
        _cache["mtime"] = None
    return _cache["valeur"]


def hote_autorise(hote: str, domaines: list[str]) -> bool:
    """`github.com` autorise `github.com` ; `*.github.com` autorise ses sous-domaines
    seulement. Jamais une simple fin de chaîne (`evilgithub.com`)."""
    h = hote.strip().lower().rstrip(".")
    for d in domaines:
        if d.startswith("*."):
            if h.endswith(d[1:]) and len(h) > len(d) - 1:
                return True
        elif h == d:
            return True
    return False


def adresse_interdite(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast
            or a.is_reserved or a.is_unspecified)


def journaliser(hote: str, port: int, decision: str, raison: str = "") -> None:
    ligne = json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "hote": hote,
                        "port": port, "decision": decision, "raison": raison},
                       ensure_ascii=False)
    print(ligne, flush=True)
    try:
        if os.path.exists(JOURNAL) and os.path.getsize(JOURNAL) > JOURNAL_MAX_OCTETS:
            os.replace(JOURNAL, JOURNAL + ".1")
        with open(JOURNAL, "a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except OSError:
        pass


async def _pipe(lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
    try:
        while True:
            donnees = await lecteur.read(65536)
            if not donnees:
                break
            ecrivain.write(donnees)
            await ecrivain.drain()
    except (ConnectionError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            ecrivain.close()
        except OSError:
            pass


async def _refuser(w: asyncio.StreamWriter, code: int, message: str) -> None:
    corps = (message + "\n").encode("utf-8")
    w.write(f"HTTP/1.1 {code} {message[:40]}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(corps)}\r\nConnection: close\r\n\r\n".encode() + corps)
    try:
        await w.drain()
    finally:
        w.close()


async def traiter(r: asyncio.StreamReader, w: asyncio.StreamWriter, resoudre=None) -> None:
    resoudre = resoudre or (lambda h, p: socket.getaddrinfo(h, p, type=socket.SOCK_STREAM))
    try:
        ligne = (await asyncio.wait_for(r.readline(), 15)).decode("latin-1").split()
        while True:
            entete = await asyncio.wait_for(r.readline(), 15)
            if entete in (b"\r\n", b"\n", b""):
                break
    except (asyncio.TimeoutError, ConnectionError):
        w.close()
        return
    if len(ligne) < 2 or ligne[0].upper() != "CONNECT":
        journaliser("?", 0, "refus", "seul CONNECT (HTTPS) est permis")
        await _refuser(w, 405, "Seul HTTPS (CONNECT) passe par le proxy de sortie de Hermes OS")
        return
    hote, _, port_txt = ligne[1].rpartition(":")
    try:
        port = int(port_txt)
    except ValueError:
        journaliser(ligne[1], 0, "refus", "port illisible")
        await _refuser(w, 400, "Requête illisible")
        return
    liste = charger_liste()
    if not hote_autorise(hote, liste["domaines"]):
        journaliser(hote, port, "refus", "domaine absent de la liste blanche")
        await _refuser(w, 403, f"Domaine non autorise : {hote}. Demandez a l'operateur de l'ajouter "
                               "(Securite > Sortie reseau). Ce n'est pas une erreur de code.")
        return
    if port not in liste["ports"]:
        journaliser(hote, port, "refus", "port non autorise")
        await _refuser(w, 403, f"Port non autorise : {port}")
        return
    try:
        infos = await asyncio.get_running_loop().run_in_executor(None, resoudre, hote, port)
    except OSError:
        journaliser(hote, port, "refus", "résolution impossible")
        await _refuser(w, 502, f"Hote introuvable : {hote}")
        return
    adresses = [i[4][0] for i in infos]
    if not adresses or any(adresse_interdite(a) for a in adresses):
        journaliser(hote, port, "refus", f"résolu vers une adresse non publique : {adresses}")
        await _refuser(w, 403, "Cet hote se resout vers une adresse privee ou locale : refuse")
        return
    try:
        ur, uw = await asyncio.wait_for(asyncio.open_connection(adresses[0], port), 15)
    except (OSError, asyncio.TimeoutError):
        journaliser(hote, port, "refus", "connexion impossible")
        await _refuser(w, 502, f"Connexion impossible vers {hote}")
        return
    journaliser(hote, port, "autorise")
    w.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
    await w.drain()
    await asyncio.gather(_pipe(r, uw), _pipe(ur, w))


async def principal() -> None:
    serveur = await asyncio.start_server(traiter, "0.0.0.0", PORT)
    async with serveur:
        await serveur.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(principal())
    except KeyboardInterrupt:
        sys.exit(0)
