"use client";

import { create } from "zustand";
import { ecrireStockage, lireStockage } from "@/lib/stockage";

/** Un brouillon par conversation, gardé dans ce navigateur (2026-12-23).
 *
 *  Changer de conversation vidait la zone de saisie : une demande à moitié écrite était perdue, ou bien elle partait
 *  dans la mauvaise conversation. Chaque texte reste maintenant attaché à la sienne, et la liste les montre en tête. */
export interface Brouillon { texte: string; a: number }

const CLE = "hermes.brouillons";
/** Au-delà, ce n'est plus un brouillon mais un oubli : les plus anciens partent. */
const MAX = 30;

export const useBrouillons = create<{
  brouillons: Record<string, Brouillon>;
  charger: () => void;
  garder: (session: string, texte: string) => void;
}>((set, get) => ({
  brouillons: {},
  charger: () => set({ brouillons: lireStockage<Record<string, Brouillon>>(CLE, {}) }),
  garder: (session, texte) => {
    if (!session) return;
    const actuel = get().brouillons;
    if ((actuel[session]?.texte ?? "") === texte) return;
    const suite = { ...actuel };
    if (texte.trim()) suite[session] = { texte, a: Date.now() };
    else delete suite[session];
    const gardes = Object.fromEntries(Object.entries(suite).sort(([, x], [, y]) => y.a - x.a).slice(0, MAX));
    set({ brouillons: gardes });
    ecrireStockage(CLE, gardes);
  },
}));
