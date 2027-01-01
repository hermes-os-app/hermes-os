import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { quotidienClient } from "@/services/api/quotidien";
import { RappelPropose } from "./rappel-propose";

it("ne crée le rappel qu'au clic, et dit où il est", async () => {
  vi.spyOn(quotidienClient, "proposerRappel").mockResolvedValue({ proposition: { texte: "Rendre le dossier", echeance: 9, quand: "jeudi à 9 h" } });
  const rappel = vi.spyOn(quotidienClient, "rappel").mockResolvedValue(undefined as never);
  render(<QueryClientProvider client={new QueryClient()}><RappelPropose message="Je dois rendre le dossier jeudi" /></QueryClientProvider>);
  const bouton = await screen.findByRole("button", { name: "Me le rappeler" });
  expect(rappel).not.toHaveBeenCalled();
  fireEvent.click(bouton);
  await waitFor(() => expect(rappel.mock.calls[0][0]).toEqual({ texte: "Rendre le dossier", echeance: 9 }));
  expect(await screen.findByText(/Il se retrouve dans Quotidien/)).toBeTruthy();
});
