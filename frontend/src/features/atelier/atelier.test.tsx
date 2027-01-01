import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { DetailTravailFactory, TravailFactory } from "@/services/client";

const base: TravailFactory = {
  id: "fact_1", titre: "Ajouter add", projet_id: "p", workspace: "/w",
  statut: "WAITING_APPROVAL", etat_avant_blocage: "", raison_blocage: "", detail_blocage: "", cycle: 1,
  reprises: 0, max_reprises: 2, approbation_id: "appr-9", checkpoint: "cp1", version: 9,
  cree_le: 0, modifie_le: 0, fini_le: null,
  changements: { verification: { created: ["backend/security/auth.py"] }, qualite: "verifiee" },
  decision: {
    issue: "WAITING_APPROVAL", raison: "changement sensible", origine: "controles_deterministes",
    escalade: ["acces_identite : backend/security/auth.py"],
    conditions: [{ nom: "revues_pass", ok: true, detail: "toutes PASS" }],
  },
  en_cours: false, transitions_permises: [],
};
const bloque: TravailFactory = {
  ...base, id: "fact_2", titre: "Bloqué GPU", statut: "BLOCKED", raison_blocage: "ressource",
  etat_avant_blocage: "BUILDING", detail_blocage: "not executed: VRAM", decision: null, approbation_id: "",
  changements: { verification: { created: [], modified: [], deleted: [] }, qualite: "non_mesuree" },
};
const detail: DetailTravailFactory = {
  ...base, demande: "Ajoute add(a, b)", specification: "", criteres: ["add(2,3)==5"], contraintes: [], plan: null,
  validations: null, applicabilite: null, changements: base.changements,
  historique: [{ de: "AUDITING", vers: "WAITING_APPROVAL", raison: "escalade", detail: "", cle: "k", le: 0 }],
  interventions: [],
};

let rapportServi: unknown = undefined;
let detailServi: DetailTravailFactory = detail;
const relire = vi.fn();
const debloquer = vi.fn();
const creer = vi.fn();
vi.mock("@/hooks/use-factory", () => ({
  useFluxFactory: () => "closed",
  useTravauxFactory: () => ({ data: [base, bloque], isLoading: false, isError: false }),
  useEtatFactory: () => ({ data: { actifs: 2, en_cours: [], total: 2, par_etat: {} } }),
  useTravailFactory: () => ({ data: detailServi, isLoading: false, isError: false }),
  useRolesFactory: () => ({ data: { max_reprises: 2, roles: [] }, isError: false }),
  useRapportFactory: () => ({ data: rapportServi }),
  useEstimationFactory: () => ({ data: undefined }),
  useCreerTravail: () => ({ mutate: creer, isPending: false, isError: false }),
  useDemarrerTravail: () => ({ mutate: vi.fn(), isError: false }),
  useAnnulerTravail: () => ({ mutate: vi.fn(), isError: false }),
  useSupprimerTravail: () => ({ mutate: vi.fn(), isError: false }),
  useNettoyerTravaux: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
  useDebloquerTravail: () => ({ mutate: debloquer, isError: false }),
  useRelireApprobation: () => ({ mutate: relire, isError: false }),
  usePauserTravail: () => ({ mutate: vi.fn(), isError: false }),
  useReprendreTravail: () => ({ mutate: vi.fn(), isError: false }),
  useValiderPlan: () => ({ mutate: vi.fn(), isError: false }),
  useDireAuTravail: () => ({ mutate: vi.fn(), isError: false }),
  useSuiteTravail: () => ({ mutate: vi.fn(), isError: false }),
  useDeuxVersions: () => ({ mutate: vi.fn(), isPending: false, isError: false }),
  useFicheProjet: () => ({ data: undefined, isLoading: false, isError: false }),
  useEcrireFiche: () => ({ mutate: vi.fn(), isError: false }),
  useTickets: () => ({ data: undefined, isError: false }),
  useProgrammer: () => ({ mutate: vi.fn(), isError: false }),
}));
vi.mock("@/hooks/use-api", () => ({
  useProjects: () => ({ data: [], isSuccess: true, isLoading: false }),
  useLoadedModels: () => ({ data: { models: [{ name: "gpt-oss:20b" }] } }),
}));
vi.mock("@/hooks/use-executions", () => ({
  useListeExecutions: () => ({ data: [], isLoading: false }),
}));
vi.mock("@/hooks/use-model-overrides", () => ({
  useModelesRolesFactory: () => ({ data: { roles: [] } }),
}));
vi.mock("next/dynamic", () => ({ default: () => () => <div>SCENE</div> }));
vi.mock("@/features/execution-viewer/preflight", () => ({ Preflight: () => <div>PREFLIGHT</div> }));
vi.mock("@/features/execution-viewer/execution-viewer", () => ({ ExecutionViewer: () => <div>EXEC</div> }));

import { ChantierView } from "./chantier-view";
import { CommandeView } from "./commande-view";
import { DetailTravail } from "./travail";
import { surveillerLesNoms } from "./accessibilite.testing";

surveillerLesNoms();

function rendre(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}
beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);

describe("Atelier › Chantier", () => {
  it("une attente de ressource est dite comme telle, pas comme un échec", () => {
    rendre(<ChantierView />);
    expect(screen.getByText(/attente de ressource/)).toBeTruthy();
  });

  it("déconnecté du flux, il dit que les données peuvent être en retard", () => {
    rendre(<ChantierView />);
    expect(screen.getByRole("status").textContent).toMatch(/déconnecté/);
  });

  it("Débloquer relance le travail bloqué avec la note saisie", () => {
    rendre(<ChantierView />);
    fireEvent.change(screen.getByLabelText("Note pour la reprise"), { target: { value: "relis" } });
    fireEvent.click(screen.getByText("Débloquer"));
    expect(debloquer).toHaveBeenCalledWith({ id: "fact_2", note: "relis" });
  });

  it("une escalade renvoie à Aegis : le bouton relit la décision, il ne l'approuve pas", () => {
    rendre(<ChantierView />);
    expect(screen.queryByText(/^Approuver$/)).toBeNull();
    fireEvent.click(screen.getByText("Vérifier la décision d'Aegis"));
    expect(relire).toHaveBeenCalledWith("fact_1");
  });
});

describe("Détail d'un travail", () => {
  it("un travail sans décision rendue (l'API sérialise `{}`) n'abat pas l'écran — incident 2026-10-21", () => {
    detailServi = { ...detail, statut: "TRIAGED", decision: {} as never, changements: {} as never };
    try {
      rendre(<DetailTravail id="fact_1" direct={false} />);
      expect(screen.getByLabelText("Détail du travail")).toBeTruthy();
      expect(screen.queryByText(/Quality Gate/)).toBeNull();
    } finally { detailServi = detail; }
  });

  it("montre la part de fenêtre, l'activité mesurée, les remarques des revues et le coût — rejeu fact_5fc1b42e3c38", () => {
    detailServi = {
      ...detail,
      interventions: [{
        id: "i1", travail_id: "fact_1", cycle: 1, role: "UI_REVIEW", tentative: 1, statut: "erreur", verdict: "INVALIDE",
        findings: [], sortie: "", raison: "", mission_id: "m1", modele: "saluki-27b-iq2-mtp-128k",
        erreur: "fenetre_depassee : request (68013 tokens) exceeds the available context size",
        contexte: { fenetre: 131072, socle_jetons: 17382, socle_mesure: true, part_de_fenetre: 0.63 },
        debut: 0, fin: 30,
      }],
    };
    rapportServi = {
      suggestions: ["CODE_REVIEW : le contraste du pied de page est limite"],
      cout: { par_role: { UI_REVIEW: { interventions: 1, duree_s: 30, appels: 8, echecs: 1, part_de_fenetre_max: 0.63, bascule: true } },
        appels: 8, echecs: 1, pannes: 1 },
    };
    try {
      rendre(<DetailTravail id="fact_1" direct={false} />);
      expect(screen.getByRole("img", { name: "Fenêtre occupée à 63 %" })).toBeTruthy();
      expect(screen.getByText(/fenêtre de contexte dépassée/)).toBeTruthy();
      expect(screen.getByText(/le contraste du pied de page est limite/)).toBeTruthy();
      expect(screen.getByText(/1 panne d'inférence/)).toBeTruthy();
    } finally { detailServi = detail; rapportServi = undefined; }
  });
});

describe("Atelier › Commande", () => {
  it("le formulaire long refuse la création sans projet validé", () => {
    rendre(<CommandeView />);
    expect(screen.getByText(/Aucun projet validé/)).toBeTruthy();
    expect((screen.getByText("Créer et démarrer") as HTMLButtonElement).disabled).toBe(true);
    expect(creer).not.toHaveBeenCalled();
  });

  // Contrat remplacé le 2026-12-23 (audit B12) : l'écran affichait un champ « Budget temps » grisé et la phrase « non réglable
  // par travail ». Une commande qui ne marche pas ne se montre plus ; ce qui reste vrai est qu'aucun budget n'est promis.
  it("le bon de commande montre titre, demande et projet, et aucun réglage qui ne marcherait pas", () => {
    rendre(<CommandeView />);
    expect([...screen.getAllByRole("textbox"), ...screen.getAllByRole("combobox")]).toHaveLength(3);
    for (const nom of [/^Titre/, /^Demande/, /^Projet/]) expect(screen.getByLabelText(nom)).toBeTruthy();
    const plus = screen.getByRole("button", { name: "Tous les réglages" });
    expect(plus.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(plus);
    expect(screen.getByLabelText(/^Critères/)).toBeTruthy();
    expect(screen.queryByText(/non réglable/)).toBeNull();
    expect(screen.queryByLabelText("Budget temps")).toBeNull();
  });

  it("un petit travail passe par le formulaire de mission, pas par la Factory", () => {
    rendre(<CommandeView />);
    fireEvent.click(screen.getByRole("button", { name: "Tous les réglages" }));
    fireEvent.click(screen.getByRole("radio", { name: /Petit/ }));
    expect(screen.getByText("PREFLIGHT")).toBeTruthy();
    expect(screen.queryByText("Créer et démarrer")).toBeNull();
  });
});
