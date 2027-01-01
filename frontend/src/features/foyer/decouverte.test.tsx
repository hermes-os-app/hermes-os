import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const etat = vi.hoisted(() => ({ messages: 0, rappels: [] as unknown[], executions: 0 }));
vi.mock("@/hooks/use-api", () => ({ useCockpitOverview: () => ({ data: { compte: { executions: etat.executions } } }) }));
vi.mock("@/services/client", async (o) => ({ ...(await o<object>()), conversationClient: { sessions: async () => ({ sessions: [{ message_count: etat.messages }] }) } }));
vi.mock("@/services/api/quotidien", () => ({ quotidienClient: { lire: async () => ({ rappels: etat.rappels }) } }));
const ouvrir = vi.hoisted(() => vi.fn(async () => undefined));
vi.mock("@/components/palette-elements", () => ({ ouvrirNouvelle: ouvrir }));

import { Decouverte } from "./decouverte";

const montrer = () => render(<QueryClientProvider client={new QueryClient()}><Decouverte /></QueryClientProvider>);
// jsdom n'expose pas `localStorage` ici : un stockage en mémoire.
const tiroir = new Map<string, string>();
Object.defineProperty(window, "localStorage", { configurable: true, value: { getItem: (c: string) => tiroir.get(c) ?? null, setItem: (c: string, v: string) => void tiroir.set(c, v) } });
beforeEach(() => { tiroir.clear(); Object.assign(etat, { messages: 0, rappels: [], executions: 0 }); });

it("cliquer ne coche rien : seul ce qui a eu lieu compte", async () => {
  montrer();
  await screen.findByText("0 sur 3 réussis");
  fireEvent.click(screen.getAllByRole("button", { name: "Essayer" })[0]);
  await waitFor(() => expect(ouvrir).toHaveBeenCalledWith({ texte: expect.stringContaining("Explique-moi") }));
  expect(screen.getByText("0 sur 3 réussis")).toBeTruthy();
});

it("un rappel sonné reste un succès, et tout réussi efface la carte", async () => {
  Object.assign(etat, { messages: 2, rappels: [{}] });
  const { unmount } = montrer();
  await screen.findByText("2 sur 3 réussis");
  unmount();
  Object.assign(etat, { rappels: [], executions: 1 });
  const { container } = montrer();
  await waitFor(() => expect(JSON.parse(window.localStorage.getItem("hermes.decouverte")!).faits).toHaveLength(3));
  expect(container.textContent).toBe("");
});
