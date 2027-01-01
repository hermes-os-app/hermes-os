"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { variablesDePalette, type OmarchyThemePalette } from "./omarchy-palette";
import { useChoixTheme } from "./choix-theme";
import { useCockpitStore } from "@/hooks/use-store";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";


function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isStringRecord(value: unknown): value is Record<string, string> {
  if (!isRecord(value)) return false;
  return Object.values(value).every((item) => typeof item === "string");
}

function isPalette(value: unknown): value is OmarchyThemePalette {
  if (!isRecord(value)) return false;
  return typeof value.theme === "string"
    && (value.mode === "dark" || value.mode === "light")
    && (value.source === null || typeof value.source === "string")
    && isStringRecord(value.colors)
    && typeof value.available === "boolean"
    && typeof value.reason === "string";
}

async function loadPalette(): Promise<OmarchyThemePalette> {
  const response = await fetch(`${API_BASE}/bridge/omarchy/theme/colors`, {
    headers: { "Content-Type": "application/json" },
  });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  const value: unknown = await response.json();
  if (!isPalette(value)) throw new Error("Invalid Omarchy theme payload");
  return value;
}

const DERIVED_PROPERTIES = [
  "--omarchy-theme-name",
  "--hermes-bg-deep", "--hermes-bg", "--hermes-surface", "--hermes-card",
  "--hermes-elevated", "--hermes-border", "--hermes-border-bright",
  "--hermes-sodium", "--hermes-sodium-deep", "--hermes-glacier", "--hermes-steel",
  "--hermes-arc", "--hermes-gold", "--hermes-alarm", "--hermes-text",
  "--hermes-text-bright", "--hermes-muted", "--hermes-dim",
] as const;

function clearPalette(): void {
  const root = document.documentElement;
  for (const property of DERIVED_PROPERTIES) root.style.removeProperty(property);
  delete root.dataset.omarchyTheme;
  delete root.dataset.omarchyMode;
  root.classList.remove("omarchy-theme-ready");
}

function setProperty(name: string, value: string | undefined): void {
  if (value) document.documentElement.style.setProperty(name, value);
}

/** Palette Omarchy → variables structurelles Hermes (méga-prompt §17).
 *
 *  2026-09-27 : les bordures prenaient `muted` et `foreground` bruts. Sur
 *  Osaka Jade, `foreground` est un ivoire (#C1C497) — chaque panneau était
 *  cerclé de crème. Les bordures, le fond des cartes et les textes
 *  secondaires sont désormais dérivés de l'accent et du fond du thème,
 *  pour que l'interface prenne la teinte du fond d'écran plutôt que de le
 *  contredire. L'échelle de santé (`arc`/`gold`/`alarm`) prend les
 *  couleurs *vives* du thème : sur Osaka Jade, `yellow` vaut #459451, un
 *  vert — un avertissement vert ne se lirait plus comme un avertissement. */
function applyPalette(palette: OmarchyThemePalette): void {
  if (!palette.available) {
    clearPalette();
    return;
  }
  setProperty("--omarchy-theme-name", palette.theme);
  for (const [nom, valeur] of Object.entries(variablesDePalette(palette))) setProperty(nom, valeur);
  document.documentElement.dataset.omarchyTheme = palette.theme;
  document.documentElement.dataset.omarchyMode = palette.mode;
  document.documentElement.classList.add("omarchy-theme-ready");
}

/** Le nom du thème Omarchy actif, pour l'afficher — `null` tant que le
 *  pont n'a rien lu (premier rendu : repli SODIUM). */
export function useNomThemeOmarchy(): string | null {
  const choix = useChoixTheme();
  const { data } = useQuery({ queryKey: ["omarchy", "theme", "palette"], queryFn: loadPalette, staleTime: 60_000,
    retry: false, enabled: choix === "omarchy" });
  return choix === "omarchy" && data?.available ? data.theme : null;
}

/** La palette Omarchy telle que lue, pour dire pourquoi elle ne s'applique
 *  pas (thème introuvable, pont injoignable) quand elle est choisie. */
export function useEtatPaletteOmarchy() {
  const choix = useChoixTheme();
  return useQuery({ queryKey: ["omarchy", "theme", "palette"], queryFn: loadPalette, staleTime: 60_000,
    retry: false, enabled: choix === "omarchy" });
}

export function OmarchyThemeBridge() {
  const choix = useChoixTheme();
  const flux = useCockpitStore((e) => e.wsConnected);
  const palette = useQuery({
    queryKey: ["omarchy", "theme", "palette"],
    queryFn: loadPalette,
    staleTime: 60_000,
    // Le flux temps réel porte l'empreinte du thème et fait relire la palette quand elle change
    // (`FluxEvenements`) ; la relecture périodique ne sert que lorsqu'il est coupé.
    refetchInterval: flux ? false : 60_000,
    refetchOnWindowFocus: true,
    retry: false,
    // Braise choisi : la palette n'est ni lue ni suivie.
    enabled: choix === "omarchy",
  });

  useEffect(() => {
    document.documentElement.dataset.themeHermes = choix;
    // Braise : les variables natives de `globals.css`, sans aucune
    // surcharge — un changement de thème Omarchy n'y touche plus.
    if (choix === "braise") clearPalette();
    else if (palette.data) applyPalette(palette.data);
    else if (palette.isError) clearPalette();
  }, [choix, palette.data, palette.isError]);

  return null;
}