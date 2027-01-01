import { readFileSync } from "node:fs";
import { join } from "node:path";
import { useEffect, useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CommandPalette } from "./command-palette";
import { useCockpitStore } from "@/hooks/use-store";
import { conversationClient } from "@/services/client";

/** Le blocage « Ctrl + K » (2026-10-16) : après une sélection, la palette
 *  s'effaçait (opacité 0) sans jamais être démontée. Le calque plein écran
 *  restait, invisible, au-dessus du cockpit : il captait chaque clic et
 *  gardait le focus. Reproduit dans Chromium sur l'interface réelle ; la
 *  cause était l'indicateur `layoutId` dans l'arbre en sortie pendant le
 *  changement de vue. */

/** Comme cockpit-shell : Ctrl+K bascule, la vue active se re-rend. */
function Coque() {
  const [ouvert, setOuvert] = useState(false);
  const vue = useCockpitStore((s) => s.activeView);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOuvert((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div>
      <main data-testid="vue">{vue}</main>
      <CommandPalette open={ouvert} onClose={() => setOuvert(false)} />
    </div>
  );
}

const ctrlK = () => fireEvent.keyDown(window, { key: "k", ctrlKey: true });
const touche = (key: string) => fireEvent.keyDown(window, { key });
const palette = () => screen.queryByRole("dialog", { name: "Palette de commandes" });
const champ = () => screen.getByRole("textbox", { name: "Rechercher partout" });
const taper = (texte: string) => fireEvent.change(champ(), { target: { value: texte } });

beforeEach(() => {
  act(() => useCockpitStore.getState().setActiveView("dashboard"));
});
afterEach(cleanup);

describe("palette Ctrl+K", () => {
  it("une sélection au clavier navigue puis démonte la palette", async () => {
    render(<Coque />);
    act(ctrlK);
    expect(palette()).not.toBeNull();
    // « missions » n'est plus un écran (la Factory prend les petites comme les
    // longues) : on cherche le Chantier par son nom.
    taper("chantier");
    act(() => touche("Enter"));
    expect(screen.getByTestId("vue").textContent).toBe("factory");
    await waitFor(() => expect(palette()).toBeNull());
  });

  it("dix recherches successives : chacune s'ouvre, navigue et se ferme", async () => {
    render(<Coque />);
    const visitees: string[] = [];
    for (const requete of ["missions", "vram", "factory", "aegis", "chat", "missions", "factory",
      "vram", "aegis", "chat"]) {
      act(ctrlK);
      await waitFor(() => expect(palette()).not.toBeNull());
      taper(requete);
      act(() => touche("Enter"));
      visitees.push(useCockpitStore.getState().activeView);
      expect(screen.getByTestId("vue").textContent).toBe(visitees.at(-1));
      await waitFor(() => expect(palette()).toBeNull());
    }
    expect(new Set(visitees).size).toBeGreaterThanOrEqual(4);
  }, 20_000);

  it("un clic sur un résultat navigue et ferme", async () => {
    render(<Coque />);
    act(ctrlK);
    taper("factory");
    fireEvent.click(screen.getAllByRole("button").find((b) => b.textContent?.includes("Atelier"))!);
    expect(useCockpitStore.getState().activeView).toBe("factory");
    await waitFor(() => expect(palette()).toBeNull());
  });

  it("Entrée ouvre ce que la frappe a trouvé, pas la liste d'avant la frappe", async () => {
    // 2026-12-24 : l'écouteur gardait la liste de l'ouverture, vide. « Demander à Hermes » menait à un écran inexistant ;
    // seul le clic marchait, et c'est le clic que l'essai employait.
    const demarrer = vi.spyOn(conversationClient, "start").mockResolvedValue({ session_id: "conv_1" } as never);
    render(<Coque />);
    act(ctrlK);
    taper("range mes notes de lecture");
    act(() => touche("Enter"));
    await waitFor(() => expect(demarrer).toHaveBeenCalledOnce());
    await waitFor(() => expect(useCockpitStore.getState().activeView).toBe("conversation"));
    demarrer.mockRestore();
  });

  it("une requête sans résultat l'annonce, Entrée ne fait rien, Échap ferme", async () => {
    render(<Coque />);
    act(ctrlK);
    taper("zzzz-introuvable");
    expect(screen.getByText("Rien ne correspond")).toBeTruthy();
    act(() => touche("Enter"));
    expect(useCockpitStore.getState().activeView).toBe("dashboard");
    expect(palette()).not.toBeNull();
    act(() => touche("Escape"));
    await waitFor(() => expect(palette()).toBeNull());
  });

  it("des changements rapides de requête suivent la dernière saisie", () => {
    render(<Coque />);
    act(ctrlK);
    for (const q of ["v", "vr", "vra", "vram", "", "zz", "mi"]) taper(q);
    expect(champ()).toHaveProperty("value", "mi");
    expect(screen.queryByText("Rien ne correspond")).toBeNull();
  });

  it("la réouverture repart d'une requête vide", async () => {
    render(<Coque />);
    act(ctrlK);
    taper("zzzz");
    act(() => touche("Escape"));
    await waitFor(() => expect(palette()).toBeNull());
    act(ctrlK);
    await waitFor(() => expect(champ()).toHaveProperty("value", ""));
  });

  it("aucun layoutId ni calque qui retient les clics en sortie", () => {
    // Garde de source : c'est l'indicateur partagé qui bloquait la sortie, et
    // jsdom n'exécute pas la projection de layout qui le déclenchait.
    const source = readFileSync(join(__dirname, "command-palette.tsx"), "utf8");
    expect(source).not.toMatch(/layoutId=/);
    expect(source).toMatch(/exit=\{\{ opacity: 0, pointerEvents: "none" \}\}/);
  });
});
