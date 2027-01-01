/** L'ancien banc, replié sous le nouveau : la matrice affiche la synthèse serveur telle quelle (un rôle non
 *  mesuré n'est jamais un 0), son erreur se dit, et « Lancer » envoie le
 *  plan choisi — jamais quand une campagne tourne déjà. */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const etat = vi.hoisted(() => ({
  syntheseErreur: false,
  active: null as null | { campagne_id: string; faites: number; a_faire: number },
  demarrer: vi.fn(),
}));

const role = (o: Record<string, unknown>) => ({
  etat: "jamais_evalue", score: null, satisfaites: 0, mesurees: 0, exigences: 1, marge: null,
  raisons: [], avertissements: [], exigences_detail: [], ...o,
});

vi.mock("@/hooks/use-qualification", () => {
  const q = (data: unknown) => ({ data, isLoading: false, isError: false, isSuccess: true, error: null, refetch: vi.fn() });
  const m = () => ({ mutate: vi.fn(), isPending: false, isError: false });
  return {
    useQualifSynthese: () => etat.syntheseErreur
      ? { data: undefined, isLoading: false, isError: true, error: new Error("503") }
      : q({
        success: true, provisoire: true, roles: ["code", "vision"], taches: {},
        classement: [
          { modele: "fort", qualifies: 1, disqualifies: 0, mesures: 1, applicables: 2, score_moyen: 88 },
          { modele: "vierge", qualifies: 0, disqualifies: 0, mesures: 0, applicables: 2, score_moyen: null },
        ],
        modeles: {
          fort: { code: role({ etat: "qualifie", score: 88, satisfaites: 7, mesurees: 8 }), vision: role({}) },
          vierge: { code: role({}), vision: role({ etat: "non_applicable" }) },
        },
      }),
    useQualifModeles: () => q({ modeles: [{ tag: "fort", type: "generatif", runtime: {}, contexte_servi: 65536 }] }),
    useQualifCatalogue: () => q({ roles: [{ id: "code", description: "" }], benchmarks: [], provisoire: true }),
    useQualifPlan: () => q({ plan: { modele: "fort", niveau: "quick", jouables: 1, duree_estimee_s: null, budget_campagne_s: 3600,
      executions: [{ cle: "x", benchmark: "ifbench", mode: "direct_llama_cpp", jouable: true, duree_estimee_s: null, items: 10, officiel: true, exigences: [] }],
      exclusions: [], roles_non_applicables: [] } }),
    useQualifActive: () => q({ active: etat.active }),
    useQualifDemarrer: () => ({ mutate: etat.demarrer, isPending: false, isError: false }),
    useQualifAnnuler: m, useQualifLicence: m, useQualifPreparer: m, useQualifSeuil: m,
    useQualifCampagnes: () => q({ campagnes: [] }),
    useQualifCampagne: () => q(undefined),
    useQualifComparer: () => q(undefined),
    useQualifExecution: () => q(undefined),
    useQualifRoles: () => q({ verdicts: [] }),
  };
});
vi.mock("@/hooks/use-api", () => ({
  useAuditLog: () => ({ data: [], isLoading: false, isError: false }),
  useAvisStatistiques: () => ({ data: { groupes: [] }, isLoading: false, isError: false }),
}));
vi.mock("@/hooks/use-websocket", () => ({ useWebSocket: () => ({ connected: true }) }));

import { AncienBanc } from "./bancs-view";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

describe("AncienBanc", () => {
  beforeEach(() => { etat.syntheseErreur = false; etat.active = null; etat.demarrer.mockReset(); });

  it("un rôle jamais mesuré n'affiche pas 0, et les latences absentes se disent", () => {
    render(<AncienBanc />);
    // Un modèle jamais mesuré se déplie (14 sur 16 le 2026-12-23) ; déplié, il ne montre toujours pas de zéro.
    expect(screen.queryByTestId("ligne-vierge")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Voir 1 modèle jamais mesuré" }));
    const vierge = screen.getByTestId("ligne-vierge");
    expect(vierge).not.toHaveTextContent(/\b0\b(?!\/)/);
    expect(vierge).toHaveTextContent("non mesuré");
    // Le croisement complet reste là, case par case.
    fireEvent.click(screen.getByRole("button", { name: /Le grand tableau/ }));
    expect(screen.getByLabelText("Code : qualifié, 7 épreuves réussies sur 8")).toHaveTextContent("88");
    for (const c of screen.getAllByLabelText(/pas encore mesuré$/)) expect(c).toHaveTextContent("·");
  });

  it("dit que la synthèse est injoignable au lieu de montrer un score", () => {
    etat.syntheseErreur = true;
    render(<AncienBanc />);
    expect(screen.getByRole("alert")).toHaveTextContent(/injoignable/);
  });

  it("Lancer envoie le corps du plan choisi", () => {
    render(<AncienBanc />);
    fireEvent.click(screen.getByRole("button", { name: "Lancer la mesure" }));
    expect(etat.demarrer).toHaveBeenCalledWith(expect.objectContaining({ modele: "fort", niveau: "quick" }), expect.anything());
  });

  it("pas de second lancement pendant qu'une campagne tourne", () => {
    etat.active = { campagne_id: "c1", faites: 1, a_faire: 3 };
    render(<AncienBanc />);
    expect(screen.getByRole("button", { name: "Lancer la mesure" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Arrêter la mesure" })).toBeEnabled();
  });
});
