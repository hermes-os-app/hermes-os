/** La palette ne savait qu'ouvrir un écran : « promethee » et « démarrer comfyui » ne donnaient rien (audit du 2026-12-23). */
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { conversationClient, projectsClient } from "@/services/client";
import { rechercheClient } from "@/services/api/recherche";
import { studioClient } from "@/services/api/studio";
import { runtimeServicesClient } from "@/services/runtime-services-client";
import { useCockpitStore } from "@/hooks/use-store";
import { useBrouillons } from "@/features/conversation/brouillons";
import { CommandPalette } from "./command-palette";
import { correspond } from "./palette-elements";

const service = (id: string, label: string, active: boolean) => ({ id, label, active, controllable: true });
beforeEach(() => {
  act(() => useCockpitStore.getState().setActiveView("dashboard"));
  vi.spyOn(conversationClient, "sessions").mockResolvedValue({ sessions: [{ session_id: "conv_1", title: "Site de Prométhée" }] } as never);
  vi.spyOn(studioClient, "projets").mockResolvedValue({ projets: [{ nom: "Prométhée" }], types: [] } as never);
  vi.spyOn(projectsClient, "list").mockRejectedValue(new Error("éteint"));
  vi.spyOn(runtimeServicesClient, "list").mockResolvedValue({ services: [service("comfyui", "ComfyUI", false), service("frontend", "Interface", true)] } as never);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const taper = (t: string) => fireEvent.change(screen.getByRole("textbox", { name: "Rechercher partout" }), { target: { value: t } });

it("cherche tous les mots, sans accent ni ordre", () => {
  expect(correspond("Site de Prométhée", "promethee site")).toBe(true);
  expect(correspond("Site de Prométhée", "promethee bleach")).toBe(false);
});

it("trouve un film et une conversation, même quand une source est éteinte", async () => {
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("promethee");
  expect(await screen.findByText("Site de Prométhée")).toBeTruthy();
  fireEvent.click(screen.getByText("Prométhée"));
  expect(useCockpitStore.getState().activeView).toBe("studio");
});

it("démarre un service arrêté, et ne propose jamais d'en arrêter un", async () => {
  const action = vi.spyOn(runtimeServicesClient, "action").mockResolvedValue({} as never);
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("comfyui");
  fireEvent.click(await screen.findByText("Démarrer ComfyUI"));
  expect(action).toHaveBeenCalledWith("comfyui", "start");
  taper("interface");
  expect(screen.queryByText(/Arrêter|Démarrer Interface/)).toBeNull();
});

it("une phrase devient une demande écrite dans une conversation neuve, sans partir seule", async () => {
  vi.spyOn(conversationClient, "start").mockResolvedValue({ session_id: "conv_neuve" } as never);
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("prépare le menu de la semaine");
  fireEvent.click(screen.getByText(/Demander à Hermes/));
  await waitFor(() => expect(useCockpitStore.getState().activeViewParam).toBe("conv_neuve"));
  expect(useBrouillons.getState().brouillons.conv_neuve.texte).toBe("prépare le menu de la semaine");
});

const trouve = (id: string, famille: string, plus: object = {}) =>
  ({ id, famille, titre: `Titre ${id}`, extrait: `extrait de ${id}`, vue: "neural", param: "savoir", lien: null, ...plus });

it("trouve un mot écrit dans un message ou une note, et y mène", async () => {
  vi.spyOn(rechercheClient, "chercher").mockResolvedValue({ illisibles: [], resultats: [
    trouve("message:c9", "message", { vue: "conversation", param: "c9" }), trouve("message:conv_1", "message"), trouve("note:x", "note"),
  ] } as never);
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("promethee");
  fireEvent.click(await screen.findByText("Titre message:c9"));
  expect(screen.getByText("extrait de note:x")).toBeTruthy();
  // La conversation déjà trouvée par son titre n'est pas rendue une seconde fois.
  expect(screen.queryByText("Titre message:conv_1")).toBeNull();
  expect(useCockpitStore.getState().activeViewParam).toBe("c9");
});

it("les passages arrivent sous la demande : rien ne bouge sous le curseur", async () => {
  vi.spyOn(rechercheClient, "chercher").mockResolvedValue({ illisibles: [], resultats: [trouve("note:x", "note")] } as never);
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("range mes lectures");
  await screen.findByText("extrait de note:x");
  const lignes = screen.getAllByRole("button").map((b) => b.textContent ?? "");
  expect(lignes.findIndex((t) => t.includes("Demander à Hermes"))).toBeLessThan(lignes.findIndex((t) => t.includes("Titre note:x")));
});

it("une recherche en panne laisse la palette utilisable", async () => {
  vi.spyOn(rechercheClient, "chercher").mockRejectedValue(new Error("éteint"));
  render(<CommandPalette open onClose={vi.fn()} />);
  taper("promethee");
  expect(await screen.findByText("Site de Prométhée")).toBeTruthy();
});
