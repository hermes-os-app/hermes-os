"use client";

import { useEffect, useRef } from "react";
import { animer, mouvementCoupe, toileDe } from "./horloge-points";
import { teintes } from "./points";

export interface Pinceau {
  /** Un grain carré centré : c'est le seul trait de toutes les nuées. */
  grain: (u: number, v: number, taille: number, couleur: string, force: number) => void;
  l: number; h: number;
  /** Secondes. Reste à 0 quand le mouvement est coupé. */
  t: number;
  calme: boolean;
  k: ReturnType<typeof teintes> & { choisie: string; mal: string };
}

/** Une toile de points qui suit le thème et dort quand on ne la voit pas. `dessin` se relit à chaque image : il peut donc
 *  dépendre de l'état du composant sans relancer la boucle. */
export function useToile(dessin: (p: Pinceau) => void, periode = 45) {
  const toile = useRef<HTMLCanvasElement>(null);
  const dernier = useRef(dessin);
  dernier.current = dessin;
  useEffect(() => {
    let k: Pinceau["k"] | null = null, luesA = -1e9, vu = true;
    const o = typeof IntersectionObserver === "undefined" ? null : new IntersectionObserver(([e]) => { vu = e.isIntersecting; });
    if (toile.current) o?.observe(toile.current);
    const fin = animer((ms) => {
      if (!vu || document.hidden) return 400;
      const c = toile.current, d = toileDe(c);
      if (!c || !d) return 400;
      // Lire un style calculé force une mise en page : toutes les deux secondes suffisent pour suivre un changement de thème.
      if (!k || ms - luesA > 2000) { const st = getComputedStyle(c); k = { ...teintes(c), choisie: st.caretColor, mal: st.columnRuleColor }; luesA = ms; }
      const { x } = d;
      let encre = "";
      dernier.current({
        l: d.l, h: d.h, t: ms / 1000, calme: mouvementCoupe(), k,
        grain: (u, v, z, couleur, force) => {
          if (couleur !== encre) { x.fillStyle = couleur; encre = couleur; }
          x.globalAlpha = force < 0 ? 0 : force > 1 ? 1 : force;
          x.fillRect(u - z / 2, v - z / 2, z, z);
        },
      });
      x.globalAlpha = 1;
    }, periode);
    return () => { fin(); o?.disconnect(); };
  }, [periode]);
  return toile;
}
