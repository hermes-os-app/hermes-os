/** Dérivations de l'onglet Capacités — pures, sans React, pour qu'un test
 *  puisse nommer ce qu'elles refusent de faire.
 *
 *  Règle de l'écran : un chiffre vient de la donnée ou s'affiche « non
 *  mesuré ». Le coût en contexte est une estimation (caractères / 4) et le
 *  dit ; la réussite et la latence des outils ne sont pas observées (la
 *  boucle d'outils appartient à Hermes Agent) : elles restent `null`, jamais
 *  0 ni 100 %. */
import { pluriel } from "@/lib/noms";
import type {
  AgentSkills, AgentToolsDTO, IntelCapabilitiesDTO, SkillConfiance, SkillProvenance,
} from "@/services/client";

/** Hermes Agent tronque ses schémas d'outils sous ~64k servis (CLAUDE.md,
 *  « Contexte Ollama ») : c'est la fenêtre de référence du budget, pas une
 *  mesure de ce qui est servi à cet instant. */
export const FENETRE_REFERENCE = 65536;

export type Genre = "skill" | "outil" | "mcp";
export type Filtre = "tout" | "skills" | "outils" | "mcp";

export type Ligne = {
  cle: string;
  genre: Genre;
  nom: string;
  description: string;
  /** Domaine d'une skill, famille d'un outil. */
  groupe: string;
  origine: string;
  jetons: number | null;
  risque: string | null;
  reussite: number | null;
  latence: number | null;
  provenance?: SkillProvenance;
  provenancePreuve?: string;
  provenanceConflit?: string[];
  confiance?: SkillConfiance;
  confiancePreuve?: string;
  confianceMotif?: string;
  etat?: string;
};

export type ServeurMcp = {
  id: string; name: string; transport?: string; status?: string; capabilities?: string[];
};

/** Le paramètre de navigation (`skills`, `outils`, `mcp`) choisit le filtre
 *  d'ouverture ; tout le reste retombe sur les skills, l'inventaire qui
 *  occupait l'ancien écran. */
export function filtreDemande(param: string | null): Filtre {
  const p = (param ?? "").split(":")[0];
  if (p === "outils" || p === "tools") return "outils";
  if (p === "mcp") return "mcp";
  if (p === "tout") return "tout";
  return "skills";
}

export function construireLignes(src: {
  agent?: AgentSkills;
  caps?: IntelCapabilitiesDTO;
  outilsAgent?: AgentToolsDTO;
  serveurs?: ServeurMcp[];
}): Ligne[] {
  const lignes: Ligne[] = [];
  const coutSkill = new Map((src.caps?.skills ?? []).map((s) => [s.name, s]));
  for (const d of src.agent?.domaines ?? []) {
    for (const c of d.competences) {
      const k = coutSkill.get(c.nom);
      lignes.push({
        cle: `skill:${d.nom}/${c.nom}`, genre: "skill", nom: c.nom, description: c.description,
        groupe: d.nom, origine: c.provenance, jetons: k?.context_cost_tokens ?? null,
        risque: k?.risk ?? null, reussite: k?.success_rate ?? null, latence: k?.latency_ms ?? null,
        provenance: c.provenance, provenancePreuve: c.provenance_preuve,
        provenanceConflit: c.provenance_conflit, confiance: c.confiance,
        confiancePreuve: c.confiance_preuve, confianceMotif: c.confiance_motif,
      });
    }
  }
  if (src.caps) {
    // Le relevé des coûts ne porte pas toujours la description ; la liste des outils de l'agent, si.
    const resumes = new Map((src.outilsAgent?.familles ?? []).flatMap((f) => f.outils.map((o) => [o.nom, o.resume] as const)));
    for (const t of src.caps.tools) {
      lignes.push({
        cle: `outil:${t.id}`, genre: "outil", nom: t.name, description: t.description || resumes.get(t.name) || "",
        groupe: t.family ?? "autres", origine: t.provider, jetons: t.context_cost_tokens,
        risque: t.risk, reussite: t.success_rate, latence: t.latency_ms,
        etat: t.available ? undefined : "indisponible",
      });
    }
  } else {
    // Le coût n'est pas lu : les outils s'affichent quand même, sans jeton.
    for (const f of src.outilsAgent?.familles ?? []) {
      for (const o of f.outils) {
        lignes.push({
          cle: `outil:${f.nom}/${o.nom}`, genre: "outil", nom: o.nom, description: o.resume,
          groupe: f.nom, origine: "hermes-os MCP", jetons: null, risque: null, reussite: null, latence: null,
        });
      }
    }
  }
  const surface = src.outilsAgent;
  if (surface) {
    lignes.push({
      cle: "mcp:hermes-os", genre: "mcp", nom: "hermes-os", groupe: "mcp",
      description: `Les outils de l'agent : ${pluriel(surface.total, "outil")}, ${pluriel(surface.familles.length, "famille")}`,
      origine: "serveur MCP · stdio", jetons: src.caps?.totals.tools_context_tokens ?? null,
      risque: null, reussite: null, latence: null, etat: "connecté",
    });
  }
  for (const s of src.serveurs ?? []) {
    const etat = (s.status ?? "").toLowerCase();
    lignes.push({
      cle: `mcp:${s.id}`, genre: "mcp", nom: s.name, groupe: "mcp",
      description: (s.capabilities ?? []).slice(0, 6).map(nomOutil).join(", ") || "aucune capacité déclarée",
      origine: `déclaré · ${s.transport ?? "liaison inconnue"}`, jetons: null, risque: null, reussite: null, latence: null,
      etat: etat === "connected" ? "connecté" : etat === "disconnected" ? "déconnecté" : etat || "état inconnu",
    });
  }
  return lignes;
}

export function filtrer(
  lignes: Ligne[],
  o: { filtre: Filtre; texte: string; groupe: { genre: Genre; nom: string } | null },
): Ligne[] {
  const q = o.texte.trim().toLowerCase();
  const genres: Genre[] = o.filtre === "skills" ? ["skill"] : o.filtre === "outils" ? ["outil"]
    : o.filtre === "mcp" ? ["mcp"] : ["skill", "outil", "mcp"];
  return lignes.filter((l) => {
    if (!genres.includes(l.genre)) return false;
    if (o.groupe && (l.genre !== o.groupe.genre || l.groupe !== o.groupe.nom)) return false;
    if (!q) return true;
    return l.nom.toLowerCase().includes(q) || l.description.toLowerCase().includes(q)
      || l.groupe.toLowerCase().includes(q);
  });
}

/** Les groupes d'un genre, du plus fourni au moins fourni. */
export function groupes(lignes: Ligne[], genre: Genre): { nom: string; n: number }[] {
  const t = new Map<string, number>();
  for (const l of lignes) if (l.genre === genre) t.set(l.groupe, (t.get(l.groupe) ?? 0) + 1);
  return [...t.entries()].map(([nom, n]) => ({ nom, n })).sort((a, b) => b.n - a.n || a.nom.localeCompare(b.nom));
}

export type Budget = {
  outils: number; skills: number; fenetre: number;
  /** Part des outils dans la fenêtre, en %. */
  partOutils: number; fenetresSkills: number;
  /** Échelle de la jauge : le plus grand de la fenêtre et du total. */
  echelle: number;
};

/** `null` tant que le coût n'est pas lu : une jauge à 0 se lirait « gratuit ». */
export function budget(caps: IntelCapabilitiesDTO | undefined, fenetre = FENETRE_REFERENCE): Budget | null {
  if (!caps) return null;
  const outils = caps.totals.tools_context_tokens;
  const skills = caps.totals.skills_context_tokens;
  return {
    outils, skills, fenetre,
    partOutils: (outils / fenetre) * 100,
    fenetresSkills: skills / fenetre,
    echelle: Math.max(fenetre, outils + skills),
  };
}

/** Les skills qu'un lot de signature peut viser : empreinte connue ou non
 *  vérifiable. Celles en alerte (`signature_invalide`, `empreinte_divergente`)
 *  en sont exclues à dessein — signer en lot certifierait des octets modifiés
 *  que personne n'a regardés. */
export function signables(agent: AgentSkills | undefined): string[] {
  return (agent?.domaines ?? []).flatMap((d) =>
    d.competences
      .filter((c) => c.confiance === "empreinte_connue" || c.confiance === "inconnue")
      .map((c) => c.nom),
  );
}

export const PROVENANCE: Record<SkillProvenance, string> = {
  systeme_intacte: "système, intacte",
  systeme_modifiee: "système, modifiée",
  posee_par_le_hub: "venue du catalogue",
  generee_par_l_agent: "écrite par l'agent",
  sans_marqueur: "sans marque d'origine",
  conflit: "origines contradictoires",
  inconnue: "inconnue",
};

export const CONFIANCE: Record<SkillConfiance, { texte: string; ton: "ok" | "alarme" | "neutre" | "vif" }> = {
  signee_operateur: { texte: "signée", ton: "ok" },
  signature_invalide: { texte: "signature invalide", ton: "alarme" },
  empreinte_divergente: { texte: "modifiée depuis", ton: "alarme" },
  importee_non_signee: { texte: "importée, non signée", ton: "vif" },
  empreinte_connue: { texte: "intacte, non signée", ton: "neutre" },
  inconnue: { texte: "non vérifiable", ton: "vif" },
};

export function formatJetons(n: number | null): string {
  return n == null ? "non mesuré" : n.toLocaleString("fr-FR");
}

/** « git_status » → « git status » : l'identifiant exact reste au survol. */
export const nomOutil = (id: string) => id.replace(/^[a-z]+\./, "").replace(/_/g, " ");

const RISQUES: Record<string, string> = {
  file_read: "lit des fichiers", file_write: "écrit des fichiers", file_delete: "supprime des fichiers", file_copy: "copie des fichiers",
  file_move: "déplace des fichiers", verification_run: "lance des vérifications", acquisition_dependances: "installe des dépendances",
  git_operation: "agit sur Git", git_critical: "action Git sensible",
};
/** Ce qu'un outil peut faire de risqué. Un risque inconnu garde son nom ; `null` se dit « non mesuré », jamais « sans risque ». */
export const nomRisque = (r: string | null) => (r == null ? "non mesuré" : RISQUES[r] ?? r.replace(/_/g, " "));

/** Le nom affiché d'une capacité : une compétence porte un nom propre, un outil un identifiant à rendre lisible. */
export const nomLigne = (l: Ligne) => (l.genre === "outil" ? nomOutil(l.nom) : l.nom);

/** Les compétences dont le contenu ne correspond plus à ce qui a été signé ou installé. */
export const enAlerte = (lignes: Ligne[]) => lignes.filter((l) => l.confiance && CONFIANCE[l.confiance]?.ton === "alarme");
