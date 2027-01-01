import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const { client } = vi.hoisted(() => ({ client: { ouJenEtais: vi.fn(), resumer: vi.fn() } }));
vi.mock("@/services/api/assistant", () => ({ assistantClient: client, raisonDuRefus: (e: Error) => e.message }));

import { OUBLI_MS, OuTuEnEtais, ResumerDici } from "./reprise";

afterEach(() => { cleanup(); vi.clearAllMocks(); });
const monter = (ui: React.ReactElement) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

describe("Reprendre une conversation", () => {
  it("rien n'est demandé au modèle pour une conversation de tout à l'heure", () => {
    monter(<OuTuEnEtais sessionId="c1" dernier={1000} maintenant={1000 + OUBLI_MS - 1} />);
    expect(client.ouJenEtais).not.toHaveBeenCalled();
  });

  it("sans phrase sûre, ce qui reste du plan suffit ; sans rien, rien ne s'affiche", async () => {
    client.ouJenEtais.mockResolvedValue({ phrase: "", reste: ["Écrire le test"] });
    monter(<OuTuEnEtais sessionId="c1" dernier={1000} maintenant={1001 + OUBLI_MS} />);
    expect(await screen.findByText("Écrire le test")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Masquer" }));
    expect(screen.queryByLabelText("Où tu en étais")).toBeNull();
  });

  it("résume d'un côté ou de l'autre, et seulement là où il y a quelque chose", async () => {
    const ouvrir = vi.fn();
    client.resumer.mockResolvedValue({ session_id: "neuve" });
    monter(<ResumerDici sessionId="c1" garder={6} total={6} onOuvrir={ouvrir} />);
    fireEvent.click(screen.getByRole("button", { name: /Résumer/ }));
    expect(screen.queryByRole("button", { name: /à partir d'ici/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /jusqu'ici/ }));
    await waitFor(() => expect(ouvrir).toHaveBeenCalledWith("neuve"));
    expect(client.resumer).toHaveBeenCalledWith("c1", 6, "avant");
  });
});
