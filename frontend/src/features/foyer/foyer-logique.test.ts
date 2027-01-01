import { describe, expect, it } from "vitest";
import { composerConstat, regrouperIncidents, titreBriefing } from "./foyer-logique";

const base = { actives: [], passage: null, modele: null, nbContredites: 0, nbAttente: null, nbPanne: 0, nbInterrompues: 0 };
const texte = (f: { t: string }[]) => f.map((x) => x.t).join("");

describe("ce que le Foyer disait mal (2026-12-26)", () => {
  const midi = new Date(2026, 11, 26, 12, 0);
  it("treize fois le même incident n'en font qu'un, à sa dernière heure", () => {
    const lot = Array.from({ length: 13 }, (_, i) => ({ quand: new Date(2026, 11, 26, 2, i).toISOString(), texte: "carte pleine" }));
    const [seul, ...reste] = regrouperIncidents([...lot, { quand: midi.toISOString(), texte: "autre" }]);
    expect(seul).toMatchObject({ fois: 13, quand: lot[12].quand });
    expect(reste).toHaveLength(1);
  });
  it("un briefing de la veille se dit d'hier : ses « ce soir » ne valent plus", () => {
    const hier = new Date(2026, 11, 25, 8, 39).getTime() / 1000;
    expect(titreBriefing(hier, midi)).toEqual({ titre: "Briefing d'hier, 08:39", ancien: true });
    expect(titreBriefing(midi.getTime() / 1000 - 3600, midi).ancien).toBe(false);
    expect(titreBriefing(hier - 86400, midi).titre).toMatch(/^Briefing du jeudi 24 décembre/);
  });
});

describe("constat", () => {
  it("sans rien à dire, il dit le repos plutôt que de se taire", () => {
    expect(texte(composerConstat(base))).toBe("Rien ne tourne. Aucun défaut mesuré.");
  });
  it("au calme, il annonce le prochain rendez-vous ; un défaut passe avant lui", () => {
    const rendezVous = { nom: "Dentiste", heure: "16:00" };
    expect(texte(composerConstat({ ...base, rendezVous }))).toBe("Rien ne tourne. Dentiste à 16:00.");
    expect(texte(composerConstat({ ...base, rendezVous, nbPanne: 1 }))).not.toMatch(/Dentiste/);
  });
  it("une file d'accords non lue (null) n'affirme rien", () => {
    expect(texte(composerConstat({ ...base, nbAttente: null }))).not.toMatch(/accord/);
  });
});
