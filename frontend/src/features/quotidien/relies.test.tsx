import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

const f = vi.hoisted(() => Object.fromEntries(["agendas", "relierAgenda", "relireAgendas", "delierAgenda", "papiers", "deposerPapier", "corrigerPapier",
  "rappelerPapier", "retirerPapier", "maison", "relierMaison", "delierMaison", "agirMaison", "courriels", "relierCourriels", "delierCourriels",
  "ouvrirCourriel", "brouillonCourriel", "deposerReponse", "retirer"].map((k) => [k, vi.fn()])) as Record<string, ReturnType<typeof vi.fn>>);
vi.mock("@/services/client", () => ({ quotidienClient: { ...f, fichierPapier: (id: string) => `/f/${id}` } }));
import { Agendas, Courriel, Maison, Papiers } from "./relies";

const monter = (ui: React.ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>);
beforeEach(() => Object.values(f).forEach((m) => m.mockReset().mockResolvedValue({})));
afterEach(cleanup);

test("un agenda refusé garde ce qui a été saisi et dit pourquoi", async () => {
  f.agendas.mockResolvedValue({ agendas: [] });
  f.relierAgenda.mockRejectedValue(new Error("cette adresse ne mène pas à un agenda"));
  monter(<Agendas />);
  fireEvent.change(await screen.findByLabelText("Nom"), { target: { value: "Famille" } });
  fireEvent.change(screen.getByLabelText("Adresse"), { target: { value: "https://x.test/a.ics" } });
  fireEvent.click(screen.getByRole("button", { name: "Relier cet agenda" }));
  expect((await screen.findByRole("alert")).textContent).toContain("ne mène pas à un agenda");
  expect((screen.getByLabelText("Nom") as HTMLInputElement).value).toBe("Famille");
  expect(f.relierAgenda).toHaveBeenCalledWith(expect.objectContaining({ genre: "ics", ecrire: false }));
});

test("un montant mal lu se corrige sur place, et un papier ne se supprime pas sans confirmation", async () => {
  f.papiers.mockResolvedValue({ papiers: [{ id: "p1", nom: "Garage", montant: 90, echeance: "2099-01-15", regle: false, rappel: "", erreur: "", origine: "", le: 1 }] });
  monter(<Papiers />);
  const montant = await screen.findByLabelText("Montant de Garage");
  fireEvent.change(montant, { target: { value: "95.5" } });
  fireEvent.blur(montant);
  await waitFor(() => expect(f.corrigerPapier).toHaveBeenCalledWith("p1", { montant: 95.5 }));
  vi.spyOn(window, "confirm").mockReturnValue(false);
  fireEvent.click(screen.getByRole("button", { name: "Supprimer Garage" }));
  expect(f.retirerPapier).not.toHaveBeenCalled();
});

test("chaque appareil porte ses gestes, un capteur n'en a pas", async () => {
  const a = { domaine: "light", genre: "", etat: "off", valeur: 0, mesure: null, unite: "", gestes: ["allumer", "eteindre", "regler"] };
  f.maison.mockResolvedValue({ reliee: true, erreur: "", appareils: [{ ...a, id: "light.salon", nom: "Salon" },
    { ...a, id: "sensor.t", nom: "Grenier", domaine: "sensor", etat: "12", unite: "°C", valeur: null, gestes: [] }] });
  monter(<Maison />);
  fireEvent.click(await screen.findByRole("button", { name: "Allumer Salon" }));
  await waitFor(() => expect(f.agirMaison).toHaveBeenCalledWith("light.salon", "allumer"));
  expect(screen.queryByRole("button", { name: /Grenier/ })).toBeNull();
});

test("une réponse se relit, puis va dans les brouillons : l'écran ne propose jamais de l'envoyer", async () => {
  const jeter = vi.fn();
  f.ouvrirCourriel.mockResolvedValue({ corps: "Peux-tu me répondre ?" });
  f.brouillonCourriel.mockResolvedValue({ a: "ana@x.test", objet: "Re: Devis", texte: "Bonjour Ana" });
  f.deposerReponse.mockResolvedValue({ a: "ana@x.test", objet: "Re: Devis", texte: "Bonjour Ana, oui." });
  monter(<ul><Courriel ranger={jeter} m={{ id: "7", de: "Ana", adresse: "ana@x.test", objet: "Devis", le: 1, lu: false, classe: "repondre", extrait: "Peux-tu…" }} /></ul>);
  fireEvent.click(await screen.findByRole("button", { name: /Devis/ }));
  await screen.findByText("Peux-tu me répondre ?");
  fireEvent.click(screen.getByRole("button", { name: "Préparer une réponse" }));
  const champ = (await screen.findByLabelText("Brouillon de réponse")) as HTMLTextAreaElement;
  expect(champ.value).toBe("Bonjour Ana");
  fireEvent.change(champ, { target: { value: "Bonjour Ana, oui." } });
  fireEvent.click(screen.getByRole("button", { name: "Mettre dans mes brouillons" }));
  await waitFor(() => expect(f.deposerReponse).toHaveBeenCalledWith("7", "Bonjour Ana, oui."));
  expect(await screen.findByRole("button", { name: "Dans tes brouillons" })).toBeDisabled();
  expect(screen.queryByRole("button", { name: /Envoyer/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Mettre à la corbeille" }));
  expect(jeter).toHaveBeenCalledWith("7", "jeter");
});
