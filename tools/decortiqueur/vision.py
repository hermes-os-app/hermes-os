"""Les deux regards du décortiqueur, sur la carte, un modèle à la fois, réservation /tmp/hermes-carte.json posée.

Banc du 2026-12-20 (banc_vision.py, trois plans de Bleach à vérité connue) :
- Heretic (Qwen4 35B, 16k, projecteur sur la carte : 3,9 s par plan) décrit : main ouverte (plan 1) et travelling arrière (10-12) justes ; Bonsai 27B rate les deux.
  Les deux se trompent sur les tailles (plan 6 : « l'immeuble est plus grand »). Projecteur d'images sur le processeur :
  65536 de fenêtre pour 13,80 Gio (contre 15,20 projecteur sur la carte, au-delà de la marge de 15,18).
- WeVisOne 4B mesure : boîtes créature 235→1000, immeuble 408→1000 sur le plan 6, donc la créature dépasse. 2,5 s.
Depuis le 2026-12-30, Swift-Heretic léger (Strata, 5,6 Gio de RAM) décrit à la place d'Heretic, retiré du disque.
La description vient du premier, les tailles et trajectoires du second ; aucun des deux ne décide seul.
"""
import base64, json, os, re, subprocess, time, urllib.request
from pathlib import Path

H = Path.home(); G = H / "AI/Models/GGUF"
BIN = H / ".local/share/hermes-os-llamacpp/actif/build/bin/llama-server"
PORT = 18391
RESERVATION = Path("/tmp/hermes-carte.json")
MODELES = {
    "wevisone": (G / "WeVisOne-VL-4B.Q8_0.gguf", G / "WeVisOne-VL-4B.mmproj-Q8_0.gguf",
                 ["-c", "8192", "-ctk", "q8_0", "-ctv", "q8_0"]),
}
#: Le lanceur du modèle qui sert déjà le Studio : un chemin de GGUF écrit ici avait survécu à son fichier (2026-12-29), et la
#: description des plans échouait sans que rien ne le signale.
LANCEURS = {"description": (Path(__file__).resolve().parents[2] / "packaging/omarchy/strata-swift-heretic.sh", 262144)}


class Serveur:
    def __init__(self, nom: str):
        self.nom = nom

    def __enter__(self):
        # Lancé par le Studio, le bail de la carte est déjà tenu par le backend (carte_reservee) : pas de second verrou.
        if os.environ.get("DECORTIQUEUR_BAIL_TENU") == "1":
            return self._demarrer()
        if RESERVATION.exists():
            r = json.loads(RESERVATION.read_text() or "{}")
            if r.get("pid") and Path(f"/proc/{r['pid']}").exists() and r["pid"] != os.getpid():
                raise RuntimeError(f"carte réservée : {r.get('travail')}")
        RESERVATION.write_text(json.dumps({"pid": os.getpid(), "travail": f"décortiqueur ({self.nom})"}))
        return self._demarrer()

    def _demarrer(self):
        if self.nom in LANCEURS:
            script, fenetre = LANCEURS[self.nom]
            commande = [str(script), str(PORT), str(fenetre)]
        else:
            g, mm, ex = MODELES[self.nom]
            commande = [str(BIN), "-m", str(g), "--mmproj", str(mm), "-ngl", "99", "-fa", "on", "-np", "1",
                        "--jinja", "--cache-ram", "0", "--host", "127.0.0.1", "--port", str(PORT), *ex]
        self.p = subprocess.Popen(commande, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t = time.time()
        while True:
            if self.p.poll() is not None:
                raise RuntimeError(f"{self.nom} n'a pas démarré (code {self.p.returncode})")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=3) as r:
                    # Strata répond 200 dès que le port écoute, avec `loaded: false`.
                    if json.load(r).get("loaded", True):
                        return self
            except Exception:
                pass
            time.sleep(1)
            if time.time() - t > 300:
                raise RuntimeError(f"{self.nom} : 300 s sans répondre")

    def __exit__(self, *_):
        self.p.terminate(); self.p.wait()
        if os.environ.get("DECORTIQUEUR_BAIL_TENU") != "1":
            RESERVATION.unlink(missing_ok=True)

    def demander(self, texte: str, image: Path, jetons: int = 900) -> str:
        b64 = base64.b64encode(Path(image).read_bytes()).decode()
        q = {"messages": [{"role": "user", "content": [{"type": "text", "text": texte},
                                                       {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]}],
             "temperature": 0.2, "seed": 9202, "max_tokens": jetons, "chat_template_kwargs": {"enable_thinking": False}}
        r = json.load(urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{PORT}/v1/chat/completions", json.dumps(q).encode(), {"Content-Type": "application/json"}), timeout=600))
        return r["choices"][0]["message"]["content"]


DECRIRE = """These are consecutive frames (numbered, left to right then top to bottom) of ONE anime shot of {duree} s.
Camera movement already measured by optical flow: {camera}. Trust it over your impression.{personnages}
Answer in French (every text value in French), as JSON only:
{{"cadrage": "plan large / plan moyen / plan rapproché / gros plan / très gros plan",
  "angle": "plongée / contre-plongée / à hauteur",
  "elements": ["1 to 3 short English nouns: the main character(s) AND, if visible, the biggest setting element (building, tower, mountain) so their sizes can be compared, e.g. 'creature', 'building'"],
  "deroule": "what happens, in order, frame by frame, in 2-4 sentences",
  "effets": "visual effects (energy, flash, speed lines, smear, particles) or empty",
  "lumiere": "light and palette in one sentence"}}"""


def decrire(srv: Serveur, planche: Path, duree: float, camera: str, personnages: str = "") -> dict:
    # Sans eux, Gaara contre Lee (2026-12-20) : Lee devenait « chevalier », Gaara « jeune fille », son sable « pelage ».
    qui = f"\nCharacters in this video (call them by these names when you recognise them): {personnages}" if personnages else ""
    t = srv.demander(DECRIRE.format(duree=duree, camera=camera, personnages=qui), planche)
    m = re.search(r"\{.*\}", t, re.S)
    try:
        return json.loads(m.group(0)) if m else {"deroule": t}
    except json.JSONDecodeError:
        return {"deroule": t}


def mesurer(srv: Serveur, image: Path, elements: list[str]) -> dict:
    """Boîtes 0-1000 de chaque élément : hauteur à l'écran, côté, et la plus haute tête."""
    noms = ", ".join(elements[:3]) or "main character"
    t = srv.demander(f"Locate each of: {noms}. Output one bounding box for each.", image, 300)
    boites = {}
    for ref, x1, y1, x2, y2 in re.findall(r"<ref>([^<]*?)</ref><box><(\d+)><(\d+)><(\d+)><(\d+)>", t):
        boites[ref] = [int(x1), int(y1), int(x2), int(y2)]
    # Une boîte qui couvre tout le cadre ne mesure rien (« night cityscape » sur Bleach 19, 2026-12-20).
    boites = {k: b for k, b in boites.items() if not (b[2] - b[0] > 950 and b[3] - b[1] > 950)}
    return {k: {"boite": b, "hauteur": round((b[3] - b[1]) / 1000, 2), "sommet": b[1],
                "cote": "gauche" if (b[0] + b[2]) / 2 < 333 else "droite" if (b[0] + b[2]) / 2 > 666 else "centre"}
            for k, b in boites.items()}


def trajectoire(debut: dict, fin: dict) -> dict:
    """Ce qui grandit vient vers la caméra, ce qui descend tombe : comparaison des boîtes entre première et dernière image."""
    res = {}
    for k in debut.keys() & fin.keys():
        a, b = debut[k]["boite"], fin[k]["boite"]
        aire = lambda x: max(x[2] - x[0], 1) * max(x[3] - x[1], 1)
        r = aire(b) / aire(a); dx = (b[0] + b[2] - a[0] - a[2]) / 2; dy = (b[1] + b[3] - a[1] - a[3]) / 2
        mots = []
        if r > 1.3: mots.append("se rapproche / grandit")
        if r < 0.75: mots.append("s'éloigne / rapetisse")
        if abs(dx) > 80: mots.append("va vers la " + ("droite" if dx > 0 else "gauche"))
        if abs(dy) > 80: mots.append("descend" if dy > 0 else "monte")
        res[k] = ", ".join(mots) or "reste en place"
    return res
