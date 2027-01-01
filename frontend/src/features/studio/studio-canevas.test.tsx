import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const soumettre = vi.fn().mockResolvedValue({ success: true, plans: 1 });
const enrich = vi.fn().mockResolvedValue({ success: true, consigne: "A lighthouse in thick fog.", modele: "saluki", error: "" });
const action = vi.fn().mockResolvedValue({ ok: true });
const arreterNuit = vi.fn().mockResolvedValue({ success: true });
const ETAT_ARRETE = { joignable: false, version: "", vram_totale: 0, vram_libre: 0, attention_sub_quadratique: true, detail: "", file: { en_cours: 0, en_attente: 0 } } as Record<string, unknown>;
let etatStudio: Record<string, unknown> = ETAT_ARRETE;
let nuit: Record<string, unknown> = { en_cours: false, rapport: null };
let rushes: Record<string, unknown>[] = [];
let carnets: Record<string, unknown> = {};
let tableaux: Record<string, Record<string, unknown>> = {};
const VIDE = { revision: 0, plans: [], blocs: [], bibliotheque: [], montage: null, versions: [] };
const texte = { prompt: { defaut: "", requis: true }, prefixe: { defaut: "studio/x/plan", requis: false } };
const R = (libelle: string, genre: string, defaut: unknown = null, extra: object = {}) => ({ libelle, genre, defaut, requis: false, groupe: "essentiel", ...extra });
const w = (titre: string, etape: string, sortie: string, parametres: object, extra: object = {}) => ({
  titre, etape, sortie, moteur: "MiniMax H3", note: "note", formats: [], manquants: [], pret: true, minutes: 10, parametres, ...extra,
});
const assemble = vi.fn().mockResolvedValue({ success: true, chemin: "/gen/m.mp4", duree_s: 5, avertissements: [] });
const relancerPlan = vi.fn().mockResolvedValue({ success: true, identifiants: ["s2c_r2"] });
const redemarrerComfyUI = vi.fn();
let projets = ["Icare"];
const creerProjet = vi.fn().mockImplementation((nom: string) => { projets = [...projets, nom]; return Promise.resolve({ success: true, nom }); });
const jeterRushes = vi.fn().mockResolvedValue({ success: true, jetons: ["j1"], refus: [] });
const proposerMontage = vi.fn().mockResolvedValue({ success: true, propositions: [] });
const avis = vi.fn().mockResolvedValue({ avis: [{ niveau: "attention", texte: "Aucun visage détecté" }] });
vi.mock("@/services/runtime-services-client", () => ({ runtimeServicesClient: { action: (...a: unknown[]) => action(...a) } }));
vi.mock("@/services/api/studio", () => ({
  voiceClient: { state: () => Promise.resolve({}) },
  studioClient: {
    soumettre: (...a: unknown[]) => soumettre(...a), enrich: (...a: unknown[]) => enrich(...a), arreterNuit: () => arreterNuit(),
    methode: (x: { consigne: string }) => Promise.resolve({ success: true, appris: null, regles: x.consigne.includes("<Picture 1>") ? [{ id: "lexique", titre: "Mots qui déraillent", etat: "ok", mots: "", explication: "", correction: null, source: "minimax-h3" }]
      : [{ id: "lexique", titre: "Mots qui déraillent", etat: "a_revoir", mots: "eyes", explication: "« irises » plutôt que « eyes »", correction: null, source: "minimax-h3" }] }),
    verdict: () => Promise.resolve({ success: true, verdict: "absent" }), defauts: () => Promise.resolve({ success: true, defauts: [], images: 120, non_mesure: ["les visages"] }),
    conversation: () => Promise.resolve({ messages: [] }), preparerVignettes: () => Promise.resolve({ success: true }), nuitResumee: () => Promise.resolve({ success: true, depuis: 0, finis: [], echecs: [], minutes: 0, texte: "" }),
    outputs: () => Promise.resolve({ racine: "/gen", fichiers: rushes }), inputs: () => Promise.resolve({ fichiers: ["cle.png", "perso.png"].map((nom) => ({ nom, genre: "image", modifie: 1 })) }),
    fichierUrl: (c: string) => c, apercuUrl: (c: string) => c, vignetteUrl: (c: string) => c, creerProjet: (...a: unknown[]) => creerProjet(...a), upload: vi.fn(), retirerDeLaFile: vi.fn(), projets: () => Promise.resolve({ projets: projets.map((nom) => ({ nom, fichiers: 1 })) }),
    assemble: (...a: unknown[]) => assemble(...a), relancerPlan: (...a: unknown[]) => relancerPlan(...a), avis: (...a: unknown[]) => avis(...a), redemarrerComfyUI: (f: boolean) => redemarrerComfyUI(f),
    tableau: (projet: string) => Promise.resolve(tableaux[projet] ?? VIDE),
    ecrireTableau: (projet: string, x: { revision: number }) => { tableaux[projet] = { ...x, revision: x.revision + 1 }; return Promise.resolve({ success: true, revision: x.revision + 1 }); },
    rangerTableau: vi.fn(), corbeille: () => Promise.resolve({ elements: [], octets: 0 }), jeterRushes: (...a: unknown[]) => jeterRushes(...a),
    dureesMontage: (c: string[]) => Promise.resolve({ durees: Object.fromEntries(c.map((x) => [x, 5])) }), proposerMontage: (...a: unknown[]) => proposerMontage(...a),
    departDeNuit: () => Promise.resolve({ programme: null }),
    lireCarnet: (nom: string) => Promise.resolve({ valeur: carnets[nom] ?? null }),
    ecrireCarnet: (nom: string, valeur: unknown) => { carnets[nom] = valeur; return Promise.resolve({ success: true }); },
  },
}));
vi.mock("@/hooks/use-api", () => ({
  useStudioState: () => ({ data: etatStudio }),
  useStudioVram: () => ({ data: { mesure: false, raison: "compteur muet" } }),
  useStudioNight: () => ({ data: nuit }),
  useStudioNarrate: () => ({ mutate: vi.fn(), isPending: false }),
  useStudioCalibration: () => ({ data: { mesures: {}, compte: 0, paliers: [] } }),
  useStudioCalibrer: () => ({ mutate: vi.fn(), isPending: false }),
  useStudioTemplates: () => ({ data: { workflows: {
    h3_image_cle: w("Image clé", "cle", "image", { ...texte, references: R("Références", "images", [], { maxi: 8 }) }),
    h3_brouillon: w("Brouillon H3", "brouillon", "video", { ...texte, premiere_image: R("Image de départ", "image"), graine: R("Graine", "entier", 9101),
      depart_en_reference: R("L'image de départ est aussi <Picture 1>", "booleen", true), references: R("Références", "images", [], { maxi: 9 }),
      pas: R("Pas", "entier", 4, { groupe: "avance", mini: 1, maxi: 30 }) }, { enchaine: ["premiere_image", "image"] }),
    recavsr: w("ReCaVSR", "agrandir", "video", { prefixe: texte.prefixe, video: R("Vidéo à agrandir", "video", "", { requis: true }) }, { enchaine: ["video", "video"] }),
    h3_visages: w("Petits visages", "visages", "video", { prefixe: texte.prefixe, video: R("Plan à corriger", "video", "", { requis: true }), confiance: R("Seuil", "decimal", 0.35) }, { enchaine: ["video", "video"] }),
    krea2_image: w("Planche Krea", "krea", "image", texte, { pret: false, manquants: ["x.gguf"] }),
  } } }),
}));
import { choisirProjetStudio } from "./projet-courant";
import { ChoixProjet } from "./projets";
import { StudioCanevasView } from "./studio-canevas";

const rendre = () => render(<QueryClientProvider client={new QueryClient()}><StudioCanevasView /></QueryClientProvider>);
const noeud = (titre: string) => within(screen.getByRole("region", { name: titre }));
const fiche = () => within(screen.getByRole("complementary", { name: "Fiche" }));
/** La file et la carte n'ont qu'un bouton, en haut à droite (direction du 2026-12-30). */
const bas = (nom: RegExp) => {
  if (!screen.queryByRole("group", { name: "File ou carte" })) fireEvent.click(screen.getByRole("button", { name: /^File/ }));
  if (nom.test("Carte")) fireEvent.click(screen.getByRole("button", { name: "Carte graphique" }));
  else expect(screen.getAllByRole("button", { name: nom }).length).toBeGreaterThan(0);
};
const fenetre = (titre: string) => within(screen.getByRole("dialog", { name: titre }));
/** L'accueil montre les films ; ce qui n'est rangé dans aucun s'ouvre de là, comme un film. */
const essais = async () => {
  fireEvent.click(await screen.findByRole("button", { name: "Ouvrir les essais sans film" }));
  await waitFor(() => expect((screen.getByRole("button", { name: "Nouveau" }) as HTMLButtonElement).disabled).toBe(false));
};
const onglet = (nom: RegExp) => fireEvent.click(nom.test("Rushes") ? screen.getByRole("button", { name: "Tous les rushes du film" })
  : within(screen.getByRole("tablist", { name: "Le film" })).getByRole("tab", { name: nom.test("Montage") ? "Monter" : "Fabriquer" }));
const etape = (nom: RegExp) => fireEvent.click(within(screen.getByRole("tablist", { name: "Étapes du plan" })).getByRole("tab", { name: nom }));
/** « Nouveau », puis l'outil ; rend la fiche ouverte. */
const ajouter = async (nom: string) => {
  if (!screen.queryByRole("button", { name: "Nouveau" })) await essais();
  const b = screen.getByRole("button", { name: "Nouveau" });
  fireEvent.click(b);
  fireEvent.click(screen.getByRole("menuitem", { name: new RegExp(`^${nom}(?! \\()`) }));
  return fiche();
};
const projet = async (nom: string) => { fireEvent.click(await screen.findByRole("button", { name: `Ouvrir ${nom}` })); };
const bloc = (id: string, plan: string, colonne: string, workflow: string, x: object = {}) => ({
  id, plan, colonne, workflow, source: "", rendus: [], fichiers: [], choisi: "", fiche: { nom: "", consigne: "", source: "", minutes: "", parametres: {} }, ...x });
const rendu = (f: string) => ({ fichiers: [f], choisi: f });
const ecrire = (n: ReturnType<typeof within>, libelle: string, valeur: string) => fireEvent.change(n.getByLabelText(libelle), { target: { value: valeur } });
class RO { observe() {} unobserve() {} disconnect() {} }
beforeEach(() => {
  carnets = { sequence: [], prereglages: {} }; projets = ["Icare"];
  tableaux = {};
  vi.stubGlobal("ResizeObserver", RO);
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  window.matchMedia = ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} })) as unknown as typeof window.matchMedia;
});
afterEach(() => { cleanup(); vi.clearAllMocks(); etatStudio = ETAT_ARRETE; rushes = []; nuit = { en_cours: false, rapport: null }; window.localStorage?.clear?.(); choisirProjetStudio(""); });

describe("Studio en nuée", () => {
  it("sur un appareil neuf, l'écran montre les films au lieu de dire « vide » (2026-12-24)", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Chute" }], blocs: [bloc("b1", "plan_1", "video", "h3_brouillon", rendu("/gen/p1.mp4"))] };
    rendre();
    const films = within(await screen.findByRole("region", { name: "Tes films" }));
    fireEvent.click(await films.findByRole("button", { name: "Ouvrir Icare" }));
    expect(await screen.findByRole("button", { name: "Plan 1, Chute, prêt" })).toBeTruthy();
    expect(screen.queryByRole("region", { name: "Tes films" })).toBeNull();
    // « Tes films » ramène à l'accueil : un film ouvert ne doit pas y enfermer.
    fireEvent.click(screen.getByRole("button", { name: "Tes films" }));
    expect(await screen.findByRole("region", { name: "Tes films" })).toBeTruthy();
  });

  it("un texte collé sur l'accueil devient un film : son projet, et un plan par phrase", async () => {
    rendre();
    fireEvent.change(await screen.findByLabelText("Commencer un film"), { target: { value: "Il monte vers le soleil malgré son père. Il tombe dans la mer sans un cri." } });
    fireEvent.click(screen.getByRole("button", { name: "Commencer" }));
    const f = fenetre("Nouveau film");
    ecrire(f, "Nom du film", "Dedale");
    fireEvent.click(f.getByRole("button", { name: "Commencer" }));
    await waitFor(() => expect(creerProjet).toHaveBeenCalledWith("Dedale"));
    await waitFor(() => expect((tableaux.Dedale as { plans: unknown[] })?.plans).toHaveLength(2), { timeout: 2000 });
    // Un film ordinaire ne suit pas le parcours d'un Short.
    expect((tableaux.Dedale as { parcours?: unknown }).parcours).toBeFalsy();
  });

  it("un plan se déplace dans le film, et se garde de côté, depuis « Dans le film »", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Envol" }, { id: "plan_2", nom: "Chute" }],
      blocs: [bloc("b1", "plan_1", "video", "h3_brouillon", rendu("/gen/p1.mp4")), bloc("b2", "plan_2", "video", "h3_brouillon", rendu("/gen/p2.mp4"))] };
    rendre(); await projet("Icare");
    fireEvent.click(await screen.findByRole("button", { name: "Plan 2, Chute, prêt" }));
    etape(/^Dans le film/);
    fireEvent.click(screen.getByRole("button", { name: "Avancer" }));
    expect(await screen.findByRole("button", { name: "Plan 1, Chute, prêt" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Garder de côté" }));
    await waitFor(() => expect((tableaux.Icare as unknown as { plans: { nom: string; ecarte?: boolean }[] }).plans.map((p) => [p.nom, Boolean(p.ecarte)])).toEqual([["Chute", true], ["Envol", false]]), { timeout: 2000 });
  });

  it("un rush envoyé à l'étape suivante reste sur son plan", async () => {
    // Projet « test », 2026-12-30 : une image, sa vidéo et son agrandissement faisaient trois plans.
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Envol" }], blocs: [bloc("b1", "plan_1", "image", "h3_image_cle", rendu("/gen/cle.png"))] };
    rushes = [{ chemin: "cles/cle.png", absolu: "/gen/cle.png", genre: "image", octets: 1048576, modifie: 1794900000, projet: "Icare" }];
    rendre();
    await projet("Icare");
    onglet(/^Rushes/);
    fireEvent.click(await screen.findByTitle("cles/cle.png"));
    fireEvent.click(await screen.findByRole("button", { name: "En faire une vidéo" }));
    const film = () => tableaux.Icare as unknown as { plans: unknown[]; blocs: { plan: string; workflow: string; source: string }[] };
    await waitFor(() => expect(film().blocs).toHaveLength(2), { timeout: 2000 });
    expect(film().plans).toHaveLength(1);
    expect(film().blocs[1]).toMatchObject({ plan: "plan_1", workflow: "h3_brouillon", source: "b1" });
  });

  it("« Fabriquer » n'envoie que les réglages changés, sous le nom du plan", async () => {
    rendre();
    const b = await ajouter("Vidéo");
    ecrire(b, "Consigne", "un duel"); ecrire(b, "Pas", "6"); ecrire(b, "Graine", "9101"); ecrire(b, "Nom du plan", "s2c");
    fireEvent.click(b.getByRole("button", { name: /^(Fabriquer|Refaire) / }));
    await waitFor(() => expect(soumettre).toHaveBeenCalledWith([{
      identifiant: "s2c", gabarit: "h3_brouillon", consigne: "un duel", parametres: { pas: 6, prefixe: "studio/x/s2c" }, minutes: 60, minutes_prevues: 10 }]));
  });

  it("image clé, vidéo et agrandissement se préparent en chaîne et partent ensemble", async () => {
    rendre();
    const c = await ajouter("Image clé");
    ecrire(c, "Consigne", "un portrait"); ecrire(c, "Nom du plan", "cle");
    fireEvent.click(c.getByText("Préparer pour cette nuit"));
    etape(/^Vidéo/);
    fireEvent.click(await screen.findByRole("button", { name: "Décrire la vidéo" }));
    const b = fiche();
    ecrire(b, "Consigne", "elle se tourne"); ecrire(b, "Nom du plan", "plan");
    expect((b.getByRole("button", { name: /^(Fabriquer|Refaire) / }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(b.getByText("Préparer pour cette nuit"));
    etape(/^Finition/);
    await waitFor(() => expect((screen.getByRole("button", { name: "Préparer : Agrandir la vidéo" }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole("button", { name: "Préparer : Agrandir la vidéo" }));
    const a = fiche();
    ecrire(a, "Nom du plan", "grand");
    fireEvent.click(a.getByText("Préparer pour cette nuit"));
    bas(/^File · 3/);
    fireEvent.click(await fenetre("File").findByText("Lancer 3 plans"));
    await waitFor(() => expect(soumettre).toHaveBeenCalled());
    expect(soumettre.mock.calls[0][0].map((p: Record<string, unknown>) => [p.identifiant, p.depend_de])).toEqual([["cle", undefined], ["plan", "cle"], ["grand", "plan"]]);
    await waitFor(() => expect(carnets.sequence).toEqual([]));
  });

  it("le film s'enregistre sur le serveur, et « Annuler » défait le dernier geste", async () => {
    rendre();
    await ajouter("Image clé");
    await waitFor(() => expect((tableaux[""] as typeof VIDE)?.plans).toHaveLength(1), { timeout: 2000 });
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await waitFor(() => expect((tableaux[""] as typeof VIDE)?.plans).toHaveLength(0), { timeout: 2000 });
  });

  it("un texte devient un découpage : une phrase, un plan, une image clé à faire", async () => {
    rendre();
    await essais();
    fireEvent.click(screen.getAllByText("Partir d'un texte")[0]);
    fireEvent.change(screen.getByLabelText("Ton texte"), { target: { value: "Orphée monte vers la lumière. Il se retourne trop tôt.\nFin." } });
    fireEvent.click(screen.getByText("Créer 3 plans"));
    expect(await screen.findAllByRole("button", { name: /^Plan \d, .*, vide$/ })).toHaveLength(3);
    fireEvent.click(screen.getByRole("button", { name: /^Plan 2, Il se retourne trop tôt/ }));
    expect(screen.getByRole("heading", { name: /^Plan 2, Il se retourne trop tôt/ })).toBeTruthy();
    expect(screen.getByRole("tab", { name: /^Image clé/, selected: true })).toBeTruthy();
  });

  it("la réécriture est une proposition : rien ne change tant que l'opérateur ne l'utilise pas", async () => {
    rendre();
    const c = await ajouter("Image clé");
    ecrire(c, "Consigne", "un phare");
    fireEvent.click(c.getByText("Écrire avec l'assistant"));
    await c.findByLabelText("Consigne proposée");
    expect((c.getByLabelText("Consigne") as HTMLTextAreaElement).value).toBe("un phare");
    fireEvent.click(c.getByText("Utiliser"));
    expect((c.getByLabelText("Consigne") as HTMLTextAreaElement).value).toBe("A lighthouse in thick fog.");
  });

  it("une consigne qui s'écarte de la méthode H3 le dit sans bloquer le rendu", async () => {
    rendre();
    const b = await ajouter("Vidéo");
    ecrire(b, "Consigne", "her eyes open");
    expect(await b.findByText("eyes", {}, { timeout: 2000 })).toBeTruthy();
    expect((b.getByRole("button", { name: /^(Fabriquer|Refaire) / }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("une étape sans sa vidéo ne part pas, et le dit", async () => {
    rendre();
    const a = await ajouter("Agrandir la vidéo");
    expect((a.getByRole("button", { name: /^(Fabriquer|Refaire) / }) as HTMLButtonElement).disabled).toBe(true);
    expect(a.getByText(/Il manque : Vidéo à agrandir/)).toBeTruthy();
  });

  it("un rush s'envoie à l'étape suivante, et ses réglages se reprennent", async () => {
    rushes = [{ chemin: "studio/p-audio.mp4", absolu: "/gen/studio/p-audio.mp4", genre: "video", octets: 1048576, modifie: 1794900000,
      recette: { identifiant: "p", workflow: "h3_brouillon", consigne: "un duel", parametres: { graine: 9202, prefixe: "studio/x/p" }, jeton: "", duree_s: 600 } }];
    rendre();
    await essais();
    onglet(/^Rushes/);
    fireEvent.click(await noeud("Rushes").findByTitle("studio/p-audio.mp4"));
    fireEvent.click(fiche().getByRole("button", { name: "Agrandir" }));
    expect((fiche().getByRole("button", { name: /^(Fabriquer|Refaire) / }) as HTMLButtonElement).disabled).toBe(false);
    onglet(/^Rushes/);
    fireEvent.click(await noeud("Rushes").findByTitle("studio/p-audio.mp4"));
    fireEvent.click(fiche().getByRole("button", { name: /^Reprendre ces réglages/ }));
    expect((fiche().getByLabelText("Consigne") as HTMLTextAreaElement).value).toBe("un duel");
    expect((fiche().getByLabelText("Graine") as HTMLInputElement).value).toBe("9202");
  });

  it("des rushes se posent dans le film, et vont à la corbeille plutôt que d'être effacés", async () => {
    rushes = ["a.mp4", "b.mp4"].map((nom) => ({ chemin: nom, absolu: `/gen/${nom}`, genre: "video", octets: 1, modifie: 1 }));
    rendre();
    await essais();
    onglet(/^Rushes/);
    const r = () => noeud("Rushes");
    fireEvent.click(await r().findByTitle("a.mp4")); fireEvent.click(r().getByTitle("b.mp4"));
    fireEvent.click(r().getByText("Mettre dans le film"));
    onglet(/^Plans/);
    expect(await screen.findAllByRole("button", { name: /^Plan \d, .*, prêt$/ })).toHaveLength(2);
    onglet(/^Rushes/);
    await r().findByTitle("a.mp4");
    if (!r().queryByText("Mettre à la corbeille")) fireEvent.click(r().getByTitle("a.mp4"));
    fireEvent.click(r().getByText("Mettre à la corbeille"));
    await waitFor(() => expect(jeterRushes).toHaveBeenCalled());
  });

  it("une référence choisie porte son numéro : <Picture 2> quand l'image de départ est <Picture 1>", async () => {
    rendre();
    const b = await ajouter("Vidéo");
    for (const [libelle, fichier] of [["Choisir : Image de départ", "cle.png"], ["Choisir : Références", "perso.png"]]) {
      const ou = libelle.endsWith("Références") ? (fireEvent.click(b.getByRole("button", { name: "Choisir les références" })), fenetre("Références")) : b;
      fireEvent.click(ou.getByRole("button", { name: libelle }));
      fireEvent.click(await ou.findByTitle(fichier));
    }
    expect(fenetre("Références").getByText("<Picture 2>")).toBeTruthy();
    // Fermée, la fiche garde la vignette et son numéro sous les yeux.
    fireEvent.click(fenetre("Références").getByText("C'est bon"));
    expect(b.getByRole("button", { name: /^Référence 2 : perso/ })).toBeTruthy();
  });

  it("un personnage du projet se met en référence d'un clic, avec son numéro", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Chute" }], blocs: [bloc("bloc_1", "plan_1", "image", "h3_image_cle")],
      bibliotheque: [{ ...bloc("fiche_1", "", "", "krea2_image", rendu("/gen/icare.png")), genre: "personnage", nom: "Icare" }] };
    rendre(); await projet("Icare");
    await screen.findByRole("button", { name: "Plan 1, Chute, vide" });
    fireEvent.click(fiche().getByRole("button", { name: "Choisir les références" }));
    const refs = within(screen.getByRole("group", { name: "Personnages et décors du projet" }));
    fireEvent.click(refs.getByTitle("Icare"));
    await waitFor(() => expect(fenetre("Références").getByText("<Picture 1>")).toBeTruthy());
    expect(fiche().getByTitle("Icare")).toBeTruthy();
  });

  const recette = (graine: number, x: object = {}) => ({ identifiant: `p${graine}`, workflow: "h3_brouillon", consigne: "un duel", parametres: { graine, prefixe: "studio/x/p" }, jeton: "", duree_s: 600, ...x });
  const troisEssais = () => {
    const f = (n: number) => `/gen/Icare_${n}.mp4`;
    rushes = [[1, 9101, 4], [2, 9102, 4], [3, 9103, 12]].map(([n, g, pas]) => ({ chemin: `videos/Icare_${n}.mp4`, absolu: f(n), genre: "video", octets: 1048576, modifie: 1794900000, projet: "Icare",
      recette: recette(g, pas === 4 ? {} : { parametres: { graine: g, pas } }) }));
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Chute" }], blocs: [bloc("b1", "plan_1", "video", "h3_brouillon", { fichiers: [f(1), f(2), f(3)], choisi: f(2),
      fiche: { nom: "", consigne: "un duel", source: "", minutes: "", parametres: { graine: 9101 } } })] };
    const lire = () => (tableaux.Icare as unknown as { blocs: { choisi: string; rendus: string[]; fiche: { parametres: Record<string, unknown> } }[] }).blocs;
    return { f, lire };
  };

  it("regarder un essai montre ses réglages à lui, sans changer celui du film ni la fiche en cours (2026-12-30)", async () => {
    // « Certaines fonctions ne sont plus accessibles, comme les réglages des rushes que je n'ai pas retrouvés. »
    const { f, lire } = troisEssais();
    rendre(); await projet("Icare");
    await waitFor(() => expect((fiche().getByLabelText("Graine") as HTMLInputElement).value).toBe("9102"));
    fireEvent.click(screen.getByRole("radio", { name: "Essai 3" }));
    await waitFor(() => expect((fiche().getByLabelText("Graine") as HTMLInputElement).value).toBe("9103"));
    expect((fiche().getByLabelText("Pas") as HTMLInputElement).value).toBe("12");
    expect(fiche().getByText(/Les réglages de l.essai 3/)).toBeTruthy();
    expect(lire()[0]).toMatchObject({ choisi: f(2), fiche: { parametres: { graine: 9101 } } });
    fireEvent.click(fiche().getByRole("button", { name: "Garder dans le film" }));
    await waitFor(() => expect(lire()[0].choisi).toBe(f(3)), { timeout: 2000 });
  });

  it("retoucher un essai puis « Refaire » part avec ses réglages, et « Annuler » rend la fiche d'avant", async () => {
    const { lire } = troisEssais();
    etatStudio = { ...ETAT_ARRETE, joignable: true };
    rendre(); await projet("Icare");
    fireEvent.click(await screen.findByRole("radio", { name: "Essai 3" }));
    await waitFor(() => expect((fiche().getByLabelText("Pas") as HTMLInputElement).value).toBe("12"));
    ecrire(fiche(), "Graine", "7");
    expect(fiche().getByText(/Modifiés depuis l.essai 3/)).toBeTruthy();
    fireEvent.click(fiche().getByRole("button", { name: "Refaire avec ces réglages" }));
    await waitFor(() => expect(soumettre).toHaveBeenCalledTimes(1));
    expect(soumettre.mock.calls[0][0][0]).toMatchObject({ gabarit: "h3_brouillon", consigne: "un duel", parametres: { pas: 12, graine: 7 } });
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await waitFor(() => expect(lire()[0].fiche.parametres).toEqual({ graine: 9101 }), { timeout: 2000 });
  });

  it("un rush se relance d'ici avec ses réglages retouchés, et le nouvel essai se range à côté de lui", async () => {
    const { lire } = troisEssais();
    rendre(); await projet("Icare");
    onglet(/^Rushes/);
    fireEvent.click(await noeud("Rushes").findByTitle("videos/Icare_3.mp4"));
    expect((fiche().getByLabelText("Pas") as HTMLInputElement).value).toBe("12");
    ecrire(fiche(), "Pas", "8");
    fireEvent.click(fiche().getByRole("button", { name: "Refaire avec ces réglages" }));
    await waitFor(() => expect(lire()[0].rendus).toHaveLength(1), { timeout: 2000 });
    expect(lire()).toHaveLength(1);
    expect(soumettre.mock.calls[0][0][0].parametres).toMatchObject({ pas: 8, graine: 9103 });
  });

  it("réglages, avis et fichier tiennent à droite, au même endroit pour un plan, une planche et un rush", async () => {
    troisEssais();
    (tableaux.Icare as unknown as { bibliotheque: unknown[] }).bibliotheque = [{ ...bloc("fiche_1", "", "", "krea2_image", rendu("/gen/Icare_1.mp4")), genre: "personnage", nom: "Icare" }];
    rendre(); await projet("Icare");
    const trois = async () => {
      const vues = within(await waitFor(() => fiche().getByRole("group", { name: "Onglet de la fiche" })));
      fireEvent.click(vues.getByText("Avis"));
      expect(await fiche().findByRole("group", { name: "Verdict" })).toBeTruthy();
      fireEvent.click(vues.getByText("Fichier"));
      for (const nom of ["Télécharger"]) expect(await fiche().findByRole("link", { name: nom })).toBeTruthy();
      for (const nom of ["Envoyer sur Telegram", "Ouvrir dans le lecteur", "Renommer", "Corbeille", "Déplacer"]) expect(fiche().getByRole("button", { name: nom })).toBeTruthy();
    };
    await screen.findByRole("radio", { name: "Essai 1" });
    await trois();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Contenu du film" })).getByRole("button", { name: /Icare/ }));
    await trois();
    onglet(/^Rushes/);
    fireEvent.click(await noeud("Rushes").findByTitle("videos/Icare_1.mp4"));
    await trois();
  });

  it("un préréglage garde les réglages, pas les images ni la consigne", async () => {
    rendre();
    const b = await ajouter("Vidéo");
    ecrire(b, "Consigne", "x"); ecrire(b, "Pas", "8"); ecrire(b, "Nom du préréglage", "fin");
    await waitFor(() => expect((b.getByText("Enregistrer") as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(b.getByText("Enregistrer"));
    await waitFor(() => expect(carnets.prereglages).toEqual({ h3_brouillon: { fin: { pas: 8 } } }));
  });

  it("arrêter la file demande une confirmation : le rendu en cours est perdu", async () => {
    nuit = { en_cours: true, rapport: { debut: 1, fin: 0, duree_s: 60, arret_anticipe: "", compte: {}, plans: [
      { identifiant: "p1", gabarit: "h3_brouillon", consigne: "", etat: "en_cours", fichiers: [], duree_s: 0, raison: "", debut: Date.now() / 1000 - 300 }] } };
    rendre();
    bas(/^File · 1/);
    const f = fenetre("File");
    expect(f.getByText(/5 min sur ≈ 10/)).toBeTruthy();
    fireEvent.click(f.getByText("Tout arrêter"));
    expect(arreterNuit).not.toHaveBeenCalled();
    fireEvent.click(f.getByText("Arrêter quand même"));
    await waitFor(() => expect(arreterNuit).toHaveBeenCalled());
  });

  it("un workflow dont un modèle manque nomme le fichier", async () => {
    rendre();
    // Dit dès le menu, avant le clic (2026-12-29) : la liste suit ce que la machine sait rendre.
    const f = await ajouter("Personnage \\(modèle absent\\)");
    expect(f.getByText(/Modèle absent : x.gguf/)).toBeTruthy();
  });

  it("ComfyUI arrêté : seul le geste de l'opérateur le démarre", async () => {
    rendre();
    expect(action).not.toHaveBeenCalled();
    // Le bouton de la file le dit sans qu'on l'ouvre.
    fireEvent.click(await screen.findByRole("button", { name: /^File.*ComfyUI est arrêté/ }));
    fireEvent.click(fenetre("File").getByRole("button", { name: "Démarrer" }));
    await waitFor(() => expect(action).toHaveBeenCalledWith("comfyui", "start"));
  });
  it("un rendu échoué s'affiche en échec, pas « Prêt » (défaut 5 du 2026-11-15)", () => {
    etatStudio = { ...ETAT_ARRETE, joignable: true,
      dernier_rendu: { prompt_id: "p1", etat: "echec", erreur: "ComfyUI ne répond plus depuis 60 s" } };
    rendre(); bas(/^Carte/);
    expect(screen.getByText("Échec du rendu")).toBeTruthy();
    expect(screen.getByText("ComfyUI ne répond plus depuis 60 s")).toBeTruthy();
    expect(screen.queryByText("Prêt")).toBeNull();
  });
  it("un rendu que le backend suit encore n'est pas « Prêt », même file vide (2026-11-16)", () => {
    etatStudio = { ...ETAT_ARRETE, joignable: true,
      dernier_rendu: { prompt_id: "p1", etat: "en_cours", erreur: "" } };
    rendre(); bas(/^Carte/);
    expect(screen.getByText("Rendu en cours")).toBeTruthy();
    expect(screen.queryByText("Prêt")).toBeNull();
  });

  it("le bloc d'un rendu échoué le dit dans la bande, sans perdre son essai précédent", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Chute" }], blocs: [bloc("bloc_1", "plan_1", "video", "h3_brouillon", { ...rendu("/gen/v1.mp4"), rendus: ["v1", "v2"] })] };
    nuit = { en_cours: false, rapport: { debut: 1, duree_s: 60, plans: [{ identifiant: "v2", etat: "echoue", consigne: "", fichiers: [], duree_s: 0, raison: "carte pleine", gabarit: "h3_brouillon" }] } };
    rendre(); await projet("Icare");
    fireEvent.click(await screen.findByRole("button", { name: "Plan 1, Chute, échec" }));
    etape(/^Vidéo/);
    expect(fiche().getByText(/carte pleine/)).toBeTruthy();
    expect(screen.getByText(/« Chute » n'a pas abouti/)).toBeTruthy();
    expect(document.querySelector(".st-vue figcaption")?.textContent).not.toContain("Rien encore");
    expect((tableaux.Icare as unknown as { blocs: { choisi: string }[] }).blocs[0].choisi).toBe("/gen/v1.mp4");
  });

  it("le montage part avec ses répliques sous leurs plans, dans le projet choisi (test Icare, 2026-12-13)", async () => {
    const replique = (id: string, plan: string, debut_s: number) => ({ id, chemin: `/gen/${id}.wav`, duree_s: 2, texte: id, plan, debut_s });
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Envol" }, { id: "plan_2", nom: "Chute" }],
      blocs: [bloc("b1", "plan_1", "video", "h3_brouillon", rendu("/gen/p1.mp4")), bloc("b2", "plan_2", "video", "h3_brouillon", rendu("/gen/p2.mp4"))],
      montage: { plans: [], repliques: [replique("a", "plan_1", 0.5), replique("b", "plan_2", 1.5)], bruitages: [], voix: "", ambiance: "",
        reglages: { sortie: "source", fps: "24", sous_titres: "non", son_des_plans: true, normaliser: true, volume_ambiance: 0.2, volume_plans: 0.5 } } };
    rendre(); await projet("Icare");
    await screen.findByRole("tablist", { name: "Le film" }); onglet(/^Montage/);
    const m = within(await screen.findByRole("region", { name: "Montage" }));
    await m.findByRole("button", { name: "Chute, 5,0 s" });
    ecrire(m, "Sous-titres", "en");
    fireEvent.click(m.getByText("Contrôler"));
    await waitFor(() => expect(assemble).toHaveBeenCalled());
    expect(assemble.mock.calls[0][0]).toEqual(["/gen/p1.mp4", "/gen/p2.mp4"]);
    expect(assemble.mock.calls[0][2]).toMatchObject({ projet: "Icare", sous_titres: true, langue: "en", repliques: [
      { chemin: "/gen/a.wav", plan: 1, debut_s: 0.5 }, { chemin: "/gen/b.wav", plan: 2, debut_s: 1.5 }] });
    await waitFor(() => expect((tableaux.Icare as typeof VIDE).versions).toHaveLength(1), { timeout: 2000 });
  });

  it("une proposition de montage ne s'applique que d'un clic, et s'annule", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Envol" }], blocs: [bloc("b1", "plan_1", "video", "h3_brouillon", rendu("/gen/p1.mp4"))] };
    proposerMontage.mockResolvedValue({ success: true, propositions: [{ id: "temps_morts", titre: "Retirer les temps morts", texte: "Immobile 1 s.", coupes: [{ debut_s: 0, fin_s: 4 }], fondus: [], duree_s: 4, avant_s: 5 }] });
    rendre(); await projet("Icare");
    await screen.findByRole("tablist", { name: "Le film" }); onglet(/^Montage/);
    const m = within(await screen.findByRole("region", { name: "Montage" }));
    await m.findByRole("button", { name: "Envol, 5,0 s" });
    const b = await m.findByRole("button", { name: "Appliquer" }, { timeout: 3000 });
    await waitFor(() => expect((b as HTMLButtonElement).disabled).toBe(false), { timeout: 3000 });
    fireEvent.click(b);
    expect(await m.findByRole("button", { name: "Envol, 4,0 s" })).toBeTruthy();
    fireEvent.click(m.getByRole("button", { name: "Annuler" }));
    expect(await m.findByRole("button", { name: "Envol, 5,0 s" })).toBeTruthy();
  });

  it("un plan échoué se relance d'un geste, un plan rendu non", async () => {
    const p = (identifiant: string, etat: string) => ({ identifiant, etat, consigne: "", fichiers: [], duree_s: 0, raison: "", gabarit: "h3_brouillon" });
    nuit = { en_cours: false, rapport: { debut: 1, duree_s: 60, plans: [p("s2c", "echoue"), p("s2d", "indetermine")] } };
    rendre(); bas(/^File/);
    const f = fenetre("File");
    expect(f.queryByLabelText("Relancer s2d")).toBeNull();
    fireEvent.click(f.getByLabelText("Relancer s2c"));
    await f.findByText(/Relancé : s2c_r2/);
    expect(relancerPlan).toHaveBeenCalledWith("s2c");
  });

  it("l'absence de visage se lit avant de rendre", async () => {
    tableaux.Icare = { ...VIDE, plans: [{ id: "plan_1", nom: "Chute" }],
      blocs: [bloc("b1", "plan_1", "finition", "h3_visages", { fiche: { nom: "", consigne: "", source: "", minutes: "", parametres: { video: "p3.mp4" } } })] };
    rendre(); await projet("Icare");
    await screen.findByRole("tablist", { name: "Étapes du plan" }); etape(/^Finition/);
    expect(await fiche().findByText("Aucun visage détecté")).toBeTruthy();
    expect(avis).toHaveBeenCalledWith("h3_visages", expect.objectContaining({ video: "p3.mp4", confiance: 0.35 }));
  });

  it("le contrôle relit la proposition affichée, pas la phrase d'origine (faux écart du 2026-12-13)", async () => {
    enrich.mockResolvedValueOnce({ success: true, consigne: "The boy in <Picture 1> falls.", modele: "bonzai", error: "" });
    rendre();
    const c = await ajouter("Image clé");
    ecrire(c, "Consigne", "il tombe");
    expect(await c.findByText(/irises/)).toBeTruthy();
    fireEvent.click(c.getByText("Écrire avec l'assistant"));
    await c.findByLabelText("Consigne proposée");
    expect(await c.findByText("Consigne conforme à la méthode H3.", {}, { timeout: 3000 })).toBeTruthy();
  });

  it("redémarrer ComfyUI demande confirmation si un rendu tourne, puis montre la carte rendue", async () => {
    etatStudio = { ...ETAT_ARRETE, joignable: true };
    redemarrerComfyUI.mockResolvedValueOnce({ success: false, raison: "rendu_en_cours", error: "« p2 » repartira de zéro" })
      .mockResolvedValueOnce({ success: true, vram_avant: 14 * 2 ** 30, vram_apres: 2 ** 30 });
    rendre(); bas(/^Carte/);
    const c = within(screen.getAllByRole("region", { name: "Carte" })[0]);
    fireEvent.click(c.getByText("Redémarrer ComfyUI"));
    fireEvent.click(await c.findByText("Redémarrer quand même"));
    expect(await c.findByText(/14\.0 → 1\.0 Gio/)).toBeTruthy();
    expect(redemarrerComfyUI.mock.calls).toEqual([[false], [true]]);
  });
  it("un projet supprimé que le navigateur retenait rend la main à « Sans projet » (écran grisé, 2026-12-17)", async () => {
    const change = vi.fn();
    const choix = (valeur: string) => <QueryClientProvider client={new QueryClient()}><ChoixProjet label="Projet" valeur={valeur} onChange={change} /></QueryClientProvider>;
    const { unmount } = render(choix("Disparu"));
    await waitFor(() => expect(change).toHaveBeenCalledWith(""));
    unmount(); change.mockClear();
    render(choix("Icare")); await screen.findByRole("option", { name: "Icare" });
    expect(change).not.toHaveBeenCalled();
  });
});
