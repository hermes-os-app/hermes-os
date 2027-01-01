"use client";

import { useEffect, useMemo, useRef } from "react";
import { useCockpitStore } from "@/hooks/use-store";
import type { SystemEvent } from "@/types/hermes";

/** Le Neural Core suit le graphe en direct (2026-11-13). Le bus annonce chaque
 *  nœud créé ou modifié (`graph.updated`) mais ne transporte pas le nœud : la
 *  vue relit le graphe. Pendant une mission, les annonces arrivent en rafale ;
 *  une relecture par annonce enverrait plusieurs Mo par seconde. On relit donc
 *  au plus une fois par `DELAI_RELECTURE_MS`, sans repousser indéfiniment. */
export const DELAI_RELECTURE_MS = 10_000;

/** Instant (ms) du `graph.updated` le plus récent, 0 s'il n'y en a pas. */
export function dernierChangement(events: SystemEvent[]): number {
  let max = 0;
  for (const e of events) {
    if (e.type !== "graph.updated") continue;
    const t = Date.parse(e.timestamp);
    if (t > max) max = t;
  }
  return max;
}

export function useGrapheVivant(relire: () => unknown): void {
  const events = useCockpitStore((s) => s.liveEvents);
  const dernier = useMemo(() => dernierChangement(events), [events]);
  // Ce qui précède l'ouverture de la vue est déjà dans la première lecture.
  const vu = useRef(dernier);
  const minuterie = useRef<ReturnType<typeof setTimeout> | null>(null);
  const relireRef = useRef(relire);
  relireRef.current = relire;

  useEffect(() => {
    if (dernier <= vu.current || minuterie.current) return;
    minuterie.current = setTimeout(() => {
      minuterie.current = null;
      vu.current = dernier;
      relireRef.current();
    }, DELAI_RELECTURE_MS);
  }, [dernier]);

  useEffect(() => () => { if (minuterie.current) clearTimeout(minuterie.current); }, []);
}
