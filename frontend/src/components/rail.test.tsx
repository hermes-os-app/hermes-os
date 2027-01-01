import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useCockpitStore } from "@/hooks/use-store";
import { Rail } from "./rail";

const poser = () => {
  const palette = vi.fn();
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><Rail onOpenPalette={palette} /></QueryClientProvider>);
  return palette;
};

describe("barre des lieux", () => {
  beforeEach(() => {
    // jsdom n'offre pas de stockage ici : un tiroir en mémoire suffit.
    const tiroir = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (c: string) => tiroir.get(c) ?? null, setItem: (c: string, v: string) => void tiroir.set(c, v) });
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined)));
    useCockpitStore.setState({ activeView: "dashboard", activeViewParam: null });
  });

  it("la touche affichée devant un lieu est celle qui l'ouvre", () => {
    poser();
    for (const bouton of screen.getByRole("navigation", { name: "Les sept lieux" }).querySelectorAll("button")) {
      fireEvent.keyDown(window, { code: `Digit${bouton.querySelector("u")!.textContent}` });
      expect(bouton.getAttribute("aria-current")).toBe("page");
    }
  });

  it("se replie par b, garde son choix et dit encore les noms entiers au lecteur d'écran", () => {
    poser();
    fireEvent.keyDown(window, { key: "b" });
    expect(document.documentElement.hasAttribute("data-rail-replie")).toBe(true);
    expect(localStorage.getItem("hermes.rail.replie")).toBe("1");
    expect(screen.getByRole("button", { name: "Mémoire" })).toBeTruthy();
  });

  it("la barre oblique ouvre la recherche, sauf dans l'Arsenal qui a la sienne", () => {
    const palette = poser();
    fireEvent.keyDown(window, { key: "/" });
    expect(palette).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(window, { code: "Digit4" });
    fireEvent.keyDown(window, { key: "/" });
    expect(palette).toHaveBeenCalledTimes(1);
  });
});
