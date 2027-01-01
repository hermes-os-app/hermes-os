// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const etat = vi.hoisted(() => ({ sante: undefined as unknown, ws: false }));
vi.mock("@/hooks/use-api", () => ({ useCockpitOverview: () => ({}), useLoadedModels: () => ({}), useSystemHealth: () => ({ data: etat.sante }) }));
vi.mock("@/hooks/use-travaux-modeles", () => ({ useTravauxModeles: () => [] }));
vi.mock("@/hooks/use-store", () => ({ useCockpitStore: () => ({ liveEvents: [], wsConnected: etat.ws, setActiveView: () => {} }) }));
import { StatusBar } from "./statusbar";

beforeEach(() => { vi.useFakeTimers(); etat.sante = undefined; etat.ws = false; });
afterEach(() => { cleanup(); vi.useRealTimers(); });

it("à l'ouverture, le serveur démarre : rien n'est perdu avant une minute (Windows neuf, 2027-01-01)", () => {
  render(<StatusBar />);
  expect(screen.getByText("Hermes OS démarre…")).toBeTruthy();
  act(() => { vi.advanceTimersByTime(60_001); });
  expect(screen.getByText("Connexion au serveur perdue")).toBeTruthy();
});

it("un serveur qui avait répondu puis se tait est perdu tout de suite", () => {
  etat.sante = { status: "HEALTHY", subsystems: {} };
  render(<StatusBar />);
  expect(screen.getByText("Connexion au serveur perdue")).toBeTruthy();
});
