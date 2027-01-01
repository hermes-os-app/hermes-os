"use client";

import { useEffect } from "react";
import { usePreferences } from "@/hooks/use-preferences";

/** Le dictionnaire ne se télécharge que pour qui l'a choisi. */
export function useLangue() {
  const langue = usePreferences((p) => p.langue);
  useEffect(() => {
    if (langue === "fr") return;
    let defaire: (() => void) | null = null, parti = false;
    void Promise.all([import("@/lib/langue"), import("@/langues/en.json")])
      .then(([m, d]) => { if (!parti) defaire = m.traduirePage(document.body, d.default as Record<string, string>, langue); })
      .catch(() => undefined);
    return () => { parti = true; defaire?.(); };
  }, [langue]);
}
