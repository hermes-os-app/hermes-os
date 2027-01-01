import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const f = vi.hoisted(() => ({ expliquer: vi.fn() }));
vi.mock("@/services/api/aide", () => ({ aideClient: f }));

import { useCockpitStore } from "@/hooks/use-store";
import { VUES } from "@/components/vues";
import { ExpliqueMoi } from "./explique-moi";
import { aideDe } from "./textes";
import { TEXTE_MAX, blocDe, lireZone } from "./zone";

const clicTuile = vi.fn();
const monter = () => render(
  <QueryClientProvider client={new QueryClient()}>
    <main><section aria-label="Mémoire de la carte"><h2>VRAM</h2><button onClick={clicTuile}>14,2 Gio occupés sur 16</button></section></main>
    <ExpliqueMoi />
  </QueryClientProvider>);

beforeEach(() => { f.expliquer.mockReset().mockResolvedValue({ reponse: "La carte est presque pleine.", modele: "tiel", duree_s: 3 }); clicTuile.mockReset(); act(() => useCockpitStore.setState({ activeView: "models" })); });

describe("Explique-moi", () => {
  it("chaque écran a son aide, tiroirs et nœuds compris", () => {
    for (const vue of Object.keys(VUES)) expect(aideDe(vue).gestes.length, vue).toBeGreaterThan(0);
    expect(aideDe("system").titre).toBe("Garde");
    expect(aideDe("bancs").titre).toBe("Arsenal");
  });

  it("la touche ? ouvre l'aide écrite sans rien demander au modèle, sauf quand on écrit dans un champ", () => {
    monter();
    fireEvent.keyDown(window, { key: "?" });
    expect(screen.getByRole("complementary", { name: "Explique-moi" })).toHaveTextContent("Les modèles installés");
    expect(f.expliquer).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByLabelText("Ta question"), { key: "?" });
    expect(screen.getByRole("complementary", { name: "Explique-moi" })).toBeInTheDocument();
  });

  it("désigner une zone envoie son texte et ne déclenche pas le bouton qu'elle porte", async () => {
    monter();
    fireEvent.click(screen.getByRole("button", { name: /Explique-moi/ }));
    fireEvent.click(screen.getByRole("button", { name: "Montrer une zone" }));
    fireEvent.click(screen.getByText("14,2 Gio occupés sur 16"));
    await waitFor(() => expect(f.expliquer).toHaveBeenCalled());
    expect(f.expliquer.mock.calls[0][0]).toMatchObject({ ecran: "Arsenal", zone: "Mémoire de la carte", question: "" });
    expect(f.expliquer.mock.calls[0][0].texte).toContain("14,2 Gio");
    expect(clicTuile).not.toHaveBeenCalled();
    expect(await screen.findByText("La carte est presque pleine.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("14,2 Gio occupés sur 16"));
    expect(clicTuile).toHaveBeenCalledTimes(1);
  });

  it("une question à la suite garde la zone et la réponse d'avant", async () => {
    monter();
    fireEvent.keyDown(window, { key: "?" });
    fireEvent.click(screen.getByRole("button", { name: "Montrer une zone" }));
    fireEvent.click(screen.getByText("14,2 Gio occupés sur 16"));
    await screen.findByText("La carte est presque pleine.");
    fireEvent.change(screen.getByLabelText("Ta question"), { target: { value: "C'est grave ?" } });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    await waitFor(() => expect(f.expliquer).toHaveBeenCalledTimes(2));
    expect(f.expliquer.mock.calls[1][0]).toMatchObject({ question: "C'est grave ?", precedent: "La carte est presque pleine.", zone: "Mémoire de la carte" });
  });

  it("un refus de la carte se lit tel quel", async () => {
    f.expliquer.mockRejectedValue(new Error("La carte graphique travaille."));
    monter();
    fireEvent.keyDown(window, { key: "?" });
    fireEvent.click(screen.getByRole("button", { name: "Tout l'écran" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("La carte graphique travaille.");
  });

  it("remonte d'un libellé trop court à un bloc qui se suffit, et borne le texte", () => {
    document.body.innerHTML = `<main><section aria-label="Grand"><ul><li id="x">oui</li></ul>${"mot ".repeat(3000)}</section></main>`;
    const b = blocDe(document.getElementById("x"), document.querySelector("main")!)!;
    expect(b.getAttribute("aria-label")).toBe("Grand");
    expect(lireZone(b).texte.length).toBeLessThanOrEqual(TEXTE_MAX);
  });
});
