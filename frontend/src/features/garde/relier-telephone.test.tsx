import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EtapesDuQr, preparer, RelierTelephone } from "./relier-telephone";

const CODE = { code: "ABCD2345", scopes: ["chat"], expires_at: 0, pair_url: "", remote_url: "", qr_svg: "", liaison_url: "hermes-os://relier?pc=a&code=ABCD2345", liaison_qr_svg: "<svg/>" };

function pc(etats: { active: boolean; etat: string; erreur?: string; relies?: number }[]) {
  const appels: string[] = [];
  let i = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const m = init?.method ?? "GET";
    appels.push(`${m} ${String(url).replace(/^.*\/mobile/, "")}${init?.body ?? ""}`);
    const corps = String(url).endsWith("/pairing") ? CODE : { identifiant: "a", relies: 0, erreur: "", ...etats[Math.min(i++, etats.length - 1)] };
    return new Response(JSON.stringify(corps), { status: 200, headers: { "content-type": "application/json" } });
  }));
  return appels;
}
const vite = async () => {};

afterEach(() => vi.unstubAllGlobals());

describe("Relier mon téléphone", () => {
  it("n'ouvre la liaison qu'au clic, attend qu'elle soit prête, puis demande le code", async () => {
    const appels = pc([{ active: false, etat: "arret" }, { active: true, etat: "demarre" }, { active: true, etat: "pret" }]);
    expect((await preparer(["chat"], vite)).liaison_url).toContain("hermes-os://");
    expect(appels).toEqual(["GET /liaison", 'POST /liaison{"active":true}', "GET /liaison", 'POST /pairing{"scopes":["chat"],"envoyer":true}']);
  });

  it("dit pourquoi elle ne s'ouvre pas, sans demander de code qui ne servirait à rien", async () => {
    const appels = pc([{ active: true, etat: "erreur", erreur: "le composant de liaison n'est pas installé" }]);
    await expect(preparer(["chat"], vite)).rejects.toThrow("le composant de liaison n'est pas installé");
    expect(appels.some((a) => a.includes("pairing"))).toBe(false);
  });

  it("s'affiche coupée sans rien ouvrir, et prévient avant de couper", async () => {
    const appels = pc([{ active: true, etat: "pret", relies: 1 }]);
    vi.stubGlobal("confirm", vi.fn(() => false));
    render(<QueryClientProvider client={new QueryClient()}><RelierTelephone scopes={["chat"]} onCode={() => {}} /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByText(/1 téléphone connecté/)).toBeInTheDocument());
    fireEvent.click(screen.getByText("Couper la liaison"));
    expect(appels.every((a) => a.startsWith("GET"))).toBe(true);
  });

  it("donne la commande du pare-feu tant que le téléphone n'a rien ouvert, puis suit l'envoi", () => {
    const envoi = { disponible: true, ouvert: true, pages: 0, envois: 0, recus: 0, pare_feu: "sudo ufw allow essai" };
    vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
    const montrer = (e: typeof envoi) => render(<QueryClientProvider client={new QueryClient()}><EtapesDuQr envoi={e} /></QueryClientProvider>);
    const { unmount } = montrer(envoi);
    expect(screen.getByText("sudo ufw allow essai")).toBeInTheDocument();
    unmount();
    montrer({ ...envoi, pages: 1, envois: 1 });
    expect(screen.queryByText("sudo ufw allow essai")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("L'application part vers le téléphone…");
  });
});
