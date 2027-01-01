"use client";

import { create } from "zustand";

/** Les préférences d'affichage de ce navigateur (2026-12-23). Le reste des réglages vit côté serveur.
 *
 *  `tailleTexte` agit sur la racine : toutes les tailles de l'interface sont en `rem`, donc un seul réglage
 *  agrandit tout, menus et tableaux compris. Le zoom du navigateur grossissait aussi les canevas et cassait leur
 *  cadrage. */
export type TailleTexte = 100 | 115 | 130 | 150;
export type Animations = "systeme" | "reduites";
export type Mode = "complet" | "simple";
export type Contraste = "normal" | "fort";
export type Langue = "fr" | "en";

export interface Preferences {
  tailleTexte: TailleTexte;
  animations: Animations;
  /** Montrer aussi, dans les menus, les projets créés par les bancs et les essais. */
  projetsEssai: boolean;
  /** `simple` : l'Arsenal, les mesures de la machine et le détail de la Garde sont repliés. Tout reste ouvrable par la
   *  recherche, et rien ne change dans ce que Hermes OS fait ni surveille (proposition 46, 2026-12-26). */
  mode: Mode;
  contraste: Contraste;
  langue: Langue;
}

const TAILLES: TailleTexte[] = [100, 115, 130, 150];
export const CLE_PREFERENCES = "hermes.preferences";
export const PREFERENCES_PAR_DEFAUT: Preferences = { tailleTexte: 100, animations: "systeme", projetsEssai: false, mode: "complet", contraste: "normal", langue: "fr" };

/** Lu au chargement du fichier : les écrans posent leurs propres clés avant que les préférences ne soient lues. */
const DEJA_EMPLOYE = (() => {
  try { return Object.keys(window.localStorage).some((c) => c.startsWith("hermes")); } catch { return false; }
})();

/** Sans choix enregistré, la langue du navigateur : un anglophone ouvrait une interface en français, dont le réglage de langue était lui
 *  aussi en français (Linux neuf, 2026-12-31). Un Hermes OS déjà employé ici garde le français, quel que soit son navigateur. */
function langueDeDepart(): Langue {
  return DEJA_EMPLOYE || /^fr\b/i.test(window.navigator.language || "fr") ? "fr" : "en";
}

export function lirePreferences(): Preferences {
  try {
    const lu = JSON.parse(window.localStorage.getItem(CLE_PREFERENCES) ?? "{}") as Partial<Preferences>;
    return {
      tailleTexte: TAILLES.includes(lu.tailleTexte as TailleTexte) ? (lu.tailleTexte as TailleTexte) : 100,
      animations: lu.animations === "reduites" ? "reduites" : "systeme",
      projetsEssai: lu.projetsEssai === true,
      mode: lu.mode === "simple" ? "simple" : "complet",
      contraste: lu.contraste === "fort" ? "fort" : "normal",
      langue: lu.langue === "en" || lu.langue === "fr" ? lu.langue : langueDeDepart(),
    };
  } catch {
    return PREFERENCES_PAR_DEFAUT;
  }
}

export function appliquerPreferences(p: Preferences): void {
  const racine = document.documentElement;
  racine.style.fontSize = p.tailleTexte === 100 ? "" : `${p.tailleTexte}%`;
  racine.toggleAttribute("data-calme", p.animations === "reduites");
  racine.toggleAttribute("data-contraste", p.contraste === "fort");
  racine.toggleAttribute("data-simple", p.mode === "simple");
}

export const usePreferences = create<Preferences & { regler: (p: Partial<Preferences>) => void; charger: () => void }>((set, get) => ({
  ...PREFERENCES_PAR_DEFAUT,
  regler: (p) => {
    const { regler: _r, charger: _c, ...actuelles } = get();
    const suite: Preferences = { ...actuelles, ...p };
    set(suite);
    appliquerPreferences(suite);
    try { window.localStorage.setItem(CLE_PREFERENCES, JSON.stringify(suite)); } catch { /* valable pour cette fenêtre */ }
  },
  charger: () => {
    const lues = lirePreferences();
    set(lues);
    appliquerPreferences(lues);
    // Retenue dès la première ouverture : les clés posées ensuite par les écrans feraient passer l'installation pour ancienne.
    try { window.localStorage.setItem(CLE_PREFERENCES, JSON.stringify(lues)); } catch { /* valable pour cette fenêtre */ }
  },
}));
