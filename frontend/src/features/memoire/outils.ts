/** Dérivations partagées par les cinq vues de la Mémoire (refonte Braise,
 *  2026-10-23). Rien ici ne lit l'API : ce sont des fonctions pures, testées
 *  à part, parce que c'est là que se sont logés les chiffres invraisemblables
 *  (un magasin pris pour un autre, un objet rendu à la place d'un nombre). */

export function lienObsidian(chemin: string | null | undefined, racineVault?: string | null): string | null {
  if (!chemin || !racineVault) return null;
  return `obsidian://open?path=${encodeURIComponent(`${racineVault}/${chemin}`)}`;
}

export const LIBELLES_FAMILLE: Record<string, string> = {
  conversations: "Conversations", missions: "Missions", objectifs: "Objectifs",
  benchmarks: "Benchmarks", decisions: "Décisions", evolution: "Évolution",
  projets: "Projets", journal: "Journal", accueil: "Accueil",
};

export const LIBELLES_MAGASIN: Record<string, string> = {
  working: "Mémoire de travail",
  episodic: "épisodique",
  semantic: "sémantique",
  procedural: "procédurale",
  documents: "documents",
};

/** Le chiffre de tête d'un magasin. Chaque magasin rend une forme différente
 *  (`{total}`, `{total_documents}`, `{total_procedures}`, `{active_memories}`) :
 *  un total explicite, sinon le premier champ numérique, sinon `null` (non
 *  mesuré) — jamais l'objet lui-même, qui a déjà blanchi tout le Cockpit
 *  (R-004), ni un 0 inventé. */
export function chiffreMagasin(value: unknown): number | null {
  if (typeof value === "number") return value;
  if (!value || typeof value !== "object") return null;
  const o = value as Record<string, unknown>;
  for (const key of ["total", "total_documents", "total_procedures", "total_nodes", "active_memories", "count"]) {
    if (typeof o[key] === "number") return o[key] as number;
  }
  const first = Object.values(o).find((v) => typeof v === "number");
  return typeof first === "number" ? first : null;
}

/** L'index que /research interroge (Echo), pas le magasin `documents` de
 *  MemoryManager — deux magasins distincts, et un écran avait affiché le
 *  second (2026-09-28). `null` : non lu. */
export function indexRecherche(stats: unknown): { documents: number; morceaux: number | null } | null {
  const r = (stats as Record<string, unknown> | undefined)?.recherche as
    { total_documents?: unknown; total_chunks?: unknown } | null | undefined;
  if (typeof r?.total_documents !== "number") return null;
  return { documents: r.total_documents, morceaux: typeof r.total_chunks === "number" ? r.total_chunks : null };
}

export function nombreGraphe(stats: unknown): number | null {
  const g = (stats as Record<string, unknown> | undefined)?.graph as { total_nodes?: unknown } | undefined;
  return typeof g?.total_nodes === "number" ? g.total_nodes : null;
}

/** Séparateur de milliers fin, pour les gros compteurs. */
export const nb = (n: number | null | undefined): string =>
  typeof n === "number" ? n.toLocaleString("fr-FR") : "non mesuré";

/** Instant d'une note : `maj_source` vaut `2026-10-23T07:52:56Z` ou, pour
 *  un journal de jour, `2026-10-23` seul. Un jour seul n'a pas d'heure. */
export function instantNote(maj: string | null | undefined): { t: number; avecHeure: boolean } | null {
  if (!maj) return null;
  const avecHeure = maj.length > 10;
  const t = Date.parse(avecHeure ? maj : `${maj}T00:00:00`);
  return Number.isNaN(t) ? null : { t, avecHeure };
}

export function dateCourte(t: number, avecHeure = true): string {
  const d = new Date(t);
  const j = `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
  return avecHeure ? `${j} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}` : j;
}

/** Surligne les mots de la requête dans un extrait (mots de 3 lettres et
 *  plus). Rend des segments, jamais du HTML : l'extrait vient d'un document
 *  non fiable. */
export function segmentsSurlignes(texte: string, requete: string): { t: string; marque: boolean }[] {
  const mots = Array.from(new Set(requete.toLowerCase().split(/\s+/).filter((m) => m.length >= 3)));
  if (!mots.length || !texte) return [{ t: texte, marque: false }];
  const re = new RegExp(`(${mots.map((m) => m.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "gi");
  return texte.split(re).filter((s) => s !== "").map((s) => ({ t: s, marque: mots.includes(s.toLowerCase()) }));
}

/* ── Neural Core : familles de types ─────────────────────────────────── */

export type FamilleId = "execution" | "savoir" | "capacites" | "modeles" | "infra";

/** Une coquille par famille ; la forme dit la famille (cercle, carré,
 *  triangle, losange, croix), la couleur ne dit que la chaleur. */
export const FAMILLES: { id: FamilleId; libelle: string; rayon: number }[] = [
  { id: "execution", libelle: "Exécution", rayon: 95 },
  { id: "savoir", libelle: "Savoir", rayon: 150 },
  { id: "capacites", libelle: "Capacités", rayon: 200 },
  { id: "modeles", libelle: "Modèles", rayon: 252 },
  { id: "infra", libelle: "Infrastructure", rayon: 60 },
];

export const TYPE_FAMILLE: Record<string, FamilleId> = {
  MISSION: "execution", TASK: "execution", CONVERSATION: "execution", ROUTINE: "execution",
  ROUTING: "execution", CHANNEL: "execution",
  MEMORY: "savoir", WORKSPACE: "savoir", DOCUMENT: "savoir", OBSIDIAN: "savoir", DECISION: "savoir",
  SKILL: "capacites", CAPABILITY: "capacites", AGENT: "capacites",
  BENCHMARK: "modeles", MODEL: "modeles", ROLE: "modeles",
  RUNTIME: "infra", INTERFACE: "infra", INCIDENT: "infra", UNKNOWN: "infra",
};

export const LIBELLE_TYPE: Record<string, string> = {
  MISSION: "mission", TASK: "tâche", CONVERSATION: "conversation", ROUTINE: "routine", ROUTING: "type de tâche",
  CHANNEL: "canal", MEMORY: "souvenir", WORKSPACE: "workspace", DOCUMENT: "document", OBSIDIAN: "note Obsidian",
  DECISION: "décision", SKILL: "skill", CAPABILITY: "capacité", AGENT: "agent", BENCHMARK: "benchmark",
  MODEL: "modèle", ROLE: "rôle", RUNTIME: "runtime", INTERFACE: "interface", INCIDENT: "incident", UNKNOWN: "autre",
};

export const familleDe = (type: string): FamilleId => TYPE_FAMILLE[type] ?? "infra";

/** Où l'entité se détaille (identifiants de `nav-model`). Un type sans vue
 *  propre (canal, interface) n'a pas de bouton : pas de lien vers une page
 *  qui ne le montre pas. */
export const VUE_DU_TYPE: Record<string, string> = {
  MISSION: "execution", TASK: "execution", AGENT: "agents", MODEL: "models", BENCHMARK: "bancs",
  ROLE: "roles", ROUTING: "roles", RUNTIME: "system", WORKSPACE: "workspace", DECISION: "governance",
  INCIDENT: "system",
  SKILL: "capacites", CAPABILITY: "capacites", CONVERSATION: "conversation", ROUTINE: "cerveau",
};

/** Chaleur d'une entité d'après son dernier instant d'activité : 1 sous
 *  l'heure, 0,6 sous 24 h, 0 sinon (cendre). `null` : aucune activité connue
 *  — ce n'est pas « dormant », c'est non mesuré. */
export function chaleur(dernierT: number | null | undefined, maintenant: number): number | null {
  if (!dernierT) return null;
  const age = maintenant - dernierT;
  if (age < 3_600_000) return 1;
  if (age < 86_400_000) return 0.6;
  return 0;
}

const CLES_ACTIVITE = ["dernier", "derniere_activite", "maj_le", "maj", "fin", "debut", "created_at", "cree_le"];
/** Dernier instant porté par les métadonnées d'une entité, si l'une des clés
 *  connues est une date lisible. */
export function instantMetadonnees(metadata: Record<string, unknown> | undefined): number | null {
  let max: number | null = null;
  for (const k of CLES_ACTIVITE) {
    const v = metadata?.[k];
    if (typeof v !== "string" || v.length < 10) continue;
    const t = Date.parse(v);
    if (!Number.isNaN(t) && (max === null || t > max)) max = t;
  }
  return max;
}
