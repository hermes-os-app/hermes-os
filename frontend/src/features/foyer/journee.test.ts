import { describe, expect, it } from "vitest";
import type { ApprobationAegis } from "@/types/hermes";
import type { BancPasseDTO, RoutinesDTO } from "@/services/client";
import { composerJournee, placerEtiquettes, touteLaJournee, type Moment } from "./journee";

const midi = new Date(2026, 11, 28, 12, 0);
const s = (h: number, m = 0) => new Date(2026, 11, 28, h, m).getTime() / 1000;
const accord = (id: string, h: number, m: number, o: Partial<ApprobationAegis> = {}) => ({
  id, status: "approved", created_at: new Date(2026, 11, 28, h, m).toISOString(), requesting_agent: "cockpit:c70e41aa", description: "Écrire notes.txt", ...o }) as ApprobationAegis;
const passe = (o: Partial<BancPasseDTO>): BancPasseDTO => ({ id: "p", genre: "profil", role: "", modeles: ["lfm3"], options: {}, statut: "terminee", message: "", resultat: {}, cree_le: 0, commence_le: null, fini_le: null, ...o });
const routines = (passages: RoutinesDTO["ticker"]["passages"], elements: unknown[] = []) =>
  ({ disponible: true, erreur: null, elements, ticker: { actif: true, en_cours: false, dernier_passage: null, erreur: null, passages } }) as RoutinesDTO;

describe("ta journée", () => {
  it("deux accords voisins n'en font qu'un, sans l'identifiant de qui l'a demandé", () => {
    const m = composerJournee({ maintenant: midi, approbations: [accord("a", 0, 37), accord("b", 0, 41, { status: "refused" }), accord("c", 9, 0), accord("d", 10, 0, { status: "pending" })] });
    expect(m.map((x) => x.nom)).toEqual(["2 accords", "1 accord"]);
    expect(m[0].detail).toMatch(/^1 refusée, 1 acceptée/);
    // Les étiquettes du fil du jour affichaient « cockpit:c70e… ».
    expect(JSON.stringify(m)).not.toMatch(/c70e/);
  });

  it("le passage qui a livré le briefing ne se répète pas à côté de lui", () => {
    const m = composerJournee({ maintenant: midi, briefing: { job: "b", a: s(5, 14), texte: "Bonjour", wav: null },
      routines: routines([{ a: s(5, 14), statut: "echec" }, { a: s(8), statut: "echec", raison: "carte tenue" }, { a: s(9), statut: "passee" }]) });
    expect(m.map((x) => [x.nom, x.ton])).toEqual([["Briefing", undefined], ["Routine en échec", "mal"]]);
  });

  it("des bancs qui se suivent font un seul moment ; ceux de la nuit prochaine sont à venir", () => {
    const m = composerJournee({ maintenant: midi, bancs: [
      passe({ id: "1", commence_le: s(6), fini_le: s(8) }), passe({ id: "2", modeles: ["muse"], commence_le: s(8), statut: "en_cours" }),
      passe({ id: "3", modeles: ["gyro"], statut: "en_attente", options: { nuit: true, des: s(24), jusqu_a: s(28, 30) } }), passe({ id: "4", statut: "en_attente" })] });
    expect(m).toHaveLength(2);
    expect(m[0]).toMatchObject({ a: 6, fin: 12, nom: "2 modèles au banc", quand: "Depuis 06:00" });
    expect(m[1]).toMatchObject({ a: 24, fin: 28.5, titre: "Banc de Gyro" });
  });

  it("garde les rendez-vous jusqu'à demain matin, et met à part ce qui dure toute la journée", () => {
    const jour = (date: string, evenements: { id: string; titre: string; debut: number; entier?: boolean }[]) => ({ date, nom: "", evenements, anniversaires: date.endsWith("28") ? ["Léo"] : [], repas: null, moments: { matin: null, midi: null, gouter: null, diner: null } });
    const jours = [jour("2026-12-28", [{ id: "a", titre: "Dentiste", debut: s(16) }, { id: "b", titre: "Congé", debut: s(0), entier: true }]), jour("2026-12-29", [{ id: "c", titre: "Train", debut: s(29) }, { id: "d", titre: "Tard", debut: s(40) }])];
    expect(composerJournee({ maintenant: midi, jours }).map((x) => x.quand)).toEqual(["Aujourd'hui à 16:00", "Demain à 05:00"]);
    expect(touteLaJournee(jours, midi)).toEqual(["Anniversaire de Léo", "Congé"]);
  });
});

describe("les étiquettes", () => {
  const m = (a: number, nom = "Rendez-vous"): Moment => ({ cle: `${a}`, a, nom, heure: "", quand: "", titre: "", detail: "" });
  it("ne se recouvrent jamais, ne débordent pas, et celle qui n'a pas de place n'est pas dessinée", () => {
    const places = placerEtiquettes([0, 0.1, 0.2, 0.3, 0.4, 0.5, 29.9].map((h) => m(h)), (h) => h * 30, 900, 450);
    const vues = places.filter((p) => p.y !== null);
    expect(vues).toHaveLength(5);
    for (const p of places) { expect(p.x).toBeGreaterThan(40); expect(p.x).toBeLessThan(860); }
    expect(new Set(vues.map((p) => `${Math.round(p.x / 100)}|${p.y}`)).size).toBe(5);
  });
  it("laisse les rangées du milieu à l'essaim près de l'heure qu'il est", () => {
    expect(placerEtiquettes([15, 15, 15, 15].map((h) => m(h)), (h) => h * 30, 900, 450).filter((p) => p.y !== null).map((p) => p.y)).toEqual([62, 236]);
  });
});
