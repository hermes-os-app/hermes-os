import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { LeconsDeLaNuit } from "./propositions-correction";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("une consigne relevée la nuit montre ses mots à lui, et n'est retenue que sur son geste", async () => {
  const envois: { url: string; corps: unknown }[] = [];
  const d = { corrections: [], propositions: [{ id: "p1", texte: "Réponds toujours en français.", citation: "ne me réponds pas en anglais", session_id: "s", titre: "Essai", cree: 1 }] };
  vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL, i?: RequestInit) => {
    if (i?.method === "POST") envois.push({ url: String(u), corps: JSON.parse(String(i.body)) });
    return { ok: true, status: 200, json: async () => d, text: async () => JSON.stringify(d) };
  }));
  render(<QueryClientProvider client={new QueryClient()}><LeconsDeLaNuit /></QueryClientProvider>);
  expect(await screen.findByText(/ne me réponds pas en anglais/)).toBeTruthy();
  expect(envois).toEqual([]);
  fireEvent.click(screen.getByRole("button", { name: /^Retenir : / }));
  await waitFor(() => expect(envois[0]).toMatchObject({ corps: { accepter: true } }));
  expect(envois[0].url).toMatch(/\/assistant\/corrections\/propositions\/p1$/);
});
