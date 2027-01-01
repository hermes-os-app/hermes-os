import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { studioClient } from "@/services/api/studio";
import { cadrePose, PoserMannequin } from "./pose";

afterEach(() => vi.restoreAllMocks());

describe("poser un mannequin depuis le Studio", () => {
  it("le cadre suit le format du plan, grand côté à 1024", () => {
    expect(cadrePose(1536, 2720)).toEqual({ largeur: 576, hauteur: 1024 });
    expect(cadrePose(2720, 1536)).toEqual({ largeur: 1024, hauteur: 576 });
    expect(cadrePose(NaN, NaN)).toEqual({ largeur: 1024, hauteur: 1024 });
  });

  it("dépose l'image du mannequin et la rend au réglage ; un autre cadre ne peut pas la remplacer", async () => {
    const choisir = vi.fn();
    const envoi = vi.spyOn(studioClient, "upload").mockResolvedValue({ success: true, nom: "pose_1.png" });
    vi.stubGlobal("fetch", vi.fn(async () => ({ blob: async () => new Blob(["x"], { type: "image/png" }) })));
    render(<PoserMannequin libelle="Image de pose" largeur={1536} hauteur={2720} onChoisir={choisir} />);
    fireEvent.click(screen.getByRole("button", { name: "Poser un mannequin : Image de pose" }));
    const cadre = screen.getByTitle("Pose Studio") as HTMLIFrameElement;
    const recu = (source: unknown, data: object) => window.dispatchEvent(new MessageEvent("message", {
      origin: window.location.origin, source: source as Window, data: { source: "pose-studio", ...data } }));
    recu(window, { type: "image", image: "data:image/png;base64,AA" });
    expect(envoi).not.toHaveBeenCalled();
    recu(cadre.contentWindow, { type: "pret" });
    await waitFor(() => expect((screen.getByRole("button", { name: "Utiliser cette pose" }) as HTMLButtonElement).disabled).toBe(false));
    recu(cadre.contentWindow, { type: "image", image: "data:image/png;base64,AA" });
    await waitFor(() => expect(choisir).toHaveBeenCalledWith("pose_1.png"));
    expect(screen.queryByRole("dialog")).toBeNull();
    vi.unstubAllGlobals();
  });
});
