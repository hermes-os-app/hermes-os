import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const f = vi.hoisted(() => ({ enCours: vi.fn(), arreter: vi.fn(), annulerTour: vi.fn(), repondre: vi.fn(), arreterNuit: vi.fn(), accorder: vi.fn(), refuser: vi.fn(), annuler: vi.fn(), pauser: vi.fn(),
  atelier: [] as unknown[], nuit: { en_cours: false } }));
vi.mock("@/services/api/assistant", () => ({ assistantClient: { enCours: f.enCours, arreter: f.arreter }, raisonDuRefus: (e: Error) => e.message }));
vi.mock("@/services/client", () => ({ conversationClient: { annulerTour: f.annulerTour, repondre: f.repondre }, studioClient: { arreterNuit: f.arreterNuit } }));
vi.mock("@/hooks/use-api", () => ({ useStudioNight: () => ({ data: f.nuit }), useApproveAction: () => ({ mutateAsync: f.accorder }), useRejectAction: () => ({ mutateAsync: f.refuser }) }));
vi.mock("@/hooks/use-factory", () => ({ useTravauxFactory: () => ({ data: f.atelier }), useAnnulerTravail: () => ({ mutateAsync: f.annuler }), usePauserTravail: () => ({ mutateAsync: f.pauser }) }));
vi.mock("./suites", () => ({ direTravail: () => "en cours" }));

import { ToutCeQuiTourne } from "./tout-ce-qui-tourne";

const tour = { tour_id: "t1", session_id: "c1", titre: "Mon rapport", debut: new Date().toISOString(), modele: "qwen4" };
beforeEach(() => { vi.clearAllMocks(); for (const x of Object.values(f)) if (typeof x === "function") x.mockResolvedValue({}); f.atelier = []; f.nuit = { en_cours: false }; });
afterEach(cleanup);
const ouvrir = (conv = vi.fn()) => { render(<QueryClientProvider client={new QueryClient()}><ToutCeQuiTourne onFermer={vi.fn()} onConversation={conv} /></QueryClientProvider>); return conv; };

describe("Tout ce qui tourne", () => {
  it("on répond à une question et on accorde sans changer de conversation", async () => {
    f.enCours.mockResolvedValue({ travaux: [], tours: [{ ...tour, question: { id: "q1", question: "PDF ?", choix: ["Oui", "Non"] } },
      { ...tour, tour_id: "t2", session_id: "c2", titre: "Autre", accord: { approval_id: "a1", action: "npm test" } }] });
    ouvrir();
    fireEvent.click(await screen.findByRole("button", { name: "Oui" }));
    await waitFor(() => expect(f.repondre).toHaveBeenCalledWith("c1", "q1", "Oui"));
    fireEvent.click(screen.getByRole("button", { name: "Accorder" }));
    await waitFor(() => expect(f.accorder).toHaveBeenCalledWith({ id: "a1" }));
  });

  it("arrêter un rendu se confirme, arrêter une réponse non", async () => {
    f.enCours.mockResolvedValue({ travaux: [], tours: [tour] });
    f.nuit = { en_cours: true };
    ouvrir();
    fireEvent.click(await screen.findByRole("button", { name: "Arrêter : Mon rapport" }));
    expect(f.annulerTour).toHaveBeenCalledWith("c1", "t1");
    fireEvent.click(screen.getByRole("button", { name: "Arrêter la file du Studio" }));
    expect(f.arreterNuit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Confirmer/ }));
    expect(f.arreterNuit).toHaveBeenCalled();
  });

  it("un travail fini de l'Atelier ne tourne pas, et une liste illisible ne dit pas « rien »", async () => {
    f.atelier = [{ id: "w1", titre: "Vieux site", statut: "COMPLETED" }];
    f.enCours.mockRejectedValue(new Error("503"));
    ouvrir();
    expect(await screen.findByText(/Liste illisible/)).toBeTruthy();
    expect(screen.queryByText("Vieux site")).toBeNull();
    expect(screen.queryByText(/Rien ne tourne/)).toBeNull();
  });
});
