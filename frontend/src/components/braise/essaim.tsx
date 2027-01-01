"use client";

import { useEffect, useRef } from "react";

import { grains, LUEURS, place, type Forme } from "./essaim-formes";
import { alea, animer, toileDe } from "./horloge-points";
import { teintes } from "./points";

export type { Forme } from "./essaim-formes";

const masques = new Set<Forme>();

/** Une forme au repos est un masque : dessiné une fois, partagé par toutes ses copies, teint par la couleur du texte. Une
 *  conversation de deux cents outils ne coûte donc aucune image. */
function graverMasque(f: Forme) {
  if (masques.has(f)) return;
  const c = document.createElement("canvas");
  c.width = c.height = 104;
  const x = c.getContext("2d");
  if (!x) return;
  masques.add(f);
  x.fillStyle = "#fff";
  for (const b of grains(f)) {
    const [u, v] = place(b, 0, f);
    x.globalAlpha = Math.min(1, 0.42 + 0.7 * b[2]);
    x.fillRect(u * 104 - 1.5, v * 104 - 1.5, 3, 3);
  }
  const feuille = document.createElement("style");
  feuille.textContent = `.b-essaim[data-forme="${f}"]{--forme:url(${c.toDataURL()})}`;
  document.head.append(feuille);
}

/** L'icône de l'essaim : petite, sur la ligne du texte. `vif` l'anime tant que le geste a lieu. */
export function Essaim({ forme, vif = false, taille = 26, className = "" }: {
  forme: Forme; vif?: boolean; taille?: number; className?: string;
}) {
  useEffect(() => { if (!vif) graverMasque(forme); }, [forme, vif]);
  if (vif) return <EssaimVif forme={forme} taille={taille} className={className} />;
  return <i aria-hidden="true" data-forme={forme} className={`b-essaim ${className}`} style={{ width: taille, height: taille }} />;
}

/** Là où l'essaim s'est arrêté la dernière fois : le geste suivant se forme à partir de lui, pas de rien. */
let laisse: { grains: [number, number][]; quand: number } | null = null;

function EssaimVif({ forme, taille, className }: { forme: Forme; taille: number; className: string }) {
  const toile = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = toile.current;
    if (!c) return;
    const pts = grains(forme);
    const avant = laisse && performance.now() - laisse.quand < 4000 ? laisse.grains : null;
    const debut = performance.now();
    let ici: [number, number][] = [];
    let t = teintes(c), lu = debut;
    const arreter = animer((instant) => {
      const d = toileDe(c);
      if (!d || !pts.length) return;
      if (instant - lu > 2000) { t = teintes(c); lu = instant; }
      const s = instant / 1000;
      const q = instant ? (instant - debut) / 1150 : 9;
      const n = q < 1 && avant ? Math.max(pts.length, avant.length) : pts.length;
      const lueur = LUEURS[forme];
      const cote = Math.max(0.66, d.l / 39);
      const suite: [number, number][] = [];
      for (let k = 0; k < n; k++) {
        const b = pts[k % pts.length], w = alea(k), but = place(b, s, forme);
        const avance = q >= 1.35 ? 1 : Math.max(0, Math.min(1, q * 1.35 - w * 0.35));
        const z = 1 - Math.pow(1 - avance, 3);
        const de = avant ? avant[k % avant.length] : [0.5 + (w - 0.5) * 1.7, 0.5 + (alea(k + 900) - 0.5) * 1.7];
        const ecart = 0.45 * Math.sin(Math.PI * z);
        const u = de[0] + (but[0] - de[0]) * z + ecart * Math.sin(w * 20 + z * 3);
        const v = de[1] + (but[1] - de[1]) * z + ecart * Math.cos(w * 17 + z * 3);
        suite.push([u, v]);
        if (k >= pts.length && z > 0.97) continue;
        const force = Math.max(0, Math.min(1.3, b[2] + (instant ? lueur?.(b, s, w) ?? 0 : 0)));
        d.x.globalAlpha = Math.min(1, 0.34 + 0.8 * force);
        d.x.fillStyle = force > 0.93 ? t.chaude : t.vive;
        d.x.fillRect(u * d.l, v * d.h, cote, cote);
      }
      d.x.globalAlpha = 1;
      ici = suite;
    });
    return () => { arreter(); if (ici.length) laisse = { grains: ici, quand: performance.now() }; };
  }, [forme]);
  return <canvas ref={toile} aria-hidden="true" data-forme={forme} data-vif className={`b-essaim-vif ${className}`} style={{ width: taille, height: taille }} />;
}
