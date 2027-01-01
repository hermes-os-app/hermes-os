"use client";

import { useCallback, useEffect, useState } from "react";
import type { PalierQualite } from "@/components/forge3d/moteur";

export interface PrefsScene {
  vue: "scene" | "plan";
  qualite: PalierQualite;
  fps: 30 | 60;
}

const CLE_PREFS = "hermes.factory.scene";

/** Préférences de la scène, gardées dans le navigateur : la 3D par défaut, 30 images/s, rendu standard. Une valeur
 *  illisible ou hors liste retombe sur le défaut plutôt que de casser l'écran. `scene3d` (ancien format booléen)
 *  est relu pour ne pas perdre le choix de l'opérateur. */
export function lirePrefs(brut: unknown, defaut: PrefsScene): PrefsScene {
  const b = (brut && typeof brut === "object" ? brut : {}) as Record<string, unknown>;
  const vue = b.vue === "plan" || b.vue === "scene" ? b.vue : b.scene3d === false ? "plan" : defaut.vue;
  return {
    vue,
    qualite: b.qualite === "frugal" || b.qualite === "standard" ? b.qualite : defaut.qualite,
    fps: b.fps === 60 || b.fps === 30 ? b.fps : defaut.fps,
  };
}

export function usePrefsScene(): [PrefsScene, (p: Partial<PrefsScene>) => void] {
  const [prefs, setPrefs] = useState<PrefsScene>({ vue: "scene", qualite: "standard", fps: 30 });
  useEffect(() => {
    try {
      const brut = JSON.parse(window.localStorage.getItem(CLE_PREFS) ?? "{}");
      setPrefs((x) => lirePrefs(brut, x));
    } catch { /* stockage indisponible : les défauts restent */ }
  }, []);
  const maj = useCallback((n: Partial<PrefsScene>) => {
    setPrefs((x) => {
      const v = { ...x, ...n };
      try { window.localStorage.setItem(CLE_PREFS, JSON.stringify(v)); } catch { /* idem */ }
      return v;
    });
  }, []);
  return [prefs, maj];
}
