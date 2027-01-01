"""Décortiquer une vidéo de référence plan par plan : coupes, durées, planches et mouvement de caméra mesuré.

Né de la reprise de Bleach (2026-12-20) : lu à l'œil, le plan 9 passait pour un personnage qui bouge alors que seule la
caméra recule, et le Hollow du plan 6 pour plus petit que l'immeuble. Ce qui se mesure ne se devine plus.

Usage : decortique.py VIDEO SORTIE [--debut S] [--fin S] [--seuil 27]
Tourne sur le processeur (OpenCV) : n'occupe pas la carte pendant les rendus.
"""
import argparse, json, math, os, subprocess, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from scenedetect import AdaptiveDetector, ContentDetector, HistogramDetector, detect


def coupes(video: str, debut: float, fin: float, seuil: float) -> list[tuple[float, float]]:
    # Mesuré sur Bleach (2026-12-20) : ContentDetector fond les plans séparés par un flash d'énergie ; l'adaptatif
    # en trouve plus pour autant de fausses coupes. Les coupes fines (histogramme) restent des candidates à vérifier.
    plans = detect(video, AdaptiveDetector(min_scene_len=4) if seuil <= 0 else ContentDetector(threshold=seuil, min_scene_len=4),
                   start_time=debut, end_time=fin)
    res = [(max(a.seconds, debut), min(b.seconds, fin)) for a, b in plans]
    return res or [(debut, fin)]


def mesures(video: str, a: float, b: float) -> tuple[list[tuple], float]:
    """Une seule lecture du plan : par image, le mouvement global (affine partiel RANSAC sur points suivis) ou None,
    le résidu du sujet et la luminance. Le déroulé par tiers se tire de cette liste au lieu de relire la vidéo
    (quatre décodages par plan avant le 2026-12-20)."""
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    cap.set(cv2.CAP_PROP_POS_MSEC, a * 1000)
    prec, res = None, []
    while cap.get(cv2.CAP_PROP_POS_MSEC) < b * 1000:
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        ok, img = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(img, (480, int(480 * img.shape[0] / img.shape[1])), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        mvt = None
        if prec is not None:
            mvt = "rejet"
            pts = cv2.goodFeaturesToTrack(prec, 300, 0.01, 8)
            if pts is not None and len(pts) >= 12:
                nxt, st, _ = cv2.calcOpticalFlowPyrLK(prec, g, pts, None)
                p0, p1 = pts[st == 1], nxt[st == 1]
                if len(p0) >= 12:
                    m, inl = cv2.estimateAffinePartial2D(p0, p1, ransacReprojThreshold=2.0)
                    if m is not None and inl is not None and inl.sum() >= 20 and inl.mean() >= 0.6:
                        s_, r_ = math.hypot(m[0, 0], m[1, 0]), math.degrees(math.atan2(m[1, 0], m[0, 0]))
                        if abs(s_ - 1) < 0.06 and abs(r_) < 2.5 and abs(m[0, 2]) < 40 and abs(m[1, 2]) < 40:
                            proj = cv2.transform(p0.reshape(-1, 1, 2), m).reshape(-1, 2)
                            mvt = (m[0, 2], m[1, 2], s_, r_, float(np.percentile(np.linalg.norm(p1 - proj, axis=1), 90)))
        res.append((t, mvt, float(g.mean())))
        prec = g
    cap.release()
    return res, fps


def resumer(res: list[tuple], fps: float = 24) -> dict:
    bons = [m for _, m, _ in res if isinstance(m, tuple)]
    rejet = sum(1 for _, m, _ in res if m == "rejet")
    lum = [l for _, _, l in res]
    dx = [m[0] for m in bons]; dy = [m[1] for m in bons]; sujet = [m[4] for m in bons]
    zoom = float(np.prod([m[2] for m in bons])) if bons else 1.0
    tx, ty, r = float(np.sum(dx)), float(np.sum(dy)), float(np.sum([m[3] for m in bons]))
    jitter = float(np.std(np.diff(dx)) + np.std(np.diff(dy))) if len(dx) > 3 else 0.0
    mots = []
    if zoom < 0.97: mots.append(f"travelling arrière / zoom out ({(1 - zoom) * 100:.0f} %)")
    if zoom > 1.03: mots.append(f"travelling avant / zoom in ({(zoom - 1) * 100:.0f} %)")
    if abs(tx) > 25: mots.append(f"panoramique vers la {'gauche' if tx > 0 else 'droite'} ({abs(tx):.0f} px)")
    if abs(ty) > 25: mots.append(f"bascule vers le {'haut' if ty > 0 else 'bas'} ({abs(ty):.0f} px)")
    if abs(r) > 3: mots.append(f"rotation {r:+.0f}°")
    if jitter > 6: mots.append("secousse")
    sm = float(np.median(sujet)) if sujet else 0.0
    fiab = len(bons) / max(len(bons) + rejet, 1)
    if fiab < 0.5:
        mots = ["incertain (trop d'effets ou de mouvement pour lire la caméra)"]
    return {
        "camera": ", ".join(mots) or "fixe",
        "zoom_total": round(zoom, 3), "translation_px": [round(tx), round(ty)], "rotation_deg": round(r, 1),
        "secousse": round(jitter, 2), "mouvement_sujet": round(sm, 2),
        "action": "très rapide" if sm > 12 else "rapide" if sm > 5 else "modérée" if sm > 1.5 else "immobile",
        "flash": bool(lum and max(lum) > 200 and max(lum) - np.median(lum) > 60),
        "images": len(lum), "fps": fps, "fiabilite": round(fiab, 2),
    }


def camera(video: str, a: float, b: float) -> dict:
    res, fps = mesures(video, a, b)
    return resumer(res, fps)


def planche(video: str, a: float, b: float, dest: Path, n: int = 8) -> None:
    d = max(b - a, 0.05)
    fps = n / d
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", video, "-vf",
                    f"fps={fps:.4f},scale=480:-2,eq=brightness=0.05,tile={n // 2}x2", "-frames:v", "1", str(dest)],
                   check=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video"); ap.add_argument("sortie")
    ap.add_argument("--debut", type=float, default=0.0); ap.add_argument("--fin", type=float, default=None)
    ap.add_argument("--seuil", type=float, default=0.0, help="0 = détecteur adaptatif ; sinon seuil du ContentDetector")
    ap.add_argument("--vision-seule", action="store_true", help="reprend plans.json et ne fait que la passe sur la carte")
    ap.add_argument("--sans-vision", action="store_true", help="sans Heretic ni WeVisOne (n'utilise pas la carte)")
    ap.add_argument("--personnages", default="", help="qui est qui, ex. « Rock Lee : tenue verte ; Gaara : cheveux roux »")
    ap.add_argument("--processus", type=int, default=3, help="plans analysés en parallèle")
    ap.add_argument("--leger", action="store_true", help="sans flux dense, profondeur, squelettes ni paroles")
    o = ap.parse_args()
    out = Path(o.sortie); out.mkdir(parents=True, exist_ok=True)
    if o.vision_seule:
        # Le Studio fait la passe processeur sans la carte, puis celle-ci sous son propre bail (backend/studio/decortiqueur.py).
        plans = json.loads((out / "plans.json").read_text())
        regarder(o.video, plans, out, o.personnages)
        (out / "plans.json").write_text(json.dumps(plans, ensure_ascii=False, indent=1, default=float))
        ecrire_fiches(plans, out)
        return
    cap = cv2.VideoCapture(o.video); duree = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 24); cap.release()
    fin = o.fin or duree
    t0 = time.time()
    decoupe = coupes(o.video, o.debut, fin, o.seuil)
    chrono = {"coupes": round(time.time() - t0, 1)}
    taches = [(o.video, i, a, b, str(out), o.leger) for i, (a, b) in enumerate(decoupe, 1)]
    # Plans indépendants : un processus par plan, fils partagés entre eux (mesure du 2026-12-20 dans chrono.json).
    with ProcessPoolExecutor(o.processus, initializer=_fils, initargs=(max(1, (os.cpu_count() or 8) // o.processus),)) as pool:
        plans = list(pool.map(analyser_plan, taches))
    for p in plans:
        for k, v in p.pop("_chrono").items():
            chrono[k] = round(chrono.get(k, 0) + v, 1)
        print(f"{p['plan']:02d} {p['debut']:6.2f}-{p['fin']:6.2f} ({p['duree']:4.2f} s)  {p['camera']:<45} action {p['action']}{'  FLASH' if p['flash'] else ''}")
    chrono["plans_mur"] = round(time.time() - t0 - chrono["coupes"], 1)
    paroles = []
    if not o.leger:
        import analyses as A
        t1 = time.time(); paroles = A.paroles(o.video, o.debut, fin); chrono["paroles"] = round(time.time() - t1, 1)
        for p in plans:
            p["paroles"] = [x["texte"] for x in paroles if p["debut"] - 0.1 <= x["debut"] < p["fin"]]
    if not o.sans_vision:
        t1 = time.time(); regarder(o.video, plans, out, o.personnages); chrono["carte"] = round(time.time() - t1, 1)
    chrono["total"] = round(time.time() - t0, 1)
    (out / "chrono.json").write_text(json.dumps(chrono, indent=1))
    print("chrono", chrono)
    (out / "plans.json").write_text(json.dumps(plans, ensure_ascii=False, indent=1, default=float))
    ecrire_fiches(plans, out)


def _fils(n: int) -> None:
    os.environ["OMP_NUM_THREADS"] = str(n)
    cv2.setNumThreads(1)
    try:
        import torch
        torch.set_num_threads(n)
    except ImportError:
        pass


def analyser_plan(t: tuple) -> dict:
    video, i, a, b, out, leger = t
    out = Path(out); ch = {}
    t0 = time.time(); res, fps = mesures(video, a, b); ch["camera"] = time.time() - t0
    p = {"plan": i, "debut": round(a, 2), "fin": round(b, 2), "duree": round(b - a, 2), **resumer(res, fps)}
    t0 = time.time(); planche(video, a, b, out / f"plan{i:02d}.png"); ch["planches"] = time.time() - t0
    p["planche"] = f"plan{i:02d}.png"
    if not leger:
        import analyses as A
        if b - a >= 1.5:
            p["camera_par_tiers"] = [resumer([r for r in res if a + (b - a) * k / 3 <= r[0] < a + (b - a) * (k + 1) / 3], fps)["camera"]
                                     for k in range(3)]
        t0 = time.time(); p.update(A.camera_dense(video, a, b, pas=max(6, int((b - a) * 4)))); ch["flux_dense"] = time.time() - t0
        d1, d2 = p["camera"].split(" (")[0].split(",")[0], p["camera_dense"].split(" (")[0].split(",")[0]
        p["camera_accord"] = d1 == d2
        # Les points suivis cumulent leurs erreurs sur un plan long : un grand zoom lu par le flux dense l'emporte
        # sur un petit zoom de sens contraire (Bleach 10-12 : +3 % lu, travelling arrière réel).
        if abs(p["zoom_dense"] - 1) > 0.10 and abs(p["zoom_total"] - 1) < 0.05:
            p["camera"] = p["camera_dense"] + " (flux dense)"; p["camera_accord"] = True
        if not p["camera_accord"] and d1.startswith("incertain"):
            p["camera"] = p["camera_dense"] + " (flux dense seul)"; p["camera_accord"] = True
        ims = A.images(video, a, b, 3)
        if ims:
            t0 = time.time(); p["profondeur"] = A.profondeur(ims[0], out / f"plan{i:02d}_profondeur.png"); ch["profondeur"] = time.time() - t0
            t0 = time.time(); p.update(A.poses(ims, out / f"plan{i:02d}_squelettes.png")); p.pop("poses", None); ch["squelettes"] = time.time() - t0
    p["_chrono"] = ch
    return p


def regarder(video: str, plans: list[dict], out: Path, personnages: str = "") -> None:
    """Swift-Heretic décrit chaque planche, puis WeVisOne mesure les éléments nommés sur la première et la dernière image."""
    import vision as V
    for p in plans:
        for nom, t in (("debut", p["debut"] + 0.04), ("fin", max(p["fin"] - 0.06, p["debut"]))):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1", "-vf",
                            "scale=1024:-2,eq=brightness=0.05", str(out / f"plan{p['plan']:02d}_{nom}.png")], check=True)
    with V.Serveur("description") as srv:
        for p in plans:
            # Bleach 10-12 (2026-12-20) : les points suivis lisaient « zoom in 3 % » sur un travelling arrière de 6 s ;
            # une mesure contredite par l'autre n'est pas donnée au modèle comme vérité.
            cam = p["camera"] if p.get("camera_accord", True) else f"uncertain (two measures disagree: {p['camera']} / {p.get('camera_dense')})"
            p.update(V.decrire(srv, out / p["planche"], p["duree"], cam, personnages))
            print(f"{p['plan']:02d} {p.get('cadrage', '?')} — {p.get('deroule', '')[:110]}", flush=True)
    with V.Serveur("wevisone") as srv:
        for p in plans:
            el = p.get("elements") or []
            # Un plan de moins de 0,4 s ne bouge pas assez pour une trajectoire : 5 s de carte gagnées par micro-plan.
            if not el or p["duree"] < 0.4:
                continue
            a = V.mesurer(srv, out / f"plan{p['plan']:02d}_debut.png", el)
            b = V.mesurer(srv, out / f"plan{p['plan']:02d}_fin.png", el)
            p["mesures"] = {"debut": a, "fin": b}
            p["trajectoires"] = V.trajectoire(a, b)
            if len(a) >= 2:
                p["plus_haut"] = min(a, key=lambda k: a[k]["sommet"])


def ecrire_fiches(plans: list[dict], out: Path) -> None:
    l = ["# Décortiqué", "", "| Plan | Temps | Durée | Caméra | Action | Paroles |", "|---|---|---|---|---|---|"]
    for p in plans:
        cam = p["camera"] + ("" if p.get("camera_accord", True) else f" ⚠ dense : {p.get('camera_dense')}")
        l.append(f"| {p['plan']} | {p['debut']}–{p['fin']} | {p['duree']} s | {cam} | {p['action']}{' + flash' if p['flash'] else ''} | {' '.join(p.get('paroles', []))} |")
    l += ["", "Rythme : " + ", ".join(f"{p['duree']}" for p in plans) + " s", ""]
    for p in plans:
        l += [f"## Plan {p['plan']} ({p['duree']} s)", f"![]({p['planche']})", f"- Caméra : {p['camera']}"]
        if p.get("camera_par_tiers"): l.append(f"- Déroulé caméra : {' → '.join(p['camera_par_tiers'])}")
        if p.get("profondeur"): l.append(f"- Premier plan : {p['profondeur']['premier_plan_hauteur'] * 100:.0f} % de la hauteur, côté {p['profondeur']['premier_plan_cote']}")
        if p.get("personnes_par_image"): l.append(f"- Silhouettes détectées : {p['personnes_par_image']} (détecteur photo : un zéro ne prouve rien en anime)")
        if p.get("cadrage"): l.append(f"- Cadrage : {p['cadrage']}, {p.get('angle', '')}")
        if p.get("deroule"): l.append(f"- Ce qui se passe : {p['deroule']}")
        if p.get("effets"): l.append(f"- Effets : {p['effets']}")
        if p.get("lumiere"): l.append(f"- Lumière : {p['lumiere']}")
        for k, m in (p.get("mesures") or {}).get("debut", {}).items():
            l.append(f"- {k} : {m['hauteur'] * 100:.0f} % de la hauteur, {m['cote']}, {p.get('trajectoires', {}).get(k, '')}")
        if p.get("plus_haut"): l.append(f"- Le plus haut à l'écran : {p['plus_haut']}")
        l.append("")
    (out / "fiches.md").write_text("\n".join(l))


if __name__ == "__main__":
    main()
