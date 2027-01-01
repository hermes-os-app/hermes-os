import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { confianceClient } from "@/services/api/confiance";
import { ChoixActions } from "./choix-actions";
import { Historique } from "./historique-view";

afterEach(cleanup);
const monter = (ui: React.ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);

it("l'historique annule ce qui peut l'être et dit le reste", async () => {
  const lignes = [{ id: "a", le: 1, quoi: "Créer un travail : Trier", source: "chat" as const, annulable: true, annulee: false, raison: "" },
    { id: "b", le: 1, quoi: "Envoyer un rendu", source: "chat" as const, annulable: false, annulee: false, raison: "cette action ne se défait pas" }];
  vi.spyOn(confianceClient, "historique").mockResolvedValue({ lignes });
  const annuler = vi.spyOn(confianceClient, "annuler").mockResolvedValue({ lignes: [{ ...lignes[0], annulee: true, annulable: false }] });
  monter(<Historique />);
  expect(await screen.findByText("sans retour")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Annuler : Créer un travail/ }));
  await waitFor(() => expect(annuler.mock.calls[0][0]).toBe("a"));
  expect(await screen.findByText("annulé")).toBeTruthy();
});

it("une action grave ne propose pas « Toujours »", async () => {
  const d = { actions: [{ action: "factory.fusionner", nom: "Fusionner", choix: "demander" as const, grave: true }, { action: "factory.pause", nom: "Pause", choix: "toujours" as const, grave: false }], dossiers: [] };
  vi.spyOn(confianceClient, "choix").mockResolvedValue(d);
  const choisir = vi.spyOn(confianceClient, "choisir").mockResolvedValue(d);
  monter(<ChoixActions />);
  const grave = await screen.findByLabelText("Fusionner");
  expect(grave.querySelectorAll("option")).toHaveLength(2);
  fireEvent.change(screen.getByLabelText("Pause"), { target: { value: "jamais" } });
  await waitFor(() => expect(choisir).toHaveBeenCalledWith("factory.pause", "jamais"));
});
