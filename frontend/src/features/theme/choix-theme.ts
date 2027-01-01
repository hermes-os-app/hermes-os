"use client";

import { useSyncExternalStore } from "react";

/** Le thème choisi pour Hermes OS, indépendant du thème global d'Omarchy.
 *
 *  « omarchy » : l'interface suit la palette du thème Omarchy actif (le
 *  comportement d'avant ce choix, donc le défaut). « braise » : le thème
 *  natif de l'application (`globals.css`, qui a remplacé Sodium le 2026-10-23), quel que soit le thème système.
 *
 *  Rangé dans le `localStorage` du navigateur : il survit au redémarrage
 *  de l'application et de la machine, et un changement de thème Omarchy ne
 *  le touche pas. Partagé entre onglets par l'événement `storage`. */
export type ChoixTheme = "braise" | "omarchy";

export const CLE_THEME = "hermes.theme";
export const THEME_PAR_DEFAUT: ChoixTheme = "omarchy";
const EVENEMENT = "hermes-theme-change";

export function lireChoixTheme(): ChoixTheme {
  if (typeof window === "undefined") return THEME_PAR_DEFAUT;
  try {
    const v = window.localStorage.getItem(CLE_THEME);
    // « sodium » : le nom du thème natif avant la refonte Braise. Un choix déjà
    // rangé dans le navigateur de l'opérateur reste donc valable.
    if (v === "sodium") return "braise";
    return v === "braise" || v === "omarchy" ? v : THEME_PAR_DEFAUT;
  } catch {
    // Stockage refusé (navigation privée stricte) : le défaut, sans planter.
    return THEME_PAR_DEFAUT;
  }
}

export function choisirTheme(choix: ChoixTheme): void {
  try {
    window.localStorage.setItem(CLE_THEME, choix);
  } catch {
    // Non persisté, mais appliqué pour cette session.
  }
  document.documentElement.dataset.themeHermes = choix;
  window.dispatchEvent(new Event(EVENEMENT));
}

function abonner(rappel: () => void): () => void {
  const surStockage = (e: StorageEvent) => { if (e.key === CLE_THEME) rappel(); };
  window.addEventListener(EVENEMENT, rappel);
  window.addEventListener("storage", surStockage);
  return () => {
    window.removeEventListener(EVENEMENT, rappel);
    window.removeEventListener("storage", surStockage);
  };
}

export function useChoixTheme(): ChoixTheme {
  return useSyncExternalStore(abonner, lireChoixTheme, () => THEME_PAR_DEFAUT);
}
