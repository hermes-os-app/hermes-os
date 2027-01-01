"use client";

import { useEffect, useRef } from "react";
import { alea, toileDe } from "./horloge-points";
import { teintes } from "./points";
import s from "./scene.module.css";

/** Une part en grains, à la place d'une barre. Dessinée à chaque changement de valeur ou de largeur, sans boucle d'images.
 *  Le chiffre reste écrit à côté : la barre ne fait que l'illustrer. */
export function GrainsPart({ part, nom, texte, plein }: { part: number | null; nom: string; texte: string; plein?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const peindre = () => {
      const d = toileDe(c);
      if (!d) return;
      const k = teintes(c), n = Math.round(d.l * 2.6);
      for (let i = 0; i < n; i++) {
        const u = alea(i + 3), on = part !== null && u < part, z = alea(i + 5e3) + alea(i + 7e3) - 1;
        d.x.fillStyle = !on ? k.vide : plein || alea(i + 9e3) > 0.85 ? k.chaude : k.vive;
        d.x.globalAlpha = on ? 0.5 + 0.5 * alea(i + 11e3) : 0.75;
        d.x.fillRect(u * d.l, d.h / 2 + z * d.h * (on ? 0.42 : 0.26) - 0.8, 1.6, 1.6);
      }
      d.x.globalAlpha = 1;
    };
    peindre();
    if (typeof ResizeObserver === "undefined") return;
    const o = new ResizeObserver(peindre);
    o.observe(c);
    return () => o.disconnect();
  }, [part, plein]);
  return <canvas ref={ref} className={s.grains} role="meter" aria-label={nom} aria-valuemin={0} aria-valuemax={100}
    aria-valuenow={part === null ? undefined : Math.round(Math.min(1, part) * 100)} aria-valuetext={texte} />;
}
