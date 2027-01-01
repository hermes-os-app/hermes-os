import { describe, expect, it } from "vitest";
import type { JourDTO } from "@/services/client";
import { dinersARepasser, lireSaisie } from "./saisie-agenda";

// Du lundi 21 au dimanche 27 décembre 2026.
const jours = Array.from({ length: 7 }, (_, i) => ({ date: `2026-12-${21 + i}`, nom: "", evenements: [], anniversaires: [], repas: null })) as unknown as JourDTO[];
const lire = (t: string) => lireSaisie(t, jours, "2026-12-26");

describe("lireSaisie", () => {
  it("lit le jour et l'heure dans la phrase, et les retire du titre", () => {
    expect(lire("dentiste mardi à 15h30")).toEqual({ titre: "dentiste", jour: "2026-12-22", heure: "15:30" });
    expect(lire("match demain 20h")).toEqual({ titre: "match", jour: "2026-12-27", heure: "20:00" });
    expect(lire("cinéma ce soir")).toEqual({ titre: "cinéma", jour: "2026-12-26", heure: "19:00" });
    expect(lire("déjeuner le jeudi à midi")).toEqual({ titre: "déjeuner", jour: "2026-12-24", heure: "12:00" });
  });
  it("laisse au titre ce qui n'est ni un jour ni une heure", () => {
    expect(lire("acheter 6 œufs")).toEqual({ titre: "acheter 6 œufs", jour: undefined, heure: undefined });
    expect(lire("appeler Vendredine")).toEqual({ titre: "appeler Vendredine", jour: undefined, heure: undefined });
  });
  it("n'invente pas de jour hors de la semaine affichée", () => {
    expect(lire("piscine après-demain").jour).toBeUndefined();
  });
});

describe("dinersARepasser", () => {
  const avec = (...plats: (string | null)[]) => jours.map((j, i) => ({ ...j, repas: plats[i] ? { plat: plats[i] } : null })) as unknown as JourDTO[];
  it("ne remplit que les soirs vides, jour pour jour", () => {
    expect(dinersARepasser(avec(null, "gratin"), avec("pâtes", "riz", "soupe"))).toEqual([{ date: "2026-12-21", plat: "pâtes" }, { date: "2026-12-23", plat: "soupe" }]);
    expect(dinersARepasser(avec(), undefined)).toEqual([]);
  });
});
