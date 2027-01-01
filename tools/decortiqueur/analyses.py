"""Analyses lourdes du décortiqueur, toutes sur le processeur pour ne jamais disputer la carte aux rendus :
flux optique dense (RAFT), profondeur (Depth Anything V2), squelettes (RTMPose via rtmlib), transcription (Whisper).

Chaque fonction prend une vidéo et un intervalle, rend un dict sérialisable et, au besoin, une image de contrôle.
"""
import math, subprocess, tempfile
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


def images(video: str, a: float, b: float, n: int, largeur: int = 512) -> list[np.ndarray]:
    """n images régulièrement espacées dans [a, b], en BGR."""
    cap = cv2.VideoCapture(video)
    res = []
    for k in range(n):
        t = a + (b - a) * (k + 0.5) / n if n > 1 else (a + b) / 2
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, img = cap.read()
        if ok:
            h = int(largeur * img.shape[0] / img.shape[1]) // 8 * 8
            res.append(cv2.resize(img, (largeur, h)))
    cap.release()
    return res


# ── Flux optique dense : la caméra lue même quand les points suivis lâchent (effets, flashs) ──────────────────────

@lru_cache(1)
def _raft():
    import torch
    from torchvision.models.optical_flow import Raft_Small_Weights, raft_small
    pass  # nombre de fils fixé par le processus (decortique._fils)
    return raft_small(weights=Raft_Small_Weights.DEFAULT).eval()


def camera_dense(video: str, a: float, b: float, pas: int = 6) -> dict:
    """Ajuste un mouvement de similitude (translation, échelle, rotation) au champ dense, par couples d'images espacés.
    Les bords pèsent plus que le centre : le sujet est au centre, le décor sur les bords."""
    import torch
    imgs = images(video, a, b, max(3, min(pas, int((b - a) * 8) + 2)), 384)
    if len(imgs) < 2:
        return {"camera_dense": "trop court"}
    modele = _raft()
    h, w = imgs[0].shape[:2]
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = xs - w / 2, ys - h / 2
    poids = np.clip(np.hypot(cx / (w / 2), cy / (h / 2)), 0.2, 1.0)
    zoom, tx, ty, rot, residus = 1.0, 0.0, 0.0, 0.0, []
    with torch.no_grad():
        for i0, i1 in zip(imgs, imgs[1:]):
            t = lambda im: torch.from_numpy(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)).permute(2, 0, 1).float()[None] / 127.5 - 1
            f = modele(t(i0), t(i1))[-1][0].numpy()
            u, v = f[0], f[1]
            # u = tx + (s-1)·cx − θ·cy ; v = ty + (s-1)·cy + θ·cx  (petits mouvements)
            A = np.stack([np.ones_like(cx), np.zeros_like(cx), cx, -cy], -1).reshape(-1, 4)
            B = np.stack([np.zeros_like(cx), np.ones_like(cx), cy, cx], -1).reshape(-1, 4)
            M = np.concatenate([A, B]) * np.concatenate([poids.ravel(), poids.ravel()])[:, None]
            y = np.concatenate([u.ravel(), v.ravel()]) * np.concatenate([poids.ravel(), poids.ravel()])
            p, *_ = np.linalg.lstsq(M, y, rcond=None)
            tx += p[0]; ty += p[1]; zoom *= 1 + p[2]; rot += math.degrees(p[3])
            pred_u = p[0] + p[2] * cx - p[3] * cy
            pred_v = p[1] + p[2] * cy + p[3] * cx
            residus.append(float(np.percentile(np.hypot(u - pred_u, v - pred_v), 90)))
    mots = []
    if zoom < 0.97: mots.append(f"travelling arrière / zoom out ({(1 - zoom) * 100:.0f} %)")
    if zoom > 1.03: mots.append(f"travelling avant / zoom in ({(zoom - 1) * 100:.0f} %)")
    if abs(tx) > 20: mots.append(f"panoramique vers la {'gauche' if tx > 0 else 'droite'}")
    if abs(ty) > 20: mots.append(f"bascule vers le {'haut' if ty > 0 else 'bas'}")
    if abs(rot) > 3: mots.append(f"rotation {rot:+.0f}°")
    return {"camera_dense": ", ".join(mots) or "fixe", "zoom_dense": round(zoom, 3),
            "translation_dense_px": [round(tx), round(ty)], "mouvement_sujet_dense": round(float(np.median(residus)), 2)}


# ── Profondeur : ce qui est près, ce qui est loin, et la taille relative des masses ─────────────────────────────

@lru_cache(1)
def _profondeur():
    from transformers import pipeline
    return pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf", device="cpu")


def profondeur(img: np.ndarray, dest: Path) -> dict:
    from PIL import Image
    d = np.array(_profondeur()(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)))["depth"], dtype=np.float32)
    d = (d - d.min()) / max(d.max() - d.min(), 1e-6)  # 1 = proche
    cv2.imwrite(str(dest), cv2.applyColorMap((d * 255).astype(np.uint8), cv2.COLORMAP_INFERNO))
    proche = d > 0.66
    ys, xs = np.nonzero(proche)
    boite = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if len(xs) else None
    h, w = d.shape
    return {"premier_plan_part": round(float(proche.mean()), 3),
            "premier_plan_hauteur": round((boite[3] - boite[1]) / h, 2) if boite else 0,
            "premier_plan_cote": ("gauche" if boite and (boite[0] + boite[2]) / 2 < w / 3 else
                                  "droite" if boite and (boite[0] + boite[2]) / 2 > 2 * w / 3 else "centre") if boite else None,
            "profondeur_etalee": round(float(np.std(d)), 3)}


# ── Squelettes : pose, nombre de bras, direction d'un geste ─────────────────────────────────────────────────────

@lru_cache(1)
def _pose():
    from rtmlib import Body
    return Body(mode="balanced", backend="onnxruntime", device="cpu")


def poses(imgs: list[np.ndarray], dest: Path) -> dict:
    from rtmlib import draw_skeleton
    modele = _pose()
    res, vues = [], []
    for im in imgs:
        kp, sc = modele(im)
        n = int(sum((s > 0.4).mean() > 0.4 for s in sc)) if len(sc) else 0
        res.append({"personnes": n, "points": [[[round(float(x)), round(float(y)), round(float(c), 2)]
                                                 for (x, y), c in zip(k, s)] for k, s in zip(kp, sc)]})
        vues.append(draw_skeleton(im.copy(), kp, sc, kpt_thr=0.4))
    if vues:
        cv2.imwrite(str(dest), np.hstack([cv2.resize(v, (320, int(320 * v.shape[0] / v.shape[1]))) for v in vues]))
    # Anime : le détecteur est entraîné sur des photos, il rate des personnages stylisés. Zéro ne prouve pas l'absence.
    return {"personnes_par_image": [r["personnes"] for r in res], "poses": res}


# ── Paroles : qui dit quoi, à quel moment ───────────────────────────────────────────────────────────────────────

@lru_cache(1)
def _whisper():
    from faster_whisper import WhisperModel
    return WhisperModel("small", device="cpu", compute_type="int8")


def paroles(video: str, a: float, b: float) -> list[dict]:
    brut = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", video, "-ac", "1",
                           "-ar", "16000", "-f", "f32le", "-"], check=True, capture_output=True).stdout
    segs, info = _whisper().transcribe(np.frombuffer(brut, np.float32), vad_filter=True, word_timestamps=True)
    if True:
        return [{"debut": round(a + s.start, 2), "fin": round(a + s.end, 2), "texte": s.text.strip(),
                 "langue": info.language} for s in segs]
