import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActionStudioDTO, TableauDTO, WorkflowDTO } from "@/services/api/studio";

/** Le Studio assisté à l'écran (audit D, 2026-12-23) : aucun modèle, aucun rendu, le serveur est simulé. */
const f = vi.hoisted(() => Object.fromEntries(["conversation", "demander", "marquerAction", "effacerConversation", "soumettre", "nuitResumee", "plancheDeNuit", "telegram", "relancerPlan", "outputs", "ecrireVerdict",
  "publication", "exportsDuProjet", "preparerPublication", "proposerPublication", "envoyerPublication", "dureesMontage", "etudierCadrage", "recadrer", "assemble", "traduireRepliques", "narrate", "voix"].map((n) => [n, vi.fn()]))) as Record<string, ReturnType<typeof vi.fn>>;
vi.mock("@/services/api/studio", () => ({ voiceClient: {}, studioClient: { ...f, fichierUrl: (c: string) => c, apercuUrl: (c: string) => c, vignetteUrl: (c: string) => c } }));
import { Conversation } from "./chat";
import { ComparerEssais } from "./comparaison";
import { Decliner } from "./declinaison";
import { Dialogue } from "./dialogue";
import { MONTAGE_VIDE } from "./montage-logique";
import { Publier } from "./publication";
import { ResumeDeNuit } from "./reveil";

const W = { h3_brouillon: { titre: "Brouillon H3", etape: "brouillon", sortie: "video", moteur: "H3", manquants: [], pret: true, minutes: 10,
  parametres: { prompt: { defaut: "", requis: true }, prefixe: { defaut: "studio/brouillons/plan" }, graine: { libelle: "Graine", genre: "entier", defaut: 9101 } } } } as unknown as Record<string, WorkflowDTO>;
const TABLEAU = { revision: 1, plans: [{ id: "p1", nom: "La chute" }, { id: "p2", nom: "Le feu" }], bibliotheque: [], versions: [], montage: null,
  blocs: [["b1", "p1", "/g/chute.mp4"], ["b2", "p2", "/g/feu.mp4"]].map(([id, plan, choisi]) => ({ id, plan, colonne: "video", workflow: "h3_brouillon", source: "", rendus: [], fichiers: [choisi], choisi,
    fiche: { nom: "", consigne: "He falls.", source: "", minutes: "", parametres: {} } })) } as unknown as TableauDTO;
const chez = (x: React.ReactElement) => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{x}</QueryClientProvider>);
const propose = (x: Partial<ActionStudioDTO>): ActionStudioDTO => ({ id: "a1", type: "consigne", etat: "proposee", titre: "Réécrire la vidéo de « La chute »", raison: "Plus sombre.", avant: "He falls.", apres: "He falls at night.", bloc: "b1", ...x });
const reponse = (a: ActionStudioDTO) => ({ success: true, messages: [{ id: "m1", role: "moi", quand: 1, texte: "plus sombre" }, { id: "m2", role: "studio", quand: 2, texte: "Voici.", actions: [a] }] });

let dernier: TableauDTO;
function Chat({ arrete = false }: { arrete?: boolean }) {
  const [t, setT] = useState(TABLEAU), [b, setB] = useState("");
  dernier = t;
  return <Conversation projet="Prométhée" tableau={t} changer={(g) => setT((x) => g(x))} workflows={W} etatDuBloc={() => ({ etat: "faire", libelle: "À faire" }) as never} pris={[]} bloc="b1" comfyArrete={arrete}
    brouillon={b} setBrouillon={setB} onOuvrir={vi.fn()} onFermer={vi.fn()} />;
}
const demander = async (texte = "plus sombre") => {
  await waitFor(() => expect(f.conversation).toHaveBeenCalled());
  fireEvent.change(screen.getByLabelText("Ta demande"), { target: { value: texte } });
  fireEvent.click(screen.getByRole("button", { name: "Demander" }));
};

beforeEach(() => {
  window.localStorage?.clear?.();
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  for (const x of Object.values(f)) x.mockReset();
  f.conversation.mockResolvedValue({ messages: [] });
  f.marquerAction.mockResolvedValue({ success: true });
  f.ecrireVerdict.mockResolvedValue({ success: true });
  f.dureesMontage.mockImplementation((c: string[]) => Promise.resolve({ durees: Object.fromEntries(c.map((x) => [x, 5])) }));
  f.assemble.mockResolvedValue({ success: true, chemin: "/g/exports/film.mp4", duree_s: 10, avertissements: [] });
});
afterEach(cleanup);

describe("l'assistant du Studio", () => {
  it("une consigne proposée ne change rien avant le clic ; l'avant et l'après se lisent", async () => {
    f.demander.mockResolvedValue(reponse(propose({})));
    chez(<Chat />);
    await demander();
    const a = within(await screen.findByRole("region", { name: /Réécrire la vidéo/ }));
    expect(f.demander).toHaveBeenCalledWith("Prométhée", "plus sombre", "b1");
    expect(a.getByRole("region", { name: "Avant" }).textContent).toBe("He falls.");
    expect(a.getByRole("region", { name: "Après" }).textContent).toBe("He falls at night.");
    expect(dernier.blocs[0].fiche.consigne).toBe("He falls.");
    fireEvent.click(a.getByRole("button", { name: /^Appliquer/ }));
    expect(dernier.blocs[0].fiche.consigne).toBe("He falls at night.");
    expect(f.marquerAction).toHaveBeenCalledWith("Prométhée", "m2", "a1", "appliquee");
    expect(await a.findByText("Appliqué")).toBeTruthy();
    expect(f.soumettre).not.toHaveBeenCalled();
  });

  it("un rendu proposé n'entre en file qu'au clic, et pas si ComfyUI est arrêté", async () => {
    f.demander.mockResolvedValue(reponse(propose({ type: "rendu", titre: "Rendre la vidéo de « La chute »" })));
    f.soumettre.mockResolvedValue({ success: true, plans: 1 });
    const vue = chez(<Chat arrete />);
    await demander();
    expect((await screen.findByRole("button", { name: /^Mettre en file/ }) as HTMLButtonElement).disabled).toBe(true);
    vue.unmount();
    chez(<Chat />);
    await demander();
    const b = await screen.findByRole("button", { name: /^Mettre en file/ });
    expect(f.soumettre).not.toHaveBeenCalled();
    fireEvent.click(b);
    await waitFor(() => expect(f.soumettre).toHaveBeenCalledTimes(1));
    expect(f.soumettre.mock.calls[0][0][0]).toMatchObject({ gabarit: "h3_brouillon", consigne: "He falls.", projet: "Prométhée" });
    await waitFor(() => expect(dernier.blocs[0].rendus).toHaveLength(1));
    expect(await screen.findByText("En file")).toBeTruthy();
  });

  it("une panne se dit, et la demande revient dans la case au lieu de se perdre", async () => {
    f.demander.mockResolvedValue({ success: false, error: "la carte est prise par un rendu" });
    chez(<Chat />);
    await demander("refais le plan 4");
    expect(await screen.findByText(/la carte est prise par un rendu/)).toBeTruthy();
    expect((screen.getByLabelText("Ta demande") as HTMLTextAreaElement).value).toBe("refais le plan 4");
  });

  it("écarter ne touche pas au canevas", async () => {
    f.demander.mockResolvedValue(reponse(propose({})));
    chez(<Chat />);
    await demander();
    fireEvent.click(await screen.findByRole("button", { name: /^Écarter/ }));
    expect(dernier).toBe(TABLEAU);
    expect(f.marquerAction).toHaveBeenCalledWith("Prométhée", "m2", "a1", "ecartee");
  });
});

describe("les fenêtres du Studio", () => {
  it("Échap ferme celle de devant, même quand le bouton cliqué s'est désactivé et a rendu le focus à la page", () => {
    const dehors = vi.fn(), dedans = vi.fn();
    render(<><Dialogue titre="Dehors" onFermer={dehors}>a</Dialogue><Dialogue titre="Dedans" onFermer={dedans}>b</Dialogue></>);
    (document.activeElement as HTMLElement).blur();
    fireEvent.keyDown(document.body, { key: "Escape" });
    expect(dedans).toHaveBeenCalledTimes(1);
    expect(dehors).not.toHaveBeenCalled();
  });
});

describe("comparer deux essais", () => {
  it("garder A écrit les deux verdicts avec la raison, et A sert à la suite", async () => {
    f.outputs.mockResolvedValue({ racine: "/g", fichiers: [] });
    const garder = vi.fn();
    chez(<ComparerEssais fichiers={["/g/1.mp4", "/g/2.mp4"]} choisi="/g/1.mp4" projet="" workflows={W} onGarder={garder} onFermer={vi.fn()} />);
    fireEvent.change(screen.getByLabelText(/raison/i), { target: { value: "main juste" } });
    fireEvent.click(screen.getByRole("button", { name: "Garder A" }));
    await waitFor(() => expect(garder).toHaveBeenCalledWith("/g/1.mp4"));
    expect(f.ecrireVerdict.mock.calls.map((c) => c.slice(0, 3))).toEqual([["/g/1.mp4", "ok", "main juste"], ["/g/2.mp4", "refaire", "main juste"]]);
  });
  it("aucune des deux vidéos ne démarre seule", () => {
    f.outputs.mockResolvedValue({ racine: "/g", fichiers: [] });
    const { baseElement } = chez(<ComparerEssais fichiers={["/g/1.mp4", "/g/2.mp4"]} choisi="/g/1.mp4" projet="" workflows={W} onGarder={vi.fn()} onFermer={vi.fn()} />);
    expect([...baseElement.querySelectorAll("video")].map((v) => v.autoplay)).toEqual([false, false]);
    expect(HTMLMediaElement.prototype.play).not.toHaveBeenCalled();
  });
});

describe("le résumé de la nuit", () => {
  const NUIT = { success: true, depuis: 1000, minutes: 42, texte: "Cette nuit : 1 rendu, 1 échec.", finis: [{ identifiant: "chute", projet: "Prométhée", workflow: "h3_brouillon", titre: "Brouillon H3", fichier: "/g/chute.mp4", duree_s: 60, le: 2000, verdict: "absent", a_regarder: 2 }],
    echecs: [{ identifiant: "feu", projet: "Prométhée", workflow: "recavsr", etat: "echec", raison: "mémoire de la carte pleine" }] };
  it("dit l'échec et sa raison, relance au clic, et ne revient pas une fois vu", async () => {
    f.nuitResumee.mockResolvedValue(NUIT);
    f.relancerPlan.mockResolvedValue({ success: true, identifiants: ["feu_r2"] });
    const aller = vi.fn();
    chez(<ResumeDeNuit onProjet={aller} />);
    fireEvent.click(await screen.findByRole("button", { name: "Voir" }));
    expect(screen.getByText("mémoire de la carte pleine")).toBeTruthy();
    expect(screen.getByText("2 points à regarder")).toBeTruthy();
    expect(f.relancerPlan).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Relancer feu" }));
    expect(await screen.findByText(/feu_r2/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Ouvrir ce projet" }));
    expect(aller).toHaveBeenCalledWith("Prométhée");
    expect(screen.queryByText(NUIT.texte)).toBeNull();
  });
  it("une nuit sans rendu ne prend pas de place", async () => {
    f.nuitResumee.mockResolvedValue({ ...NUIT, finis: [], echecs: [] });
    const { container } = chez(<ResumeDeNuit onProjet={vi.fn()} />);
    await waitFor(() => expect(f.nuitResumee).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });
});

describe("préparer la publication", () => {
  it("le texte proposé attend « Utiliser » ; le paquet s'écrit au clic, et rien n'est publié", async () => {
    const vide = { success: true, titre: "", legende: "", mots_cles: [], date: "", couverture: "", prete: false, points: [{ id: "titre", titre: "Titre", ok: false, texte: "Titre à écrire" }] };
    f.exportsDuProjet.mockResolvedValue({ success: true, exports: ["/g/exports/Promethee_fr.mp4"] });
    f.publication.mockResolvedValue(vide);
    f.proposerPublication.mockResolvedValue({ success: true, titre: "Prométhée", legende: "Il vola le feu.", mots_cles: ["mythologie"] });
    f.preparerPublication.mockImplementation((x: { mots_cles: string }) => Promise.resolve({ ...vide, ...x, mots_cles: ["mythologie"], prete: true, points: [] }));
    chez(<Publier projet="Prométhée" onDecliner={vi.fn()} onMontage={vi.fn()} onResultats={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Proposer un texte" }));
    const utiliser = await screen.findByRole("button", { name: "Utiliser" });
    expect((screen.getByLabelText("Titre") as HTMLInputElement).value).toBe("");
    expect((screen.getByRole("button", { name: "Envoyer sur mon téléphone" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(utiliser);
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer le paquet" }));
    await waitFor(() => expect(f.preparerPublication).toHaveBeenCalledWith({ chemin: "/g/exports/Promethee_fr.mp4", titre: "Prométhée", legende: "Il vola le feu.", mots_cles: "mythologie", date: "" }));
    await waitFor(() => expect((screen.getByRole("button", { name: "Envoyer sur mon téléphone" }) as HTMLButtonElement).disabled).toBe(false));
    expect(f.envoyerPublication).not.toHaveBeenCalled();
  });
});

describe("décliner le film", () => {
  const voix = { ...TABLEAU, montage: { ...MONTAGE_VIDE, plans: [{ cle: "p1", nom: "La chute", chemin: "/g/chute.mp4", duree_s: 5, debut_s: 0, fin_s: 0 }], repliques: [{ id: "r1", plan: "p1", texte: "Il tombe.", chemin: "/g/r1.wav", duree_s: 2, debut_s: 0 }] } } as unknown as TableauDTO;
  it("en 9:16, recadre chaque plan là où l'opérateur a posé le cadre, puis ajoute une version sans toucher aux plans", async () => {
    f.etudierCadrage.mockImplementation((c: string[]) => Promise.resolve({ success: true, plans: c.map((chemin) => ({ chemin, largeur: 1344, hauteur: 768, position: 0.5, garde: 0.32, sens: "horizontal" })) }));
    f.recadrer.mockResolvedValue({ success: true, chemins: ["/g/montage/a.mp4", "/g/montage/b.mp4"] });
    let t = TABLEAU;
    chez(<Decliner tableau={TABLEAU} projet="Prométhée" changer={(g) => { t = g(t); }} onFermer={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText(/Cadre de La chute/), { target: { value: "0.8" } });
    expect(f.recadrer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Fabriquer la version 9:16" }));
    await waitFor(() => expect(t.versions).toHaveLength(1));
    expect(f.recadrer).toHaveBeenCalledWith([{ chemin: "/g/chute.mp4", position: 0.8 }, { chemin: "/g/feu.mp4", position: 0.5 }], "9:16", "Prométhée");
    expect(f.assemble.mock.calls[0][0]).toEqual(["/g/montage/a.mp4", "/g/montage/b.mp4"]);
    expect(t.versions[0]).toMatchObject({ nom: "Version 9:16", chemin: "/g/exports/film.mp4" });
    expect(t.blocs).toBe(TABLEAU.blocs);
  });
  it("en anglais, la traduction se relit avant que la voix parte, et une réplique trop longue se dit", async () => {
    f.voix.mockResolvedValue({ defaut: "conteur_fr", voix: [{ id: "conteur_en", nom: "Conteur", langue: "en" }] });
    f.traduireRepliques.mockResolvedValue({ success: true, lignes: ["He falls."], voix: "conteur_en" });
    f.narrate.mockResolvedValue({ success: true, segments: [{ id: "r1", reussi: true, chemin: "/g/en.wav", duree_s: 9 }] });
    f.etudierCadrage.mockResolvedValue({ success: true, plans: [] });
    let t = voix;
    chez(<Decliner tableau={voix} projet="Prométhée" changer={(g) => { t = g(t); }} onFermer={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Une autre langue" }));
    fireEvent.click(await screen.findByRole("button", { name: "Traduire 1 réplique" }));
    fireEvent.change(await screen.findByLabelText("Traduction de la réplique 1"), { target: { value: "Down he falls." } });
    expect(f.narrate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Dire et assembler" }));
    expect(await screen.findByText(/plus longue que son plan/)).toBeTruthy();
    expect(f.narrate.mock.calls[0][0]).toEqual([{ id: "r1", texte: "Down he falls." }]);
    expect(f.narrate.mock.calls[0][2]).toBe("conteur_en");
    expect(t.versions[0].nom).toBe("Version en anglais");
    expect(t.montage).toBe(voix.montage);
  });
});
