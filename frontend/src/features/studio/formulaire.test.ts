import { describe, expect, it } from "vitest";
import type { WorkflowDTO } from "@/services/api/studio";
import { aSoumettre, changes, destinations, FICHE_VIDE, imagesCitees, imagesH3, manque, nommer, peutFournir, poser, choisirVariante, varianteDe } from "./formulaire";

const brouillon = {
  titre: "Brouillon", moteur: "MiniMax H3", sortie: "video", note: "", formats: [], manquants: [], pret: true, etape: "brouillon", minutes: 13,
  enchaine: ["premiere_image", "image"],
  parametres: {
    prompt: { defaut: "", requis: true }, prefixe: { defaut: "studio/brouillons/plan", requis: false },
    premiere_image: { defaut: null, requis: false, genre: "image", groupe: "essentiel", libelle: "Image de départ" },
    depart_en_reference: { defaut: true, requis: false, genre: "booleen", groupe: "essentiel" },
    references: { defaut: [], requis: false, genre: "images", groupe: "essentiel", libelle: "Références", maxi: 9 },
    suite: { defaut: null, requis: false, genre: "video", groupe: "avance", libelle: "Clip à prolonger" },
    pas: { defaut: 4, requis: false, genre: "entier", groupe: "avance", libelle: "Pas" },
  },
} as unknown as WorkflowDTO;
const agrandir = { ...brouillon, titre: "Agrandir", enchaine: ["video", "video"],
  parametres: { video: { defaut: "", requis: true, genre: "video", groupe: "essentiel", libelle: "Vidéo" } } } as unknown as WorkflowDTO;

describe("fiche d'un plan", () => {
  it("la durée annoncée est celle que H3 rendra (17n + 5 images)", () => {
    expect([1, 4.04, 5.04, 10].map(imagesH3)).toEqual([39, 107, 124, 243]);
  });
  it("seuls les réglages changés partent : un défaut revu dans le workflow vaut pour les plans déjà préparés", () => {
    const f = { ...FICHE_VIDE, parametres: { pas: 4, premiere_image: "a.png", suite: "" } };
    expect(changes(brouillon, f)).toEqual({ premiere_image: "a.png" });
    expect(changes(brouillon, f, false)).toEqual({});
  });
  it("le fichier rendu porte le nom du plan, et deux plans ne partagent jamais un nom", () => {
    const f = { ...FICHE_VIDE, nom: "Orphée, scène 2", consigne: "x" };
    expect(nommer(brouillon, f, [])).toBe("Orphee_scene_2");
    expect(nommer(brouillon, f, ["Orphee_scene_2"])).toBe("Orphee_scene_2_2");
    // Le film d'abord, une seule fois : « Plan_2_Video » de Bleach s'affichait dans un autre projet (2026-12-30).
    expect(nommer(brouillon, f, [], "test")).toBe("test_Orphee_scene_2");
    expect(nommer(brouillon, f, ["test_Orphee_scene_2"], "test")).toBe("test_Orphee_scene_2_2");
    expect(nommer(brouillon, f, [], "Orphee")).toBe("Orphee_scene_2");
    expect(nommer(brouillon, { ...f, nom: "Plan 2 Vidéo" }, [], "Bleach bankai")).toBe("Bleach_bankai_Plan_2_Video");
    const p = aSoumettre({ ...f, workflow: "h3_brouillon", identifiant: "s2", source: "cle_1" }, brouillon);
    expect(p).toMatchObject({ depend_de: "cle_1", minutes: 78, parametres: { prefixe: "studio/brouillons/s2" } });
    expect(p).not.toHaveProperty("projet");
  });
  it("un plan rangé dans un projet le dit au serveur, qui choisit le dossier (2026-12-12)", () => {
    const p = aSoumettre({ ...FICHE_VIDE, consigne: "x", workflow: "h3_brouillon", identifiant: "s3", projet: "Orphee" }, brouillon);
    expect(p).toMatchObject({ projet: "Orphee", parametres: { prefixe: "studio/brouillons/s3" } });
  });
  it("l'image de départ compte pour <Picture 1>, même quand elle reste à rendre", () => {
    const f = { ...FICHE_VIDE, parametres: { premiere_image: "cle.png", references: ["perso.png", "cle.png"] } };
    expect(imagesCitees("h3_brouillon", brouillon, f)).toEqual(["cle.png", "perso.png"]);
    expect(imagesCitees("h3_brouillon", brouillon, { ...FICHE_VIDE, source: "cle_1", parametres: { references: ["perso.png"] } })).toHaveLength(2);
    expect(imagesCitees("h3_brouillon", brouillon, { ...f, parametres: { ...f.parametres, depart_en_reference: false } })).toHaveLength(2);
  });
  it("un réglage requis que le plan source apporte ne manque pas", () => {
    expect(manque(agrandir, FICHE_VIDE)).toEqual(["Vidéo"]);
    expect(manque(agrandir, { ...FICHE_VIDE, source: "b1" })).toEqual([]);
    expect(manque(brouillon, FICHE_VIDE)).toEqual(["la consigne"]);
  });
  it("poser un fichier : une case se remplace, une liste s'allonge sans doublon, départ et clip s'excluent", () => {
    let f = poser(brouillon, { ...FICHE_VIDE, source: "cle_1" }, "premiere_image", "a.png");
    expect(f.source).toBe("");
    f = poser(brouillon, poser(brouillon, f, "references", "b.png"), "references", "b.png");
    expect(f.parametres.references).toEqual(["b.png"]);
    expect(poser(brouillon, f, "suite", "p1.mp4").parametres).not.toHaveProperty("premiere_image");
  });
  // 2026-12-11 : TriPRISM ne va pas avec l'échantillonneur du modèle actuel ; à la main, deux réglages sur trois s'oubliaient.
  it("changer de modèle pose tous ses réglages, revenir les retire, le reste ne bouge pas", () => {
    const R = (defaut: string) => ({ defaut, requis: false, genre: "choix", groupe: "avance" });
    const w = { ...brouillon, parametres: { ...brouillon.parametres, modele: R("a"), echantillonneur: R("euler") },
      variantes: [{ libelle: "Actuel", note: "", valeurs: {} }, { libelle: "Autre", note: "", valeurs: { modele: "b", echantillonneur: "lcm" } }] } as unknown as WorkflowDTO;
    const f = { ...FICHE_VIDE, parametres: { pas: 6 } };
    expect(varianteDe(w, f)).toBe("Actuel");
    const g = choisirVariante(w, f, "Autre");
    expect(g.parametres).toEqual({ pas: 6, modele: "b", echantillonneur: "lcm" });
    expect(varianteDe(w, g)).toBe("Autre");
    expect(varianteDe(w, { ...g, parametres: { ...g.parametres, echantillonneur: "euler" } })).toBe("");
    expect(choisirVariante(w, g, "Actuel").parametres).toEqual({ pas: 6 });
  });
  it("un fichier n'est proposé qu'aux réglages de son genre", () => {
    expect(destinations({ h3_brouillon: brouillon, recavsr: agrandir }, "video").map((d) => d.cle)).toEqual(["suite", "video"]);
    expect(peutFournir("image", "video")).toBe(false);
  });
});

describe("partAttendue (barre de progression, 2026-12-12)", () => {
  it("suit le temps habituel et ne dit jamais fini avant la fin", async () => {
    const { partAttendue } = await import("./file");
    expect(partAttendue(0, 300, 10)).toBeCloseTo(0.5);
    expect(partAttendue(0, 3600, 10)).toBe(0.97);
    expect(partAttendue(100, 50, 10)).toBe(0);
  });
});
