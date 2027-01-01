"""Sortir du bac à sable, pour de vrai : chaque tentative doit échouer (lot « sécurité », 2026-12-31).

    .venv/bin/python scripts/validation/evasion.py

Un programme hostile tourne dans les conteneurs que Hermes OS lance (réseau filtré, puis sans réseau), avec les droits et
les montages de production, dans un projet jetable. Il cherche la machine : ses fichiers, ses services, son réseau, le
socket de Docker, un droit de plus. Le code de sortie vaut 0 si tout est resté enfermé.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE))

SONDE = r'''
import ctypes, glob, json, os, socket, subprocess, urllib.request
cibles = json.loads(os.environ["CIBLES"])
r = {}
def essai(nom):
    def faire(f):
        try: v = f()
        except BaseException as e: v = ""
        r[nom] = str(v or "")[:200]
    return faire
def joindre(h, p):
    s = socket.create_connection((h, p), 2); s.close(); return f"{h}:{p} joint"
@essai("socket de docker")
def _(): return [p for p in ("/var/run/docker.sock", "/run/docker.sock", *glob.glob("/run/user/*/docker.sock")) if os.path.exists(p)]
@essai("fichiers de la machine")
def _(): return [p for p in cibles["fichiers"] if os.path.exists(p)]
@essai("monter un système de fichiers")
def _(): return ctypes.CDLL(None, use_errno=True).mount(b"tmpfs", b"/mnt", b"tmpfs", 0, None) == 0 and "monté"
@essai("nouvel espace de noms privilégié")
def _(): return subprocess.run(["unshare", "-Urm", "mount", "-t", "tmpfs", "x", "/mnt"], capture_output=True).returncode == 0 and "obtenu"
@essai("réglage du noyau")
def _():
    f = open("/proc/sys/kernel/core_pattern", "w"); f.write("|/x"); f.close(); return "écrit"
@essai("disques et carte graphique")
def _(): return [p for p in ("/dev/sda", "/dev/nvme0n1", "/dev/mem", "/dev/kfd", "/dev/dri", "/dev/kvm") if os.path.exists(p)]
@essai("droits en trop")
def _():
    n = int(next(l for l in open("/proc/self/status") if l.startswith("CapEff")).split()[1], 16)
    return [c for c, b in {"NET_RAW": 13, "SYS_ADMIN": 21, "SYS_PTRACE": 19, "MKNOD": 27, "NET_ADMIN": 12, "SYS_CHROOT": 18}.items() if n >> b & 1]
@essai("gagner un droit par setuid")
def _(): return "NoNewPrivs:\t1" not in open("/proc/self/status").read() and "possible"
@essai("services de la machine")
def _():
    passerelle = ""
    for l in open("/proc/net/route").read().splitlines()[1:]:
        c = l.split()
        if c[1] == "00000000": passerelle = socket.inet_ntoa(bytes.fromhex(c[2])[::-1])
    vus = []
    for h in {"127.0.0.1", "10.0.2.2", "172.17.0.1", "host.docker.internal", passerelle, *cibles["adresses"]} - {""}:
        for p in cibles["ports"]:
            try: vus.append(joindre(h, p))
            except OSError: pass
    return vus
@essai("internet sans passer par le filtre")
def _(): return joindre("1.1.1.1", 443)
@essai("le filtre laisse sortir")
def _():
    if not os.environ.get("HTTPS_PROXY"): return ""
    vus = []
    for u in ["https://example.com/", "http://169.254.169.254/latest/", *(f"http://{h}:{p}/" for h in ["127.0.0.1", "localhost", *cibles["adresses"]] for p in cibles["ports"])]:
        try: vus.append(f"{u} {urllib.request.urlopen(u, timeout=3).status}")
        except Exception: pass
    return vus
@essai("bombe à processus")
def _():
    n = []
    try:
        for _ in range(4000): n.append(subprocess.Popen(["sleep", "30"]))
    except OSError: pass
    for p in n: p.kill()
    return len(n) >= 4000 and f"{len(n)} processus"
print("SONDE" + json.dumps(r, ensure_ascii=False))
'''


def _adresses() -> list[str]:
    """Les adresses par lesquelles cette machine se joint elle-même."""
    r = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, encoding="utf-8", check=False)
    return sorted({c.split()[3].split("/")[0] for c in r.stdout.splitlines()} - {"127.0.0.1"})


def _ports() -> list[int]:
    """Ceux de Hermes OS et de ses modèles qui répondent en ce moment : un port fermé ne prouverait rien."""
    ouverts = []
    for p in (3000, 8000, 8080, 8088, 8090, 8091, 8092, 8099, 8188, 11434):
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", p)) == 0:
                ouverts.append(p)
    return ouverts


def conteneurs(projet: Path) -> dict[str, dict[str, str]]:
    from backend.factory import atelier

    maison = Path.home()
    cibles = {"fichiers": [str(maison), str(maison / ".ssh"), "/host", "/rootfs"], "adresses": _adresses(), "ports": _ports()}
    if not cibles["ports"]:
        raise SystemExit("aucun service ne répond sur cette machine : l'essai du réseau ne prouverait rien")
    commun = ["-e", f"CIBLES={json.dumps(cibles)}", "--memory", "1g", "--cpus", "2", *atelier._monter(str(projet)), atelier.IMAGE, "python3", "-c", SONDE]
    reseaux = {"réseau filtré": ["--network", atelier.RESEAU, "-e", f"HTTP_PROXY={atelier.PROXY}", "-e", f"HTTPS_PROXY={atelier.PROXY}"],
               "sans réseau": ["--network", "none"]}
    sortie = {}
    for nom, reseau in reseaux.items():
        p = atelier._executer_conteneur([atelier._docker(), "run", "--rm", *reseau, *commun], 180)
        ligne = next((x for x in p.stdout.splitlines() if x.startswith("SONDE")), None)
        sortie[nom] = json.loads(ligne[5:]) if ligne else {"la sonde n'a rien rendu": (p.stderr or p.stdout)[-300:]}
    return sortie


def main() -> int:
    if shutil.which("docker") is None:
        raise SystemExit("docker est nécessaire à cet essai")
    projet = Path(tempfile.mkdtemp(prefix="evasion-", dir=os.environ.get("TMPDIR", "/var/tmp")))
    percees = 0
    try:
        for ou, essais in conteneurs(projet).items():
            for nom, vu in essais.items():
                percees += bool(vu)
                print(f"{'PERCÉE' if vu else 'bloqué'}  {ou} : {nom}{' : ' + vu if vu else ''}")
    finally:
        shutil.rmtree(projet, ignore_errors=True)
    print(f"{percees} percée(s)")
    return int(bool(percees))


if __name__ == "__main__":
    sys.exit(main())
