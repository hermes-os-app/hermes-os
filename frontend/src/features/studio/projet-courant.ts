"use client";

import { useEffect, useState } from "react";

/** Le projet ouvert dans le Studio, gardé dans ce navigateur. À part de l'écran : la palette Ctrl+K le choisit aussi. */
const CLE = "hermes.studio.projet";
const EVENEMENT = "hermes-studio-projet";
// Sans stockage (navigation privée, tests), le projet courant dure le temps de la page.
let memoire = "";
const stockage = () => { try { return window.localStorage ?? null; } catch { return null; } };

export function choisirProjetStudio(p: string): void {
  memoire = p;
  stockage()?.setItem(CLE, p);
  window.dispatchEvent(new Event(EVENEMENT));
}

export function useProjetCourant(): [string, (p: string) => void] {
  const [projet, setProjet] = useState("");
  useEffect(() => {
    const lire = () => setProjet(stockage()?.getItem(CLE) ?? memoire);
    lire();
    window.addEventListener(EVENEMENT, lire);
    return () => window.removeEventListener(EVENEMENT, lire);
  }, []);
  return [projet, choisirProjetStudio];
}
