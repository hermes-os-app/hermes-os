import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ExecutionSituation } from "@/types/cockpit";

const f = vi.hoisted(() => ({ sessions: vi.fn(), action: vi.fn(), lister: vi.fn(), renvoyer: vi.fn(), oublier: vi.fn() }));
vi.mock("@/services/api/envois", () => ({ envoisCoupesClient: { lister: f.lister, renvoyer: f.renvoyer, oublier: f.oublier } }));
vi.mock("@/services/client", () => ({ conversationClient: { sessions: f.sessions }, executionsClient: { action: f.action } }));
import { useCockpitStore } from "@/hooks/use-store";
import { Reprendre } from "./reprendre";

const conv = (id: string, title: string, jours: number, o = {}) => ({ session_id: id, title, message_count: 6, updated_at: new Date(Date.now() - jours * 86_400_000).toISOString(), ...o });
const monter = (interrompues: ExecutionSituation[] = []) => render(
  <QueryClientProvider client={new QueryClient()}><Reprendre interrompues={interrompues} /></QueryClientProvider>);

beforeEach(() => { f.sessions.mockReset(); f.action.mockReset().mockResolvedValue({}); f.lister.mockReset().mockResolvedValue({ envois: [] }); f.renvoyer.mockReset().mockResolvedValue({}); });

describe("Reprendre", () => {
  it("rouvre la conversation, nommée par son sujet et non par la commande tapée", async () => {
    f.sessions.mockResolvedValue({ sessions: [conv("c1", "/grill-me je veux un site", 1), conv("c2", "Vieux sujet", 40), conv("c3", "Vide", 0, { message_count: 0 })] });
    monter();
    fireEvent.click(await screen.findByRole("button", { name: "Continuer : Je veux un site" }));
    expect(useCockpitStore.getState()).toMatchObject({ activeView: "conversation", activeViewParam: "c1" });
    expect(screen.queryByText("Vieux sujet")).toBeNull();
    expect(screen.queryByText("Vide")).toBeNull();
  });

  it("un message coupé en plein envoi attend un choix, il ne repart pas seul", async () => {
    f.sessions.mockResolvedValue({ sessions: [] });
    f.lister.mockResolvedValue({ envois: [{ id: "briefing:a.md", le: Date.now() / 1000 - 60, titre: "Briefing" }] });
    monter();
    const bouton = await screen.findByRole("button", { name: "Renvoyer : Briefing" });
    expect(f.renvoyer).not.toHaveBeenCalled();
    fireEvent.click(bouton);
    await waitFor(() => expect(f.renvoyer).toHaveBeenCalledWith("briefing:a.md"));
  });

  it("un travail coupé se relance d'ici", async () => {
    f.sessions.mockResolvedValue({ sessions: [] });
    monter([{ id: "x1", titre: "Site vitrine" } as ExecutionSituation]);
    fireEvent.click(await screen.findByRole("button", { name: "Relancer" }));
    await waitFor(() => expect(f.action).toHaveBeenCalledWith("x1", "reprendre"));
  });

  it("rien à reprendre : pas de tuile vide", async () => {
    f.sessions.mockResolvedValue({ sessions: [] });
    const { container } = monter();
    await waitFor(() => expect(f.sessions).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
