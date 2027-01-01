"""Banc du décortiqueur (2026-12-20) : quel modèle décrit le mieux un plan d'anime, et jusqu'où monte la fenêtre
de Heretic sans déborder de la carte. llama-server à part, sur un port libre, binaire actif de Hermes OS.

Usage : banc_vision.py fenetres   → charge Heretic à plusieurs fenêtres, relève la carte
        banc_vision.py questions  → les deux modèles sur les planches dont on connaît la vérité
"""
import base64, json, pathlib, subprocess, sys, time, urllib.request

H = pathlib.Path.home(); G = H / "AI/Models/GGUF"
B = H / ".local/share/hermes-os-llamacpp/actif/build/bin/llama-server"
ICI = pathlib.Path(__file__).parent; PORT = 18391; P = pathlib.Path("/tmp/banc-vision")
M = {"heretic": [G / "qwen4-35b-heretic-v3/Qwen4-35B-A3B-Uncensored-Heretic-v3-GSQ-RCO-IQ2_S-00001-of-00002.gguf",
                 G / "qwen4-35b-heretic-v3/mmproj-Qwen4-35B-A3B-BF16.gguf", ["-ctk", "f16", "-ctv", "f16"]],
     "bonsai": [G / "bonsai-2.5/Ternary-Bonsai-2.5-27B-Q2_0-mtp.gguf", G / "bonsai-2.5/Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf",
                ["-ctk", "q4_0", "-ctv", "q4_0", "--spec-type", "draft-mtp", "-ctkd", "q4_0", "-ctvd", "q4_0",
                 "--spec-draft-n-ubatch", "64"]],
     # Projecteur d'images sur le processeur : rend ~0,9 Gio à la carte pour la fenêtre (essai du 2026-12-17 sur le réécrivain).
     "heretic_cpu": [G / "qwen4-35b-heretic-v3/Qwen4-35B-A3B-Uncensored-Heretic-v3-GSQ-RCO-IQ2_S-00001-of-00002.gguf",
                     G / "qwen4-35b-heretic-v3/mmproj-Qwen4-35B-A3B-BF16.gguf", ["-ctk", "f16", "-ctv", "f16", "--no-mmproj-offload"]],
     "wevisone": [G / "WeVisOne-VL-4B.Q8_0.gguf", G / "WeVisOne-VL-4B.mmproj-Q8_0.gguf", ["-ctk", "q8_0", "-ctv", "q8_0"]]}
QUESTIONS = [
    ("p1", "These are 6 consecutive frames (numbered) of one anime shot. Describe in order what happens. Then answer: "
           "does the giant skeletal creature's hand stay OPEN or close into a FIST, and does it touch the sword?",
     "main ouverte qui touche la lame"),
    ("p6", "These are 6 consecutive frames (numbered) of one anime shot. Describe in order what happens. Then answer: "
           "which is TALLER, the creature or the building? Does the creature move, and in which direction? Does the camera move?",
     "créature plus grande que l'immeuble, bascule en arrière vers la caméra, caméra fixe"),
    ("p1012", "These are 6 consecutive frames (numbered) of one anime shot. Describe in order what happens. Then answer: "
              "does the CAMERA move toward or away from the character, or stay still? What does he do with his sword?",
     "travelling arrière depuis le visage ; il place le sabre en diagonale puis le lève"),
]


def vram() -> float:
    return round(int(open("/sys/class/drm/card1/device/mem_info_vram_used").read()) / 2**30, 2)


def lancer(nom: str, ctx: int):
    g, mm, ex = M[nom]
    log = open(ICI / f"banc_{nom}_{ctx}.log", "w")
    p = subprocess.Popen([str(B), "-m", str(g), "--mmproj", str(mm), "-c", str(ctx), "-ngl", "99", "-fa", "on", "-np", "1",
                          "--jinja", "--cache-ram", "0", "--host", "127.0.0.1", "--port", str(PORT), *ex], stdout=log, stderr=log)
    t = time.time()
    while True:
        if p.poll() is not None:
            return None, f"arrêté code {p.returncode}"
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=3); return p, round(time.time() - t)
        except Exception:
            time.sleep(1)
        if time.time() - t > 300:
            p.terminate(); return None, "300 s sans répondre"


def demander(texte: str, image: pathlib.Path) -> dict:
    b64 = base64.b64encode(image.read_bytes()).decode()
    q = {"messages": [{"role": "user", "content": [{"type": "text", "text": texte},
                                                   {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]}],
         "temperature": 0.2, "seed": 9202, "max_tokens": 900, "chat_template_kwargs": {"enable_thinking": False}}
    t = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                                                json.dumps(q).encode(), {"Content-Type": "application/json"}), timeout=600))
    return {"duree": round(time.time() - t, 1), "texte": r["choices"][0]["message"]["content"],
            "tok_s": round((r.get("timings") or {}).get("predicted_per_second", 0), 1), "entree": (r.get("usage") or {}).get("prompt_tokens")}


def perception() -> None:
    """WeVisOne mesure : boîtes de la créature et de l'immeuble sur la première image du plan 6, hauteurs comparées."""
    import cv2
    v = "/mnt/HDD1/YouTube/Projets/Bleach bankai/reference/reference_mcG93FZupiA.mp4"
    cap = cv2.VideoCapture(v); cap.set(cv2.CAP_PROP_POS_MSEC, 14600); ok, im = cap.read(); cap.release()
    im = cv2.convertScaleAbs(im, alpha=1.3, beta=25); cv2.imwrite(str(P / "p6_image.png"), im)
    p, d = lancer("wevisone", 8192)
    try:
        for q in ["Locate the giant creature and the tall apartment building. Output a bounding box for each as JSON: "
                  '[{"label": "creature", "bbox_2d": [x1, y1, x2, y2]}, {"label": "building", "bbox_2d": [...]}], coordinates 0-1000.',
                  "Point to the top of the creature's head and to the top of the building's roof."]:
            r = demander(q, P / "p6_image.png"); print(f"\n=== wevisone ({r['duree']} s)\n{r['texte']}", flush=True)
    finally:
        p.terminate(); p.wait()


def fenetres(nom: str = "heretic", depart: int = 16384) -> None:
    res = []
    for ctx in [c for c in [16384, 32768, 65536, 131072, 262144] if c >= depart]:
        repos = vram(); p, d = lancer(nom, ctx)
        if p is None:
            res.append({"ctx": ctx, "erreur": d}); print(ctx, d, flush=True); break
        charge = vram()
        r = demander(QUESTIONS[1][1], P / "p6.png"); apres = vram(); p.terminate(); p.wait()
        res.append({"ctx": ctx, "repos": repos, "charge": charge, "apres_requete": apres, "chargement_s": d, "tok_s": r["tok_s"]})
        print(res[-1], flush=True)
        if apres > 15.18:  # marge d'admission de Hermes OS (95 %)
            break
        time.sleep(3)
    (ICI / f"banc_fenetres_{nom}.json").write_text(json.dumps(res, indent=1))


def questions(ctx_heretic: int, qui: str = "heretic,bonsai") -> None:
    res = []
    for nom, ctx in [(n, ctx_heretic if n.startswith("heretic") else 131072) for n in qui.split(",")]:
        p, d = lancer(nom, ctx)
        if p is None:
            print(nom, d); continue
        try:
            for cle, q, verite in QUESTIONS:
                r = demander(q, P / f"{cle}.png"); r.update(modele=nom, plan=cle, verite=verite, pic=vram()); res.append(r)
                print(f"\n=== {nom} {cle} ({r['duree']} s, {r['tok_s']} tok/s, {r['entree']} jetons) — vérité : {verite}\n{r['texte']}", flush=True)
        finally:
            p.terminate(); p.wait()
    (ICI / f"banc_questions_{qui.replace(',', '_')}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "fenetres": fenetres(a[1] if len(a) > 1 else "heretic", int(a[2]) if len(a) > 2 else 16384)
    elif a[0] == "perception": perception()
    else: questions(int(a[1]) if len(a) > 1 else 65536, a[2] if len(a) > 2 else "heretic,bonsai")
