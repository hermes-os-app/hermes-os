import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { installationClient, type VueInstallation } from "@/services/client";
import { PropositionModeles } from "./proposition-modeles";

const element = (id: string, nom: string, octets: number, condition = "") => ({ id, nom, octets, condition, sert_a: "essayer", groupe: "modele", etat: "absent",
  detail: "", licence: "MIT", lien: "", memoire: "", page: null, installable: true, essayable: true, retirable: false });
const vue = { elements: [element("a", "Modèle A", 2e9), element("b", "Modèle B", 3e9), element("c", "Modèle C", 9e9)],
  proposition: { pays: "FR", pays_devine: true, usage: "personnel", libre: 1e11, lignes: [
    { id: "a", verdict: "conseille", raison: "il tient sur ce PC" }, { id: "b", verdict: "possible", raison: "si tu en as l'usage" },
    { id: "c", verdict: "ecarte", raison: "sa licence exclut ton pays" }] } } as unknown as VueInstallation;

it("coche le conseil, laisse le reste au choix et dit pourquoi un modèle manque", async () => {
  const installer = vi.spyOn(installationClient, "installer").mockResolvedValue(vue);
  const client = vi.spyOn(installationClient, "client").mockResolvedValue(vue);
  render(<QueryClientProvider client={new QueryClient()}><PropositionModeles v={vue} /></QueryClientProvider>);
  expect(screen.getByText(/Modèle C : sa licence exclut ton pays/)).toBeTruthy();
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
  fireEvent.click(screen.getByRole("checkbox", { name: /Modèle B/ }));
  fireEvent.click(screen.getByRole("button", { name: /Installer la sélection \(5 Go\)/ }));
  await waitFor(() => expect(installer).toHaveBeenCalledWith(["a", "b"]));
  fireEvent.change(screen.getByLabelText("Pays"), { target: { value: "CH" } });
  await waitFor(() => expect(client).toHaveBeenCalledWith("CH", "personnel"));
});

it("un modèle que la licence interdit dans ce pays s'installe, après l'avertissement seulement", async () => {
  const installer = vi.spyOn(installationClient, "installer").mockClear().mockResolvedValue(vue);
  const h3 = { ...vue, elements: [element("h3", "Studio (vidéo)", 85e9, "Interdit ici sans accord écrit. Sous ma responsabilité.")],
    proposition: { ...vue.proposition, lignes: [{ id: "h3", verdict: "a_confirmer", raison: "sa licence exclut ton pays" }] } } as unknown as VueInstallation;
  render(<QueryClientProvider client={new QueryClient()}><PropositionModeles v={h3} /></QueryClientProvider>);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "J'ai compris, installer" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Lire l'avertissement/ }));
  expect(screen.getByText(/Interdit ici sans accord écrit/)).toBeTruthy();
  expect(installer).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "J'ai compris, installer" }));
  await waitFor(() => expect(installer).toHaveBeenCalledWith(["h3"], ["h3"]));
});

it("ce qui est déjà installé n'est pas rangé parmi les « non proposés »", () => {
  // 2026-12-31 : le Studio marchait sur une carte AMD, et la liste le disait réservé à NVIDIA.
  const pose = { ...vue, elements: [{ ...element("s", "Studio (images)", 25e9), etat: "pret" }],
    proposition: { ...vue.proposition, lignes: [{ id: "s", verdict: "ecarte", raison: "il demande une carte graphique NVIDIA RTX ou AMD Radeon" }] } } as unknown as VueInstallation;
  render(<QueryClientProvider client={new QueryClient()}><PropositionModeles v={pose} /></QueryClientProvider>);
  expect(screen.queryByText(/NVIDIA/)).toBeNull();
});

it("un modèle installé dont l'essai attend ne se propose plus à l'installation", () => {
  // Windows neuf, 2027-01-01 : Whisper était sur le disque, son essai attendait la voix, et la liste proposait encore ses 0,5 Go.
  const attente = { ...vue, elements: [{ ...element("a", "Modèle A", 2e9), etat: "attente", present: true }, { ...element("b", "Modèle B", 3e9), etat: "attente", present: false }] } as unknown as VueInstallation;
  render(<QueryClientProvider client={new QueryClient()}><PropositionModeles v={attente} /></QueryClientProvider>);
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect(screen.getByRole("checkbox", { name: /Modèle B/ })).toBeTruthy();
});
