/** Les lectures propres au Foyer « pont de commandement » (2026-11-15) :
 *  fraîcheur de la mesure, touches 1-5, extrait du briefing, disques.
 *  VRAM, RAM et température n'ont pas de tuile : l'anneau de l'opérateur et
 *  la barre du haut les donnent déjà (doublon retiré à la demande de
 *  l'opérateur, 2026-11-15). */
import type { DisqueDTO } from "@/services/client";

/** Âge d'une mesure en secondes, `null` si aucune n'est jamais arrivée. */
export function ageMesure(recuLe: string | undefined | null, nowMs: number): number | null {
  if (!recuLe) return null;
  const t = Date.parse(recuLe);
  return Number.isNaN(t) ? null : Math.max(0, Math.round((nowMs - t) / 1000));
}

/** Au-delà, la trame est réputée figée : la barre du haut publie à la seconde. */
export const MESURE_FIGEE_S = 15;

export function libelleFraicheur(age: number | null): { texte: string; figee: boolean } {
  if (age === null) return { texte: "aucune mesure reçue", figee: true };
  if (age > MESURE_FIGEE_S) return { texte: `mesure figée depuis ${age < 120 ? `${age} s` : `${Math.round(age / 60)} min`}`, figee: true };
  return { texte: age <= 1 ? "mesuré à l'instant" : `mesuré il y a ${age} s`, figee: false };
}

/** Les premières lignes du briefing, sans titres Markdown ni lignes vides. */
export function extraitBriefing(texte: string | undefined | null, lignes = 3): string[] {
  if (!texte) return [];
  return texte.split("\n").map((l) => l.replace(/^#+\s*|^[-*]\s+|\*\*/g, "").trim()).filter(Boolean).slice(0, lignes);
}

const GIO = 1024 ** 3;

/** Une taille de disque lisible : « 931 Gio », « 1,8 Tio ». */
export function taille(octets: number): string {
  const g = octets / GIO;
  return g >= 1000 ? `${(g / 1024).toFixed(1).replace(".", ",")} Tio` : `${Math.round(g)} Gio`;
}

export interface LectureDisque {
  nom: string; type: "NVMe" | "SSD" | "HDD"; modele: string; montages: string;
  pct: number | null; texte: string; plein: boolean;
}

/** Un disque se lit sur sa partie montée et mesurée : une partition non montée
 *  n'est pas « vide », elle n'est pas mesurée, et le texte le dit. */
export function lireDisque(d: DisqueDTO, seuilPlein = 90): LectureDisque {
  const type = d.type === "nvme" ? "NVMe" : d.type === "ssd" ? "SSD" : "HDD";
  const montages = d.partitions.map((p) => p.monte_sur).filter((m): m is string => !!m).join(" · ");
  if (!d.occupation_mesuree || d.utilise_octets === null || !d.taille_mesuree_octets) {
    return { nom: d.nom, type, modele: d.modele ?? d.nom, montages, pct: null, texte: `${taille(d.taille_octets)} · non monté, non mesuré`, plein: false };
  }
  const pct = (d.utilise_octets / d.taille_mesuree_octets) * 100;
  return {
    nom: d.nom, type, modele: d.modele ?? d.nom, montages, pct, plein: pct >= seuilPlein,
    texte: `${taille(d.taille_mesuree_octets - d.utilise_octets)} libres sur ${taille(d.taille_mesuree_octets)}`,
  };
}

/** « Principal », « HDD1 » : le nom sous lequel on connaît un disque. Le modèle exact reste au survol. */
export function nomDisque(d: LectureDisque): string {
  const points = d.montages.split(" · ").filter(Boolean);
  if (!points.length) return d.modele;
  return points.includes("/") ? "Principal" : points[0].split("/").filter(Boolean).pop() ?? d.modele;
}
