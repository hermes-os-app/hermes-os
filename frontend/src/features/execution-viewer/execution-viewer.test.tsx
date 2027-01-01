import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { ProjectionExecution, TacheExecution } from "@/types/execution";

const client = vi.hoisted(() => ({
  get: vi.fn(),
  journal: vi.fn(),
  decider: vi.fn(),
  action: vi.fn(),
}));
const flux = vi.hoisted(() => ({ open: vi.fn(() => () => {}) }));

vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  executionsClient: client,
  runtimeClient: { resources: () => Promise.reject(new Error("hors test")) },
}));
vi.mock("@/lib/events", () => ({ openEventStream: flux.open }));

import { ExecutionViewer } from "./execution-viewer";
import { ModeleTache } from "./taches";

const tache = (o: Partial<TacheExecution>): TacheExecution => ({
  id: "t1", titre: "Écrire le module", description: "", statut: "pending", depend_de: [], vague: 0,
  recommande: "", modele_servi: "", modele_demande: "", runtime_servi: "", duree_ms: 0, tentatives: 0,
  outils_appeles: 0, modifications: 0, resultat: "", erreurs: [], routage: null, run: null,
  competences: [], type: "", ...o,
});

const projection = (o: Partial<ProjectionExecution>): ProjectionExecution => ({
  id: "m1", mode: "mission", mission_id: "m1", goal_id: "", titre: "Mission test", demande: "faire",
  interpretation: null, statut: "", phase: "en_cours", vivant: true, raison: "", cree_le: null,
  demarre_le: null, fini_le: null, projet: null,
  plan: { taches: [tache({})], vagues: [["t1"]], decomposition: "", generique: false, tentatives_mission: 0 },
  progression: { total: 1, terminees: 0, echouees: 0, en_cours: 1, en_attente: 0, bloquees: 0, pct: 0 },
  tache_courante: "t1", runs: [], approbations: [], approbation_en_attente: null, porte_previsionnelle: null,
  verification: null, qualite: "non_mesuree", fichiers: null, checkpoint: null, budget: null,
  recuperation: [], resultat: null, journal: { dernier_seq: 0, entrees: 0 },
  actions: { demarrer: false, pause: true, reprendre: false, annuler: true }, ...o,
});

function rendre(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  client.journal.mockResolvedValue({ execution: "m1", entrees: [], dernier_seq: 0 });
});

describe("ExecutionViewer", () => {
  /** Une exécution finie s'affichait « En direct » tant que la socket du
   *  Cockpit était ouverte : rien ne la faisait plus avancer, et l'écran
   *  laissait attendre une suite qui ne viendrait pas. */
  it("une exécution terminée est en relecture, jamais en direct, et n'ouvre pas de flux", async () => {
    client.get.mockResolvedValue(projection({ phase: "terminee", vivant: false }));
    rendre(<ExecutionViewer id="m1" />);
    const etat = await screen.findByTestId("etat-reseau");
    expect(etat.dataset.etat).toBe("relecture");
    expect(flux.open).not.toHaveBeenCalled();
  });

  it("une exécution interrompue par un redémarrage n'est pas non plus « en direct »", async () => {
    client.get.mockResolvedValue(projection({ phase: "interrompue", vivant: false }));
    rendre(<ExecutionViewer id="m1" />);
    expect((await screen.findByTestId("etat-reseau")).dataset.etat).toBe("relecture");
  });

  /** L'accord se donnait sur la page Sécurité, loin de l'exécution qu'il
   *  bloquait ; la décision doit partir du fil, par la même porte. */
  it("la carte Aegis du fil approuve par /approbations et affiche la suite", async () => {
    const attente = {
      id: "a1", action_type: "file_write", description: "écrire", target_path: "/p/x.py",
      requesting_agent: "hermes", reason: "écriture hors zone", status: "pending" as const, task_id: "t1",
      created_at: "", decided_at: null, expires_at: null, expired: false, portee: "usage unique",
    };
    client.get.mockResolvedValue(projection({ phase: "attente_approbation", approbation_en_attente: attente, approbations: [attente] }));
    client.decider.mockResolvedValue({
      ...projection({ approbation_en_attente: { ...attente, status: "approved" } }),
      suite: { reprise: "relancée" },
    });
    rendre(<ExecutionViewer id="m1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Approuver" }));
    await waitFor(() => expect(client.decider).toHaveBeenCalledWith("m1", "a1", true));
    expect(await screen.findByTestId("suite-accord")).toHaveTextContent("relancée");
  });
});

describe("useFluxExecution, en direct", () => {
  /** Une coupure de socket laissait un fil « en direct » auquel il manquait
   *  des entrées. Un trou de seq doit se voir et se combler par apres=. */
  it("dédoublonne le direct et relit le journal à partir du dernier seq sûr sur un trou", async () => {
    type Gestionnaires = { onEvent: (ev: { type: string; payload: unknown }) => void; onState: (s: string) => void };
    let g: Gestionnaires | undefined;
    flux.open.mockImplementation(((_t: string[], h: Gestionnaires) => { g = h; return () => {}; }) as never);
    const ent = (seq: number) => ({
      execution: "m1", seq, horodatage: "2026-10-07T10:00:00Z", genre: "outil", niveau: "info", type: "x",
      titre: `entrée ${seq}`, attribution: "preuve", donnees: {}, mission_id: "m1", goal_id: "", run_id: "",
      task_id: "", node_id: "", attempt: 1,
    });
    client.get.mockResolvedValue(projection({ journal: { dernier_seq: 1, entrees: 1 } }));
    client.journal.mockImplementation(async (_id: string, apres: number) =>
      apres === 0 ? { execution: "m1", entrees: [ent(1)], dernier_seq: 1 } : { execution: "m1", entrees: [ent(2)], dernier_seq: 3 });
    rendre(<ExecutionViewer id="m1" />);
    await screen.findByText("entrée 1");
    await waitFor(() => expect(g).toBeDefined());
    act(() => {
      g!.onState("open");
      g!.onEvent({ type: "execution.journal", payload: ent(1) });
      g!.onEvent({ type: "execution.journal", payload: { ...ent(9), execution: "autre" } });
      g!.onEvent({ type: "execution.journal", payload: ent(3) });
    });
    await waitFor(() => expect(client.journal).toHaveBeenCalledWith("m1", 1));
    await screen.findByText("entrée 2");
    expect(screen.getAllByTestId("entree-journal").map((e) => e.dataset.seq)).toEqual(["1", "2", "3"]);
    expect(screen.getByTestId("etat-reseau").dataset.etat).toBe("live");
  });
});

/** Le planificateur recommande un modèle avant de tourner ; l'ancien panneau
 *  l'affichait comme s'il avait servi. */
describe("ModeleTache", () => {
  it("affiche une recommandation comme telle", () => {
    render(<ModeleTache tache={tache({ recommande: "qwen3.6-35b" })} />);
    expect(screen.getByTestId("modele-recommande")).toHaveTextContent("qwen3.6-35b · recommandé");
    expect(screen.queryByTestId("modele-servi")).toBeNull();
  });

  it("affiche le modèle servi, et l'écart avec la demande", () => {
    render(<ModeleTache tache={tache({ recommande: "a", modele_servi: "b", modele_demande: "a" })} />);
    expect(screen.getByTestId("modele-servi")).toHaveTextContent("b (demandé a)");
    expect(screen.queryByTestId("modele-recommande")).toBeNull();
  });
});

describe("BlocResultat", () => {
  /** Smoke test du 2026-10-07 : un ✅ fixe coiffait une mission dont le
   *  disque contredisait le succès annoncé. */
  it("l'icône suit la qualité constatée, jamais un succès par défaut", async () => {
    const { BlocResultat } = await import("./resultat");
    const resultat = { resume: "3/4", sorties: [], erreurs: [], duree_ms: 1000, lecons: [], ameliorations: [] };
    const { unmount } = rendre(<BlocResultat projection={projection({ phase: "echouee", qualite: "contredite", resultat })} />);
    expect(screen.getByTestId("icone-resultat").textContent).not.toBe("✅");
    unmount();
    rendre(<BlocResultat projection={projection({ phase: "terminee", qualite: "verifiee", resultat })} />);
    expect(screen.getByTestId("icone-resultat").textContent).toBe("✅");
  });
});
