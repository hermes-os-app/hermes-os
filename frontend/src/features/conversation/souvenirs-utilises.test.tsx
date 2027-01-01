import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const etat = vi.hoisted(() => vi.fn());
vi.mock("@/services/client", () => ({ memoryClient: { etat } }));
import { SouvenirsUtilises } from "./souvenirs-utilises";

it("montre le souvenir servi et l'écarte dans son projet, puis le remet", async () => {
  etat.mockResolvedValue({});
  render(<SouvenirsUtilises souvenirs={[{ id: "m1", texte: "Le port est 3000", projet: "p1" }]} />);
  fireEvent.click(screen.getByRole("button", { name: /1 souvenir utilisé/ }));
  fireEvent.click(screen.getByRole("button", { name: "Ne plus s'en servir" }));
  await waitFor(() => expect(etat).toHaveBeenLastCalledWith("m1", "obsolete", "p1"));
  fireEvent.click(await screen.findByRole("button", { name: "Remettre" }));
  await waitFor(() => expect(etat).toHaveBeenLastCalledWith("m1", "actif", "p1"));
});

it("dit quand l'écart n'a pas été enregistré", async () => {
  etat.mockRejectedValueOnce(new Error("non"));
  render(<SouvenirsUtilises souvenirs={[{ id: "m1", texte: "x" }]} />);
  fireEvent.click(screen.getByRole("button", { name: /souvenir utilisé/ }));
  fireEvent.click(screen.getByRole("button", { name: "Ne plus s'en servir" }));
  expect(await screen.findByRole("alert")).toBeTruthy();
});
