/** Moteur de la constellation d'Athéna (Garde, validée le 2026-11-15).
 *
 *  Canvas 2D, sans dépendance : ~24 500 étoiles échantillonnées sur une photo de notre sculpture,
 *  gonflées en un seul bloc (profondeur lissée, ombrage par la normale). Par-dessus, les étoiles maîtresses
 *  portent les données de la Garde : trois anneaux du bouclier (règles, toujours humaines, seules au niveau
 *  courant), les deux yeux de la Gorgone (une demande Aegis attend), et trois portes (casque = entrant,
 *  chouette = sortant, lance = terminal isolé). Rien n'est inventé : un compte absent n'allume rien.
 *
 *  Les yeux sont posés sur ceux de la Gorgone relevés sur l'image : (416 ; 612) et (453 ; 613).
 *  La première version les plaçait 37 px trop haut ; l'opérateur l'a vu tout de suite. */

export interface PorteAthena {
  nom: string;
  detail: string;
  /** `ouverte` = flux réellement observé ; `accord` = sortie possible sur accord ; `fermee` = rien ne passe. */
  regime: "ouverte" | "accord" | "fermee";
}

export interface EtatAthena {
  portes: [PorteAthena, PorteAthena, PorteAthena];
  demande: boolean;
  anneaux: { regles: number; humaines: number; seules: number };
  niveau: string;
}

export interface Etoile {
  x: number; y: number; z: number; s: number; col: string;
  lab?: string; oeil?: boolean; flare?: boolean; porte?: 0 | 1 | 2; cache?: boolean;
}

const CX = 390, CY = 395, K = 365, CAM = 8;
export const YEUX_GORGONE: readonly [number, number][] = [[416, 612], [453, 613]];
export const BOUCLIER = { cx: 443.5, cy: 617.4, rx: 118, ry: 119 };
const TETE: [number, number] = [(369 - CX) / K, (CY - 161) / K];
const COULEUR_PORTE: Record<PorteAthena["regime"], string> = { ouverte: "143,191,122", accord: "255,176,58", fermee: "154,163,173" };

/** Décodage du nuage (10 octets par étoile, cf. athena-points.ts). */
export function decoderNuage(b64: string): Float32Array {
  const bin = atob(b64), n = bin.length / 10, o = new Float32Array(n * 7);
  const u = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
  const dv = new DataView(u.buffer);
  for (let i = 0; i < n; i++) {
    const k = i * 10;
    o[i * 7] = dv.getUint16(k, true) / 10; o[i * 7 + 1] = dv.getUint16(k + 2, true) / 10; o[i * 7 + 2] = dv.getInt16(k + 4, true) / 1000;
    o[i * 7 + 3] = dv.getUint8(k + 6) / 10; o[i * 7 + 4] = dv.getUint8(k + 7); o[i * 7 + 5] = dv.getUint8(k + 8); o[i * 7 + 6] = dv.getUint8(k + 9);
  }
  return o;
}

export const zBouclier = (px: number, py: number) => {
  const e = ((px - BOUCLIER.cx) / BOUCLIER.rx) ** 2 + ((py - BOUCLIER.cy) / BOUCLIER.ry) ** 2;
  return 0.06 + (px - BOUCLIER.cx) / BOUCLIER.rx * 0.10 + 0.05 * Math.sqrt(Math.max(0, 1 - e)) + 0.012;
};

/** Étoiles maîtresses : elles seules portent des données. Pure, testée. */
export function etoilesMaitresses(e: EtatAthena): { etoiles: Etoile[]; fils: [number, number][]; cible: number } {
  const etoiles: Etoile[] = [], fils: [number, number][] = [];
  const hs = (px: number, py: number, z: number, s: number, col: string, o: Partial<Etoile> = {}) => {
    etoiles.push({ x: (px - CX) / K, y: (CY - py) / K, z, s, col, ...o }); return etoiles.length - 1;
  };
  const anneau = (n: number, cx: number, cy: number, rx: number, ry: number, rot: number, col: string, lab: (i: number) => string, s: number) => {
    if (n <= 0) return;
    const ids: number[] = [];
    for (let i = 0; i < n; i++) { const a = rot + i / n * Math.PI * 2, px = cx + Math.cos(a) * rx, py = cy + Math.sin(a) * ry; ids.push(hs(px, py, zBouclier(px, py), s, col, { lab: lab(i) })); }
    for (let i = 0; i < n; i++) fils.push([ids[i], ids[(i + 1) % n]]);
  };
  const { regles, humaines, seules } = e.anneaux;
  anneau(regles, BOUCLIER.cx, BOUCLIER.cy, 115, 116, 0.1, "255,190,74", (i) => `règle ${i + 1} sur ${regles}`, 2.4);
  anneau(humaines, BOUCLIER.cx, BOUCLIER.cy, 98, 99, 0.3, "190,140,255", (i) => `toujours à toi · ${i + 1} sur ${humaines}`, 2.5);
  anneau(seules, BOUCLIER.cx, BOUCLIER.cy, 81, 82, 0.2, "143,191,122", (i) => `passe seule · ${i + 1} sur ${seules}`, 2.3);
  for (const [ex, ey] of YEUX_GORGONE) {
    const z = zBouclier(ex, ey) + 0.02;
    hs(ex, ey, z, 4.2, "255,60,50", { oeil: true, flare: true, lab: e.demande ? "œil de la Gorgone · une demande attend ta décision" : "œil de la Gorgone · rien n'attend" });
    for (let i = 0; i < 8; i++) { const a = i / 8 * Math.PI * 2; hs(ex + Math.cos(a) * 4.4, ey + Math.sin(a) * 2, z, 1.5, "255,60,50", { oeil: true }); }
  }
  const cible = hs(434, 630, zBouclier(434, 630) + 0.02, 1, "255,240,220", { cache: true });
  const pos: [number, number, number][] = [[374, 103, 0.18], [529, 132, 0.03], [243, 655, 0.02]];
  e.portes.forEach((p, k) => {
    const [px, py, z] = pos[k];
    hs(px, py, z, 4.8, COULEUR_PORTE[p.regime], { porte: k as 0 | 1 | 2, flare: true, lab: `${p.nom} — ${p.detail}` });
  });
  return { etoiles, fils, cible };
}

interface Scene { maj(e: EtatAthena): void; recentrer(sur: "figure" | "visage"): void; detruire(): void }

/** Monte la scène sur un canvas. `surEtiquette` reçoit le libellé de l'étoile touchée ou survolée (null sinon). */
export function creerScene(cv: HTMLCanvasElement, nuage: Float32Array, etat0: EtatAthena, surEtiquette: (l: string | null, x: number, y: number) => void): Scene {
  const cx = cv.getContext("2d")!;
  const police = getComputedStyle(cv).fontFamily || "system-ui";
  let W = 0, H = 0;
  const DPR = Math.min(2, window.devicePixelRatio || 1);
  const taille = () => { const r = cv.getBoundingClientRect(); W = r.width; H = r.height; cv.width = Math.max(1, W * DPR); cv.height = Math.max(1, H * DPR); cx.setTransform(DPR, 0, 0, DPR, 0, 0); };
  const ro = new ResizeObserver(taille); ro.observe(cv); taille();
  const mouvement = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const NP = nuage.length / 7;
  const MX = new Float32Array(NP), MY = new Float32Array(NP), MZ = new Float32Array(NP), SZ = new Float32Array(NP), AILE = new Float32Array(NP), PLUME = new Float32Array(NP);
  const CQ = new Uint8Array(NP), CC = new Uint8Array(NP * 3);
  for (let i = 0; i < NP; i++) {
    const x = nuage[i * 7], y = nuage[i * 7 + 1], r = nuage[i * 7 + 4], g = nuage[i * 7 + 5], b = nuage[i * 7 + 6];
    MX[i] = (x - CX) / K; MY[i] = (CY - y) / K; MZ[i] = nuage[i * 7 + 2]; SZ[i] = nuage[i * 7 + 3];
    CC[i * 3] = r; CC[i * 3 + 1] = g; CC[i * 3 + 2] = b; CQ[i] = (r >> 6) * 16 + (g >> 6) * 4 + (b >> 6);
    if (x > 440 && x < 640 && y > 40 && y < 130) AILE[i] = Math.min(1, Math.abs(x - 529) / 95);
    if (y < 95 && x > 335 && x < 410) PLUME[i] = (95 - y) / 75;
  }
  const QS: string[] = [];
  for (let r = 0; r < 4; r++) for (let g = 0; g < 4; g++) for (let b = 0; b < 4; b++) QS.push(`rgb(${r * 64 + 32},${g * 64 + 32},${b * 64 + 32})`);
  /* fils fins : le plus proche voisin de chaque étoile */
  const EA: number[] = [], EB: number[] = [];
  {
    const C = 7, G = new Map<number, number[]>();
    const cle = (a: number, b: number) => a * 1000 + b;
    for (let i = 0; i < NP; i++) { const k = cle((nuage[i * 7] / C) | 0, (nuage[i * 7 + 1] / C) | 0); const l = G.get(k); if (l) l.push(i); else G.set(k, [i]); }
    for (let i = 0; i < NP; i++) {
      const x = nuage[i * 7], y = nuage[i * 7 + 1], c0 = (x / C) | 0, c1 = (y / C) | 0;
      let best = -1, bd = 9;
      for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) {
        const l = G.get(cle(c0 + a, c1 + b)); if (!l) continue;
        for (const j of l) { if (j <= i) continue; const d = Math.hypot(x - nuage[j * 7], y - nuage[j * 7 + 1], (MZ[i] - MZ[j]) * K); if (d < bd) { bd = d; best = j; } }
      }
      if (best >= 0) { EA.push(i); EB.push(best); }
    }
  }
  const NE = EA.length;
  let etat = etat0, M = etoilesMaitresses(etat0);
  const fond = Array.from({ length: 260 }, (_, i) => {
    const r = (k: number) => { const v = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453; return v - Math.floor(v); };
    const bande = r(1) < 0.45, t = r(2) * 2 - 1;
    return { x: bande ? t * 1.7 + (r(3) - 0.5) * 0.35 : (r(4) * 2 - 1) * 1.7, y: bande ? -t * 1.1 + (r(5) - 0.5) * 0.35 : (r(6) * 2 - 1) * 1.3, z: -0.5 - r(7) * 1.1, s: 0.5 + r(8) * 1.1, p: r(9) * 6.28 };
  });
  const SX = new Float32Array(NP), SY = new Float32Array(NP), SF = new Float32Array(NP), BIN = new Uint8Array(NP);
  const CNT = new Int32Array(6 * 64 + 1), ORD = new Int32Array(NP);
  let yaw = 0, pit = -0.06, ty = 0, tp = -0.06, survol = false, focus = false, zoom = 1, zt = 1, panX = 0, panY = 0, ptx = 0, pty = 0;
  let glisse: { x: number; y: number; yaw: number; pit: number } | null = null, pince: { d: number; z: number; mx: number; my: number; px: number; py: number } | null = null, deplace = 0;
  const doigts = new Map<number, { x: number; y: number }>();
  let projMaitresses: [number, number, number, number][] = [];
  let raf = 0, filante: { x: number; y: number; t: number } | null = null;
  // L'étoile filante n'est qu'un décor : une graine fixe et un générateur congruentiel suffisent, et aucune valeur
  // affichée ne naît de `Math.random()` (garde-fou `test_le_frontend_ne_fabrique_pas_de_compteurs`).
  let graineDecor = 0x9e3779b9;
  const aleaDecor = () => { graineDecor = (Math.imul(graineDecor, 1664525) + 1013904223) >>> 0; return graineDecor / 2 ** 32; };
  const t0 = performance.now();

  const dessine = (now: number) => {
    const t = (now - t0) / 1000;
    if (!glisse && mouvement && !survol) { ty = Math.sin(t * 0.32) * 0.22; tp = -0.06 + Math.sin(t * 0.21) * 0.05; }
    if (!glisse) { yaw += (ty - yaw) * 0.05; pit += (tp - pit) * 0.05; }
    zoom += (zt - zoom) * 0.09; panX += (ptx - panX) * 0.09; panY += (pty - panY) * 0.09;
    const c = Math.cos(yaw), s = Math.sin(yaw), c2 = Math.cos(pit), s2 = Math.sin(pit);
    const grand = H > 800, sc0 = Math.min(H * (grand ? 0.44 : 0.4), W * 0.66), sc = sc0 * zoom, decY = grand ? 14 : 10;
    const ox = W / 2 + panX, oy = H / 2 + decY + panY;
    const prj = (x: number, y: number, z: number): [number, number, number, number] => {
      const x1 = x * c + z * s; let z1 = -x * s + z * c; const y1 = y * c2 - z1 * s2; z1 = y * s2 + z1 * c2; const f = CAM / (CAM - z1);
      return [ox + x1 * sc * f, oy - y1 * sc * f, z1, f];
    };
    if (focus) { zt = grand ? 4.4 : 3.4; const p = prj(TETE[0], TETE[1], 0.2); ptx = panX + (W / 2 - p[0]); pty = panY + (H / 2 - p[1]); }
    cx.globalCompositeOperation = "source-over"; cx.globalAlpha = 1; cx.clearRect(0, 0, W, H);
    const neb = (x: number, y: number, r: number, col: string, a: number) => { const g = cx.createRadialGradient(x, y, 0, x, y, r); g.addColorStop(0, `rgba(${col},${a})`); g.addColorStop(1, `rgba(${col},0)`); cx.fillStyle = g; cx.fillRect(0, 0, W, H); };
    const m = Math.min(W, H);
    neb(W * 0.5 + Math.sin(t * 0.1) * 20, H * 0.62, m * 0.6, "255,106,38", 0.12); neb(W * 0.2, H * 0.25, m * 0.5, "120,60,160", 0.07); neb(W * 0.82, H * 0.2, m * 0.45, "60,110,170", 0.06);
    for (const b of fond) {
      const x = b.x * c + b.z * s, z = -b.x * s + b.z * c, f = CAM / (CAM - z), X = W / 2 + panX * 0.3 + x * sc0 * f * (0.6 + 0.4 * zoom), Y = H / 2 + decY + panY * 0.3 - b.y * sc0 * f * (0.6 + 0.4 * zoom);
      if (X < 0 || X > W || Y < 0 || Y > H) continue;
      cx.fillStyle = `rgba(255,238,222,${0.25 + 0.35 * (0.5 + 0.5 * Math.sin(t * 1.3 + b.p))})`; cx.beginPath(); cx.arc(X, Y, b.s * 0.8, 0, 6.29); cx.fill();
    }
    CNT.fill(0);
    for (let i = 0; i < NP; i++) {
      let x = MX[i], y = MY[i], z = MZ[i];
      if (mouvement) { if (AILE[i]) { y += Math.sin(t * 3.2) * 0.045 * AILE[i]; z += Math.cos(t * 3.2) * 0.05 * AILE[i]; } if (PLUME[i]) x += Math.sin(t * 1.6 + PLUME[i] * 2) * 0.012 * PLUME[i]; }
      const x1 = x * c + z * s; let z1 = -x * s + z * c; const y1 = y * c2 - z1 * s2; z1 = y * s2 + z1 * c2; const f = CAM / (CAM - z1);
      SX[i] = ox + x1 * sc * f; SY[i] = oy - y1 * sc * f; SF[i] = f;
      let b = ((z1 + 0.45) / 0.9 * 6) | 0; b = b < 0 ? 0 : b > 5 ? 5 : b; BIN[i] = b; CNT[b * 64 + CQ[i] + 1]++;
    }
    for (let k = 1; k <= 6 * 64; k++) CNT[k] += CNT[k - 1];
    const POS = CNT.slice(); for (let i = 0; i < NP; i++) ORD[POS[BIN[i] * 64 + CQ[i]]++] = i;
    cx.globalCompositeOperation = "lighter"; cx.lineWidth = 0.6;
    for (let b = 0; b < 6; b++) {
      cx.strokeStyle = `rgba(255,214,170,${0.035 + b * 0.02})`; cx.beginPath();
      for (let e = 0; e < NE; e++) { if (BIN[EA[e]] !== b) continue; cx.moveTo(SX[EA[e]], SY[EA[e]]); cx.lineTo(SX[EB[e]], SY[EB[e]]); }
      cx.stroke();
    }
    const zs = Math.pow(zoom, 0.3); let idx = 0;
    for (let b = 0; b < 6; b++) {
      cx.globalAlpha = (0.42 + b * 0.09) * (mouvement ? 0.92 + 0.08 * Math.sin(t * 1.4 + b) : 1);
      for (let q = 0; q < 64; q++) {
        const n = CNT[b * 64 + q + 1] - CNT[b * 64 + q]; if (!n) continue;
        cx.fillStyle = QS[q];
        for (let k = 0; k < n; k++) { const i = ORD[idx++], sz = Math.max(0.9, SZ[i] * SF[i] * zs * sc0 / 400 * 1.25); cx.fillRect(SX[i] - sz / 2, SY[i] - sz / 2, sz, sz); }
      }
    }
    cx.globalAlpha = 0.5;
    for (let i = 0; i < NP; i += 2) { if (SZ[i] < 1.4) continue; const sz = Math.max(0.9, SZ[i] * SF[i] * zs * sc0 / 400 * 1.1); cx.fillStyle = `rgb(${CC[i * 3]},${CC[i * 3 + 1]},${CC[i * 3 + 2]})`; cx.fillRect(SX[i] - sz / 2, SY[i] - sz / 2, sz, sz); }
    cx.globalAlpha = 1;
    /* étoiles maîtresses */
    projMaitresses = M.etoiles.map((h) => prj(h.x, h.y, h.z));
    const hp = projMaitresses;
    cx.globalCompositeOperation = "source-over"; cx.lineWidth = 0.7;
    for (const [a, b] of M.fils) { const A = hp[a], B = hp[b]; cx.strokeStyle = `rgba(${M.etoiles[a].col},${0.12 + 0.3 * ((A[2] + B[2]) / 2 + 0.4)})`; cx.beginPath(); cx.moveTo(A[0], A[1]); cx.lineTo(B[0], B[1]); cx.stroke(); }
    M.etoiles.forEach((h, i) => {
      if (h.porte === undefined) return;
      const A = hp[i], B = hp[M.cible], p = etat.portes[h.porte], ouverte = p.regime === "ouverte";
      cx.beginPath(); cx.moveTo(A[0], A[1]); cx.lineTo(B[0], B[1]);
      cx.strokeStyle = `rgba(${COULEUR_PORTE[p.regime]},${ouverte ? 0.75 : 0.3})`; cx.lineWidth = 1.1;
      cx.setLineDash(ouverte ? [3, 8] : [1, 7]); cx.lineDashOffset = ouverte && mouvement ? -t * 16 : 0; cx.stroke(); cx.setLineDash([]);
    });
    cx.globalCompositeOperation = "lighter";
    M.etoiles.forEach((h, i) => {
      if (h.cache) return;
      const q = hp[i]; let col = h.col, s = h.s * q[3] * (sc0 / 330) * 0.8 * Math.pow(zoom, 0.35), al = Math.max(0.45, Math.min(1, 0.6 + q[2] * 1.2));
      if (h.oeil) { const k = etat.demande ? 0.5 + 0.5 * Math.sin(t * 6) : 0.5 + 0.5 * Math.sin(t * 2); s *= 1 + (etat.demande ? 0.7 : 0.18) * k; if (!etat.demande) al *= 0.55; col = "255,60,50"; }
      else if (mouvement) al *= 0.82 + 0.18 * Math.sin(t * 1.7 + i * 1.9);
      const gr = s * (h.flare ? 6 : 4), gl = cx.createRadialGradient(q[0], q[1], 0, q[0], q[1], gr);
      gl.addColorStop(0, `rgba(${col},${0.6 * al})`); gl.addColorStop(1, `rgba(${col},0)`); cx.fillStyle = gl; cx.beginPath(); cx.arc(q[0], q[1], gr, 0, 6.29); cx.fill();
      cx.fillStyle = `rgba(255,250,240,${al})`; cx.beginPath(); cx.arc(q[0], q[1], Math.max(0.9, s * 0.45), 0, 6.29); cx.fill();
      if (h.flare) { const L = s * 7 * (0.8 + 0.2 * Math.sin(t * 2 + i)); cx.strokeStyle = `rgba(${col},${0.55 * al})`; cx.lineWidth = 0.8; cx.beginPath(); cx.moveTo(q[0] - L, q[1]); cx.lineTo(q[0] + L, q[1]); cx.moveTo(q[0], q[1] - L); cx.lineTo(q[0], q[1] + L); cx.stroke(); }
    });
    cx.globalCompositeOperation = "source-over";
    M.etoiles.forEach((h, i) => {
      if (h.porte === undefined) return;
      const q = hp[i], p = etat.portes[h.porte], s = h.s * q[3] * (sc0 / 330) * 0.8 * Math.pow(zoom, 0.35);
      cx.strokeStyle = `rgba(${COULEUR_PORTE[p.regime]},.85)`; cx.lineWidth = 1; cx.beginPath(); cx.arc(q[0], q[1], s * 1.9, 0, 6.29); cx.stroke();
      /* chacune dans un vide de la figure : à gauche du casque, sous la chouette, à gauche de la lance */
      const gauche = h.porte === 1, dx = gauche ? -26 : -14, dy = h.porte === 1 ? 26 : h.porte === 0 ? -20 : 0;
      cx.textAlign = gauche ? "left" : "right"; cx.font = `600 14px ${police}`; cx.fillStyle = "rgba(255,244,236,.95)"; cx.fillText(p.nom, q[0] + dx, q[1] + dy + 4);
      cx.font = `13px ${police}`; cx.fillStyle = "rgba(168,153,143,.95)"; cx.fillText(p.detail, q[0] + dx, q[1] + dy + 21);
    });
    if (mouvement) {
      if (!filante && aleaDecor() < 0.004) filante = { x: W * (0.1 + aleaDecor() * 0.5), y: H * 0.08, t: 0 };
      if (filante) {
        filante.t += 0.02; const x = filante.x + filante.t * W * 0.45, y = filante.y + filante.t * H * 0.22, g = cx.createLinearGradient(x, y, x - 70, y - 35);
        g.addColorStop(0, "rgba(255,244,230,.9)"); g.addColorStop(1, "rgba(255,190,74,0)"); cx.strokeStyle = g; cx.lineWidth = 1.4; cx.beginPath(); cx.moveTo(x, y); cx.lineTo(x - 70, y - 35); cx.stroke();
        if (filante.t > 1) filante = null;
      }
    }
    raf = requestAnimationFrame(dessine);
  };
  raf = requestAnimationFrame(dessine);

  const proche = (mx: number, my: number, rayon: number) => {
    let best = -1, bd = rayon;
    M.etoiles.forEach((h, i) => { if (!h.lab) return; const p = projMaitresses[i]; if (!p) return; const d = Math.hypot(p[0] - mx, p[1] - my); if (d < bd) { bd = d; best = i; } });
    return best;
  };
  const local = (e: PointerEvent | WheelEvent) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] as const; };
  const bas = (e: PointerEvent) => {
    cv.setPointerCapture(e.pointerId); doigts.set(e.pointerId, { x: e.clientX, y: e.clientY }); focus = false; deplace = 0; survol = true;
    if (doigts.size === 1) glisse = { x: e.clientX, y: e.clientY, yaw, pit };
    else { glisse = null; const [a, b] = [...doigts.values()]; pince = { d: Math.hypot(a.x - b.x, a.y - b.y), z: zt, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, px: ptx, py: pty }; }
  };
  const bouge = (e: PointerEvent) => {
    const [mx, my] = local(e);
    if (!doigts.has(e.pointerId)) {
      if (e.pointerType !== "mouse") return;
      survol = true; ty = (mx / W - 0.5) * 0.7; tp = -0.06 + (my / H - 0.5) * 0.3;
      const i = proche(mx, my, 13); surEtiquette(i >= 0 ? M.etoiles[i].lab ?? null : null, mx, my); return;
    }
    doigts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (doigts.size >= 2 && pince) {
      const [a, b] = [...doigts.values()], d = Math.hypot(a.x - b.x, a.y - b.y), z2 = Math.max(1, Math.min(6, pince.z * d / pince.d)), k = z2 / pince.z;
      const r = cv.getBoundingClientRect();
      ptx = (a.x + b.x) / 2 - r.left - W / 2 - (pince.mx - r.left - W / 2 - pince.px) * k; pty = (a.y + b.y) / 2 - r.top - H / 2 - (pince.my - r.top - H / 2 - pince.py) * k;
      zt = z2; if (zt <= 1.01) { ptx = 0; pty = 0; } panX = ptx; panY = pty; zoom = zt; return;
    }
    if (glisse) { const dx = e.clientX - glisse.x, dy = e.clientY - glisse.y; deplace = Math.max(deplace, Math.hypot(dx, dy)); yaw = glisse.yaw + dx * 0.009; pit = Math.max(-0.9, Math.min(0.9, glisse.pit + dy * 0.006)); }
  };
  const haut = (e: PointerEvent) => {
    doigts.delete(e.pointerId); if (doigts.size < 2) pince = null;
    if (doigts.size === 0) {
      ty = yaw; tp = pit;
      if (glisse && deplace < 6) { const [mx, my] = local(e); const i = proche(mx, my, 26); surEtiquette(i >= 0 ? M.etoiles[i].lab ?? null : null, mx, my); }
      glisse = null; if (e.pointerType !== "mouse") setTimeout(() => { if (!doigts.size) survol = false; }, 2500);
    } else if (doigts.size === 1) { const [a] = [...doigts.values()]; glisse = { x: a.x, y: a.y, yaw, pit }; }
  };
  const sort = () => { survol = false; surEtiquette(null, 0, 0); };
  const molette = (e: WheelEvent) => {
    e.preventDefault(); focus = false; const [x, y] = local(e), mx = x - W / 2, my = y - H / 2;
    const z2 = Math.max(1, Math.min(6, zt * (e.deltaY < 0 ? 1.2 : 1 / 1.2))), k = z2 / zt; ptx = mx - (mx - ptx) * k; pty = my - (my - pty) * k; zt = z2; if (zt === 1) { ptx = 0; pty = 0; }
  };
  cv.addEventListener("pointerdown", bas); cv.addEventListener("pointermove", bouge); cv.addEventListener("pointerup", haut); cv.addEventListener("pointercancel", haut);
  cv.addEventListener("pointerleave", sort); cv.addEventListener("wheel", molette, { passive: false });

  return {
    maj(e) { etat = e; M = etoilesMaitresses(e); },
    recentrer(sur) { if (sur === "visage") focus = true; else { focus = false; zt = 1; ptx = 0; pty = 0; } },
    detruire() {
      cancelAnimationFrame(raf); ro.disconnect();
      cv.removeEventListener("pointerdown", bas); cv.removeEventListener("pointermove", bouge); cv.removeEventListener("pointerup", haut); cv.removeEventListener("pointercancel", haut);
      cv.removeEventListener("pointerleave", sort); cv.removeEventListener("wheel", molette);
    },
  };
}
