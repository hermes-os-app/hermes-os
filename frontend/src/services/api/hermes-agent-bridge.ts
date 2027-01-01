import { API_BASE, fetchJSON } from "./base";

// ── Hermes Agent Bridge (HOS-265) ────────────────────
// Ce que le runtime agentique installe sait reellement faire, **mesure**
// contre son gateway JSON-RPC et non deduit d'un numero de version.
export interface BridgeCapabilityDTO {
  nom: string;
  methodes_presentes: string[];
  methodes_absentes: string[];
  disponible: boolean;
  complete: boolean;
}

// Une surface dont la capacite existe dans l'agent mais qu'aucune methode
// du gateway n'expose — verifie contre le registre entier, pas contre un
// nom devine. Corriger la matrice ne doit pas faire disparaitre l'absence.
export interface BridgeSansRpcDTO {
  nom: string;
  raison: string;
}

export interface BridgeNegotiationDTO {
  empreinte: string;
  version: string;
  commit: string;
  mesure_le: number;
  negociee: boolean;
  erreur: string | null;
  capacites: BridgeCapabilityDTO[];
  sans_rpc: BridgeSansRpcDTO[];
}

// Ce que le cerveau porte : sessions, outils, profils, delegation,
// routines. Une seule route parce que le gateway coute ~6 s a froid et que
// le pont n'en garde qu'un — cinq appels separes le rouvriraient cinq fois.
export interface AgentSessionDTO {
  id: string;
  title: string;
  preview: string;
  started_at: number;
  message_count: number;
  source: string;
}

export interface AgentToolsetDTO {
  name: string;
  description: string;
  tool_count: number;
  enabled: boolean;
  tools?: string[];
}

export interface AgentProfileDTO {
  name: string;
  model: string;
  provider: string;
  description: string;
  display_name: string;
  is_default: boolean;
  skill_count: number;
}

// Un message d'une session stockee. `reasoning` n'est present que sur les
// reponses de l'assistant, et reste replie : c'est le raisonnement, pas la
// reponse — l'afficher au meme rang tromperait sur ce qui a ete dit.
export interface AgentMessageDTO {
  role: string;
  // Un message `tool` n'a ni `text`, ni `timestamp`, ni `row_id` : il porte
  // `name`, `args` et `context`. Mesure du 2026-09-09 sur une session
  // reelle — d'ou les champs optionnels, et le rendu distinct.
  text?: string;
  timestamp?: number;
  row_id?: number;
  reasoning?: string;
  name?: string;
  args?: unknown;
}

export interface AgentRoutineDTO {
  [cle: string]: unknown;
}

export interface AgentListeDTO<T> {
  disponible: boolean;
  erreur: string | null;
  total: number;
  // `total` est ce que la page contient, pas un decompte global :
  // `session.list` plafonne a 200 cote gateway. `tronque` dit qu'il en
  // reste au-dela — un chiffre exact sans lui se lirait comme un total.
  tronque: boolean;
  elements: T[];
}

// G-18 : Hermes OS **demande** a l'agent d'ecrire, il n'ecrit pas lui-meme.
// Un refus du runtime revient en 200 avec `applique: false` — c'est un
// resultat, pas une panne de transport.
// Basculer un toolset ecrit `config.yaml` cote agent, que tous ses
// processus relisent — missions comprises. Le refus porte la meme forme
// que les autres mutations : `applique: false` et sa raison.
export interface AgentToolsetMutationDTO {
  applique: boolean;
  erreur: string | null;
  toolset?: string;
  actif?: boolean;
  toolsets_actifs?: string[];
}

export interface AgentMutationDTO {
  applique: boolean;
  erreur: string | null;
  cle_stockee: string | null;
  parent: string | null;
  titre: string | null;
  messages: number | null;
}

export interface AgentDelegationDTO {
  disponible: boolean;
  erreur: string | null;
  actifs: unknown[];
  en_pause: boolean | null;
  profondeur_max: number | null;
  enfants_max: number | null;
}

export interface AgentVueDTO {
  // L'agent n'a pas fini de répondre : rien n'est encore lu, il faut relire.
  en_cours?: boolean;
  sessions: AgentListeDTO<AgentSessionDTO>;
  toolsets: AgentListeDTO<AgentToolsetDTO>;
  profils: AgentListeDTO<AgentProfileDTO>;
  delegation: AgentDelegationDTO;
  routines: AgentListeDTO<AgentRoutineDTO>;
}

// Ce que Hermes OS a repondu quand l'agent a demande a ecrire. Observation
// seule : la decision vit dans l'adaptateur ACP. Un refus ne prouve pas
// qu'une ecriture a ete empechee — le terminal de l'agent ne demande rien.
export interface AgentPermissionDTO {
  issue: string;
  chemin: string;
  detail: string;
  session: string;
  workspace: string;
  quand: number;
}

export interface AgentPermissionsDTO {
  disponible: boolean;
  erreur: string | null;
  total: number;
  tronque: boolean;
  borne: number;
  refus: number;
  elements: AgentPermissionDTO[];
}

// §9.3 Lot E, items 25-26 : les routines de l'agent, ecrites sous Aegis,
// executees sous bail par le ticker de Hermes OS.
export interface RoutineDTO {
  id: string;
  nom: string;
  horaire: string | null;
  consigne: string;
  active: boolean;
  etat: string | null;
  suspendue_pour: string | null;
  prochain: string | null;
  dernier: string | null;
  dernier_statut: string | null;
  derniere_erreur: string | null;
  approbation: "approuvee" | "non_approuvee" | "modifiee" | "hors_politique";
  ecart: string;
  genre: string;
}
export interface RoutinesDTO {
  disponible: boolean;
  erreur: string | null;
  elements: RoutineDTO[];
  ticker: {
    actif: boolean;
    en_cours: boolean;
    dernier_passage: number | null;
    erreur: string | null;
    passages: { a: number; statut: string; raison?: string; duree_s?: number }[];
  };
}
export interface RoutineGesteDTO {
  statut: string;
  raison?: string;
  id?: string;
}
export interface BriefingDTO {
  briefing: {
    job: string;
    a: number;
    texte: string;
    wav: string | null;
    erreur?: string;
    synthese_s?: number;
    voix?: string;
  } | null;
}

// §9.3 Lot E, item 27 : une boucle d'outils reperee dans un tour de
// l'agent. Un constat, jamais une interruption.
export interface AgentBoucleDTO {
  motif: "repetition" | "alternance" | "echecs_identiques" | string;
  outils: string[];
  nombre: number;
  apercu: string;
  session: string;
  a: number;
}

// Le catalogue de Skills du hub — 5493 entrees mesurees, distantes. La
// population INSTALLEE a sa propre source (`skillsClient.agentSkills`, lue
// sur le disque avec les descriptions) : deux populations, deux clients, et
// aucun des deux ne raconte l'autre.
export interface SkillCatalogueDTO {
  name?: string;
  description?: string;
  identifier?: string;
  source?: string;
  trust?: string;
}

export interface SkillsCataloguePageDTO {
  disponible: boolean;
  erreur: string | null;
  page: number;
  pages: number;
  total: number;
  elements: SkillCatalogueDTO[];
}

export interface SkillsRechercheDTO {
  disponible: boolean;
  erreur: string | null;
  tronque: boolean;
  total: number;
  elements: SkillCatalogueDTO[];
}

export interface SkillDetailDTO {
  disponible: boolean;
  erreur: string | null;
  // false = le hub ignore ce nom. Ce n'est pas une panne : une Skill
  // installee hors hub tombe legitimement la.
  connu: boolean;
  info: Record<string, unknown>;
}

export const bridgeClient = {
  permissions: () => fetchJSON<AgentPermissionsDTO>("/bridge/agent/permissions"),
  boucles: () => fetchJSON<{ alertes: AgentBoucleDTO[] }>("/bridge/agent/boucles"),
  routines: () => fetchJSON<RoutinesDTO>("/bridge/agent/routines"),
  creerRoutine: (nom: string, horaire: string, consigne: string) =>
    fetchJSON<RoutineGesteDTO>("/bridge/agent/routines", {
      method: "POST",
      body: JSON.stringify({ nom, horaire, consigne }),
    }),
  creerBriefing: (heure: string) =>
    fetchJSON<RoutineGesteDTO>("/bridge/agent/routines/briefing", {
      method: "POST",
      body: JSON.stringify({ heure }),
    }),
  // « lancer » : le ticker passe la routine à la minute suivante, sous bail
  // (jamais `hermes cron run`, qui s'exécuterait hors relais).
  gesteRoutine: (id: string, geste: "approuver" | "suspendre" | "reprendre" | "lancer") =>
    fetchJSON<RoutineGesteDTO>(
      `/bridge/agent/routines/${encodeURIComponent(id)}/${geste}`,
      { method: "POST" },
    ),
  supprimerRoutine: (id: string) =>
    fetchJSON<RoutineGesteDTO>(`/bridge/agent/routines/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  briefing: () => fetchJSON<BriefingDTO>("/bridge/agent/briefing"),
  // Lu par un <audio> : le proxy Next pose le jeton, le navigateur ne le
  // voit jamais.
  audioBriefing: `${API_BASE}/bridge/agent/briefing/audio`,
  capabilities: () => fetchJSON<BridgeNegotiationDTO>("/bridge/capabilities"),
  agent: () => fetchJSON<AgentVueDTO>("/bridge/agent"),
  basculerToolset: (nom: string, actif: boolean) =>
    fetchJSON<AgentToolsetMutationDTO>(
      `/bridge/agent/toolsets/${encodeURIComponent(nom)}`,
      { method: "POST", body: JSON.stringify({ actif }) },
    ),
  historiqueSession: (cle: string) =>
    fetchJSON<AgentListeDTO<AgentMessageDTO>>(
      `/bridge/agent/sessions/${encodeURIComponent(cle)}/historique`,
    ),
  renommerSession: (cle: string, titre: string) =>
    fetchJSON<AgentMutationDTO>(
      `/bridge/agent/sessions/${encodeURIComponent(cle)}/titre`,
      { method: "POST", body: JSON.stringify({ titre }) },
    ),
  brancherSession: (cle: string, titre: string) =>
    fetchJSON<AgentMutationDTO>(
      `/bridge/agent/sessions/${encodeURIComponent(cle)}/brancher`,
      { method: "POST", body: JSON.stringify({ titre }) },
    ),
  skillsCatalogue: (page: number) =>
    fetchJSON<SkillsCataloguePageDTO>(
      `/bridge/agent/skills/catalogue?page=${encodeURIComponent(String(page))}`,
    ),
  skillsRecherche: (q: string) =>
    fetchJSON<SkillsRechercheDTO>(
      `/bridge/agent/skills/recherche?q=${encodeURIComponent(q)}`,
    ),
  skillDetail: (nom: string) =>
    fetchJSON<SkillDetailDTO>(
      `/bridge/agent/skills/detail?nom=${encodeURIComponent(nom)}`,
    ),
  refresh: () =>
    fetchJSON<BridgeNegotiationDTO>("/bridge/capabilities/refresh", {
      method: "POST",
    }),
};

export interface LoadedModelDTO {
  name: string;
  size_bytes: number;
  size_vram_bytes: number;
  expires_at: string | null;
}
