import type { CheminGraphe, EpisodicMemoryRecord, EtatKnowledge, Experience, GenreConnaissance, JobKnowledge, KnowledgeGraph, MemoireAgent, MemoryEntry, MemoryModification, ModeRecherche, NoteKnowledge, ProvenanceNoeud, ReponseRecherche, SanteKnowledge, VaultKnowledge } from "@/types/hermes";
import { fetchJSON, unwrap } from "./base";
import { deplier, type GrapheCompact } from "./graphe-compact";

// ── Memory ───────────────────────────────────────────
/** POST /research — la boucle RAG de Minerva : réponse fondée sur les
 *  seuls passages retrouvés, et ces passages. Non streamée côté backend. */
export interface ResearchPassage {
  id: string;
  content: string;
  metadata: Record<string, unknown>;
  distance: number | null;
  /** Score du reranker, 0-1 (2026-09-28). Absent en repli. */
  relevance?: number | null;
  /** Qui a classé : « reranker », ou « embedding » quand il n'a pas répondu. */
  classement?: "reranker" | "embedding" | null;
  /** §9.3 Lot B : amené par la recherche plein texte (distance vide). */
  bm25?: number | null;
}
export interface ResearchResult {
  answer: string;
  passages: ResearchPassage[];
  model: string;
  tier: string;
}
export const researchClient = {
  ask: (query: string, n_results = 5) =>
    fetchJSON<ResearchResult>("/research", {
      method: "POST",
      body: JSON.stringify({ query, n_results }),
    }),
};

/** 2026-09-28 : un fichier ou un dossier entier vers l'index que lit
 *  /research. Le dossier passe par la même porte Aegis, fichier par
 *  fichier ; les fichiers cachés (.env) ne sont jamais lus. */
export interface IndexationDocuments {
  indexed: boolean;
  chunks: number;
  format: string;
  units: number;
  warnings: string[];
  characters: number;
  reason: string | null;
  /** Dossier (§9.3 Lot B) : fichiers déjà à jour, non ré-embarqués, et
   *  fichiers disparus, retirés de l'index. Absents d'une réponse ancienne. */
  unchanged?: number;
  removed?: number;
}

export const documentsClient = {
  index: (path: string) =>
    fetchJSON<IndexationDocuments>("/documents/index", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
};

export interface OptionsRecherche {
  mode?: ModeRecherche;
  projet?: string | null;
  genres?: GenreConnaissance[];
  vaults?: string[];
  quarantaine?: boolean;
}

/** Knowledge (2026-10-16) : état, vaults, jobs, activité, conflits,
 *  chemin et provenance dans le graphe — `backend/knowledge/routes.py`. */
export const knowledgeClient = {
  etat: () => fetchJSON<EtatKnowledge>("/knowledge/etat"),
  sante: () => fetchJSON<SanteKnowledge>("/knowledge/sante"),
  activite: (limite = 100, famille?: string) =>
    fetchJSON<{ notes: NoteKnowledge[]; vault: { nom: string; chemin: string } }>(
      `/knowledge/activite?limite=${limite}${famille ? `&famille=${encodeURIComponent(famille)}` : ""}`),
  conflits: () => fetchJSON<{ notes: NoteKnowledge[] }>("/knowledge/conflits"),
  /** La note telle qu'elle est sur le disque, modifiée à la main comprise. */
  note: (hosId: string) =>
    fetchJSON<NoteKnowledge & { present: boolean; contenu: string }>(`/knowledge/notes/${encodeURIComponent(hosId)}`),
  resoudre: (hosId: string, choix: "garder" | "prendre" | "reactiver") =>
    fetchJSON<NoteKnowledge>(`/knowledge/conflits/${encodeURIComponent(hosId)}`, {
      method: "POST", body: JSON.stringify({ choix }),
    }),
  lancer: (genre: JobKnowledge["genre"], simulation = false) =>
    fetchJSON<{ lance: boolean; job_courant: string | null }>("/knowledge/jobs", {
      method: "POST", body: JSON.stringify({ genre, simulation }),
    }),
  annuler: () => fetchJSON<{ annule: boolean }>("/knowledge/jobs/annuler", { method: "POST" }),
  vaultPersonnel: (chemin: string, actif: boolean) =>
    fetchJSON<VaultKnowledge>("/knowledge/vaults/personnel", {
      method: "PUT", body: JSON.stringify({ chemin, actif }),
    }),
  chemin: (de: string, a: string) =>
    fetchJSON<CheminGraphe>(`/knowledge/graphe/chemin?de=${encodeURIComponent(de)}&a=${encodeURIComponent(a)}`),
  provenance: (nodeId: string) =>
    fetchJSON<ProvenanceNoeud>(`/knowledge/graphe/provenance/${encodeURIComponent(nodeId)}`),
};

export interface ContradictionDTO {
  id: string; raison: string; statut: string; detectee_par: string; detectee_le: string; gagnant_id: string | null;
  a: { id: string; content: string; etat: string; created_at: string | null; verifie_le: string | null } | null;
  b: { id: string; content: string; etat: string; created_at: string | null; verifie_le: string | null } | null;
}

export interface GroupeQuarantaine {
  groupe: string; titre: string; raison: string;
  /** Vrai si le groupe est proposé à l'écart ; faux s'il doit être lu un par un. */
  ecarter: boolean;
  souvenirs: { id: string; content: string; created_at: string | null; project_id: string | null; double_de: string | null }[];
}

export interface PourquoiDTO {
  servie: number; derniere: string | null;
  requetes: { requete: string; le: string }[]; avec: { id: string; fois: number }[];
}

export interface ToiDeduction { id: string; texte: string; source: string; deduit: true }
export interface ToiLigne { index: number; texte: string; source: string }
export interface RappelDTO { id: string; motif: "lie_a_l_actuel" | "decision_sans_suite" | "dormante" | "a_reverifier"; content: string; age_jours: number }

export const memoryClient = {
  /** 2026-10-16 : le contrat canonique, tel quel. Ce client fabriquait de
   *  faux `MemoryEntry` (identifiant `type-i`, portée « GLOBAL ») : un
   *  résultat ne menait à aucune source, et le mode n'était pas lu par la
   *  route. */
  search: (q: string, options: OptionsRecherche = {}) => {
    const qs = new URLSearchParams({ q, mode: options.mode ?? "hybride" });
    if (options.projet) qs.set("project_id", options.projet);
    if (options.genres?.length) qs.set("genres", options.genres.join(","));
    if (options.vaults?.length) qs.set("vaults", options.vaults.join(","));
    if (options.quarantaine === false) qs.set("inclure_quarantaine", "false");
    return fetchJSON<Partial<ReponseRecherche>>(`/memory/search?${qs}`)
      .then((d): ReponseRecherche => ({
        results: Array.isArray(d?.results) ? d.results : [],
        total: typeof d?.total === "number" ? d.total : 0,
        mode: (d?.mode ?? options.mode ?? "hybride") as ModeRecherche,
        classement: d?.classement ?? "",
        sources_indisponibles: d?.sources_indisponibles ?? [],
        portee: d?.portee,
      }));
  },
  searchAdvanced: (data: Record<string, unknown>) =>
    fetchJSON<ReponseRecherche>("/memory/search", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  graph: (node_id?: string, depth?: number) => {
    const qs = new URLSearchParams();
    if (node_id) qs.set("node_id", node_id);
    if (depth) qs.set("depth", String(depth));
    return fetchJSON<KnowledgeGraph>(`/memory/graph?${qs}`);
  },
  /** La galaxie entière, en forme compacte. Un serveur plus ancien ignore `forme` et rend l'ordinaire : les deux se lisent. */
  galaxie: () => fetchJSON<GrapheCompact | KnowledgeGraph>("/memory/graph?forme=compacte").then(deplier),
  experiences: () => fetchJSON<unknown>("/memory/experiences").then((d) => unwrap<Experience>(d, "recommendations")),
  index: (data: Record<string, unknown>) =>
    fetchJSON<MemoryEntry>("/memory/index", {
      method: "POST",
      body: JSON.stringify(data),
    }),
  statistics: () => fetchJSON<Record<string, number>>("/memory/statistics"),
  // ── Chemin episodique (EchoAgent -> episodic.py) ──────────────────
  // Distinct des methodes ci-dessus, qui servent la memoire unifiee
  // (MemoryManager). C'est ici que vit la provenance (HOS-250) : ce
  // qu'un operateur doit voir pour savoir quoi promouvoir (G-10).
  list: () => fetchJSON<EpisodicMemoryRecord[]>("/memory"),
  // Niveau permanent uniquement (§12) — hors tout projet, distinct de
  // `list()` qui mélange les entrées de tous les projets.
  permanent: () => fetchJSON<EpisodicMemoryRecord[]>("/memory/permanent"),
  promote: (id: string, promu_par: string) =>
    fetchJSON<EpisodicMemoryRecord>(`/memory/${encodeURIComponent(id)}/promote`, {
      method: "POST",
      body: JSON.stringify({ promu_par }),
    }),
  // ── Lot F : cycle de vie (politique mémoire de l'opérateur) ──
  modifier: (id: string, content: string, apercu: boolean, projectId: string | null = null) =>
    fetchJSON<MemoryModification>(`/memory/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ content, apercu, project_id: projectId }),
    }),
  groupes: () => fetchJSON<{ groupes: GroupeQuarantaine[] }>("/memory/quarantaine/groupes"),
  etat: (id: string, etat: "actif" | "obsolete", projectId: string | null = null) =>
    fetchJSON<EpisodicMemoryRecord>(`/memory/${encodeURIComponent(id)}/etat`, {
      method: "POST",
      body: JSON.stringify({ etat, project_id: projectId }),
    }),
  verifier: (id: string, par: string, projectId: string | null = null) =>
    fetchJSON<EpisodicMemoryRecord>(`/memory/${encodeURIComponent(id)}/verifier`, {
      method: "POST",
      body: JSON.stringify({ par, project_id: projectId }),
    }),
  oublier: (id: string, projectId: string | null = null) =>
    fetchJSON<{ deleted: boolean; id: string }>(
      `/memory/${encodeURIComponent(id)}${projectId ? `?project_id=${encodeURIComponent(projectId)}` : ""}`,
      { method: "DELETE" }),
  pourquoi: (id: string) => fetchJSON<PourquoiDTO>(`/memory/${encodeURIComponent(id)}/pourquoi`),
  /** « Retiens que… » : un souvenir d'origine humaine (la route est celle de l'opérateur, pas du modèle). */
  retenir: (content: string) =>
    fetchJSON<EpisodicMemoryRecord>("/memory", { method: "POST", body: JSON.stringify({ type: "fact", content, tags: ["retiens-que"] }) }),
  toi: () => fetchJSON<ToiLigne[]>("/memory/toi"),
  toiDeductions: () => fetchJSON<ToiDeduction[]>("/memory/toi/deductions"),
  toiModifier: (index: number, attendu: string, nouveau: string | null) =>
    fetchJSON<ToiLigne[]>("/memory/toi", { method: "POST", body: JSON.stringify({ index, attendu, nouveau }) }),
  rappel: () => fetchJSON<RappelDTO[]>("/memory/rappel"),
  // ── Contradictions : l'opérateur tranche (refonte Mémoire, étape 2) ──
  contradictions: () => fetchJSON<ContradictionDTO[]>("/memory/contradictions"),
  detecter: () => fetchJSON<{ juges: number; signales: number; illisibles: number }>("/memory/contradictions/detecter", { method: "POST" }),
  trancher: (id: string, garderId: string) =>
    fetchJSON<ContradictionDTO>(`/memory/contradictions/${encodeURIComponent(id)}/trancher`, {
      method: "POST", body: JSON.stringify({ garder_id: garderId }) }),
  ecarter: (id: string) =>
    fetchJSON<ContradictionDTO>(`/memory/contradictions/${encodeURIComponent(id)}/ecarter`, { method: "POST" }),
  agent: () => fetchJSON<MemoireAgent>("/memory/agent"),
};
