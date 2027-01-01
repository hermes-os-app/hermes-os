import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, describe, expect, it } from "vitest";
import type { WorkflowDTO } from "@/services/api/studio";
import { Etabli } from "./etabli";
import { ETAPES } from "./film-logique";
import { OUTILS, suivreLeCatalogue } from "./tableau";

const NOMS = [...new Set(OUTILS.map((o) => o.workflow))];
const catalogue = (absents: string[] = []) => Object.fromEntries(NOMS.filter((n) => !absents.includes(n)).map((n) => [n, { pret: true, parametres: {}, tailles: [] }])) as unknown as Record<string, WorkflowDTO>;
const rien = () => {};

afterEach(() => { cleanup(); suivreLeCatalogue(catalogue()); });

const plan = { id: "p1", nom: "Un plan", numero: 1 };
const etabli = (etape: string) => {
  const props = { p: { plan, etapes: {} }, dernier: true, etape, tableau: { plans: [plan], blocs: [], bibliotheque: [] }, workflows: {}, etats: {}, pris: [], gardes: [], projet: "essai",
    comfy: { arrete: false, enCours: false, demarrer: rien }, etatDuBloc: () => ({ etat: "vide" }), onEtape: rien, onBloc: rien, changer: rien, setGardes: rien, onAjouterPlans: rien, onAjouter: rien, onDemander: rien,
    onMontage: rien, onBruitages: rien, onPersonnages: rien, onRushes: rien, onRaccord: rien } as unknown as ComponentProps<typeof Etabli>;
  render(<QueryClientProvider client={new QueryClient()}><Etabli {...props} /></QueryClientProvider>);
};

it("« Finition » s'ouvre sur un PC qui ne sait pas corriger les visages", () => {
  // Carte de 8 Go, 2026-12-29 : l'outil absent faisait tomber tout l'écran du Studio.
  suivreLeCatalogue(catalogue(["h3_visages"]));
  etabli("finition");
  expect(screen.getByRole("button", { name: /Agrandir/ })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /visages/i })).toBeNull();
});

// La même panne attendait derrière chaque outil : tous manquent ici tour à tour, à chaque étape d'un plan.
describe.each(NOMS)("sans l'outil %s", (absent) => {
  it.each(ETAPES.map((e) => e.id))("l'étape « %s » s'ouvre", (id) => {
    suivreLeCatalogue(catalogue([absent]));
    etabli(id);
    expect(screen.getByRole("tablist", { name: "Étapes du plan" })).toBeTruthy();
  });
});
