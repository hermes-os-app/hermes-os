import { describe, expect, it } from "vitest";
import type { ActionStudioDTO, BlocDTO, PlanNuitDTO, TableauDTO, WorkflowDTO } from "@/services/api/studio";
import { appliquer, comparerReglages, corriger, depassee, differences, etiquetteDuRush, planDuBloc, plansDuProjet, voisinsDe } from "./assistant";
import { FICHE_VIDE } from "./formulaire";

const bloc = (id: string, plan: string, consigne = ""): BlocDTO => ({
  id, plan, colonne: "video", workflow: "h3_brouillon", source: "", rendus: [], fichiers: [], choisi: "", fiche: { ...FICHE_VIDE, consigne, parametres: { pas: 4 } } } as unknown as BlocDTO);
const tableau = (): TableauDTO => ({
  revision: 1, plans: [{ id: "p1", nom: "Le feu" }, { id: "p2", nom: "La chute" }, { id: "p3", nom: "Le vautour" }],
  blocs: [bloc("b1", "p1", "He falls."), bloc("b2", "p2")], bibliotheque: [], montage: null, versions: [] } as unknown as TableauDTO);
const action = (x: Partial<ActionStudioDTO>): ActionStudioDTO => ({ id: "a", type: "consigne", etat: "proposee", titre: "", raison: "", avant: "", apres: "", ...x });
const W = { titre: "Brouillon H3", etape: "brouillon", sortie: "video", moteur: "H3", manquants: [], pret: true, minutes: 10, parametres: {
  prompt: { defaut: "", requis: true }, prefixe: { defaut: "studio/brouillons/plan" }, pas: { libelle: "Pas", genre: "entier", defaut: 4 }, graine: { libelle: "Graine", genre: "entier", defaut: 9101 } } } as unknown as WorkflowDTO;

describe("appliquer une action de l'assistant", () => {
  it("change la seule fiche visée, et garde ses réglages", () => {
    const t = tableau(), x = appliquer(t, action({ bloc: "b1", apres: "He rises." }));
    expect(x.blocs[0].fiche).toMatchObject({ consigne: "He rises.", parametres: { pas: 4 } });
    expect(x.blocs[1]).toEqual(t.blocs[1]);
    expect(t.blocs[0].fiche.consigne).toBe("He falls.");
  });
  it("un réglage s'ajoute aux autres", () => {
    expect(appliquer(tableau(), action({ type: "reglage", bloc: "b1", reglages: { graine: 9202 } })).blocs[0].fiche.parametres).toEqual({ pas: 4, graine: 9202 });
  });
  it("un plan neuf se place après celui qu'il suit, pas à la fin du film", () => {
    const x = appliquer(tableau(), action({ type: "plan", nom: "La main", consigne: "A hand.", apres_plan: "p1" }));
    expect(x.plans.map((p) => p.nom)).toEqual(["Le feu", "La main", "La chute", "Le vautour"]);
    expect(x.blocs[x.blocs.length - 1]).toMatchObject({ plan: x.plans[1].id, workflow: "h3_image_cle", fiche: { consigne: "A hand." } });
  });
  it("un rendu ne passe jamais par là : le tableau ressort tel quel", () => {
    const t = tableau();
    expect(appliquer(t, action({ type: "rendu", bloc: "b1" }))).toBe(t);
  });
  it("prévient quand l'opérateur a retouché la consigne entre-temps, ou retiré le bloc", () => {
    expect(depassee(tableau(), action({ bloc: "b1", avant: "He falls." }))).toBe("");
    expect(depassee(tableau(), action({ bloc: "b1", avant: "He sleeps." }))).toMatch(/remplacera ta version/);
    expect(depassee(tableau(), action({ bloc: "parti" }))).toMatch(/plus dans le film/);
  });
  it("un bloc sans consigne ne part pas à la file, et dit pourquoi", () => {
    const t = tableau(), etat = () => ({ etat: "faire", libelle: "À faire" }) as never;
    expect(planDuBloc(t.blocs[1], t, W, etat, [], "Prométhée").raison).toMatch(/il manque/);
    expect(planDuBloc(t.blocs[0], t, W, etat, [], "Prométhée").plan).toMatchObject({ workflow: "h3_brouillon", projet: "Prométhée", consigne: "He falls." });
  });
});

describe("corriger une règle", () => {
  it("la taille pose deux réglages ; une voix choisie retire l'audio de référence", () => {
    expect(corriger({ ...FICHE_VIDE }, { libelle: "", champ: "taille", valeur: [1344, 768] }).parametres).toEqual({ largeur: 1344, hauteur: 768 });
    expect(corriger({ ...FICHE_VIDE, parametres: { reference_audio: "a.wav" } }, { libelle: "", champ: "voix", valeur: "v1" }).parametres).toEqual({ voix: "v1" });
  });
});

describe("avant et après", () => {
  it("ne marque que les mots changés, et rend les deux textes entiers", () => {
    const d = differences("A wide shot of the red sea.", "A wide shot of the dark sea.");
    expect(d.avant.filter((m) => m.change).map((m) => m.texte)).toEqual(["red"]);
    expect(d.apres.filter((m) => m.change).map((m) => m.texte)).toEqual(["dark"]);
    expect(d.apres.map((m) => m.texte).join("")).toBe("A wide shot of the dark sea.");
  });
});

describe("comparer deux essais", () => {
  const recette = (parametres: Record<string, unknown>) => ({ identifiant: "x", workflow: "h3_brouillon", consigne: "", parametres, jeton: "", duree_s: 0 });
  it("les réglages différents d'abord ; un réglage absent vaut son défaut, donc ne diffère pas", () => {
    const l = comparerReglages(recette({ pas: 4, graine: 9202, prefixe: "a" }), recette({ prefixe: "b" }), { h3_brouillon: W });
    expect(l).toEqual([{ cle: "graine", libelle: "Graine", a: "9202", b: "9101", change: true }, { cle: "pas", libelle: "Pas", a: "4", b: "4", change: false }]);
  });
});

describe("noms des rushes et file du projet", () => {
  it("dit le plan et le type, pas « Promethee_agrandi_chu… »", () => {
    expect(etiquetteDuRush({ chemin: "Prométhée/agrandis/Promethee_agrandi_chute_00002_.mp4", genre: "video", plan: "La chute" })).toEqual({ titre: "La chute", type: "Agrandi", fichier: "Promethee agrandi chute" });
    expect(etiquetteDuRush({ chemin: "divers/essai_00001_.png", genre: "image" })).toEqual({ titre: "essai", type: "Image", fichier: "" });
  });
  it("ne garde que les rendus du projet ouvert", () => {
    const plans = [{ identifiant: "a" }, { identifiant: "b" }, { identifiant: "c" }] as PlanNuitDTO[];
    const ou = { a: { projet: "Achille", plan: "" }, b: { projet: "Icare", plan: "" } };
    expect(plansDuProjet(plans, ou, "Achille").map((p) => p.identifiant)).toEqual(["a"]);
    expect(plansDuProjet(plans, ou, "").map((p) => p.identifiant)).toEqual(["c"]);
  });
  it("le raccord se mesure avec les plans d'à côté, jamais avec une image", () => {
    const t = tableau(), film = [{ plan: t.plans[0], chemin: "/a.mp4" }, { plan: t.plans[1], chemin: "/b.mp4" }, { plan: t.plans[2], chemin: "/c.png" }];
    expect(voisinsDe(t, "p2", film)).toEqual({ avant: { chemin: "/a.mp4", nom: "Le feu" } });
  });
});
