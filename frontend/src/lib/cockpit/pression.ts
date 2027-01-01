/** La pression machine, lue — pas jugée (2026-10-08).
 *
 *  **La règle.** Un niveau n'est donné que si deux choses existent : une
 *  mesure physique (`occupation_mesuree`) et les seuils du `ResourceManager`
 *  servis par `/cockpit/overview` (85 % alerte, 95 % critique à ce jour).
 *  C'est la même règle que celle qui publie `memory.warning` et
 *  `vram.limit_reached` côté backend : le Cockpit ne peut donc pas dire
 *  « critique » quand le backend dit « sain », ni l'inverse. Sans mesure ou
 *  sans seuil, le niveau est `null` et l'écran dit pourquoi.
 *
 *  **L'explication.** Chaque maillon de `chaine` est un fait mesuré ou
 *  déclaré, jamais une supposition : l'occupation, le modèle qui la porte
 *  (déclaré par `config/models.yaml`), et ce qui tiendrait dans ce qui
 *  reste. */

import type { ResourceStatus } from "@/types/hermes";
import type { MesureSysteme, SeuilsRessources } from "@/types/cockpit";
import type { SystemModelDTO } from "@/services/client";
import { vramLibre, vramOccupee, vramPourcent } from "@/lib/format";

export type NiveauPression = "normale" | "elevee" | "critique";

export const LIBELLE_NIVEAU: Record<NiveauPression, string> = {
  normale: "marge confortable",
  elevee: "marge faible",
  critique: "critique",
};

export const TEINTE_NIVEAU: Record<NiveauPression, string> = {
  normale: "var(--hermes-arc)",
  elevee: "var(--hermes-gold)",
  critique: "var(--hermes-alarm)",
};

export function niveau(pct: number | null, seuil: { alerte_pct: number; critique_pct: number } | undefined): NiveauPression | null {
  if (pct === null || !seuil) return null;
  if (pct >= seuil.critique_pct) return "critique";
  if (pct >= seuil.alerte_pct) return "elevee";
  return "normale";
}

const GIO = 1024 ** 3;

export interface LecturePression {
  vram: {
    occupee: number | null;
    totale: number | null;
    libre: number | null;
    pct: number | null;
    niveau: NiveauPression | null;
    /** Pourquoi il n'y a pas de niveau, quand il n'y en a pas. */
    sansNiveau: string | null;
  };
  ram: { occupee: number; totale: number; pct: number; niveau: NiveauPression | null } | null;
  /** Depuis `system.metrics` (WebSocket) : `null` si le flux est coupé ou
   *  si la sonde ne publie pas la valeur. */
  cpuPct: number | null;
  gpuPct: number | null;
  swap: { occupee_gb: number; totale_gb: number } | null;
  temperature: { bord: number | null; jonction: number | null; alerte: number | null; depasse: boolean };
  resident: { tag: string; vram_gb: number | null; roles: string[] } | null;
  /** Les modèles de la flotte dont l'empreinte déclarée tient dans la VRAM
   *  libre mesurée, à côté du résident. */
  tiennentACote: { tag: string; vram_gb: number }[] | null;
  plusPetit: { tag: string; vram_gb: number } | null;
  chaine: string[];
}

export function lirePression(
  res: ResourceStatus | undefined,
  mesure: MesureSysteme | null,
  seuils: SeuilsRessources | null | undefined,
  flotte: SystemModelDTO[] | undefined,
): LecturePression {
  const occupee = vramOccupee(res?.gpu);
  const libre = vramLibre(res?.gpu);
  const pct = vramPourcent(res?.gpu);
  const n = niveau(pct, seuils?.vram);
  const sansNiveau = !res ? "lecture en cours"
    : !res.gpu?.available ? "aucune carte détectée"
    : pct === null ? "occupation non mesurée (aucune sonde physique)"
    : !seuils?.vram ? "seuils du ResourceManager indisponibles"
    : null;

  const ramPct = typeof res?.ram?.usage_pct === "number" ? res.ram.usage_pct : null;
  const ram = res?.ram && ramPct !== null
    ? { occupee: res.ram.used_bytes, totale: res.ram.total_bytes, pct: ramPct, niveau: niveau(ramPct, seuils?.ram) }
    : null;

  const residentDto = flotte?.find((m) => m.loaded) ?? null;
  const resident = residentDto ? { tag: residentDto.tag, vram_gb: residentDto.vram_gb, roles: residentDto.roles } : null;
  const autres = (flotte ?? []).filter((m) => !m.loaded && typeof m.vram_gb === "number") as (SystemModelDTO & { vram_gb: number })[];
  const plusPetitDto = autres.reduce<(SystemModelDTO & { vram_gb: number }) | null>((min, m) => (!min || m.vram_gb < min.vram_gb ? m : min), null);
  const tiennent = libre === null || !flotte ? null
    : autres.filter((m) => m.vram_gb * GIO <= libre).map((m) => ({ tag: m.tag, vram_gb: m.vram_gb }));

  const bord = res?.gpu?.temperature_celsius ?? null;
  const jonction = res?.gpu?.temperature_hotspot_celsius ?? null;
  const alerteTemp = seuils?.temperature_alerte_c ?? null;

  const chaine: string[] = [];
  if (n && n !== "normale" && occupee !== null && libre !== null) {
    chaine.push(`VRAM ${Math.round(pct!)} % — au-delà du seuil d'alerte (${seuils!.vram!.alerte_pct} %)`);
    if (resident) chaine.push(`portée par ${resident.tag}${resident.vram_gb ? ` (${resident.vram_gb.toFixed(2)} Gio déclarés)` : ""}`);
    if (tiennent && plusPetitDto) {
      chaine.push(tiennent.length === 0
        ? `${(libre / GIO).toFixed(2)} Gio libres : aucun autre modèle de la flotte n'y tient (le plus petit déclare ${plusPetitDto.vram_gb.toFixed(2)} Gio) — un second modèle déconseillé`
        : `${(libre / GIO).toFixed(2)} Gio libres : ${tiennent.length} modèle(s) y tiennent encore`);
    }
  }

  const m = mesure;
  return {
    vram: { occupee, totale: res?.gpu?.vram_total_bytes ?? null, libre, pct, niveau: n, sansNiveau },
    ram,
    cpuPct: typeof m?.cpu_load_pct === "number" ? m.cpu_load_pct : null,
    gpuPct: typeof m?.gpu?.load_pct === "number" ? m.gpu.load_pct : (typeof res?.gpu?.utilization_pct === "number" ? res.gpu.utilization_pct : null),
    swap: typeof m?.swap_used_gb === "number" && typeof m?.swap_total_gb === "number" ? { occupee_gb: m.swap_used_gb, totale_gb: m.swap_total_gb } : null,
    temperature: { bord, jonction, alerte: alerteTemp, depasse: alerteTemp !== null && bord !== null && bord > alerteTemp },
    resident,
    tiennentACote: tiennent,
    plusPetit: plusPetitDto ? { tag: plusPetitDto.tag, vram_gb: plusPetitDto.vram_gb } : null,
    chaine,
  };
}
