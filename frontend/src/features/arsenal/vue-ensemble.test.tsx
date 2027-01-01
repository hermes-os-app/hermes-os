import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

const etat = vi.hoisted(() => ({
  assigner: [] as unknown[], retablir: [] as unknown[], propositions: [] as unknown[],
  shadow: { policy: { enabled: true }, runs: [{ model: "oss", status: "completed", production_model: "q27" }] },
}));

const modele = (tag: string, roles: string[], loaded = false) => ({
  tag, label: null, vram_gb: 12, num_ctx_applied: 65536, context_max: 65536, kv_applied: { ctk: "q4_0", ctv: "q4_0" },
  thinking_control: null, reasoning_efforts: null, roles, loaded, vision: false,
});

vi.mock("@/hooks/use-api", () => ({
  useSystemModelRoles: () => ({
    data: { models: [modele("q27", ["code"], true), modele("oss", [])], roles: [{ role: "code", model: "q27", loaded: true, vram_gb: 12, installe: true }] },
    isLoading: false, isError: false,
  }),
  useMonitoringResources: () => ({ data: undefined }),
  useAgents: () => ({ data: [] }),
  useIntelligenceShadow: () => ({ data: etat.shadow }),
  useIntelligenceDecisions: () => ({ data: { decisions: [] } }),
}));
const travaux = vi.hoisted(() => ({ v: [] as unknown[] }));
vi.mock("@/hooks/use-travaux-modeles", () => ({ useTravauxModeles: () => travaux.v }));
vi.mock("@/hooks/use-banc", () => ({ useBanc: () => ({ data: { roles: etat.propositions } }) }));
vi.mock("@/hooks/use-model-overrides", () => ({
  useRolesAssignation: () => ({ data: { roles: [{ role: "code", model: "q27", model_defaut: "q27", reassignable: true }] } }),
  useAssignerRole: () => ({ mutate: (c: unknown) => etat.assigner.push(c), isPending: false, error: null }),
  useRetablirRole: () => ({ mutate: (c: unknown) => etat.retablir.push(c), isPending: false, error: null }),
}));

import { Palette } from "./palette";
import { ChaineNoeud } from "./vue-ensemble";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

afterEach(() => { etat.assigner = []; etat.retablir = []; etat.propositions = []; travaux.v = []; });

// Noms clairs, repli des vues rares et vrais pluriels depuis le 2026-12-23 : les libellés cherchés ici ont suivi, les
// garanties (rien sans confirmation, rien de conclu, ce que le curseur rejoue) sont les mêmes.
describe("La vue d'ensemble", () => {
  it("glisser un rôle sur un autre modèle demande confirmation avant de rebrancher", () => {
    render(<ChaineNoeud onPalette={() => {}} />);
    const transfert = { setData: () => {}, effectAllowed: "" };
    fireEvent.dragStart(screen.getByRole("button", { name: "Code" }), { dataTransfer: transfert });
    fireEvent.dragOver(screen.getByTestId("modele-oss"), { dataTransfer: transfert });
    fireEvent.drop(screen.getByTestId("modele-oss"), { dataTransfer: transfert });
    expect(etat.assigner).toEqual([]);
    expect(screen.getByTestId("rebranchement").textContent).toContain("q27 → oss");
    fireEvent.click(screen.getByText("Changer de modèle"));
    expect(etat.assigner).toEqual([{ role: "code", model: "oss" }]);
  });

  it("au clavier aussi, un rôle change de modèle : le glisser n'est pas le seul chemin", () => {
    render(<ChaineNoeud onPalette={() => {}} />);
    fireEvent.keyDown(screen.getByRole("button", { name: "Code" }), { key: "Enter" });
    fireEvent.change(screen.getByLabelText("Nouveau modèle"), { target: { value: "oss" } });
    expect(etat.assigner).toEqual([]);
    fireEvent.click(screen.getByText("Changer de modèle"));
    expect(etat.assigner).toEqual([{ role: "code", model: "oss" }]);
  });

  it("le calque shadow montre où le routage a essayé une alternative, sans rien conclure", () => {
    render(<ChaineNoeud onPalette={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Revoir un autre jour/ }));
    expect(screen.queryByTestId("ombre-oss")).toBeNull();
    fireEvent.click(screen.getByLabelText(/essais en parallèle · 1/));
    expect(screen.getByTestId("ombre-oss").textContent).toContain("1 essai, 1 fini · contre q27");
  });

  it("le curseur du temps dit qu'il rejoue l'exécuté, pas le câblage", () => {
    render(<ChaineNoeud onPalette={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Revoir un autre jour/ }));
    fireEvent.change(screen.getByLabelText("Curseur du temps"), { target: { value: "10" } });
    expect(screen.getByTestId("note-temps").textContent).toContain("l'historique des affectations n'est pas enregistré");
  });
});

describe("Palette /", () => {
  it("lit la phrase, puis n'exécute qu'après la confirmation", () => {
    render(<Palette noeuds={[{ id: "bancs", titre: "Bancs" }]} onAller={() => {}} onFermer={() => {}} />);
    const champ = screen.getByLabelText("Commande");
    fireEvent.change(champ, { target: { value: "servir code avec oss" } });
    expect(screen.getByTestId("lecture-palette").textContent).toContain("Servir Code avec oss");
    fireEvent.keyDown(champ, { key: "Enter" });
    expect(etat.assigner).toEqual([]);
    fireEvent.click(screen.getByText("Changer de modèle"));
    expect(etat.assigner).toEqual([{ role: "code", model: "oss" }]);
  });

  it("un rôle conseillé par le banc s'ouvre d'un clic, et rien ne change sans confirmation", () => {
    etat.propositions = [{ role: "code", titulaire: { modele: "q27" }, conseil: { etat: "mieux", modele: "oss" } }];
    render(<ChaineNoeud onPalette={() => {}} />);
    expect(screen.getByText(/Nettement mieux noté au banc/)).toBeTruthy();
    fireEvent.click(within(screen.getByRole("list", { name: "Rôles proposés" })).getByRole("button"));
    expect(screen.getByTestId("rebranchement")).toBeTruthy();
    expect(etat.assigner).toEqual([]);
  });

  it("un banc lancé par une autre session se voit ici : l'Arsenal annonçait « aucune mesure » (2026-12-26)", () => {
    travaux.v = [{ id: "b", lieu: "arsenal", vue: "models", nom: "Banc d'essai", modele: "q27", etat: "calcule", depuis: Date.now() / 1000 - 720 }];
    render(<ChaineNoeud onPalette={() => {}} />);
    expect(screen.getByRole("region", { name: "En ce moment" }).textContent).toMatch(/Banc d'essai.*travaille depuis 12 min/);
  });

  it("« aller » centre le nœud nommé", () => {
    const aller = vi.fn();
    render(<Palette noeuds={[{ id: "bancs", titre: "Bancs" }]} onAller={aller} onFermer={() => {}} />);
    const champ = screen.getByLabelText("Commande");
    fireEvent.change(champ, { target: { value: "bancs" } });
    fireEvent.keyDown(champ, { key: "Enter" });
    expect(aller).toHaveBeenCalledWith("bancs");
  });
});
