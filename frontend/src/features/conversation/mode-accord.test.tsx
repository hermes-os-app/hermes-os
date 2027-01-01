import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { client, approve } = vi.hoisted(() => ({
  client: { modeAccord: vi.fn(), choisirModeAccord: vi.fn(), autorisations: vi.fn(), retirerRegle: vi.fn(), ajouterRegle: vi.fn(), annulerModification: vi.fn(),
    fermerDossier: vi.fn(), ouvrirDossier: vi.fn(), modifications: vi.fn() },
  approve: vi.fn(),
}));
vi.mock("@/services/api/securite", () => ({ securityClient: client }));

import { CarteAccord, type AccordEntry } from "./accord-aegis";
import { ModeDAccord, useStyleDeReponse } from "./mode-accord";
import { MesAutorisations } from "../garde/mes-autorisations";

const monter = (ui: React.ReactElement) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);

beforeEach(() => {
  vi.clearAllMocks();
  client.modeAccord.mockResolvedValue({ mode: "modifier" });
  client.choisirModeAccord.mockImplementation((_id: string, mode: string) => Promise.resolve({ mode }));
});

describe("ce que l'assistant fait sans demander", () => {
  it("se choisit par conversation, et Plan reste un mode à part", async () => {
    const plan = vi.fn();
    monter(<ModeDAccord sessionId="c1" modePlan={false} onModePlan={plan} />);
    fireEvent.click(await screen.findByRole("button", { name: /Modifier/ }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Autonome/ }));
    await waitFor(() => expect(client.choisirModeAccord).toHaveBeenCalledWith("c1", "autonome"));
    expect(await screen.findByRole("button", { name: /Autonome/ })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Autonome/ }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: /Plan/ }));
    expect(plan).toHaveBeenLastCalledWith(true);
    expect(client.choisirModeAccord).toHaveBeenCalledTimes(1);
  });

  it("le style de réponse se choisit au même endroit, pour cette conversation seulement", async () => {
    function Hote({ id }: { id: string }) {
      const [style, choisir] = useStyleDeReponse(id);
      return <ModeDAccord sessionId={id} modePlan={false} onModePlan={vi.fn()} style={style} onStyle={choisir} />;
    }
    const garde = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (c: string) => garde.get(c) ?? null, setItem: (c: string, v: string) => garde.set(c, v), removeItem: (c: string) => garde.delete(c) });
    const { rerender } = render(<QueryClientProvider client={new QueryClient()}><Hote id="c1" /></QueryClientProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Accord/ }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Court" }));
    expect(screen.getByText(/· Court/)).toBeTruthy();
    rerender(<QueryClientProvider client={new QueryClient()}><Hote id="c2" /></QueryClientProvider>);
    expect(screen.queryByText(/· Court/)).toBeNull();
    expect(garde.get("hermes.style.c1")).toBe("court");
  });

  it("« toujours autoriser » n'existe que si une règle est possible, et dit laquelle", () => {
    const accord = { approval_id: "a1", action_type: "system_command", action: "npm test", cible: "", raison: "", risque: "élevé", diff: "",
      expire_le: new Date(Date.now() + 60_000).toISOString(), reprise: "suspendue", etat: "attente", toujours: "npm test …" } as AccordEntry;
    const { rerender } = render(<CarteAccord accord={accord} onDecider={approve} />);
    fireEvent.click(screen.getByRole("button", { name: "Toujours autoriser npm test …" }));
    expect(approve).toHaveBeenCalledWith("a1", true, undefined, true);
    rerender(<CarteAccord accord={{ ...accord, action: "sudo ls", toujours: "" }} onDecider={approve} />);
    expect(screen.queryByRole("button", { name: /Toujours/ })).toBeNull();
  });

  it("la Garde montre chaque règle et la reprend", async () => {
    client.autorisations.mockResolvedValue({
      regles: [{ id: "r1", modele: "npm test …", projet: "/home/x/site", creee_le: 1, derniere_utilisation: null, utilisations: 0 }],
      dossiers: [{ chemin: "/mnt/notes", nom: "notes", present: true, ecriture: true }, { chemin: "/c", nom: "Coffre", present: true, ecriture: false }],
      suggestions: [{ modele: "make build", projet: "/home/x/site", commande: "make build", fois: 5 }],
      modifications: [{ id: "m1", chemin: "/mnt/notes/a.md", le: 1, existait: true, annulee: false }],
    });
    client.retirerRegle.mockResolvedValue({}); client.ajouterRegle.mockResolvedValue({}); client.annulerModification.mockResolvedValue({});
    monter(<MesAutorisations />);
    fireEvent.click(await screen.findByRole("button", { name: "Retirer" }));
    fireEvent.click(screen.getByRole("button", { name: "Toujours autoriser" }));
    fireEvent.click(screen.getByRole("button", { name: "Partout" }));
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await waitFor(() => expect(client.retirerRegle.mock.calls[0][0]).toBe("r1"));
    await waitFor(() => expect(client.ajouterRegle).toHaveBeenCalledWith("make build", "/home/x/site"));
    await waitFor(() => expect(client.ajouterRegle).toHaveBeenCalledWith("npm test", "/home/x/site", true));
    await waitFor(() => expect(client.annulerModification.mock.calls[0][0]).toBe("m1"));
    expect(screen.queryByText("Coffre")).toBeNull();
  });
});
