import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { SituationCockpit, ExecutionSituation } from "@/types/cockpit";
import type { ApprobationAegis } from "@/types/hermes";

/** Le Foyer, cliqué comme un opérateur le clique. Contrats gardés depuis le
 *  Cockpit qu'il remplace :
 *  * « Flux complet » mène aux événements (Garde › Services, param « evenements »),
 *    pas à un retour silencieux au Foyer (vue « events » inexistante, 2026-10) ;
 *  * une exécution en préparation n'est jamais dite « en cours » (« Missions
 *    actives » comptait PLANNING et READY, qui ne tournent pas) ;
 *  * Workspace mène à l'Atelier › Workspace, plus à la conversation ;
 *  * un agent en échec n'est pas « hors ligne » ;
 *  * 13 sous-systèmes sans télémétrie ne se lisent pas comme 13 pannes ;
 *  * « terminée » ne veut pas dire « vérifiée » : un résultat contredit par le
 *    disque est dit contredit, dans le constat comme dans « À relire ». */

const memoire = new Map<string, string>();
Object.defineProperty(window, "localStorage", {
  configurable: true,
  value: { getItem: (k: string) => memoire.get(k) ?? null, setItem: (k: string, v: string) => void memoire.set(k, v), removeItem: (k: string) => void memoire.delete(k), clear: () => memoire.clear() },
});

function execution(p: Partial<ExecutionSituation>): ExecutionSituation {
  return {
    id: "m1", mode: "mission", mission_id: "m1", goal_id: "", titre: "Mission", statut: "running", phase: "en_cours", vivant: true, raison: "",
    cree_le: null, demarre_le: null, fini_le: null, projet: null,
    progression: { total: 4, terminees: 1, echouees: 0, en_cours: 1, en_attente: 2, bloquees: 0, pct: 25 },
    tache: null, approbation_en_attente: null, approbations: [], porte_previsionnelle: null, qualite: "non_mesuree",
    verification: null, budget: null, recuperation: [], erreurs: 0, routage: null, ...p,
  };
}
const vide: SituationCockpit = {
  genere_le: "", travail: { actives: [], interrompues: [], preparation: [], recentes: [] },
  compte: { executions: 0, actives: 0, interrompues: 0, preparation: 0 }, approbations_liees: {}, dernier_routage_mission: null, seuils: null,
};
const etat: { situation: SituationCockpit; approbations: ApprobationAegis[]; agents: { status: string }[]; sante: Record<string, { status: string }>; routines: unknown; disques: unknown; attente: unknown; semaine: unknown; telephone: boolean } =
  { situation: vide, approbations: [], agents: [], sante: {}, routines: undefined, disques: undefined, attente: undefined, semaine: undefined, telephone: false };

// Les premiers pas ont leur propre test, avec leurs propres lectures.
vi.mock("./decouverte", () => ({ Decouverte: () => null }));
vi.mock("@/hooks/use-api", () => {
  const q = (data: unknown) => ({ data, isLoading: false, error: null });
  return {
    useCockpitOverview: () => q(etat.situation),
    useAttente: () => ({ data: etat.attente, isError: false }),
  useApproveAction: () => ({ mutate: () => {}, isPending: false, error: null }),
  useRejectAction: () => ({ mutate: () => {}, isPending: false, error: null }),
  useApprovals: () => q(etat.approbations),
    useSystemHealth: () => q({ status: "HEALTHY", version: "", uptime_seconds: 0, subsystems: etat.sante }),
    useResourceStatus: () => q(undefined),
    useResourcePouls: () => q(undefined),
    useSystemModelRoles: () => q({ models: [{ tag: "saluki:27b", loaded: true, roles: [], vram_gb: 12 }] }),
    useAgents: () => q(etat.agents),
    useRoutines: () => q(etat.routines),
    useBriefing: () => q(undefined),
    usePuissance: () => q(undefined),
    useDisques: () => q(etat.disques),
  };
});
const travaux: { liste: unknown[] } = { liste: [] };
vi.mock("@/hooks/use-travaux-modeles", () => ({ useTravauxModeles: () => travaux.liste }));
vi.mock("@/hooks/use-omarchy", () => ({ useOmarchyCurrentTheme: () => ({ data: { theme: "matte-black" } }) }));
vi.mock("@/hooks/use-banc", () => ({ useBanc: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-telephone", () => ({ useTelephone: () => etat.telephone }));
const ouvrirNouvelle = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock("@/components/palette-elements", () => ({ ouvrirNouvelle }));
vi.mock("@tanstack/react-query", async (vrai) => ({ ...(await vrai<object>()), useQuery: () => ({ data: etat.semaine, isError: false }) }));

vi.mock("./activites", () => ({ Activites: () => null }));
vi.mock("./film-en-cours", () => ({ FilmEnCours: () => null }));
vi.mock("./reprendre", () => ({ Reprendre: () => null }));
vi.mock("./bilan-semaine", () => ({ BilanSemaine: () => <p>Le bilan</p>, useBilan: () => ({ data: undefined }) }));
vi.mock("@/features/installation/accueil-installation", () => ({ AccueilInstallation: () => null }));
vi.mock("@/features/system/mises-a-jour", () => ({ AvisMisesAJour: () => null }));
import { useCockpitStore } from "@/hooks/use-store";
import { FoyerView as Vue } from "./foyer-view";

const FoyerView = () => <QueryClientProvider client={new QueryClient()}><Vue /></QueryClientProvider>;

const ligne = (cle: string) => document.querySelector(`[data-ligne="${cle}"]`) as HTMLElement;

beforeEach(() => {
  etat.situation = vide; etat.approbations = []; etat.agents = []; etat.sante = {}; etat.routines = undefined; etat.disques = undefined; etat.attente = undefined; etat.semaine = undefined; etat.telephone = false;
  useCockpitStore.setState({ activeView: "dashboard", activeViewParam: null, liveEvents: [], wsConnected: true });
});

describe("Foyer — navigation", () => {
  it("« Flux complet » mène aux événements de Garde › Services", () => {
    render(<FoyerView />);
    fireEvent.click(within(ligne("Machine")).getByText(/Flux complet/));
    expect(useCockpitStore.getState().activeView).toBe("system");
    expect(useCockpitStore.getState().activeViewParam).toBe("evenements");
  });

  it("Workspace ouvre l'Atelier › Workspace, plus la conversation", () => {
    render(<FoyerView />);
    fireEvent.click(within(ligne("Machine")).getByText(/Workspace/));
    expect(useCockpitStore.getState().activeView).toBe("workspace");
  });

  it("chaque ligne mène à l'onglet qui porte désormais sa fonction", () => {
    render(<FoyerView />);
    const va = (cle: string, texte: RegExp) => { fireEvent.click(within(ligne(cle)).getByText(texte)); return useCockpitStore.getState().activeView; };
    expect(va("En cours", /Suivre/)).toBe("factory");
    expect(va("À relire", /Registre/)).toBe("execution");
    expect(va("Machine", /Garde/)).toBe("system");
    expect(va("Cerveau", /Arsenal/)).toBe("models");
    expect(va("Cerveau", /Agents/)).toBe("agents");
    expect(va("Cerveau", /Sécurité/)).toBe("security");
    expect(va("Cerveau", /Validation/)).toBe("validation");
  });
});

describe("Foyer — états réels", () => {
  it("une exécution en préparation n'est pas dite « en cours »", () => {
    etat.situation = { ...vide, travail: { ...vide.travail, preparation: [execution({ id: "p", phase: "preparation", vivant: false })] }, compte: { ...vide.compte, preparation: 1, executions: 1 } };
    render(<FoyerView />);
    expect(within(ligne("En cours")).getByText("Aucun travail actif")).toBeInTheDocument();
    expect(within(ligne("En cours")).getByText(/1 en préparation — non lancées/)).toBeInTheDocument();
    expect(screen.getByText(/Rien ne tourne/)).toBeInTheDocument();
  });

  it("un résultat contredit par le disque est dit tel dans le constat et dans À relire", () => {
    etat.situation = { ...vide, travail: { ...vide.travail, recentes: [execution({ id: "r1", phase: "terminee", statut: "completed", qualite: "contredite", fini_le: new Date().toISOString() })] } };
    render(<FoyerView />);
    expect(document.querySelector("[data-constat]")!.textContent).toMatch(/Un résultat récent est contredit par le disque/);
    expect(within(ligne("À relire")).getByText(/contredit par le disque/)).toBeInTheDocument();
  });

  it("la santé sépare panne et absence de télémétrie — jamais « 100 % »", () => {
    etat.sante = { a: { status: "HEALTHY" }, b: { status: "HEALTHY" }, c: { status: "NOT_INSTRUMENTED" } };
    render(<FoyerView />);
    expect(within(ligne("Machine")).getByText(/2 sains · 0 en panne · 1 non instrumenté/)).toBeInTheDocument();
    expect(screen.queryByText(/100 %/)).not.toBeInTheDocument();
  });

  it("un agent en échec garde son nom, il n'est pas « hors ligne »", () => {
    etat.agents = [{ status: "READY" }, { status: "FAILED" }, { status: "PAUSED" }, { status: "BUSY" }];
    render(<FoyerView />);
    const t = ligne("Cerveau").textContent!;
    expect(t).toMatch(/2\/4 agents prêts ou occupés/);
    expect(t).toMatch(/En échec 1/);
    expect(t).not.toMatch(/hors ligne/i);
  });

  it("une approbation Aegis en attente est comptée, une expirée non", () => {
    const base = { id: "a1", action_type: "file_write", description: "Approve edit: x.txt", target_path: null, requesting_agent: "hermes", reason: "", status: "pending", task_id: null, project_id: null, created_at: new Date().toISOString(), decided_at: null, expires_at: null, portee: "action", portee_racine: null, usages_restants: 1, discriminants: null, expired: false } as ApprobationAegis;
    etat.approbations = [base, { ...base, id: "a2", expired: true }];
    render(<FoyerView />);
    // Sans la liste unique (serveur d'avant, ou illisible), le constat retombe sur les demandes d'Aegis.
    expect(document.querySelector("[data-constat]")!.textContent).toMatch(/Une décision t'attend/);
  });

  it("un passage de routine en cours est dit, avec le modèle résident", () => {
    etat.routines = { disponible: true, erreur: null, elements: [{ id: "b", nom: "Briefing quotidien", genre: "briefing", active: true, etat: "running", prochain: null }], ticker: { actif: true, en_cours: true, dernier_passage: Date.now() / 1000 - 49 * 60, erreur: null, passages: [] } };
    render(<FoyerView />);
    expect(document.querySelector("[data-constat]")!.textContent).toMatch(/Briefing quotidien tourne depuis 49 min sur Saluki 27 Md/);
  });
});

describe("Foyer — ce qui tient un modèle hors des missions (2026-12-26)", () => {
  it("un banc n'est plus « Rien ne tourne » : il est nommé, dans le constat et dans l'état", () => {
    etat.routines = undefined;
    travaux.liste = [{ id: "x", lieu: "arsenal", vue: "models", nom: "Banc d'essai", modele: "qwen4-35b", etat: "attend", depuis: null }];
    render(<FoyerView />);
    expect(document.querySelector("[data-constat]")!.textContent).toMatch(/Banc d'essai : Qwen 4 35 Md attend la carte/);
    expect(screen.getByText(/Banc d'essai : Qwen 4 35 Md attend la carte/, { selector: "p" })).toBeInTheDocument();
    travaux.liste = [];
  });
});

describe("Foyer — contrats gardés du pont de commandement (2026-11-15)", () => {
  // Jusqu'au 2026-12-25 le Foyer ouvrait lui-même des tuiles sur 1 à 5 : la touche 1 menait à l'Atelier alors que la barre
  // des lieux affiche « 1 Foyer ». Les chiffres n'appartiennent plus qu'à la barre (rail-touches.ts).
  it("laisse les chiffres à la barre des lieux", () => {
    render(<FoyerView />);
    fireEvent.keyDown(window, { key: "1", code: "Digit1" });
    fireEvent.keyDown(window, { key: "2", code: "Digit2" });
    expect(useCockpitStore.getState().activeView).toBe("dashboard");
  });

  it("une touche tapée dans un champ ne change pas d'onglet", () => {
    render(<><FoyerView /><input aria-label="champ" /></>);
    fireEvent.keyDown(screen.getByLabelText("champ"), { key: "1" });
    expect(useCockpitStore.getState().activeView).toBe("dashboard");
  });

  it("sans trame système, la mesure est dite absente, pas « à l'instant »", () => {
    useCockpitStore.setState({ mesureSysteme: null });
    render(<FoyerView />);
    const puce = document.querySelector("[data-fraicheur]")!;
    expect(puce.getAttribute("data-fraicheur")).toBe("figee");
    expect(puce.textContent).toMatch(/aucune mesure reçue/i);
  });

  it("les disques portent leur nom d'usage, le modèle au survol ; VRAM et température restent à la barre du haut", () => {
    const G = 1024 ** 3;
    etat.disques = [
      { nom: "nvme0n1", modele: "Samsung 990", type: "nvme", taille_octets: 1000 * G, partitions: [{ nom: "p2", etiquette: null, systeme_fichiers: "btrfs", chiffre: true, taille_octets: 1000 * G, monte_sur: "/", utilise_octets: 500 * G, occupation_mesuree: true }], utilise_octets: 500 * G, taille_mesuree_octets: 1000 * G, occupation_mesuree: true },
      { nom: "sda", modele: "WDC HDD", type: "hdd", taille_octets: 2000 * G, partitions: [], utilise_octets: null, taille_mesuree_octets: 0, occupation_mesuree: false },
    ];
    render(<FoyerView />);
    const t = ligne("Stockage").textContent!;
    expect(t).toMatch(/Principal/);
    expect(document.querySelector('[data-disque="nvme0n1"]')!.getAttribute("title")).toBe("NVMe · Samsung 990 · /");
    expect(t).toMatch(/500 Gio libres sur 1,0 Tio/);
    expect(t).toMatch(/non monté, non mesuré/);
    expect(document.querySelector('[data-ligne="Pouls GPU"]')).toBeNull();
    expect(ligne("Machine").textContent).not.toMatch(/% VRAM/);
  });
});

describe("Foyer en nuée (2026-12-28)", () => {
  const demande = { id: "aegis:a1", cible: "a1", source: "aegis", urgence: "maintenant", titre: "Écrire notes.txt", detail: "", depuis: null, vue: "governance", onglet: "", decision: true };
  const demain = new Date(); demain.setDate(demain.getDate() + 1); demain.setHours(4, 0, 0, 0);
  const semaine = () => ({ jours: [{ date: "x", nom: "", anniversaires: [], repas: null, evenements: [{ id: "r", titre: "Train pour Lyon", debut: demain.getTime() / 1000 }] }], rappels: [] });

  it("une demande écrite ouvre une conversation avec son texte, et rien d'autre", async () => {
    render(<FoyerView />);
    const champ = screen.getByLabelText("Demander à Hermes");
    fireEvent.submit(champ.closest("form")!);
    fireEvent.change(champ, { target: { value: " range mes photos " } });
    fireEvent.submit(champ.closest("form")!);
    await waitFor(() => expect(ouvrirNouvelle).toHaveBeenCalledWith({ texte: "range mes photos" }));
    expect(ouvrirNouvelle).toHaveBeenCalledTimes(1);
  });

  it("ce qui t'attend maintenant prend le panneau, et une panne passe devant", () => {
    etat.attente = { lignes: [demande], illisibles: [], partiel: false, compte: 1 };
    const { unmount } = render(<FoyerView />);
    const scene = () => screen.getByRole("region", { name: "Ta journée" });
    expect(within(scene()).getByRole("heading", { name: "Écrire notes.txt" })).toBeInTheDocument();
    expect(within(scene()).getByRole("button", { name: "Autoriser une fois" })).toBeInTheDocument();
    unmount();
    etat.sante = { memory_manager: { status: "UNHEALTHY" } };
    render(<FoyerView />);
    expect(within(scene()).getByRole("heading", { name: "Mémoire ne répond plus" })).toBeInTheDocument();
  });

  it("un rendez-vous se choisit et montre son détail ; l'heure ramène à maintenant", () => {
    etat.semaine = semaine();
    render(<FoyerView />);
    const scene = screen.getByRole("region", { name: "Ta journée" });
    fireEvent.click(within(scene).getAllByRole("button", { name: /Train pour Lyon/ })[0]);
    expect(within(scene).getByText("Demain à 04:00")).toBeInTheDocument();
    fireEvent.click(within(scene).getByRole("button", { name: /^Maintenant/ }));
    expect(within(scene).queryByText("Demain à 04:00")).toBeNull();
  });

  it("au téléphone, le détail s'ouvre par-dessus et se ferme", () => {
    etat.telephone = true; etat.semaine = semaine();
    render(<FoyerView />);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: /Train pour Lyon/ })[0]);
    expect(within(screen.getByRole("dialog")).getByText("Demain à 04:00")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Fermer" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("la semaine remplace la journée dans la même scène", () => {
    render(<FoyerView />);
    fireEvent.click(screen.getByRole("button", { name: "Semaine" }));
    expect(within(screen.getByRole("region", { name: "Ta semaine" })).getByText("Le bilan")).toBeInTheDocument();
  });
});
