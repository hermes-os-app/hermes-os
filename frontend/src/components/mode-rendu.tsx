"use client";

import { useEffect } from "react";
import { useStudioNight } from "@/hooks/use-api";

/** Pendant une file du Studio, `<html data-rendu>` coupe animations et flous (globals.css) : la carte va au rendu. */
export function ModeRendu() {
  const enCours = Boolean(useStudioNight().data?.en_cours);
  useEffect(() => {
    document.documentElement.toggleAttribute("data-rendu", enCours);
    return () => document.documentElement.removeAttribute("data-rendu");
  }, [enCours]);
  return null;
}
