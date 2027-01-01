/**
 * Galaxie-horloge : la forme porte les données. Ce que ces tests empêchent :
 * un nœud sans date placé parmi les anciens (il ferait croire à un oubli
 * mesuré), un éclat qui ne décroît pas, une place qui change d'un rendu à l'autre.
 */
import { describe, expect, it } from "vitest";
import { RMAX, RMIN, RSANS, ageDe, eclat, gaussDe, rayonDe, xAge } from "./moteur";

describe("moteur de la galaxie", () => {
  it("le cœur est maintenant, le bord est l'oubli", () => {
    expect(rayonDe(0)).toBe(RMIN);
    expect(rayonDe(2160)).toBe(RMAX);
    expect(rayonDe(1)).toBeLessThan(rayonDe(24));
    expect(rayonDe(24)).toBeLessThan(rayonDe(168));
  });

  it("un nœud sans date va dans son propre anneau, hors de l'axe du temps", () => {
    expect(rayonDe(null)).toBe(RSANS);
    expect(RSANS).toBeGreaterThan(RMAX);
    expect(eclat(null)).toBe(0);
  });

  it("l'éclat décroît continûment et s'éteint à sept jours", () => {
    expect(eclat(0)).toBe(1);
    expect(eclat(1)).toBeGreaterThan(eclat(24));
    expect(eclat(24)).toBeGreaterThan(0);
    expect(eclat(168)).toBe(0);
    expect(eclat(500)).toBe(0);
  });

  it("l'axe du spectrographe est celui des anneaux", () => {
    expect(xAge(0)).toBe(0);
    expect(xAge(2160)).toBe(1);
    expect(rayonDe(24)).toBeCloseTo(RMIN + (RMAX - RMIN) * xAge(24));
  });

  it("un astre garde sa place : le placement ne dépend que de son identifiant", () => {
    expect(gaussDe("mission:a")).toBe(gaussDe("mission:a"));
    expect(gaussDe("mission:a")).not.toBe(gaussDe("mission:b"));
    expect(Math.abs(gaussDe("x"))).toBeLessThanOrEqual(1);
  });

  it("l'âge vient de l'instant d'activité, ou n'existe pas", () => {
    expect(ageDe(undefined, 10)).toBeNull();
    expect(ageDe(0, 10)).toBeNull();
    expect(ageDe(Date.UTC(2026, 10, 14, 10), Date.UTC(2026, 10, 14, 12))).toBe(2);
  });
});
