"use client";

import { useEffect, useRef, useState } from "react";
import type { Astre } from "./scene";
import { GRADUATIONS, eclat, formatAge, xAge } from "./moteur";

/* Le spectrographe remplace les tableaux du Neural Core (spec validée le
   2026-11-13) : une ligne par bras, une raie par mémoire sur l'axe du temps
   (même échelle que les anneaux de la galaxie). Glisser isole une période,
   toucher une raie choisit l'astre. Les nœuds sans date ont leur colonne. */

type Props = {
  astres: Astre[];
  bras: { libelle: string }[];
  choisi: string | null;
  survol: string | null;
  fenetre: [number, number] | null;
  onFenetre: (f: [number, number] | null) => void;
  onSurvol: (id: string | null) => void;
  onChoisir: (id: string) => void;
};

const G = 104, D = 52, HAUT = 8, BAS = 18;

const vers = (v: string) => {
  const c = typeof document === "undefined" ? "" : getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  return c || "#ffb03a";
};

export function Spectrographe({ astres, bras, choisi, survol, fenetre, onFenetre, onSurvol, onChoisir }: Props) {
  const cv = useRef<HTMLCanvasElement>(null);
  const [taille, setTaille] = useState({ w: 0, h: 0 });
  const brosse = useRef<[number, number] | null>(null);

  useEffect(() => {
    const c = cv.current;
    if (!c) return;
    const ro = new ResizeObserver(() => setTaille({ w: c.clientWidth, h: c.clientHeight }));
    ro.observe(c);
    return () => ro.disconnect();
  }, []);

  const largeur = Math.max(1, taille.w - G - D);
  const ligne = (taille.h - HAUT - BAS) / Math.max(1, bras.length);
  const sx = (v: number) => G + v * largeur;
  const vx = (x: number) => Math.max(0, Math.min(1, (x - G) / largeur));

  useEffect(() => {
    const c = cv.current, g = c?.getContext("2d");
    if (!c || !g || !taille.w) return;
    const d = Math.min(2, window.devicePixelRatio || 1);
    c.width = taille.w * d; c.height = taille.h * d;
    g.setTransform(d, 0, 0, d, 0, 0);
    g.clearRect(0, 0, taille.w, taille.h);
    const texte = vers("--hermes-text"), or = vers("--hermes-gold"), braise = vers("--hermes-sodium"), blanc = vers("--hermes-text-bright");
    if (fenetre) {
      const a = sx(Math.min(...fenetre)), b = sx(Math.max(...fenetre));
      g.globalAlpha = 0.08; g.fillStyle = or; g.fillRect(a, HAUT - 4, b - a, taille.h - HAUT - BAS + 8);
      g.globalAlpha = 0.6; g.strokeStyle = or; g.strokeRect(a + 0.5, HAUT - 4, b - a, taille.h - HAUT - BAS + 8);
    }
    g.font = "11px ui-monospace,monospace"; g.fillStyle = texte;
    // Sur un téléphone les dates se chevauchaient (« maintenant24 h 7 j30 jsans date ») : une date sans place se tait, son trait reste.
    const pris: [number, number][] = [];
    const dater = (lb: string, x: number, ancre: "left" | "center") => {
      const l = g.measureText(lb).width, a = ancre === "left" ? x : x - l / 2;
      if (pris.some(([d, f]) => a < f + 6 && a + l > d - 6)) return;
      pris.push([a, a + l]);
      g.textAlign = ancre; g.globalAlpha = 0.6; g.fillStyle = texte; g.fillText(lb, x, taille.h - 5);
    };
    dater(taille.w < 480 ? "0 h" : "maintenant", G, "left");
    dater("sans date", Math.min(G + largeur + D / 2, taille.w - g.measureText("sans date").width / 2 - 2), "center");
    for (const [h, lb] of GRADUATIONS) {
      const x = sx(xAge(h));
      g.globalAlpha = 0.12; g.strokeStyle = texte; g.beginPath(); g.moveTo(x, HAUT - 4); g.lineTo(x, taille.h - BAS + 2); g.stroke();
      dater(lb, x, "center");
    }
    g.font = "500 11px system-ui"; g.textAlign = "left"; g.globalAlpha = 0.75; g.fillStyle = texte;
    bras.forEach((f, i) => g.fillText(f.libelle, 10, HAUT + i * ligne + ligne * 0.62));
    for (const a of astres) {
      const b = eclat(a.ageH), y = HAUT + (a.bras % bras.length) * ligne;
      const x = a.ageH === null ? G + largeur + 8 + ((a.id.length * 7) % (D - 16)) : sx(xAge(a.ageH));
      const h = ligne * (0.25 + b * 0.7);
      const hors = !!fenetre && (a.ageH === null || xAge(a.ageH) < Math.min(...fenetre) || xAge(a.ageH) > Math.max(...fenetre));
      g.globalAlpha = (0.25 + b * 0.75) * (hors ? 0.25 : 1);
      g.fillStyle = b > 0.66 ? blanc : b > 0.33 ? or : b > 0 ? braise : texte;
      const fin = a.id === choisi || a.id === survol;
      g.fillRect(x, y + (ligne - h) / 2, fin ? 2 : 1, h);
      if (fin) { g.globalAlpha = 0.9; g.strokeStyle = blanc; g.strokeRect(x - 3.5, y + 1.5, 7, ligne - 3); }
    }
    g.globalAlpha = 1;
  }, [astres, bras, choisi, survol, fenetre, taille]); // eslint-disable-line react-hooks/exhaustive-deps

  const astreSous = (x: number, y: number): string | null => {
    const i = Math.floor((y - HAUT) / ligne);
    let best: string | null = null, bd = 6;
    for (const a of astres) {
      if (a.bras % bras.length !== i || a.ageH === null) continue;
      const dx = Math.abs(sx(xAge(a.ageH)) - x);
      if (dx < bd) { bd = dx; best = a.id; }
    }
    return best;
  };

  return (
    <canvas ref={cv} aria-label="Spectrographe : chaque raie est une mémoire placée selon sa dernière activité"
      className="h-[118px] w-full cursor-crosshair rounded-xl border border-[var(--line)] bg-[color-mix(in_srgb,var(--hermes-bg)_55%,transparent)] backdrop-blur"
      onPointerDown={(e) => { const x = e.nativeEvent.offsetX; brosse.current = [vx(x), vx(x)]; e.currentTarget.setPointerCapture?.(e.pointerId); }}
      onPointerMove={(e) => {
        const { offsetX: x, offsetY: y } = e.nativeEvent;
        if (brosse.current) { brosse.current[1] = vx(x); if (Math.abs(brosse.current[1] - brosse.current[0]) > 0.01) onFenetre([...brosse.current]); return; }
        onSurvol(astreSous(x, y));
      }}
      onPointerUp={(e) => {
        const b = brosse.current;
        brosse.current = null;
        if (b && Math.abs(b[1] - b[0]) <= 0.01) {
          const id = astreSous(e.nativeEvent.offsetX, e.nativeEvent.offsetY);
          if (id) onChoisir(id); else onFenetre(null);
        }
      }}
      onPointerLeave={() => onSurvol(null)}
      title={fenetre ? "Toucher le vide pour effacer la période" : "Glisser pour isoler une période, toucher une raie pour la trouver"}
    />
  );
}

export { formatAge };
