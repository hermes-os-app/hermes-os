"use client";

import { useEffect, useRef } from "react";
import {
  GRADUATIONS, RMAX, RMIN, RSANS, angle, eclat, epaisseur, gaussDe, hache, melange, projeter, rayonDe, teinte, xAge,
  type Camera, type P3, type Palette, type Projete, type RGB,
} from "./moteur";

/** `fantome` : un souvenir périmé, gardé pour l'historique ; il ne compte pas dans ce que l'agent rappelle. */
export type Astre = { id: string; label: string; bras: number; ageH: number | null; fantome?: boolean };
export type Lien = { source: string; target: string };

export type Props = {
  astres: Astre[];
  bras: { libelle: string }[];
  liens: Lien[];
  choisi: string | null;
  survol: string | null;
  /** Fenêtre du spectrographe sur l'axe du temps (0..1), ou `null`. */
  fenetre: [number, number] | null;
  effets: boolean;
  /** Lentille de rappel : id → score 0..1 de ce que `memory_search` rendrait ; `null` = éteinte. */
  lentille?: Map<string, number> | null;
  /** L'étoile « Toi » : le profil que l'agent tient (USER.md), jumelle bleutée du cœur. */
  toi?: boolean;
  onChoisir: (id: string | null) => void;
  /** Anneau des familles (même ordre que `bras`) : un arc par famille, dans le plan du disque, au bout de son bras.
   *  Sa longueur suit le volume ; une famille masquée reste en filigrane. Les libellés sont du HTML posé par l'appelant. */
  anneau?: { n: number; eteint: boolean }[];
  /** Appelé à chaque image : où sont l'astre choisi et les ancres des libellés de l'anneau, en pixels de la toile.
   *  L'appelant y pose ses éléments par référence, sans rendu React à 30 images par seconde. */
  cadre?: (c: Cadre) => void;
};

/** Une teinte par famille, toutes tirées du thème (braise, or, texte vif) : la même dans l'anneau et dans les libellés. */
export function couleursFamilles(P: Palette): RGB[] {
  return [P.braise, P.or, P.blanc, melange(P.or, P.blanc, 0.55), melange(P.braise, P.or, 0.5)];
}

export type Ancre = { X: number; Y: number; cote: -1 | 0 | 1; devant: boolean; /** Opacité voulue ; à défaut, `devant` décide. */ a?: number };
export type Cadre = { choisi: { X: number; Y: number } | null; etiquettes: Ancre[]; largeur: number; hauteur: number };

/** Une image toutes les ~33 ms suffit à une rotation lente et laisse le processeur à l'inférence. */
const PAS_MS = 33;

const rgba = (c: RGB, a: number) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

/** Lit une variable de couleur du thème, quelle que soit sa forme (hex, color-mix…). */
function couleurCss(nom: string, repli: RGB): RGB {
  if (typeof document === "undefined") return repli;
  const v = getComputedStyle(document.documentElement).getPropertyValue(nom).trim();
  const c = document.createElement("canvas").getContext("2d");
  if (!v || !c) return repli;
  c.fillStyle = v;
  c.fillRect(0, 0, 1, 1);
  const d = c.getImageData(0, 0, 1, 1).data;
  return [d[0], d[1], d[2]];
}

export function palette(): Palette {
  const fond = couleurCss("--hermes-bg", [13, 9, 8]), texte = couleurCss("--hermes-text", [230, 216, 207]);
  return {
    fond, texte, braise: couleurCss("--hermes-sodium", [255, 106, 38]), or: couleurCss("--hermes-gold", [255, 176, 58]),
    blanc: couleurCss("--hermes-text-bright", [255, 244, 236]), cendre: melange(fond, texte, 0.4), froid: melange(fond, texte, 0.22),
  };
}

function sprite(c: RGB, doux: number): HTMLCanvasElement {
  const o = document.createElement("canvas");
  o.width = o.height = 64;
  const g = o.getContext("2d");
  if (g) {
    const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, rgba(c, 1)); gr.addColorStop(doux, rgba(c, 0.3)); gr.addColorStop(1, rgba(c, 0));
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
  }
  return o;
}

/** Le décor (poussière, bulbe, halo, ciel) : déterministe, sans donnée. */
function decor(nbBras: number) {
  let s = 7;
  const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
  const g = () => (rnd() + rnd() + rnd() - 1.5) / 1.5;
  const poussiere = Array.from({ length: 2400 }, (_, i) => {
    const r = RMIN + Math.pow(rnd(), 0.8) * (RMAX + 40 - RMIN);
    return { bras: i % nbBras, r, o: g() * (0.28 + 18 / r), y: g() * (14 + 72 * Math.exp(-r / 100)), w: rnd() };
  });
  const bandes = Array.from({ length: 500 }, (_, i) => ({ bras: i % nbBras, r: RMIN + 30 + rnd() * (RMAX - RMIN), o: -0.26 + g() * 0.05, y: g() * 3, w: rnd() }));
  const sphere = (n: number, rmin: number, rmax: number, p: number, aplat: number) => Array.from({ length: n }, () => {
    const u = rnd() * 2 - 1, a = rnd() * 6.283, q = Math.sqrt(1 - u * u), R = rmin + Math.pow(rnd(), p) * (rmax - rmin);
    return { x: Math.cos(a) * q * R, y: u * R * aplat, z: Math.sin(a) * q * R, w: rnd(), R };
  });
  const ciel = Array.from({ length: 800 }, () => ({ u: rnd(), v: rnd(), l: (rnd() * 3) | 0, b: rnd(), tw: rnd() * 6 }));
  return { poussiere, bandes, bulbe: sphere(1800, 2, 190, 2.4, 0.72), halo: sphere(1200, 140, 460, 0.7, 0.78), ciel };
}

export function Galaxie(props: Props) {
  const cv = useRef<HTMLCanvasElement>(null);
  const etat = useRef(props);
  etat.current = props;
  const projetes = useRef<{ id: string; p: Projete }[]>([]);

  useEffect(() => {
    const canevas = cv.current;
    const g = canevas?.getContext("2d");
    if (!canevas || !g) return;
    const P = palette();
    const SP = { braise: sprite(P.braise, 0.25), or: sprite(P.or, 0.2), blanc: sprite(P.blanc, 0.12), froid: sprite(P.froid, 0.4), noir: sprite([0, 0, 0], 0.5) };
    const D = decor(Math.max(1, etat.current.bras.length));
    const reduit = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const cam: Camera & { vr: number; vt: number } = { rot: 0, tilt: 0.58, zoom: 1, vr: 0, vt: 0 };
    let W = 0, H = 0, spin = 0, id = 0, dernier = 0, glisse: { x: number; y: number; d: number } | null = null;
    const pointeurs = new Map<number, [number, number]>();
    let pince = 0;

    const ajuster = () => {
      const d = Math.min(2, window.devicePixelRatio || 1);
      W = canevas.clientWidth; H = canevas.clientHeight;
      canevas.width = W * d; canevas.height = H * d;
      g.setTransform(d, 0, 0, d, 0, 0);
    };
    ajuster();
    const ro = new ResizeObserver(ajuster);
    ro.observe(canevas);

    const pos = (bras: number, r: number, off: number, y: number): P3 => {
      const a = angle(bras, Math.max(1, etat.current.bras.length), r, off, spin);
      return { x: Math.cos(a) * r, y, z: Math.sin(a) * r };
    };
    const pr = (p: P3) => projeter(p, cam, W, H);

    const dessiner = (t: number) => {
      const { astres, bras, liens, choisi, survol, fenetre, effets, lentille, toi } = etat.current;
      const nb = Math.max(1, bras.length);
      g.globalCompositeOperation = "source-over";
      g.fillStyle = effets ? "rgba(0,0,0,.35)" : "#000";
      g.fillRect(0, 0, W, H);
      const vg = g.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.hypot(W, H) / 1.7);
      vg.addColorStop(0, rgba(melange(P.fond, P.braise, 0.05), 0.5)); vg.addColorStop(1, "rgba(0,0,0,.6)");
      g.fillStyle = vg; g.fillRect(0, 0, W, H);
      for (const c of D.ciel) {
        const par = [0.12, 0.3, 0.55][c.l], x = (((c.u * W * 1.4 - cam.rot * 70 * par) % (W * 1.4)) + W * 1.4) % (W * 1.4) - W * 0.2;
        g.fillStyle = rgba(c.b > 0.93 ? P.or : P.blanc, (0.12 + c.b * 0.45) * (effets ? 0.75 + 0.25 * Math.sin(t * 1.2 + c.tw) : 1));
        g.fillRect(x, c.v * H + (cam.tilt - 0.58) * 90 * par, 0.8, 0.8);
      }
      const coeur = pr({ x: 0, y: 0, z: 0 });
      let versToi: Projete | null = null;

      // Graduations du temps, et l'anneau des nœuds sans date.
      g.lineWidth = 0.7;
      for (const [h, lb] of [...GRADUATIONS, [-1, "sans date"] as [number, string]]) {
        const R = h < 0 ? RSANS : rayonDe(h);
        g.strokeStyle = rgba(P.texte, h === 24 ? 0.16 : 0.08); g.setLineDash(h === 24 ? [] : [2, 5]); g.beginPath();
        for (let i = 0; i <= 96; i++) { const a = (i / 96) * 6.2832, q = pr({ x: Math.cos(a) * R, y: 0, z: Math.sin(a) * R }); if (i) g.lineTo(q.X, q.Y); else g.moveTo(q.X, q.Y); }
        g.stroke();
        const q = pr({ x: 0, y: 0, z: -R });
        g.font = "10px ui-monospace,monospace"; g.textAlign = "center"; g.fillStyle = rgba(P.texte, 0.4); g.fillText(lb, q.X, q.Y - 4);
      }
      g.setLineDash([]);

      g.globalCompositeOperation = effets ? "lighter" : "source-over";
      for (const d of D.halo) { const p = pr(d); g.globalAlpha = 0.15 + d.w * 0.3; g.fillStyle = rgba(d.w > 0.9 ? P.or : P.blanc, 1); g.fillRect(p.X, p.Y, 0.7, 0.7); }
      for (const d of D.poussiere) {
        const p = pr(pos(d.bras % nb, d.r, d.o, d.y));
        if (effets) { const R = 13 * p.k * (0.5 + d.w); g.globalAlpha = 0.06 * (1.3 - (d.r / RMAX) * 0.7) * (d.r < 110 ? 0.6 : 1); g.drawImage(d.w > 0.94 ? SP.braise : SP.froid, p.X - R, p.Y - R, R * 2, R * 2); }
        g.globalAlpha = 0.2 + d.w * 0.4; g.fillStyle = rgba(d.w > 0.92 ? P.or : P.blanc, 1); g.fillRect(p.X, p.Y, 0.8, 0.8);
      }
      g.globalAlpha = 1;
      if (effets) {
        g.globalCompositeOperation = "source-over";
        for (const d of D.bandes) { const p = pr(pos(d.bras % nb, d.r, d.o, d.y)), R = 10 * p.k * (0.6 + d.w); g.globalAlpha = 0.16; g.drawImage(SP.noir, p.X - R, p.Y - R, R * 2, R * 2); }
        g.globalAlpha = 1; g.globalCompositeOperation = "lighter";
      }
      // Le cœur, Hermes Agent : un bulbe d'étoiles en volume.
      const respire = 1 + (effets ? 0.06 * Math.sin(t * 0.9) : 0);
      for (const [R0, a, sp] of [[320, 0.14, SP.braise], [180, 0.2, SP.or], [80, 0.32, SP.blanc], [30, 0.6, SP.blanc]] as const) {
        const R = R0 * coeur.k * respire; g.globalAlpha = a * (R0 < 100 ? 0.12 : 0.35); // cœur atténué à la demande de l'opérateur (2026-11-14)
        g.drawImage(sp, coeur.X - R, coeur.Y - R * 0.72, R * 2, R * 1.44);
      }
      const cb = Math.cos(spin * 1.6), sb = Math.sin(spin * 1.6);
      for (const b of D.bulbe) {
        const p = pr({ x: b.x * cb - b.z * sb, y: b.y, z: b.x * sb + b.z * cb });
        g.globalAlpha = (0.25 + b.w * 0.5) * Math.min(1, 1.25 - b.R / 190) * (b.R < 60 ? 0.3 : 0.7);
        g.fillStyle = rgba(b.R < 45 ? P.blanc : b.w > 0.6 ? P.or : P.braise, 1);
        const z = (b.R < 35 ? 1.4 : 0.9) * Math.min(1.6, p.k); g.fillRect(p.X, p.Y, z, z);
      }
      g.globalAlpha = 1;

      // Les astres.
      const proj = astres.map((a) => {
        const r = rayonDe(a.ageH), off = gaussDe(a.id) * 0.22, y = gaussDe(a.id + "y") * epaisseur(r);
        return { a, p: pr(pos(a.bras % nb, r, off, y)) };
      });
      projetes.current = proj.map(({ a, p }) => ({ id: a.id, p }));
      const parId = new Map(proj.map((e) => [e.a.id, e]));
      const voisins = new Set<string>();
      if (choisi) for (const l of liens) { if (l.source === choisi) voisins.add(l.target); else if (l.target === choisi) voisins.add(l.source); }

      // Liens : seulement ceux de l'astre choisi, en arcs au-dessus du disque.
      const c0 = choisi ? astres.find((a) => a.id === choisi) : undefined;
      if (c0) {
        const ra = rayonDe(c0.ageH), A = pos(c0.bras % nb, ra, gaussDe(c0.id) * 0.22, gaussDe(c0.id + "y") * epaisseur(ra));
        let i = 0;
        for (const vid of voisins) {
          const v = parId.get(vid)?.a;
          if (!v) continue;
          const rb = rayonDe(v.ageH), B = pos(v.bras % nb, rb, gaussDe(v.id) * 0.22, gaussDe(v.id + "y") * epaisseur(rb));
          const d = Math.hypot(A.x - B.x, A.z - B.z), M = { x: (A.x + B.x) / 2, y: (A.y + B.y) / 2 - 20 - d * 0.45, z: (A.z + B.z) / 2 };
          const pts: Projete[] = [];
          for (let k = 0; k <= 24; k++) { const u = k / 24, w = (1 - u) ** 2, w1 = 2 * u * (1 - u), w2 = u * u; pts.push(pr({ x: A.x * w + M.x * w1 + B.x * w2, y: A.y * w + M.y * w1 + B.y * w2, z: A.z * w + M.z * w1 + B.z * w2 })); }
          g.strokeStyle = rgba(teinte(Math.max(0.4, eclat(v.ageH)), P), 0.55); g.lineWidth = 1; g.beginPath();
          pts.forEach((q, k) => (k ? g.lineTo(q.X, q.Y) : g.moveTo(q.X, q.Y))); g.stroke();
          if (effets) { const q = pts[Math.floor(((t * 0.45 + i * 0.17) % 1) * 24)]; g.globalAlpha = 0.9; g.drawImage(SP.blanc, q.X - 6, q.Y - 6, 12, 12); g.globalAlpha = 1; }
          i++;
        }
      }
      proj.sort((x, y) => y.p.z - x.p.z);
      for (const { a, p } of proj) {
        const b = eclat(a.ageH);
        const hors = fenetre && a.ageH !== null ? (xAge(a.ageH) < Math.min(...fenetre) || xAge(a.ageH) > Math.max(...fenetre)) : !!fenetre;
        const ls = lentille?.get(a.id);
        const dim = (choisi && a.id !== choisi && !voisins.has(a.id) ? 0.18 : 1) * (hors ? 0.1 : 1) * (lentille && ls === undefined ? 0.07 : 1);
        const tw = effets ? 0.85 + 0.15 * Math.sin(t * (1.5 + b * 3) + hache(a.id) * 6) : 1;
        const base = (0.8 + b * 1.8) * p.k, c = teinte(b, P);
        if (a.fantome) { g.globalAlpha = 0.5 * dim; g.strokeStyle = rgba(P.blanc, 0.45); g.lineWidth = 0.6; g.setLineDash([2, 3]); g.beginPath(); g.arc(p.X, p.Y, base + 2.5, 0, 7); g.stroke(); g.setLineDash([]); continue; }
        if (effets && b > 0.05) { const R = base * (3 + b * b * 14) * 0.8; g.globalAlpha = Math.min(1, 0.15 + b * b * 0.8) * tw * dim * 0.6; g.drawImage(b > 0.66 ? SP.blanc : b > 0.33 ? SP.or : SP.braise, p.X - R, p.Y - R, R * 2, R * 2); }
        g.globalAlpha = (a.ageH === null ? 0.3 : 0.35 + b * 0.65) * tw * dim; g.fillStyle = rgba(c, 1);
        g.beginPath(); g.arc(p.X, p.Y, base, 0, 7); g.fill();
        if (effets && b > 0.6 && dim === 1) {
          const L = base * (3 + b * 7); g.globalAlpha = (b - 0.6) * 1.6 * tw * 0.65; g.strokeStyle = rgba(P.blanc, 1); g.lineWidth = 0.5;
          g.beginPath(); g.moveTo(p.X - L, p.Y); g.lineTo(p.X + L, p.Y); g.moveTo(p.X, p.Y - L * 0.6); g.lineTo(p.X, p.Y + L * 0.6); g.stroke();
        }
        if (a.id === survol || voisins.has(a.id)) { g.globalAlpha = 0.7; g.strokeStyle = rgba(P.or, 0.7); g.lineWidth = 0.6; g.beginPath(); g.arc(p.X, p.Y, base + 4, 0, 7); g.stroke(); }
        if (ls !== undefined) { g.globalAlpha = 0.45 + ls * 0.5; g.strokeStyle = rgba(P.or, 1); g.lineWidth = 0.8 + ls * 1.6; g.beginPath(); g.arc(p.X, p.Y, base + 4 + ls * 9, 0, 7); g.stroke(); }
        if (a.id === choisi) { g.globalAlpha = 1; g.strokeStyle = rgba(P.blanc, 0.85); g.lineWidth = 0.8; g.beginPath(); g.arc(p.X, p.Y, base + 7, 0, 7); g.stroke(); }
      }
      if (toi) {
        const q = pr({ x: 46, y: -38, z: -30 }), R = 14 * q.k;
        g.globalAlpha = choisi === "toi" ? 0.9 : 0.4; g.drawImage(SP.blanc, q.X - R, q.Y - R, R * 2, R * 2);
        g.globalAlpha = 0.85; g.strokeStyle = rgba(P.blanc, 1); g.lineWidth = 1; g.beginPath(); g.arc(q.X, q.Y, 5 * q.k + (choisi === "toi" ? 3 : 0), 0, 7); g.stroke();
        projetes.current.push({ id: "toi", p: q });
        versToi = q;
      }
      g.globalAlpha = 1; g.globalCompositeOperation = "source-over";

      // Zoom sémantique : les bras de loin, les astres brillants de près.
      g.shadowColor = "rgba(0,0,0,.95)"; g.shadowBlur = 8;
      if (toi && versToi) { g.globalAlpha = 0.9; g.fillStyle = rgba(P.blanc, 1); g.font = "500 10px system-ui"; g.textAlign = "center"; g.fillText("T O I", versToi.X, versToi.Y - 14 * versToi.k - 4); }
      const etiquettes: Ancre[] = [];
      if (etat.current.anneau) {
        const an = etat.current.anneau, max = Math.max(1, ...an.map((f) => f.n)), RR = RSANS + 26;
        const couleurs = couleursFamilles(P);
        // Graduations fines sur tout le tour : l'anneau se lit comme un cadran, pas comme une décoration.
        g.shadowBlur = 0; g.lineWidth = 0.6; g.strokeStyle = rgba(P.blanc, 0.07); g.beginPath();
        for (let k = 0; k < 120; k++) {
          const a = (k / 120) * Math.PI * 2, l = k % 10 ? 4 : 9;
          const q1 = pr({ x: Math.cos(a) * (RR - 10), y: 0, z: Math.sin(a) * (RR - 10) }), q2 = pr({ x: Math.cos(a) * (RR - 10 - l), y: 0, z: Math.sin(a) * (RR - 10 - l) });
          g.moveTo(q1.X, q1.Y); g.lineTo(q2.X, q2.Y);
        }
        g.stroke();
        an.forEach((f, i) => {
          const centre = angle(i, nb, RR, 0, spin), demi = (Math.PI / nb) * 0.86 * (0.3 + 0.7 * Math.sqrt(f.n / max));
          const pts: Projete[] = [];
          for (let k = 0; k <= 36; k++) { const a = centre - demi + (2 * demi * k) / 36; pts.push(pr({ x: Math.cos(a) * RR, y: 0, z: Math.sin(a) * RR })); }
          const c = couleurs[i % couleurs.length];
          const trait = (largeur: number, alpha: number) => {
            g.lineWidth = largeur; g.strokeStyle = rgba(c, alpha); g.beginPath();
            pts.forEach((q, k) => (k ? g.lineTo(q.X, q.Y) : g.moveTo(q.X, q.Y))); g.stroke();
          };
          if (f.eteint) trait(1, 0.16);
          else { if (effets) trait(7, 0.08); trait(2, 0.8); }
          for (const q of [pts[0], pts[pts.length - 1]]) { g.fillStyle = rgba(c, f.eteint ? 0.2 : 0.9); g.fillRect(q.X - 1.5, q.Y - 1.5, 3, 3); }
          const ancre = pr({ x: Math.cos(centre) * (RR + 34), y: 0, z: Math.sin(centre) * (RR + 34) });
          const dx = ancre.X - coeur.X;
          etiquettes.push({ X: ancre.X, Y: ancre.Y, cote: dx > 40 ? 1 : dx < -40 ? -1 : 0, devant: ancre.z < coeur.z });
        });
      } else if (cam.zoom < 1.6) {
        bras.forEach((f, i) => {
          const q = pr(pos(i, RMAX + 12, 0, 0));
          g.font = "500 10px system-ui"; g.textAlign = "center"; g.fillStyle = rgba(P.blanc, 0.85);
          g.fillText(f.libelle.toUpperCase().split("").join(" "), q.X, q.Y);
        });
      } else {
        g.font = "10px ui-monospace,monospace"; g.textAlign = "left"; g.fillStyle = rgba(P.blanc, 0.8);
        for (const { a, p } of proj) if (eclat(a.ageH) > 0.3 && p.z < 200) g.fillText(a.label.slice(0, 32), p.X + 8, p.Y - 6);
      }
      g.shadowBlur = 0;
      if (etat.current.cadre) {
        const ch = etat.current.choisi ? projetes.current.find((x) => x.id === etat.current.choisi)?.p : undefined;
        etat.current.cadre({ choisi: ch ? { X: ch.X, Y: ch.Y } : null, etiquettes, largeur: W, hauteur: H });
      }
    };

    const boucle = (now: number) => {
      id = requestAnimationFrame(boucle);
      if (document.hidden || now - dernier < PAS_MS) return;
      const dt = Math.min(0.05, (now - dernier) / 1000);
      dernier = now;
      if (!pointeurs.size) { cam.vr *= 0.94; cam.vt *= 0.9; }
      cam.rot += cam.vr; cam.tilt = Math.max(0.1, Math.min(1.35, cam.tilt + cam.vt));
      if (!reduit && !etat.current.choisi) spin += dt * 0.06;
      dessiner(now / 1000);
    };
    id = requestAnimationFrame(boucle);

    const bas = (e: PointerEvent) => { pointeurs.set(e.pointerId, [e.clientX, e.clientY]); canevas.setPointerCapture?.(e.pointerId); glisse = { x: e.clientX, y: e.clientY, d: 0 }; };
    const bouge = (e: PointerEvent) => {
      if (!pointeurs.has(e.pointerId) || !glisse) return;
      pointeurs.set(e.pointerId, [e.clientX, e.clientY]);
      if (pointeurs.size === 2) {
        const [a, b] = [...pointeurs.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
        if (pince) cam.zoom = Math.max(0.6, Math.min(4, (cam.zoom * d) / pince));
        pince = d; glisse.d = 99; return;
      }
      const dx = e.clientX - glisse.x, dy = e.clientY - glisse.y;
      glisse.d += Math.abs(dx) + Math.abs(dy); glisse.x = e.clientX; glisse.y = e.clientY;
      cam.vr = dx * 0.005; cam.vt = dy * 0.004;
    };
    const haut = (e: PointerEvent) => {
      pointeurs.delete(e.pointerId); pince = 0;
      if (glisse && glisse.d < 6) {
        const r = canevas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
        let best: string | null = null, bd = 14;
        for (const { id: nid, p } of projetes.current) { const d = Math.hypot(p.X - x, p.Y - y); if (d < bd) { bd = d; best = nid; } }
        etat.current.onChoisir(best);
      }
      glisse = null;
    };
    const molette = (e: WheelEvent) => { e.preventDefault(); cam.zoom = Math.max(0.6, Math.min(4, cam.zoom * (e.deltaY < 0 ? 1.08 : 0.93))); };
    canevas.addEventListener("pointerdown", bas);
    canevas.addEventListener("pointermove", bouge);
    canevas.addEventListener("pointerup", haut);
    canevas.addEventListener("pointercancel", haut);
    canevas.addEventListener("wheel", molette, { passive: false });
    return () => {
      cancelAnimationFrame(id); ro.disconnect();
      canevas.removeEventListener("pointerdown", bas); canevas.removeEventListener("pointermove", bouge);
      canevas.removeEventListener("pointerup", haut); canevas.removeEventListener("pointercancel", haut);
      canevas.removeEventListener("wheel", molette);
    };
  }, []);

  return (
    <canvas ref={cv} role="img" aria-label="Galaxie de la mémoire, le cœur est maintenant, le bord l'oubli"
      className="absolute inset-0 h-full w-full cursor-grab touch-none" />
  );
}
