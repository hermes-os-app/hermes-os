/** « Ce que Hermes a appris » : une panne de la machine n'offre pas « Corrige ça », et un domaine ne s'allume qu'après l'accord. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Progres } from "./progres";

const api = vi.hoisted(() => ({ lire: vi.fn(), corriger: vi.fn(), ranger: vi.fn(), repondre: vi.fn(), domaine: vi.fn(), annuler: vi.fn(), modifier: vi.fn(), reprendre: vi.fn(), oublier: vi.fn() }));
vi.mock("@/services/api/progres", () => ({ progresClient: api }));
vi.mock("@/features/conversation/carte-amelioration", () => ({ CarteAmelioration: () => <p>carte</p> }));

const echec = { lieux: ["Chat"], fois: 4, derniere: 1798600000, exemple: "message brut", etat: "ouverte" };
const vue = {
  pannes: [{ id: "relecture", titre: "La relecture échoue", detail: "3 fois de suite", depuis: null }],
  echecs: [{ ...echec, id: "a", titre: "Carte pleine", nature: "ressource" }, { ...echec, id: "b", titre: "KeyError", nature: "defaut" }],
  automatisations: [{ id: "p", genre: "routine", titre: "Résume les actualités", consigne: "Résume", heure: "08:10", jours: [], quand: "tous les jours à 08 h 10", fois: 3,
    etat: "proposee", essai: [{ quand: 1798600000, demandee: true }] }],
  autonomie: { domaines: [{ id: "code", nom: "Le code de Hermes OS", actif: false }], pause: false, le: null,
    journal: [{ id: "j", le: 1798600000, domaine: "chat", quoi: "Consigne en double retirée", statut: "pose", detail: "", defaire: {}, annule: false }] },
  consignes: [], correction: null,
};
const ouvrir = () => render(<QueryClientProvider client={new QueryClient()}><Progres /></QueryClientProvider>);

describe("Ce que Hermes a appris", () => {
  beforeEach(() => { Object.values(api).forEach((f) => f.mockReset().mockResolvedValue({})); api.lire.mockResolvedValue(vue); });

  it("ne propose de corriger que ce qui vient du code", async () => {
    ouvrir();
    await screen.findByText("Carte pleine");
    expect(screen.getAllByRole("button", { name: "Corrige ça" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Corrige ça" }));
    await waitFor(() => expect(api.corriger).toHaveBeenCalledWith("b"));
  });

  it("allumer un domaine renvoie à la Garde tant que l'accord manque", async () => {
    api.domaine.mockResolvedValue({ statut: "approbation_requise" });
    ouvrir();
    fireEvent.click(await screen.findByRole("switch", { name: "Le code de Hermes OS" }));
    expect(await screen.findByRole("status")).toHaveTextContent("accord dans la Garde");
    expect(api.domaine).toHaveBeenCalledWith("code", true);
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("une proposition se refuse pour toujours, un changement de nuit s'annule", async () => {
    ouvrir();
    fireEvent.click(await screen.findByRole("button", { name: "Jamais" }));
    await waitFor(() => expect(api.repondre).toHaveBeenCalledWith("p", "jamais"));
    await waitFor(() => expect(screen.getByRole("button", { name: "Annuler" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await waitFor(() => expect(api.annuler).toHaveBeenCalledWith("j"));
  });
});
