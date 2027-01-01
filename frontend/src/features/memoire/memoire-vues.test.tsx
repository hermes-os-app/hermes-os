/**
 * Mémoire (refonte Braise, 2026-10-23) — les cinq vues. Ces tests reprennent
 * les contrats des anciens écrans Knowledge / Memory : une recherche sans
 * fabrication (jamais un pourcentage inventé), la simulation avant le
 * backfill, la promotion qui nomme son acteur, les conflits jamais écrasés
 * en silence, le chemin entre deux entités, l'aperçu lu sur le disque.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { EpisodicMemoryRecord, EtatKnowledge, ReponseRecherche } from "@/types/hermes";

const etat = vi.hoisted(() => ({
  options: [] as unknown[], requetes: [] as string[],
  recherche: undefined as ReponseRecherche | undefined,
  knowledge: undefined as EtatKnowledge | undefined,
  conflits: [] as unknown[], quarantaine: [] as unknown[], permanent: [] as unknown[], projet: undefined as unknown,
  actions: [] as unknown[], activite: undefined as unknown,
  promouvoir: vi.fn(), cycle: vi.fn(),
}));

const vide = { data: undefined, isLoading: false, isError: false, error: null };
vi.mock("@/features/conversation/propositions-correction", () => ({ LeconsDeLaNuit: () => null }));
vi.mock("@/hooks/use-store", () => ({
  useCockpitStore: (sel: (s: unknown) => unknown) => sel({ liveEvents: [], setActiveView: vi.fn(), activeViewParam: null }),
}));
vi.mock("@/hooks/use-api", () => ({
  useMemorySearch: (q: string, o: unknown) => { etat.requetes.push(q); etat.options.push(o); return { ...vide, data: q ? etat.recherche : undefined, isFetching: false }; },
  useKnowledgeEtat: () => ({ ...vide, data: etat.knowledge }),
  useKnowledgeSante: () => ({ ...vide, data: { controles: [{ id: "conflits", ok: true, detail: "0 note(s) modifiée(s) à la main" }], familles_non_capturees: {} } }),
  useKnowledgeConflits: () => ({ ...vide, data: { notes: etat.conflits } }),
  useKnowledgeActivite: () => ({ ...vide, data: etat.activite }),
  useKnowledgeAction: () => ({ mutate: (f: () => unknown) => { etat.actions.push(f); f(); }, isPending: false }),
  useProvenanceNoeud: () => vide,
  useKnowledgeGraph: () => ({ ...vide, data: { nodes: [{ id: "a", type: "MISSION", label: "Mission A", metadata: {} }, { id: "b", type: "MODEL", label: "Modèle B", metadata: {} }], edges: [{ source: "a", target: "b", relation: "utilise" }] } }),
  useExperiences: () => ({ ...vide, data: [] }),
  useMemoryStatistics: () => ({ ...vide, data: { working: { active_memories: 0 }, recherche: { total_documents: 650, total_chunks: 1684 }, graph: { total_nodes: 2 } } }),
  useMemoryList: () => ({ ...vide, data: etat.quarantaine }),
  useMemoryGroupes: () => ({ ...vide }),
  useMemoryPermanent: () => ({ ...vide, data: etat.permanent }),
  useMemoryPromote: () => ({ mutate: etat.promouvoir, isPending: false }),
  useMemoryCycle: () => ({ mutate: etat.cycle, isPending: false }),
  useMemoireAgent: () => ({ ...vide, data: { dossier: "~/.hermes/memories", cibles: {} } }),
  useResearch: () => ({ mutate: vi.fn(), isPending: false, isError: false, error: null, data: undefined }),
  useIndexerDocuments: () => ({ mutate: vi.fn(), isPending: false, isError: false, error: null, data: undefined }),
  useProjects: () => ({ data: [] }),
  useMemoireProjet: () => ({ ...vide, data: etat.projet }),
}));

const chemin = vi.fn();
const lireNote = vi.fn();
const lancer = vi.fn();
const resoudre = vi.fn();
vi.mock("@/services/client", async (orig) => ({
  ...(await orig<typeof import("@/services/client")>()),
  knowledgeClient: { chemin: (...a: unknown[]) => chemin(...a), note: (...a: unknown[]) => lireNote(...a),
    lancer: (...a: unknown[]) => lancer(...a), resoudre: (...a: unknown[]) => resoudre(...a), annuler: vi.fn(), vaultPersonnel: vi.fn() },
  memoryClient: { modifier: vi.fn(), verifier: vi.fn(), etat: vi.fn(), oublier: vi.fn() },
}));

import { ExplorerView } from "./explorer-view";
import { SourcesView } from "./sources-view";
import { SanteMemoireView } from "./sante-view";
import { MemoireProjet } from "./memoire-projet";
import { JournalView } from "./journal-view";
import { chaleur, chiffreMagasin, indexRecherche, instantMetadonnees, segmentsSurlignes } from "./outils";

const ETAT: EtatKnowledge = {
  vaults: [{ id: "vh", nom: "Hermes OS", chemin: "/home/x/Documents/Hermes OS", genre: "hermes", actif: true, ecriture: true, existe: true },
           { id: "vp", nom: "Obsidian Vault", chemin: "/home/x/Documents/Obsidian Vault", genre: "personnel", actif: true, ecriture: false, existe: true }],
  vaults_decouverts: [], notes: { par_statut: { a_jour: 3, conflit: 1 }, par_famille: { missions: 1 }, total: 4 },
  curseurs: {}, jobs: [], job_courant: null, familles: [], familles_non_capturees: { incidents: "aucun registre" },
};
const memoire = (o: Partial<EpisodicMemoryRecord>): EpisodicMemoryRecord => ({
  id: "m1", project_id: null, type: "fait", content: "Cloud à 0 € par défaut", tags: [], confidence: 1,
  created_at: "2026-10-20T10:00:00", origine: "agent", en_quarantaine: true, promu_par: null, verifie_le: null, ...o,
});

// jsdom n'expose pas `localStorage` ici : un stockage en mémoire, vidé avant chaque essai.
const range = new Map<string, string>();
beforeEach(() => {
  range.clear();
  vi.stubGlobal("localStorage", { getItem: (c: string) => range.get(c) ?? null, setItem: (c: string, v: string) => void range.set(c, v) });
  etat.options = []; etat.requetes = []; etat.recherche = undefined; etat.knowledge = ETAT; etat.conflits = [];
  etat.quarantaine = []; etat.permanent = []; etat.projet = undefined; etat.actions = []; etat.activite = undefined;
  [chemin, lireNote, lancer, resoudre, etat.promouvoir, etat.cycle].forEach((m) => m.mockReset());
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe("Explorer", () => {
  it("nomme les strates réelles, et ne chiffre pas ce qui n'est pas mesuré", () => {
    render(<ExplorerView />);
    expect(screen.getByText("Vault Hermes OS")).toBeInTheDocument();
    expect(screen.getByText("Obsidian Vault")).toBeInTheDocument();
    expect(screen.getByText(/aucun registre/)).toBeInTheDocument();
    // le vault personnel n'est pas compté : « non mesuré », jamais 0
    expect(screen.getAllByText("non mesuré").length).toBeGreaterThan(0);
  });

  it("ne cherche pas à la frappe (l'embedding tourne sur le CPU), mais au clic, avec le mode choisi", () => {
    etat.recherche = {
      results: [{ id: "doc-g-0", genre: "note", titre: "Procédure", extrait: "le gateway du briefing",
        source: { magasin: "documents", vault_id: "vh", chemin: "30 - Missions/P.md", hos_id: "mission:m" },
        provenance: { origine: "document", fiable: false, quarantaine: false }, score: 0.8123, score_genre: "cosinus", rang: 1 }],
      total: 1, mode: "semantique", classement: "cosinus", sources_indisponibles: [],
    };
    render(<ExplorerView />);
    fireEvent.click(screen.getByRole("button", { name: "Sémantique" }));
    fireEvent.change(screen.getByLabelText("Requête"), { target: { value: "gateway" } });
    expect(etat.requetes.at(-1)).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Chercher" }));
    expect(etat.requetes.at(-1)).toBe("gateway");
    expect(etat.options.at(-1)).toMatchObject({ mode: "semantique" });
    const ligne = screen.getByTestId("resultat-connaissance");
    expect(ligne.textContent).toContain("doc-g-0");
    expect(ligne.textContent).toContain("cosinus 0.812");
    expect(ligne.textContent).toContain("non fiable");
    expect(ligne.textContent).not.toMatch(/\d+\s?%/);
    expect(screen.getByText(/ouvrir dans Obsidian/).getAttribute("href"))
      .toBe(`obsidian://open?path=${encodeURIComponent("/home/x/Documents/Hermes OS/30 - Missions/P.md")}`);
  });

  it("un clic sur une strate limite la recherche à son genre", () => {
    render(<ExplorerView />);
    fireEvent.click(screen.getByRole("button", { name: /Souvenirs/ }));
    expect(screen.getByRole("checkbox", { name: "Souvenirs", checked: true })).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Documents", checked: false })).toBeInTheDocument();
  });

  it("affiche le chemin rendu par le backend", async () => {
    chemin.mockResolvedValue({ trouve: true, noeuds: [{ id: "a", label: "Mission A", type: "MISSION" }, { id: "b", label: "Modèle B", type: "MODEL" }],
      aretes: [{ de: "a", a: "b", relation: "utilise" }] });
    render(<ExplorerView />);
    fireEvent.click(screen.getByRole("button", { name: "Chemin entre entités" }));
    fireEvent.change(screen.getByLabelText("Entité de départ"), { target: { value: "a" } });
    fireEvent.change(screen.getByLabelText("Entité d'arrivée"), { target: { value: "b" } });
    fireEvent.click(screen.getByRole("button", { name: "Trouver le chemin" }));
    await waitFor(() => expect(screen.getByTestId("chemin-graphe")).toBeInTheDocument());
    expect(chemin).toHaveBeenCalledWith("a", "b");
    expect(screen.getByText(/utilise/)).toBeInTheDocument();
  });
});

describe("Sources", () => {
  it("le backfill réel reste bloqué tant qu'aucune simulation n'a abouti", () => {
    render(<SourcesView />);
    expect(screen.getByRole("button", { name: "Lancer le backfill" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Simuler le backfill" }));
    expect(lancer).toHaveBeenCalledWith("backfill", true);
  });

  it("une simulation terminée débloque le backfill ; le vault personnel reste en lecture seule", () => {
    etat.knowledge = { ...ETAT, jobs: [{ id: "j", genre: "backfill", simulation: true, statut: "termine", compteurs: {}, debut: "2026-10-23T10:00:00Z", fin: null, erreur: "" }] };
    render(<SourcesView />);
    expect(screen.getByRole("button", { name: "Lancer le backfill" })).toBeEnabled();
    expect(screen.getByText("lecture seule")).toBeInTheDocument();
    expect(screen.getByText("écriture contrôlée")).toBeInTheDocument();
  });

  it("le bouton lance le job d'ingestion", () => {
    render(<SourcesView />);
    fireEvent.click(screen.getByRole("button", { name: "Indexer les vaults" }));
    expect(lancer).toHaveBeenCalledWith("ingestion", false);
  });
});

describe("Santé", () => {
  it("une mémoire en quarantaine se promeut avec l'acteur saisi", () => {
    etat.quarantaine = [memoire({})];
    vi.spyOn(window, "prompt").mockReturnValue("  Camille ");
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder" }));
    expect(etat.promouvoir).toHaveBeenCalledWith({ id: "m1", promuPar: "Camille" }, expect.anything());
  });

  it("la signature n'est demandée qu'une fois, même après avoir quitté la page", () => {
    etat.quarantaine = [memoire({})];
    const demande = vi.spyOn(window, "prompt").mockReturnValue("Moi");
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder" }));
    cleanup();
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder" }));
    expect(demande).toHaveBeenCalledTimes(1);
    expect(etat.promouvoir).toHaveBeenCalledTimes(2);
  });

  it("« Écarter » s'annule : un souvenir écarté par erreur d'une touche disparaissait sans retour visible (2026-12-26)", () => {
    etat.quarantaine = [memoire({ content: "aime le café" })];
    etat.cycle.mockImplementation((_f: unknown, o?: { onSuccess?: () => void }) => o?.onSuccess?.());
    render(<SanteMemoireView />);
    fireEvent.keyDown(screen.getByRole("region", { name: "Quarantaine" }), { key: "e" });
    expect(screen.getByRole("status").textContent).toContain("Écarté : « aime le café »");
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(etat.cycle).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("une saisie annulée ne promeut rien", () => {
    etat.quarantaine = [memoire({})];
    vi.spyOn(window, "prompt").mockReturnValue(null);
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder" }));
    expect(etat.promouvoir).not.toHaveBeenCalled();
  });

  it("une promotion refusée affiche sa raison sur l'entrée concernée", () => {
    etat.quarantaine = [memoire({})];
    vi.spyOn(window, "prompt").mockReturnValue("Camille");
    etat.promouvoir.mockImplementation((_a, o) => o.onError(new Error("acteur inconnu")));
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder" }));
    expect(screen.getByText("acteur inconnu")).toBeInTheDocument();
  });

  it("une quarantaine vide se dit, et ne montre aucune mémoire déjà promue", () => {
    etat.quarantaine = [memoire({ id: "p", en_quarantaine: false, content: "déjà promue" })];
    render(<SanteMemoireView />);
    expect(screen.getByText(/Rien n'attend ton avis/)).toBeInTheDocument();
    expect(screen.queryByText("déjà promue")).not.toBeInTheDocument();
  });

  it("la mémoire permanente offre les quatre gestes", () => {
    etat.permanent = [memoire({ id: "k", en_quarantaine: false, content: "Jamais importer backend.main", etat: "actif" })];
    render(<SanteMemoireView />);
    for (const g of ["Modifier", "Confirmer", "Obsolète", "Oublier"]) expect(screen.getByRole("button", { name: g })).toBeInTheDocument();
  });

  it("la mémoire du projet lié offre les mêmes gestes que la permanente (vue projet sans geste jusqu'au 2026-10-29)", () => {
    Object.defineProperty(window, "localStorage", { configurable: true, value: { getItem: (k: string) => (k === "hermes.assistant.project" ? "p1" : null) } });
    etat.projet = {
      project_id: "p1", total: 1, other: [],
      by_type: { decision: [memoire({ id: "d1", project_id: "p1", type: "decision", content: "Auth par jeton signé", en_quarantaine: false, etat: "actif" })] },
    };
    render(<MemoireProjet />);
    fireEvent.click(screen.getByRole("button", { name: /1 entrée\(s\), voir/ }));
    expect(screen.getByText("Auth par jeton signé")).toBeInTheDocument();
    for (const g of ["Modifier", "Confirmer", "Obsolète", "Oublier"]) expect(screen.getByRole("button", { name: g })).toBeInTheDocument();
    Object.defineProperty(window, "localStorage", { configurable: true, value: undefined });
  });

  it("la mémoire permanente dit qui l'a promue, et ne l'invente pas quand personne ne l'a fait", () => {
    etat.permanent = [
      memoire({ id: "a", en_quarantaine: false, content: "Promue à la main", promu_par: "Camille" }),
      memoire({ id: "b", en_quarantaine: false, content: "Écrite par l'humain", origine: "humain", promu_par: null }),
    ];
    render(<SanteMemoireView />);
    expect(screen.getByText(/promu par Camille/)).toBeInTheDocument();
    expect(screen.queryAllByText(/promu par/)).toHaveLength(1);
  });

  it("une mémoire encore en quarantaine n'est pas aussi montrée comme permanente (45 souvenirs en double, 2026-10-29)", () => {
    const m = memoire({ id: "q", content: "Écrit par l'agent, pas validé" });
    etat.quarantaine = [m];
    etat.permanent = [m, memoire({ id: "k", en_quarantaine: false, content: "Validé par l'opérateur" })];
    render(<SanteMemoireView />);
    expect(screen.getAllByText("Écrit par l'agent, pas validé")).toHaveLength(1);
    expect(screen.getByText("Validé par l'opérateur")).toBeInTheDocument();
  });

  it("un conflit s'affiche avec ses deux résolutions", () => {
    etat.conflits = [{ hos_id: "mission:m", titre: "Mission M", chemin: "30/M.md", statut: "conflit", erreur: "" }];
    render(<SanteMemoireView />);
    fireEvent.click(screen.getByRole("button", { name: "Garder ma version" }));
    expect(resoudre).toHaveBeenCalledWith("mission:m", "garder");
    expect(screen.getByRole("button", { name: /Prendre le rendu Hermes OS/ })).toBeInTheDocument();
  });
});

describe("Journal", () => {
  it("lit la note sur le disque, retouche à la main comprise", async () => {
    etat.activite = { vault: { nom: "Hermes OS", chemin: "/v" }, notes: [{ hos_id: "mission:m", famille: "missions", nature: "synthese", source_id: "m", titre: "Mission M", chemin: "30/M.md", projet: "", jour: "2026-10-23", statut: "a_jour", erreur: "", maj_source: "2026-10-23T07:52:56Z", maj_le: "" }] };
    lireNote.mockResolvedValue({ present: true, contenu: "# retouchée à la main" });
    render(<JournalView />);
    fireEvent.click(screen.getByRole("button", { name: "Lire Mission M" }));
    await waitFor(() => expect(screen.getByTestId("apercu-note").textContent).toContain("retouchée à la main"));
  });
});

describe("dérivations", () => {
  it("un magasin sans total lisible est « non mesuré » (null), jamais l'objet ni un 0 inventé", () => {
    expect(chiffreMagasin({ total: 3 })).toBe(3);
    expect(chiffreMagasin({ categories: {} })).toBeNull();
    expect(chiffreMagasin(undefined)).toBeNull();
  });
  it("l'index de recherche n'est pas le magasin `documents`", () => {
    expect(indexRecherche({ documents: { total_documents: 0 }, recherche: { total_documents: 650, total_chunks: 1684 } }))
      .toEqual({ documents: 650, morceaux: 1684 });
    expect(indexRecherche({})).toBeNull();
  });
  it("la chaleur distingue sous l'heure, sous 24 h, dormant et non mesuré", () => {
    const now = 1_000_000_000_000;
    expect(chaleur(now - 60_000, now)).toBe(1);
    expect(chaleur(now - 5 * 3_600_000, now)).toBe(0.6);
    expect(chaleur(now - 3 * 86_400_000, now)).toBe(0);
    expect(chaleur(null, now)).toBeNull();
    expect(instantMetadonnees({ dernier: "2026-10-23T13:16:32+02:00" })).not.toBeNull();
    expect(instantMetadonnees({ x: 1 })).toBeNull();
  });
  it("le surlignage ne rend jamais du HTML d'un document non fiable", () => {
    const s = segmentsSurlignes("<b>gateway</b> du briefing", "gateway");
    expect(s.find((x) => x.marque)?.t).toBe("gateway");
    expect(s.map((x) => x.t).join("")).toBe("<b>gateway</b> du briefing");
  });
});
