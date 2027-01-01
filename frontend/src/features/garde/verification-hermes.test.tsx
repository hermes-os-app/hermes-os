import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useVerificationHermes, VerificationHermes } from "./verification-hermes";

afterEach(() => vi.unstubAllGlobals());

const vue = (statut: "echec" | "ok") => ({ dernier: {
  verifie_a: 1, duree_s: 1, bilan: { echec: statut === "echec" ? 2 : 1, alerte: 0, ok: 0 }, constats: [
    { domaine: "service", sujet: "hermes-os-embedding.socket", titre: "Service : recherche", statut, raison: "", action: "systemctl …", reparable: statut === "echec" },
    { domaine: "modèle", sujet: "x", titre: "Fichier", statut: "echec", raison: "", action: "python -m installer", reparable: false },
  ] } });

function Page() { return <VerificationHermes {...useVerificationHermes()} />; }

it("propose « Réparer » sur un service arrêté seulement, et montre le nouveau contrôle", async () => {
  const appels = vi.fn(async (url: string, init?: RequestInit) => ({ ok: true, status: 200, json: async () => vue(init?.method === "POST" && url.endsWith("/reparer") ? "ok" : "echec") }));
  vi.stubGlobal("fetch", appels);
  render(<QueryClientProvider client={new QueryClient()}><Page /></QueryClientProvider>);
  const bouton = await screen.findByRole("button", { name: "Réparer" });
  expect(screen.getByText("python -m installer")).toBeTruthy();
  fireEvent.click(bouton);
  await waitFor(() => expect(screen.queryByRole("button", { name: "Réparer" })).toBeNull());
  expect(appels.mock.calls.at(-1)?.[1]?.body).toBe(JSON.stringify({ sujet: "hermes-os-embedding.socket" }));
});
