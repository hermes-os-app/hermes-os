import { describe, expect, it } from "vitest";
import type { BlocDTO, TableauDTO } from "@/services/api/studio";
import { blocAOuvrir, etapeUtile, phraseDuFilm, plansDuFilm } from "./film-logique";
import type { Etat } from "./tableau";

const bloc = (id: string, plan: string, colonne: string, choisi = "") => ({ id, plan, colonne, workflow: "h3_brouillon", source: "", rendus: [], fichiers: choisi ? [choisi] : [], choisi,
  fiche: { nom: "", consigne: "", source: "", minutes: "", parametres: {} } }) as unknown as BlocDTO;
const film = (blocs: BlocDTO[], n = 2) => ({ revision: 1, plans: Array.from({ length: n }, (_, i) => ({ id: `p${i + 1}`, nom: `Plan ${i + 1}` })), blocs, bibliotheque: [], montage: null, versions: [] }) as unknown as TableauDTO;
const etats = (x: Record<string, Partial<Etat>>) => x as Record<string, Etat>;

describe("ce que l'écran dit d'un film", () => {
  it("un échec se dit avant le compte des plans : c'est lui qui demande un geste", () => {
    const t = film([bloc("a", "p1", "video", "/g/a.mp4"), bloc("b", "p2", "video")]);
    const p = plansDuFilm(t, etats({ a: { etat: "pret" }, b: { etat: "echec", libelle: "Échec", raison: "carte pleine" } }));
    expect(phraseDuFilm(p, 0).mal).toContain("2");
    expect(p[0].video).toBe("/g/a.mp4");
    expect(p[1].echec).toBeTruthy();
  });
  it("un plan gardé de côté ne compte pas comme un plan à finir", () => {
    const t = film([bloc("a", "p1", "video", "/g/a.mp4")]);
    t.plans[1].ecarte = true;
    expect(phraseDuFilm(plansDuFilm(t, etats({ a: { etat: "pret" } })), 0).suite).toMatch(/1 plan prêt sur 1/);
  });
  it("un film vide a une phrase, pas un compte à zéro", () => {
    expect(JSON.stringify(phraseDuFilm([], 0))).not.toMatch(/0 plan/);
  });
  it("un plan s'ouvre sur l'étape où il en est", () => {
    const t = film([bloc("a", "p1", "image", "/g/a.png")]);
    const [avecImage, vide] = plansDuFilm(t, etats({ a: { etat: "pret" } }));
    expect(etapeUtile(t, vide)).toBe("image");
    expect(["image", "video"]).toContain(etapeUtile(t, avecImage));
  });
  it("entre deux essais, celui qui tourne s'ouvre d'abord", () => {
    const a = bloc("a", "p1", "video", "/g/a.mp4"), b = bloc("b", "p1", "video");
    expect(blocAOuvrir([a, b], etats({ a: { etat: "pret" }, b: { etat: "cours", libelle: "", part: 0.2 } }))?.id).toBe("b");
  });
});
