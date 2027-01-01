/* Galaxie-horloge du Neural Core (spec `.scratch/neural-core/spec.md`, validée
   le 2026-11-13). Fonctions pures : placement, éclat, projection. Le rendu est
   dans `scene.tsx`, sur un canevas 2D : le GPU sert l'inférence.

   La forme porte les données : le rayon est l'âge de la dernière activité
   (échelle log, le cœur = maintenant), chaque famille est un bras spiral, et la
   couleur ne dit que l'éclat. Un nœud sans date n'est pas placé comme ancien :
   il va dans l'anneau « sans date », au-delà du bord. */

export const RMIN = 34;
export const RMAX = 330;
/** Bord de l'anneau des nœuds sans date. */
export const RSANS = RMAX + 34;
/** Âges en heures : 5 min au cœur, 90 jours au bord. */
export const AMIN = 0.08;
export const AMAX = 2160;
/** Un nœud s'éteint en 7 jours. */
export const EXTINCTION_H = 168;

export const GRADUATIONS: [number, string][] = [[1, "1 h"], [24, "24 h"], [168, "7 j"], [720, "30 j"]];

const borne = (v: number) => Math.max(0, Math.min(1, v));

/** Position 0..1 sur l'axe du temps (échelle log). */
export function xAge(ageH: number): number {
  return borne(Math.log(Math.max(ageH, AMIN) / AMIN) / Math.log(AMAX / AMIN));
}

export function rayonDe(ageH: number | null): number {
  return ageH === null ? RSANS : RMIN + (RMAX - RMIN) * xAge(ageH);
}

/** 1 juste après une activité, 0 à 7 jours ; 0 sans date. */
export function eclat(ageH: number | null): number {
  if (ageH === null) return 0;
  return borne(1 - Math.log(Math.max(ageH, AMIN) / AMIN) / Math.log(EXTINCTION_H / AMIN));
}

export type RGB = [number, number, number];
export type Palette = { fond: RGB; texte: RGB; braise: RGB; or: RGB; blanc: RGB; cendre: RGB; froid: RGB };

export const melange = (a: RGB, b: RGB, t: number): RGB =>
  a.map((v, i) => Math.round(v + (b[i] - v) * t)) as RGB;

/** Cendre → braise → or → blanc, selon l'éclat. */
export function teinte(b: number, p: Palette): RGB {
  if (b > 0.66) return melange(p.or, p.blanc, (b - 0.66) / 0.34);
  if (b > 0.33) return melange(p.braise, p.or, (b - 0.33) / 0.33);
  return melange(p.cendre, p.braise, b / 0.33);
}

/** Hachage stable d'un identifiant : un nœud garde sa place d'un rendu à l'autre. */
export function hache(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0) / 4294967296;
}

/** Gaussienne approchée et déterministe, dans [-1, 1]. */
export function gaussDe(s: string): number {
  return (hache(s + "a") + hache(s + "b") + hache(s + "c") - 1.5) / 1.5;
}

const PAS = 0.42;
/** Angle d'un point d'un bras. `off` écarte du centre du bras, `spin` fait tourner le disque. */
export function angle(bras: number, nbBras: number, r: number, off: number, spin: number): number {
  return (bras * Math.PI * 2) / nbBras + (Math.log(r / RMIN) / PAS) * 0.55 + off * (1 + r / 200)
    + spin * Math.sqrt(RMIN / r);
}

/** Épaisseur du disque : épais au centre, mince au bord. */
export const epaisseur = (r: number) => 16 + 62 * Math.exp(-r / 110);

export type P3 = { x: number; y: number; z: number };
export type Camera = { rot: number; tilt: number; zoom: number };
export type Projete = { X: number; Y: number; k: number; z: number };

export function projeter(p: P3, cam: Camera, W: number, H: number): Projete {
  const c = Math.cos(cam.rot), s = Math.sin(cam.rot);
  const x = p.x * c - p.z * s, z1 = p.x * s + p.z * c;
  const ct = Math.cos(cam.tilt), st = Math.sin(cam.tilt);
  const y = p.y * ct - z1 * st, z = p.y * st + z1 * ct;
  const k = (520 / (520 + z)) * cam.zoom * (Math.min(W, H) / 710);
  return { X: W / 2 + x * k, Y: H / 2 + y * k, k, z };
}

/** Âge en heures depuis un instant (ms), ou `null`. */
export const ageDe = (instant: number | undefined, maintenant: number): number | null =>
  instant ? Math.max(0, (maintenant - instant) / 3_600_000) : null;

export const formatAge = (h: number | null) =>
  h === null ? "sans date" : h < 1 ? `${Math.round(h * 60)} min` : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} j`;
