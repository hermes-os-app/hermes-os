import type { EtatAthena } from "@/features/garde/athena-moteur";
export type VueAegis = "silhouette" | "visage" | "chouette" | "bouclier";
export type MoteurAegis = {
  maj(e: EtatAthena): void;
  pas(dt: number, calme?: boolean): void;
  taille(w: number, h: number, px?: number): void;
  vue(v: VueAegis): void;
  laquelle(): VueAegis;
  accent(c: string): void;
  tourne(dx: number, dy: number): void;
  lache(): void;
  /** Place à l'écran des trois portes, dans l'ordre de `EtatAthena.portes`. */
  portes(): [number, number][];
  touche(x: number, y: number): { l: string; x: number; y: number; porte?: number } | null;
  detruire(): void;
};
export function creerAegis(toile: HTMLCanvasElement, sculpture: string, reglage?: { etoiles?: number; lueur?: boolean; px?: number }): Promise<MoteurAegis>;
