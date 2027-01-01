"use client";

import { useEffect, useRef } from "react";

/** Les quatre teintes d'un canvas, lues sur des propriétés déjà calculées : `--ember` est un `color-mix`, que le navigateur
 *  ne résout que dans une vraie propriété. Elles suivent donc le thème sans une ligne de plus. */
export function teintes(c: HTMLCanvasElement) {
  const s = getComputedStyle(c);
  return { faible: s.borderTopColor, vive: s.color, chaude: s.outlineColor, vide: s.textDecorationColor };
}

/** Une courbe en points, comme dans un terminal : chaque colonne est la moyenne de quelques relevés, le plus récent à
 *  droite. Une colonne sans relevé reste vide : rien n'est inventé pour remplir la courbe. */
export function Points({ releves, max, pas = 2.6 }: { releves: number[]; max: number; pas?: number }) {
  const toile = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = toile.current;
    const l = c?.clientWidth ?? 0;
    const h = c?.clientHeight ?? 0;
    const x = l && h ? c?.getContext("2d") : null;
    if (!c || !x) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (c.width !== Math.round(l * dpr)) c.width = Math.round(l * dpr);
    if (c.height !== Math.round(h * dpr)) c.height = Math.round(h * dpr);
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
    x.clearRect(0, 0, l, h);
    const t = teintes(c);
    const colonnes = Math.floor(l / pas);
    const lignes = Math.floor(h / pas);
    const lot = Math.max(1, Math.ceil(120 / colonnes));
    for (let i = 0; i < colonnes; i++) {
      const fin = releves.length - (colonnes - 1 - i) * lot;
      const tranche = fin > 0 ? releves.slice(Math.max(0, fin - lot), fin) : [];
      const v = tranche.length ? tranche.reduce((a, b) => a + b, 0) / tranche.length : null;
      const pleins = v === null ? 0 : Math.max(1, Math.round(Math.min(1, v / max) * lignes));
      for (let j = 0; j < Math.max(1, pleins); j++) {
        const u = j / lignes;
        x.fillStyle = j >= pleins ? t.vide : u > 0.74 ? t.chaude : u > 0.3 ? t.vive : t.faible;
        x.fillRect(i * pas, h - pas * (j + 1), pas * 0.66, pas * 0.66);
      }
    }
  });
  return <canvas ref={toile} className="b-points" aria-hidden="true" />;
}
