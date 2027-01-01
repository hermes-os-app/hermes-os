import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { Aparte } from "./aparte";
import { assistantClient } from "@/services/api/assistant";

const rendre = (sessionId: string, question = "", rappels = {}) => {
  const r = { onFermer: vi.fn(), onCiter: vi.fn(), onAuGrand: vi.fn(), ...rappels };
  return { ...r, ...render(<Aparte sessionId={sessionId} demande={{ question, n: 1 }} {...r} />) };
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Le chat parallèle", () => {
  it("pose la question du départ, garde le fil et le retrouve après fermeture", async () => {
    const appel = vi.spyOn(assistantClient, "aparte").mockImplementation(async (_s, q, _e, dire) => { dire(`Réponse à ${q}`); });
    const v = rendre("s1", "un zip ?");
    await screen.findByText("Réponse à un zip ?");
    fireEvent.change(screen.getByLabelText("Ta question au petit modèle"), { target: { value: "et un tar ?" } });
    fireEvent.keyDown(screen.getByLabelText("Ta question au petit modèle"), { key: "Enter" });
    await screen.findByText("Réponse à et un tar ?");
    expect(appel.mock.calls[1][2]).toEqual([{ role: "user", content: "un zip ?" }, { role: "assistant", content: "Réponse à un zip ?" }]);
    v.unmount();
    rendre("s1");
    expect(screen.getByText("Réponse à et un tar ?")).toBeTruthy();
    cleanup();
    rendre("s2");
    expect(screen.queryByText("Réponse à et un tar ?")).toBeNull();
  });

  it("ne met rien dans la conversation sans un clic", async () => {
    vi.spyOn(assistantClient, "aparte").mockImplementation(async (_s, _q, _e, dire) => { dire("Canberra."); });
    const v = rendre("s3", "capitale ?");
    await screen.findByText("Canberra.");
    expect(v.onCiter).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByText("Ajouter à la conversation"));
    expect(v.onCiter).toHaveBeenCalledWith("Canberra.");
    fireEvent.click(screen.getByText("Demander au grand modèle"));
    expect(v.onAuGrand).toHaveBeenCalledWith("capitale ?");
  });

  it("dit la panne et laisse reposer la question", async () => {
    vi.spyOn(assistantClient, "aparte").mockRejectedValue(new Error("le petit modèle ne répond pas (ConnectError)"));
    rendre("s4", "là ?");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("ne répond pas"));
    expect(screen.getByText("Demander au grand modèle")).toBeTruthy();
  });
});
