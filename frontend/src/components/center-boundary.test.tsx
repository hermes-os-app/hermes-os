import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { CenterBoundary } from "./center-boundary";

const Tombe = () => { throw new Error("outil absent"); };

beforeEach(() => { vi.spyOn(console, "error").mockImplementation(() => {}); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("un onglet qui tombe laisse les autres marcher", () => {
  // 2026-12-29 : l'étape Finition du Studio emportait tout le film sur un PC sans tous les modèles.
  const { rerender } = render(<CenterBoundary viewKey="finition" onglet><Tombe /></CenterBoundary>);
  expect(screen.getByText(/n'a pas pu s'afficher/)).toBeTruthy();
  expect(screen.getByText("Les autres onglets marchent toujours.")).toBeTruthy();
  rerender(<CenterBoundary viewKey="rushes" onglet><p>Rushes</p></CenterBoundary>);
  expect(screen.getByText("Rushes")).toBeTruthy();
});

it("autour d'un onglet, rien ne s'ajoute à la mise en page", () => {
  const { container } = render(<CenterBoundary viewKey="plans" onglet><p>Plans</p></CenterBoundary>);
  expect(container.innerHTML).toBe("<p>Plans</p>");
});
