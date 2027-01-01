"use client";

import { useEffect, useRef, useState } from "react";
import { usePuissance, useResourcePouls } from "@/hooks/use-api";
import { vramOccupee } from "@/lib/format";

const GIO = 1024 ** 3;
// Le flux temps réel bat à 0,5 s : 120 relevés font une minute de courbe.
const POINTS_MAX = 120;
const FENETRE_PIC_MS = 60 * 60 * 1000;

export interface Pouls {
  /** VRAM occupée (Gio) sur les derniers relevés ; `null` = non mesurée. */
  vram: number[];
  ram: number[];
  /** Température du bord de la puce (°C) et puissance (W), sur la même fenêtre que les mémoires. */
  temperature: number[];
  puissance: number[];
  watts: number | null;
  /** Plus haute puissance relevée depuis l'ouverture, bornée à 1 h. */
  pic: number | null;
}

/** Les relevés de la barre du haut : un pouls, pas un historique.
 *
 *  Le tampon vit dans le navigateur — la fenêtre n'est donc que celle de la
 *  session ouverte, et c'est dit au survol plutôt que présenté comme une
 *  mesure persistée. Un relevé non mesuré n'entre jamais dans la courbe
 *  (zéro de prudence ≠ carte vide). */
export function usePouls(): Pouls {
  const ressources = useResourcePouls();
  const puissance = usePuissance();
  const tampon = useRef<{ vram: number[]; ram: number[]; temperature: number[]; watts: { t: number; w: number }[] }>({ vram: [], ram: [], temperature: [], watts: [] });
  const [, retracer] = useState(0);

  const instantRessources = ressources.dataUpdatedAt;
  useEffect(() => {
    const d = ressources.data;
    if (!d) return;
    const v = vramOccupee(d.gpu);
    if (v !== null) tampon.current.vram = [...tampon.current.vram, v / GIO].slice(-POINTS_MAX);
    if (d.ram) tampon.current.ram = [...tampon.current.ram, d.ram.used_bytes / GIO].slice(-POINTS_MAX);
    const t = d.gpu?.temperature_celsius ?? null;
    if (t !== null) tampon.current.temperature = [...tampon.current.temperature, t].slice(-POINTS_MAX);
    retracer((n) => n + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instantRessources]);

  const w = puissance.data?.mesure_partielle_w ?? null;
  const instantPuissance = puissance.dataUpdatedAt;
  useEffect(() => {
    if (w === null) return;
    const maintenant = Date.now();
    tampon.current.watts = [...tampon.current.watts, { t: maintenant, w }].filter((p) => maintenant - p.t < FENETRE_PIC_MS);
    retracer((n) => n + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [instantPuissance]);

  const releves = tampon.current.watts;
  return {
    vram: tampon.current.vram,
    ram: tampon.current.ram,
    temperature: tampon.current.temperature,
    puissance: releves.slice(-POINTS_MAX).map((p) => p.w),
    watts: w,
    pic: releves.length ? Math.max(...releves.map((p) => p.w)) : null,
  };
}
