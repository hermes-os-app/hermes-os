"""Enchaîne les campagnes de qualification, un modèle à la fois (2026-10-17).

Le serveur ne contient aucune file : il joue une campagne à la fois et c'est
à l'appelant d'attendre la fin avant de lancer la suivante. Cette nuit-là,
l'enchaînement tournait sans garde-fou et cinq modèles ont été « essayés »
en moins de deux minutes chacun : une fuite du pilote avait pris 7 Gio de
VRAM, aucun n'a pu charger, et tous sont repartis dans l'historique comme
des campagnes incomplètes. Ici, avant chaque modèle on vérifie que la carte
est rendue, et un échec de chargement arrête la file au lieu de la vider.

    python3 scripts/file_qualification.py                  # ordre par défaut
    python3 scripts/file_qualification.py --seulement frognano-4b-bf16-mtp-128k
    python3 scripts/file_qualification.py --modes direct_llama_cpp hermes_agent

Le briefing de 6 h a besoin de la carte (45 min d'attente au plus, puis il est
reporté). Deux heures limites protègent donc le matin de l'opérateur : aucun
nouveau modèle ne démarre après `--pas-apres` (02:30), et la campagne en cours
est annulée à `--annuler-a` (05:30) — une épreuve interrompue reste honnêtement
« annulée », jamais notée.

Le jeton d'API est lu dans `~/.config/hermes-os/api_token` (ou
`HERMES_API_TOKEN`) au moment où l'opérateur lance le script : rien ne le
copie ailleurs. Sans argument, seul le mode `direct_llama_cpp` est joué : les
épreuves d'agent expirent toutes à leur limite (0 item noté sur 82, 2026-10-16)
et coûteraient une à deux heures par modèle tant qu'elles ne sont pas
diagnostiquées.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("HERMES_OS_URL", "http://127.0.0.1:8000/api/v1")
SYSFS = Path("/sys/class/drm/card1/device")
GIO = 1024 ** 3

#: Du plus rapide au plus long (poids du fichier, MoE avant denses). Les trois
#: modèles sans épreuve applicable (lightonocr, reranker) et ceux sans fichier
#: (muse-glimmer-64k, qwen3.6-35b) n'y figurent pas.
ORDRE = [
    "lfm2.5-2.6b-125k",
    "frognano-4b-bf16-mtp-128k",
    "lfm2.5-24b-a2b-128k",
    "neohorse-1-9b-128k",
    "qwen3.8-9b-heretic-uncensored-128k",
    "ornith-1.5-9b-mtp-192k",
    "qwen3.5-9b-vl-128k",
    "gpt-oss-20b-128k",
    "lfm2.5-24b-a2b-64k",
    "muse-glimmer-30b-iq3m-128k",
    "saluki-27b-iq2-mtp-128k",
    "qwen3.8-27b-iq3s-mtp-64k",
    "qwen3.8-27b-iq2s-mtp-128k",
]
#: Au repos, le bureau tient ~0,7 Gio. Au-delà, quelque chose d'autre tient la carte.
VRAM_REPOS_MAX_GIO = 2.0


def jeton() -> str:
    if os.environ.get("HERMES_API_TOKEN"):
        return os.environ["HERMES_API_TOKEN"].strip()
    return (Path.home() / ".config" / "hermes-os" / "api_token").read_text(encoding="utf-8").strip()


def appel(methode: str, chemin: str, corps: dict | None = None) -> dict:
    req = urllib.request.Request(
        BASE + chemin, method=methode,
        data=json.dumps(corps).encode() if corps is not None else None,
        headers={"X-Hermes-Token": JETON, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return {"success": False, "http": exc.code, "detail": exc.read().decode(errors="replace")[:300]}


def vram_gio() -> float:
    """VRAM occupée par autre chose qu'un llama-server.

    Le modèle de la campagne précédente reste chargé jusqu'au prochain
    `ensure`, qui l'arrête lui-même (une seule instance, sous bail). Compter
    ses 5,5 Gio comme « carte occupée » a arrêté la file à 21:41 après un
    premier modèle réussi. Ce que le garde-fou cherche, c'est ce que le
    serveur ne peut pas libérer : la fuite du pilote de la veille, dont les
    processus n'existent plus et que `rocm-smi` donne sans nom."""
    utilise = int((SYSFS / "mem_info_vram_used").read_text(encoding="utf-8"))
    try:
        sortie = subprocess.run(["/opt/rocm/bin/rocm-smi", "--showpids"], capture_output=True,
                                text=True, timeout=20, encoding="utf-8", errors="replace").stdout
        for ligne in sortie.splitlines():
            champs = ligne.split()
            if len(champs) >= 4 and champs[0].isdigit() and champs[1] == "llama-server" \
                    and champs[3].isdigit():
                utilise -= int(champs[3])
    except (OSError, subprocess.SubprocessError):
        pass  # sans rocm-smi, on garde la mesure brute : plus prudent, jamais plus laxiste
    return max(utilise, 0) / GIO


def attendre_carte_libre(delai_s: float = 300.0) -> bool:
    fin = time.monotonic() + delai_s
    while time.monotonic() < fin:
        if vram_gio() <= VRAM_REPOS_MAX_GIO:
            return True
        time.sleep(10)
    return False


def heure_du_jour(hhmm: str) -> float:
    """Prochaine occurrence de HH:MM, en secondes depuis l'époque."""
    h, m = (int(x) for x in hhmm.split(":"))
    maintenant = time.localtime()
    cible = time.mktime((maintenant.tm_year, maintenant.tm_mon, maintenant.tm_mday, h, m, 0, 0, 0, -1))
    return cible if cible > time.time() else cible + 86400


def attendre_fin(cid: str, journal, limite: float) -> dict:
    while True:
        time.sleep(30)
        if time.time() >= limite:
            journal(f"heure limite atteinte : annulation de la campagne {cid}")
            appel("POST", f"/models/qualification/campagnes/{cid}/annuler")
            limite = float("inf")
        c = appel("GET", f"/models/qualification/campagnes/{cid}")
        camp = c.get("campagne") or {}
        if camp.get("statut") and camp["statut"] != "en_cours":
            return camp
        actif = (appel("GET", "/models/qualification/campagnes/active").get("active") or {})
        if actif.get("item"):
            journal(f"   … {actif.get('benchmark', '?')} {actif['item']}")


def bilan(camp: dict) -> tuple[int, int, list[str]]:
    """(épreuves incomplètes, échecs de chargement, détail lisible)."""
    incompletes = charge_ko = 0
    detail = []
    for e in camp.get("executions") or []:
        st = e.get("statut")
        if st == "erreur_runner":
            charge_ko += 1
        if st == "incomplete":
            incompletes += 1
        if st not in ("terminee",):
            detail.append(f"{e.get('benchmark')}@{e.get('mode')}: {st} {str(e.get('raison') or e.get('erreur') or '')[:90]}")
    return incompletes, charge_ko, detail


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seulement", nargs="*", help="ne jouer que ces modèles")
    ap.add_argument("--modes", nargs="*", default=["direct_llama_cpp"])
    ap.add_argument("--niveau", default="role_qualification")
    ap.add_argument("--pas-apres", default="02:30", help="aucun nouveau modèle après cette heure")
    ap.add_argument("--annuler-a", default="05:30", help="annule la campagne en cours à cette heure")
    a = ap.parse_args()
    global JETON
    JETON = jeton()

    def journal(msg: str) -> None:
        print(time.strftime("%H:%M:%S"), msg, flush=True)

    modeles = a.seulement or ORDRE
    pas_apres, limite = heure_du_jour(a.pas_apres), heure_du_jour(a.annuler_a)
    # « Après 02:30 » veut dire la nuit qui vient : si l'heure limite tombe
    # après l'heure d'annulation, c'est qu'elle est déjà passée aujourd'hui.
    if pas_apres > limite:
        pas_apres -= 86400
    sonde = appel("GET", "/models/qualification/campagnes/active")
    if not sonde.get("success"):
        journal(f"API injoignable ou jeton refusé : {sonde}")
        return 2
    for tag in modeles:
        if (appel("GET", "/models/qualification/campagnes/active").get("active")):
            journal("une campagne est déjà en cours : arrêt de la file")
            return 3
        if time.time() >= pas_apres:
            journal(f"il est plus de {a.pas_apres} : aucun nouveau modèle ({tag} et les suivants restent à jouer)")
            return 0
        if not attendre_carte_libre():
            journal(f"carte occupée ({vram_gio():.1f} Gio au repos) : arrêt avant {tag}")
            return 4
        journal(f"▶ {tag}  modes={a.modes}")
        r = appel("POST", "/models/qualification/campagnes",
                  {"modele": tag, "niveau": a.niveau, "modes": a.modes})
        if not r.get("success"):
            journal(f"   refus : {r}")
            return 5
        camp = attendre_fin(r["campagne_id"], journal, limite)
        incompletes, charge_ko, detail = bilan(camp)
        journal(f"■ {tag} : {camp.get('statut')}, {incompletes} épreuve(s) incomplète(s)")
        for ligne in detail:
            journal(f"   {ligne}")
        if charge_ko:
            journal(f"   le modèle n'a pas pu se charger ({charge_ko} épreuve(s) en erreur_runner) : "
                    "arrêt de la file, pour ne pas griller les suivants")
            return 6
    journal("file terminée")
    return 0


JETON = ""

if __name__ == "__main__":
    sys.exit(main())
