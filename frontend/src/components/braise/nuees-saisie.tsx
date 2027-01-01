"use client";

import { useEffect, useRef } from "react";

import { alea, animer, toileDe } from "./horloge-points";
import { teintes } from "./points";

/** Le cadre vivant de la saisie : une comète en fait le tour quand l'agent travaille, il respire quand l'agent attend une
 *  réponse. Au repos, le même cadre est un fond CSS (`.chat-composeur`) et cette toile n'existe pas. */
export function CadreDePoints({ etat }: { etat: "travail" | "attente" | "saisie" }) {
  const toile = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = toile.current;
    if (!c) return;
    return animer((instant) => {
      const d = toileDe(c);
      if (!d) return;
      const t = teintes(c), s = instant / 1000, l = d.l - 1.3, h = d.h - 1.3, tourne = 2 * (l + h), n = Math.round(tourne / 4);
      for (let k = 0; k < n; k++) {
        const p = (k * tourne) / n;
        const [u, v] = p < l ? [p, 0] : p < l + h ? [l, p - l] : p < 2 * l + h ? [2 * l + h - p, h] : [0, tourne - p];
        let e = 0;
        if (etat === "attente") e = 0.45 + 0.3 * Math.sin(s * 2.2 + k * 0.05);
        else if (etat === "saisie") e = 0.35 + 0.25 * Math.max(0, Math.sin(s * 1.5 - k * 0.09));
        else for (const o of [0, 0.5]) e = Math.max(e, 1 - (1 - ((((k / n - s * 0.11 - o) % 1) + 1) % 1)) * 7);
        const vif = e > 0.05;
        d.x.fillStyle = e > 0.85 ? t.chaude : vif ? t.vive : t.vide;
        d.x.globalAlpha = vif ? Math.min(1, 0.35 + e * 0.8) : 1;
        const saut = instant && e > 0.6 && alea(k) > 0.6 ? (alea(k + 9) - 0.5) * 3 * e : 0;
        d.x.fillRect(u + (u === 0 ? Math.abs(saut) : u === l ? -Math.abs(saut) : 0), v + (v === 0 ? Math.abs(saut) : v === h ? -Math.abs(saut) : 0), 1.3, 1.3);
      }
      d.x.globalAlpha = 1;
    }, etat === "saisie" ? 80 : 40);
  }, [etat]);
  return <canvas ref={toile} aria-hidden="true" data-cadre={etat} className="chat-cadre" />;
}

/** Une mesure de 0 à 100 qui se remplit comme une nuée : les grains s'entassent, quelques-uns s'échappent du bord. `null`
 *  laisse la nuée vide : une mesure absente ne se dessine pas à zéro. */
export function MesureEnNuee({ valeur, pic, repere, vive = false, className = "" }: {
  valeur: number | null; pic?: number | null; repere?: number | null; vive?: boolean; className?: string;
}) {
  const toile = useRef<HTMLCanvasElement>(null);
  const affichee = useRef<number | null>(null);
  useEffect(() => {
    const c = toile.current;
    if (!c) return;
    return animer((instant) => {
      const d = toileDe(c);
      if (!d) return;
      const t = teintes(c), s = instant / 1000, cible = (valeur ?? 0) / 100;
      const de = affichee.current ?? cible;
      const q = !instant || Math.abs(cible - de) < 0.003 ? cible : de + (cible - de) * 0.12;
      affichee.current = q;
      const pas = 2.1, colonnes = Math.floor(d.l / pas), milieu = d.h / 2;
      for (let k = 0; k < colonnes; k++) {
        const u = (k + 0.5) / colonnes, plein = valeur !== null && u <= q;
        const bord = Math.max(0, 1 - Math.abs(u - q) * 14) * (q > 0.005 ? 1 : 0);
        const haut = 2.75 + 0.55 * Math.sin(k * 0.55) + 0.45 * Math.sin(k * 0.23 + 2);
        for (let j = 0; j < 7; j++) {
          const w = alea(k * 17 + j), loin = Math.abs(j - 3);
          // Vide, la nuée n'est qu'un filet : pleine, elle prend toute la hauteur. À la même épaisseur, on lisait du texte brouillé.
          if (loin > (plein ? haut * 1.1 : 1) || w < (plein ? 0.04 + loin * 0.09 : 0.1 + loin * 0.35)) continue;
          d.x.globalAlpha = plein ? 0.55 + 0.45 * (0.62 + 0.38 * Math.sin(s * 2.4 + w * 9 - k * 0.25)) : 1;
          d.x.fillStyle = plein ? (bord > 0.45 && w > 0.35 ? t.chaude : t.vive) : t.vide;
          d.x.fillRect(k * pas, milieu + (j - 3) * pas - 0.65, 1.35, 1.35);
        }
      }
      if (instant && vive && valeur !== null && q > 0.01) {
        for (let k = 0; k < 7; k++) {
          const z = (s * (0.5 + alea(k) * 0.4) + alea(k + 4)) % 1;
          d.x.globalAlpha = 1 - z;
          d.x.fillStyle = k % 3 ? t.vive : t.chaude;
          d.x.fillRect(q * d.l + z * 9, milieu + (alea(k + 11) - 0.5) * (6 + z * 10), 1.1, 1.1);
        }
      }
      d.x.globalAlpha = 0.9;
      d.x.fillStyle = t.faible;
      if (repere) for (let j = 0; j < 5; j++) d.x.fillRect((repere / 100) * d.l, j * 4, 1.2, 2.4);
      if (pic && valeur !== null && pic > valeur + 1) d.x.fillRect((pic / 100) * d.l, 4, 1.2, d.h - 8);
      d.x.globalAlpha = 1;
      // Immobile, la nuée n'a rien de neuf à montrer : une image toutes les cinq secondes, pour suivre le thème.
      return q !== cible ? 33 : vive ? 80 : 5000;
    });
  }, [valeur, pic, repere, vive]);
  return <canvas ref={toile} aria-hidden="true" className={`b-mesure ${className}`} />;
}

/** L'onde de la voix, au volume vraiment entendu : `niveau` rend de 0 à 1, et le silence est plat. */
export function OndeDePoints({ niveau, className = "" }: { niveau: () => number; className?: string }) {
  const toile = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = toile.current;
    if (!c) return;
    const passe: number[] = [];
    return animer(() => {
      const d = toileDe(c);
      if (!d) return;
      const t = teintes(c), n = Math.floor(d.l / 3);
      passe.push(niveau());
      if (passe.length > n) passe.splice(0, passe.length - n);
      for (let k = 0; k < passe.length; k++) {
        const u = n - passe.length + k, haut = Math.ceil((passe[k] * d.h) / 2 / 2.4);
        for (let j = -haut; j <= haut; j++) {
          if (alea(u * 13 + j + 50) < (Math.abs(j) / (haut + 1)) * 0.6) continue;
          d.x.fillStyle = Math.abs(j) < haut * 0.35 ? t.chaude : t.vive;
          d.x.globalAlpha = 1 - (Math.abs(j) / (haut + 1)) * 0.6;
          d.x.fillRect(u * 3, d.h / 2 + j * 2.4, 1.4, 1.4);
        }
      }
      d.x.globalAlpha = 1;
    }, 50);
  }, [niveau]);
  return <canvas ref={toile} aria-hidden="true" className={`b-onde ${className}`} />;
}
