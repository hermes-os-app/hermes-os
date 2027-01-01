import { describe, expect, it } from "vitest";
import type { ArticleDTO, JourDTO, QuotidienDTO, RepasDTO } from "@/services/client";
import { casesVides, coutDuRepas, expediteur, limiteDe, phraseAgenda, phraseAujourdhui, phrasePapiers, phraseRepas, placer, source } from "./semaine-logique";
import { semaineDe } from "./agenda";
import { dessinDe } from "./nuees";

const repas = (plat: string, o: Partial<RepasDTO> = {}): RepasDTO => ({ id: plat, plat, ...o });
const jour = (date: string, o: Partial<JourDTO> = {}): JourDTO => ({ date, nom: "Mercredi", evenements: [], anniversaires: [], repas: null, moments: { matin: null, midi: null, gouter: null, diner: null }, ...o });
const d = (jours: JourDTO[], articles: Partial<ArticleDTO>[] = []) => ({ jours, courses: { rayons: [{ nom: "Frais", articles }], enseignes: [], habituels: [], prix_en_cours: false } }) as unknown as QuotidienDTO;
const midi = new Date("2026-12-30T12:40"), lu = (f: { t: string }[]) => f.map((x) => x.t).join("");

describe("La phrase du haut", () => {
  it("dit le jour, ce qui reste et le dîner", () => {
    const j = jour("2026-12-30", { evenements: [{ id: "a", titre: "Passé", debut: midi.getTime() / 1000 - 3600 }, { id: "b", titre: "Dentiste", debut: midi.getTime() / 1000 + 3600 }], moments: { matin: null, midi: null, gouter: null, diner: repas("Poulet rôti") } });
    expect(lu(phraseAujourdhui(d([j]), midi))).toBe("Mercredi. 1 rendez-vous. Ce soir, poulet rôti.");
    expect(lu(phraseAujourdhui(d([jour("2026-12-30")]), midi))).toBe("Mercredi. Le dîner reste à choisir.");
  });
  it("compte les repas à choisir à partir de maintenant, pas ceux d'hier", () => {
    const jours = [jour("2026-12-29"), jour("2026-12-30"), jour("2026-12-31", { moments: { matin: repas("x"), midi: repas("Pas à la maison", { dehors: true }), gouter: null, diner: null } })];
    expect(casesVides(jours, midi)).toEqual(["2026-12-30:midi", "2026-12-30:gouter", "2026-12-30:diner", "2026-12-31:gouter", "2026-12-31:diner"]);
    expect(lu(phraseRepas(d(jours, [{ fait: false }, { fait: true }]), midi))).toBe("5 repas à choisir. 1 article à acheter.");
  });
  it("dit le prochain rendez-vous et la facture qui presse", () => {
    const j = jour("2026-12-30", { evenements: [{ id: "b", titre: "Dentiste", debut: new Date("2026-12-30T14:30").getTime() / 1000 }] });
    expect(lu(phraseAgenda(d([j]), midi))).toBe("1 rendez-vous cette semaine. Le prochain : Dentiste, mercredi à 14:30.");
    const p = { nom: "Électricité", echeance: "2026-12-31" } as never;
    expect(lu(phrasePapiers({ mails: 3, factures: [p] }, midi))).toBe("3 réponses à donner. Électricité : c'est pour demain.");
    expect(lu(phrasePapiers({}, midi))).toContain("Rien n'attend");
  });
});

describe("Les prix", () => {
  it("disent toujours d'où ils viennent", () => {
    expect(source({ prix: 1, source: "ticket", le: "2026-12-22", releves: 1 })).toBe("ticket du 22 déc.");
    expect(source({ prix: 1, source: "moyenne", le: "", releves: 1 })).toBe("moyenne nationale");
    expect(source(null)).toBe("sans prix");
  });
  it("un repas sans aucun prix n'en invente pas", () => {
    expect(coutDuRepas(repas("Soupe"), [], "Carrefour")).toBeNull();
    const a = { pour: [{ id: "Soupe" }, { id: "Curry" }], prix: { Carrefour: { prix: 3 } } } as unknown as ArticleDTO;
    expect(coutDuRepas(repas("Soupe"), [a], "Carrefour")).toBe(1.5);
  });
});

it("deux rendez-vous qui se chevauchent se décalent", () => {
  const a = (h: string) => new Date(`2026-12-30T${h}`).getTime() / 1000;
  expect(placer([{ id: "b", debut: a("11:30") }, { id: "a", debut: a("11:00") }], 8, 40)).toEqual({ a: 120, b: 174 });
});
it("un reste dit quand le manger", () => {
  const p = { id: "1", texte: "Riz", quantite: "200 g", limite: "2026-12-31", vite: true };
  expect(limiteDe(p, midi)).toBe("200 g, à manger demain au plus tard");
  expect(limiteDe({ ...p, limite: "2026-12-29" }, midi)).toBe("200 g, date dépassée");
});
it("le numéro de semaine suit l'année du jeudi", () => {
  expect([semaineDe("2027-01-01"), semaineDe("2027-01-04"), semaineDe("2026-12-28")]).toEqual(["2026-W53", "2027-W01", "2026-W53"]);
});
it("un plat se dessine par son premier aliment", () => {
  expect([dessinDe("Poulet rôti, carottes"), dessinDe("Pommes de terre"), dessinDe("Machin", "Boissons")]).toEqual(["🍗", "🥔", "🥤"]);
});
it("un expéditeur garde son nom, parenthèses comprises", () => { expect(expediteur("Darty (Offres) (212)")).toEqual({ nom: "Darty (Offres)", nombre: 212 }); });
