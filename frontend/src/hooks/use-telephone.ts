"use client";

import { useSyncExternalStore } from "react";

const REQUETE = "(max-width: 820px)";

/** Le même seuil que `telephone.css`. Sur ordinateur jusqu'au premier affichage : le serveur ne connaît pas l'écran. */
export function useTelephone(): boolean {
  return useSyncExternalStore((prevenir) => {
    const mq = window.matchMedia?.(REQUETE);
    mq?.addEventListener("change", prevenir);
    return () => mq?.removeEventListener("change", prevenir);
  }, () => window.matchMedia?.(REQUETE).matches ?? false, () => false);
}
