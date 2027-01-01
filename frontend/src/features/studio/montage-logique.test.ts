import { describe, expect, it } from "vitest";
import { appliquer, couper, deplacer, gardee, MONTAGE_VIDE, poserNarration, positions, pourAssembler, retirer, sonsDeLaConsigne, suivreCanevas, tirer } from "./montage-logique";
import { ajouterBloc, deplacerPlan, filmDe, OUTILS, phrases, poserRush, retirerBloc, retirerPlan, TABLEAU_VIDE } from "./tableau";
import type { PlanMonteDTO, TableauDTO } from "@/services/api/studio";

const plan = (cle: string, x: Partial<PlanMonteDTO> = {}): PlanMonteDTO => ({ cle, nom: cle, chemin: `/${cle}.mp4`, duree_s: 5, debut_s: 0, fin_s: 5, fondu_s: 0, ...x });
const m = (...plans: PlanMonteDTO[]) => ({ ...MONTAGE_VIDE, plans });
const canevas = (...fichiers: string[]): TableauDTO => fichiers.reduce((t, f) => poserRush(t, { absolu: f }, ""), TABLEAU_VIDE);

describe("le montage", () => {
  it("un fondu fait se chevaucher deux plans : la durée totale raccourcit d'autant", () => {
    expect(positions([plan("a", { fondu_s: 0.5 }), plan("b")])).toEqual({ departs: [0, 4.5], total: 9.5 });
  });
  it("une consigne de jeu ne passe pas dans le texte de la réplique posée", () => {
    const x = poserNarration(m(plan("a")), { segments: [{ id: "a", reussi: true, chemin: "/a.wav", duree_s: 2, erreur: "" }] },
      [{ id: "a", texte: "[émue] Il est revenu. [inspire] Seul." }], ["a"]);
    expect(x.repliques[0].texte).toBe("Il est revenu. Seul.");
  });
  it("des répliques sans plan se suivent, au lieu de parler toutes à la même seconde", () => {
    const dites = ["x", "y"].map((id) => ({ id, reussi: true, chemin: `/${id}.wav`, duree_s: 2, erreur: "" }));
    const x = poserNarration(m(plan("a")), { segments: dites }, [], ["a"]);
    expect(x.repliques.map((r) => r.debut_s)).toEqual([0.5, 2.9]);
  });
  it("un bord tiré ne sort pas du fichier et laisse une demi-seconde", () => {
    expect(tirer(plan("a"), "fin", 3).fin_s).toBe(5);
    expect(tirer(plan("a"), "fin", -9).fin_s).toBe(0.5);
    expect(tirer(plan("a"), "debut", -1).debut_s).toBe(0);
    expect(gardee(tirer(plan("a"), "debut", 9))).toBe(0.5);
  });
  it("couper garde la durée totale, et ne fait rien trop près d'un bord", () => {
    const x = couper(m(plan("a"), plan("b")), 7);
    expect(x.plans.map(gardee)).toEqual([5, 2, 3]);
    expect(new Set(x.plans.map((p) => p.cle)).size).toBe(3);
    expect(couper(x, 5.1)).toBe(x);
  });
  it("un plan refait remplace l'ancien à sa place, avec sa coupe si elle tient", () => {
    let t = canevas("/v1.mp4", "/v2.mp4");
    const durees = { "/v1.mp4": 5, "/v2.mp4": 5, "/v1g.mp4": 5, "/court.mp4": 1 };
    let x = suivreCanevas(MONTAGE_VIDE, t, [], durees);
    x = { ...x, plans: x.plans.map((p, i) => (i ? p : { ...p, debut_s: 1, fin_s: 4 })) };
    t = poserRush(t, { absolu: "/v1g.mp4" }, t.plans[0].id, "finition");
    expect(suivreCanevas(x, t, [], durees).plans[0]).toMatchObject({ chemin: "/v1g.mp4", debut_s: 1, fin_s: 4 });
    t = { ...t, blocs: t.blocs.map((b) => (b.choisi === "/v1g.mp4" ? { ...b, choisi: "/court.mp4" } : b)) };
    expect(suivreCanevas(x, t, [], durees).plans[0]).toMatchObject({ chemin: "/court.mp4", debut_s: 0, fin_s: 1 });
  });
  it("un plan retiré du montage n'y revient pas à la réouverture, sauf s'il est regardé à nouveau depuis les rushes", () => {
    const t = canevas("/v1.mp4", "/v2.mp4"), durees = { "/v1.mp4": 5, "/v2.mp4": 5 };
    const sans = retirer(suivreCanevas(MONTAGE_VIDE, t, [], durees), t.plans[0].id);
    expect(suivreCanevas(sans, t, [], durees).plans.map((p) => p.chemin)).toEqual(["/v2.mp4"]);
    expect(suivreCanevas(sans, t, ["/v1.mp4"], durees).plans.map((p) => p.chemin)).toEqual(["/v2.mp4", "/v1.mp4"]);
  });
  it("un plan retiré du canevas sort du montage", () => {
    const t = canevas("/v1.mp4", "/v2.mp4"), x = suivreCanevas(MONTAGE_VIDE, t, [], { "/v1.mp4": 5, "/v2.mp4": 5 });
    expect(suivreCanevas(x, retirerPlan(t, t.plans[0].id), [], {}).plans.map((p) => p.chemin)).toEqual(["/v2.mp4"]);
  });
  it("sans coupe ni fondu, rien de plus ne part : ffmpeg copie les plans sans les réencoder", () => {
    const envoi = pourAssembler(m(plan("a"), plan("b")), "");
    expect(envoi).not.toHaveProperty("coupes"); expect(envoi).not.toHaveProperty("fondus"); expect(envoi).not.toHaveProperty("projet");
    expect(pourAssembler(appliquer(m(plan("a"), plan("b")), { coupes: [{ debut_s: 1, fin_s: 5 }, { debut_s: 0, fin_s: 5 }], fondus: [0.3] }), "P"))
      .toMatchObject({ projet: "P", coupes: [{ debut_s: 1, fin_s: 5 }, { debut_s: 0, fin_s: 5 }], fondus: [0.3] });
  });
  it("une réplique suit son plan quand on le déplace", () => {
    const x = { ...m(plan("a"), plan("b")), repliques: [{ id: "r", chemin: "/r.wav", duree_s: 1, texte: "", plan: "b", debut_s: 0.5 }] };
    expect(pourAssembler(deplacer(x, "b", 0), "")).toMatchObject({ repliques: [{ chemin: "/r.wav", debut_s: 0.5, plan: 1 }] });
  });
  it("les bruits se lisent dans la section son d'une consigne H3", () => {
    expect(sonsDeLaConsigne("summary: x\noverall_soundscape: Fire crackling. Slow footsteps on stone.\nstyle: y")).toEqual(["Fire crackling", "Slow footsteps on stone"]);
    expect(sonsDeLaConsigne("il tombe")).toEqual([]);
  });
});

describe("le canevas", () => {
  it("retirer une étape rattache la suivante à ce dont elle partait", () => {
    const outil = (id: string) => OUTILS.find((o) => o.id === id)!;
    const [t1, image] = ajouterBloc(TABLEAU_VIDE, outil("cle"));
    const [t2, video] = ajouterBloc(t1, outil("video"), image);
    const [t, grand] = ajouterBloc(t2, outil("agrandir"), video);
    expect(t.plans).toHaveLength(1);
    expect(retirerBloc(t, video.id).blocs.find((b) => b.id === grand.id)?.source).toBe(image.id);
  });
  it("une suite faite après l'agrandissement représente le plan, pas l'agrandissement qu'elle prolonge", () => {
    let t = canevas("/p3_brouillon.mp4"); const id = t.plans[0].id;
    t = poserRush(t, { absolu: "/p3.mp4" }, id, "finition");
    expect(filmDe(t)[0].chemin).toBe("/p3.mp4");
    t = poserRush(t, { absolu: "/p3s_recolle.mp4" }, id, "suite");
    t = { ...t, blocs: t.blocs.map((b) => (b.colonne === "suite" ? { ...b, source: t.blocs[1].id } : b)) };
    expect(filmDe(t)[0].chemin).toBe("/p3s_recolle.mp4");
  });
  it("déplacer un plan change l'ordre du film", () => {
    const t = canevas("/a.mp4", "/b.mp4", "/c.mp4");
    expect(deplacerPlan(t, t.plans[2].id, 0).plans.map((p) => p.id)).toEqual([t.plans[2].id, t.plans[0].id, t.plans[1].id]);
  });
  it("un mot seul rejoint la phrase d'avant, sauf seul sur sa ligne", () => {
    expect(phrases("Il monte vers la lumière. Hélas !")).toHaveLength(1);
    expect(phrases("Il monte vers la lumière.\nHélas !")).toHaveLength(2);
  });
});
