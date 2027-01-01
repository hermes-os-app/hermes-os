/** Dérivations pures de la Garde, testées sans rendu (garde-logique.test.ts).
 *  Aucune n'invente une donnée : elles classent ce que les routes servent. */
import { pluriel } from "@/lib/noms";
import type { ApprobationAegis } from "@/types/hermes";
import type { AutonomyDTO, CategorieAegis } from "@/services/client";
import { statutDe } from "@/services/erreur-api";

// ── Registre : les décisions d'accord ──────────────────────────────────

export type ClasseDecision = "attente" | "accordee" | "refusee" | "expiree";

/** Statuts d'Aegis (minuscules) : `pending` · `approved` · `refused` · `used`.
 *
 *  - `used` : accordée, puis consommée par la tentative suivante ;
 *  - `approved` encore valable : accordée, pas encore servie ;
 *  - `approved` expirée : accordée mais jamais consommée — elle n'autorise plus
 *    rien, elle se range avec les expirées ;
 *  - `pending` expirée : personne n'a décidé à temps. */
export function classerDecision(a: Pick<ApprobationAegis, "status" | "expired">): ClasseDecision {
  const s = String(a.status).toLowerCase();
  if (s === "pending") return a.expired ? "expiree" : "attente";
  if (s === "used") return "accordee";
  if (s === "approved") return a.expired ? "expiree" : "accordee";
  if (s === "refused" || s === "rejected" || s === "denied") return "refusee";
  return a.expired ? "expiree" : "attente";
}

export const LIBELLE_DECISION: Record<Exclude<ClasseDecision, "attente">, string> = {
  accordee: "accordé",
  refusee: "refusé",
  expiree: "expiré",
};

/** Ce qui attend une décision maintenant : en attente ET non expiré. */
export function enAttente(liste: ApprobationAegis[] | undefined): ApprobationAegis[] {
  return (liste ?? []).filter((a) => classerDecision(a) === "attente");
}

/** L'historique : tout ce qui a été tranché ou laissé expirer, du plus récent au plus ancien. */
export function historique(liste: ApprobationAegis[] | undefined): ApprobationAegis[] {
  return (liste ?? [])
    .filter((a) => classerDecision(a) !== "attente")
    .sort((x, y) => (y.decided_at ?? y.created_at).localeCompare(x.decided_at ?? x.created_at));
}

/** La cible lisible d'une demande : le chemin s'il y en a un, sinon la description. */
export function cibleDe(a: Pick<ApprobationAegis, "target_path" | "description" | "portee_racine">): string {
  return a.target_path || a.portee_racine || a.description || "cible non déclarée";
}

/** L'action en une phrase, sujet compris : « L'agent voulait écrire index.html » (2026-12-23). La tuile affichait
 *  `file_write · ` suivi de la cible brute, et la cible d'une de ces demandes portait 24 000 caractères de HTML.
 *  `cibleDe` reste ce qu'on montre en détail. */
export const GESTES: Record<string, string> = {
  file_write: "écrire", write_file: "écrire", file_delete: "supprimer", file_move: "déplacer", file_copy: "copier",
  // « L'agent : acquisition dependances pdf-lib » : le geste le plus courant sans nom, vu en tournant la démonstration (2027-01-01).
  acquisition_dependances: "installer",
  file_read: "lire", system_command: "lancer", routine_agent: "activer la routine", factory_integration: "intégrer le travail",
  envoi_cloud: "envoyer vers un service en ligne", mission_execute: "démarrer la mission",
  data_migration: "modifier la base de données", omarchy_write: "modifier un réglage Omarchy", cockpit_action: "agir dans Hermes OS",
  desktop_preference: "changer un réglage du bureau", network_call: "contacter", system_config: "changer la configuration",
  regle_operateur: "",
};
const QUI: Record<string, string> = {
  atlas: "L'agent", omarchy: "Hermes OS", conversation: "Le chat", "hermes-os.cockpit": "Toi, depuis l'écran", "hermes-os.stockage": "Toi, depuis l'Arsenal",
};

export function nomDemandeur(id: string | null | undefined): string {
  // `cockpit:<session>` : l'assistant d'une conversation. L'identifiant de session prenait toute la ligne (2026-12-26).
  return id ? QUI[id] ?? (id.startsWith("hermes-agent") ? "L'agent" : id.startsWith("cockpit:") ? "Le chat" : id.startsWith("regle:") ? "Ta règle" : id) : "Hermes OS";
}

/** Les formules anglaises que Hermes Agent et le ticker mettent devant la commande : elles prenaient toute la ligne. */
function sansFormule(texte: string): string {
  const routine = /^Approve unattended Hermes Agent routine '([^']+)'/.exec(texte);
  return routine ? `«\u00a0${routine[1]}\u00a0»` : texte.replace(/^Hermes Agent native '[^']+' call:\s*/, "");
}

export function phraseDeDecision(a: Pick<ApprobationAegis, "action_type" | "requesting_agent" | "target_path" | "description" | "portee_racine">): string {
  const qui = nomDemandeur(a.requesting_agent);
  // Une action du cockpit se décrit déjà en français : « Créer un fichier hors du projet (chemin = /tmp/x.txt) ».
  if (a.action_type === "cockpit_action" && a.description) {
    const dite = a.description.split("\n")[0].replace(/\s*\(\w+ = ([^)]*)\)\s*$/, (_, v: string) => ` : ${v.split(/[\\/]/).filter(Boolean).pop() ?? v}`);
    return `${qui} : ${dite.charAt(0).toLowerCase()}${dite.slice(1, 110)}`;
  }
  const geste = GESTES[a.action_type] ?? a.action_type.replace(/_/g, " ");
  // Un chemin donne son nom de fichier ; un texte libre, sa première ligne sans balises.
  // « Run omarchy plugin clone … » dit la commande ; son exécutable (`/usr/bin/omarchy`) ne disait rien.
  const commande = a.action_type === "system_command" ? /^Run (.+)/.exec(a.description ?? "")?.[1] : undefined;
  const brut = sansFormule(commande || a.target_path || a.portee_racine || a.description || "").replace(/<[^>]*>/g, " ").trim().split("\n")[0].trim();
  const objet = /^(?:[~/]|[A-Za-z]:[\\/])[^\s]*$/.test(brut) ? brut.split(/[\\/]/).filter(Boolean).pop() ?? brut : brut;
  const court = objet.length > 70 ? `${objet.slice(0, 69).trimEnd()}…` : objet;
  return `${qui} : ${[geste, court].filter(Boolean).join(" ")}`;
}

/** Portées vivantes : un accord d'arborescence encore valable (HOS-224). Une
 *  ligne qui autorise un dossier entier ne se lit pas comme une action unique. */
export function porteesVivantes(liste: ApprobationAegis[] | undefined): ApprobationAegis[] {
  return (liste ?? []).filter(
    (a) => String(a.status).toLowerCase() === "approved" && !a.expired && (a.portee ?? "action") !== "action",
  );
}

// ── Validation : ce qui passe seul à chaque niveau ─────────────────────

export const NIVEAUX = ["low", "medium", "high", "full"] as const;
const RANG: Record<string, number> = { low: 0, medium: 1, high: 2, full: 3 };

/** Catégories qu'Aegis laisse passer sans demander, au niveau donné.
 *
 *  Même comparaison que le moteur (`effet_courant` du backend le confirme au
 *  niveau en vigueur, cf. test) : une lecture passe toujours ; une catégorie
 *  §17.3 ne passe jamais ; les autres passent dès leur seuil. */
export function passeSeule(c: CategorieAegis, niveau: string): boolean {
  if (c.mandatory_validation) return false;
  if (!c.mutating) return true;
  if (!c.min_autonomy_for_auto_allow) return false;
  return (RANG[niveau] ?? -1) >= (RANG[c.min_autonomy_for_auto_allow] ?? 99);
}

export interface Cadran {
  niveau: string;
  effet: string;
  seules: number;
  bloquees: number;
  total: number;
  enVigueur: boolean;
}

export function cadrans(a: AutonomyDTO | undefined): Cadran[] {
  if (!a) return [];
  const cats = a.categories ?? [];
  const bloquees = cats.filter((c) => c.mandatory_validation).length;
  const noms = a.levels.length ? a.levels.map((l) => l.name) : [...NIVEAUX];
  return noms.map((n) => ({
    niveau: n,
    effet: a.levels.find((l) => l.name === n)?.effect ?? "",
    seules: cats.filter((c) => passeSeule(c, n)).length,
    bloquees,
    total: cats.length,
    enVigueur: n === a.level,
  }));
}

/** Arc d'un cadran : 270° de -225° à 45°, en coordonnées SVG d'une boîte 132. */
export function arc(debut: number, fin: number, r = 52, cx = 66, cy = 66): string {
  if (fin <= debut) return "";
  const pt = (deg: number) => {
    const rad = (deg * Math.PI) / 180;
    return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
  };
  const [x0, y0] = pt(debut);
  const [x1, y1] = pt(fin);
  const grand = fin - debut > 180 ? 1 : 0;
  return `M${x0.toFixed(1)},${y0.toFixed(1)} A${r},${r} 0 ${grand} 1 ${x1.toFixed(1)},${y1.toFixed(1)}`;
}

// ── Services : le résultat d'une action de cycle de vie ────────────────

export interface ResultatAction {
  ok: boolean;
  planned?: boolean;
  label?: string;
  error?: string | null;
  action?: string;
}

const VERBE: Record<string, string> = { start: "démarrage", restart: "redémarrage", stop: "arrêt" };

/** Le message honnête d'une action sur un service.
 *
 *  `planned` (2026-10-23) : redémarrer ou arrêter le backend depuis l'écran est
 *  confié à une minuterie systemd 2 s plus tard — le backend ne peut pas
 *  attendre sa propre mort. L'action est acceptée mais pas encore observable :
 *  « planifié », jamais « fait », et jamais une erreur. */
export function messageAction(r: ResultatAction): string {
  const nom = r.label ?? "Service";
  const verbe = VERBE[r.action ?? ""] ?? "action";
  if (r.planned) return `${nom} : ${verbe} planifié dans 2 s. Cet écran reviendra tout seul.`;
  if (r.ok) return `${nom} : ${verbe} accepté.`;
  return `${nom} : ${r.error ?? "échec"}.`;
}

/** Une requête vers le backend qui échoue au transport pendant qu'il redémarre
 *  n'est pas une panne de l'action : c'est l'action elle-même. */
export function perteDeTransport(e: unknown): boolean {
  const m = e instanceof Error ? e.message : String(e ?? "");
  return [502, 503, 504].includes(statutDe(e) ?? 0) || /Failed to fetch|NetworkError|Load failed|fetch failed|ECONNRESET|socket hang up/i.test(m);
}

// ── Services : le bornier ──────────────────────────────────────────────

/** Les couches du bornier, dans l'ordre de lecture, avec leurs sous-systèmes
 *  connus. Un sous-système que le backend ajoute demain et que cette table ne
 *  connaît pas tombe dans « Autres » : il n'est jamais perdu de l'affichage. */
const COUCHES: readonly (readonly [string, readonly string[]])[] = [
  ["Événements", ["event_hub", "system_event_bus", "event_dispatcher", "runtime_event_bus"]],
  ["Modèles", ["resource_manager", "runtime_orchestrator", "runtime_intelligence", "model_intelligence"]],
  ["Exécution", ["recovery_engine", "task_executor", "execution_engine", "execution_controller", "mission_executor", "mission_planner"]],
  ["Agents", ["security_engine", "agent_supervisor", "collaboration", "conversation_manager", "explainability"]],
  ["Savoir", ["memory_manager", "evolution_engine", "skill_distributor", "code_intelligence"]],
  ["Outils", ["tool_platform", "workspace_manager", "benchmark_suite", "qualification", "system_monitor"]],
  ["Intégrations", ["ohmypi", "omarchy"]],
];

export interface Borne { nom: string; statut: string; detail: string }

export function couchesDuBornier(bornes: Borne[]): { couche: string; bornes: Borne[] }[] {
  const connus = new Set(COUCHES.flatMap(([, noms]) => noms));
  const sortie = COUCHES.map(([couche, noms]) => ({
    couche,
    bornes: noms.map((n) => bornes.find((b) => b.nom === n)).filter((b): b is Borne => !!b),
  }));
  const autres = bornes.filter((b) => !connus.has(b.nom));
  if (autres.length) sortie.push({ couche: "Autres", bornes: autres });
  return sortie.filter((c) => c.bornes.length > 0);
}

// ── Hermes Agent : la frise de vie ─────────────────────────────────────

export type PisteFrise = "passages" | "accords" | "entretien";
export interface RepereFrise {
  id: string;
  piste: PisteFrise;
  /** Position horizontale en % de la fenêtre [hier 00:00 → demain 12:00]. */
  x: number;
  /** Largeur en % (un passage a une durée ; un accord, non). */
  largeur: number;
  libelle: string;
  detail: string;
  ton: "ok" | "a" | "neutre";
  futur?: boolean;
}

export const FENETRE_FRISE_H = 60; // hier 00:00 → demain 12:00

/** Début de la fenêtre : hier à 00:00, heure locale. */
export function debutFrise(maintenant: Date): Date {
  const d = new Date(maintenant);
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - 1);
  return d;
}

const hhmm = (d: Date) => d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
const duree = (s: number) => (s >= 90 ? `${Math.round(s / 60)} min` : `${Math.round(s)} s`);

export interface EntreesFrise {
  maintenant: Date;
  /** `ticker.passages` : `a` en secondes epoch. */
  passages: { a: number; statut: string; duree_s?: number; routines_verifiees?: { executee: boolean; statut: string }[] }[];
  /** Décisions d'accord liées à la routine (approbations Aegis). */
  accords: { a: Date; ton: "ok" | "a"; libelle: string }[];
  sauvegarde: { a: number; octets: number; ok: boolean } | null;
  prochain: Date | null;
}

/** Ce que la frise montre : uniquement des événements mesurés, placés à leur
 *  heure. Un événement hors de la fenêtre n'est pas dessiné (il ne l'est pas
 *  non plus tronqué : il n'existe pas ici). */
export function friseDeVie(e: EntreesFrise): RepereFrise[] {
  const t0 = debutFrise(e.maintenant).getTime();
  const total = FENETRE_FRISE_H * 3600_000;
  const pos = (d: Date) => ((d.getTime() - t0) / total) * 100;
  const dans = (x: number) => x >= 0 && x <= 100;
  const reperes: RepereFrise[] = [];

  for (const p of e.passages) {
    const d = new Date(p.a * 1000);
    const x = pos(d);
    if (!dans(x)) continue;
    const execs = p.routines_verifiees ?? [];
    const reussi = p.statut === "passee" && execs.every((r) => r.executee && r.statut === "ok");
    reperes.push({
      id: `passage-${p.a}`, piste: "passages", x, largeur: Math.max(0.4, ((p.duree_s ?? 0) / (FENETRE_FRISE_H * 3600)) * 100),
      libelle: `${hhmm(d)} ${reussi ? "passage réussi" : "passage manqué"}`,
      detail: p.duree_s != null ? `${duree(p.duree_s)}${execs.length ? `, ${pluriel(execs.length, "routine")}` : ""}` : "durée non mesurée",
      ton: reussi ? "ok" : "a",
    });
  }
  for (const a of e.accords) {
    const x = pos(a.a);
    if (!dans(x)) continue;
    reperes.push({ id: `accord-${a.a.getTime()}`, piste: "accords", x, largeur: 0, libelle: `${hhmm(a.a)} ${a.libelle}`, detail: "Aegis", ton: a.ton });
  }
  if (e.sauvegarde) {
    const d = new Date(e.sauvegarde.a * 1000);
    const x = pos(d);
    if (dans(x)) {
      reperes.push({
        id: "sauvegarde", piste: "entretien", x, largeur: 0, libelle: `${hhmm(d)} sauvegarde`,
        detail: `${Math.round(e.sauvegarde.octets / 1024 ** 2)} Mio`, ton: e.sauvegarde.ok ? "neutre" : "a",
      });
    }
  }
  if (e.prochain) {
    const x = pos(e.prochain);
    if (dans(x)) {
      const reste = Math.max(0, Math.round((e.prochain.getTime() - e.maintenant.getTime()) / 60000));
      reperes.push({
        id: "prochain", piste: "passages", x, largeur: 0.8, futur: true, ton: "neutre",
        libelle: `${hhmm(e.prochain)} prochain passage`, detail: `dans ${Math.floor(reste / 60)} h ${String(reste % 60).padStart(2, "0")}`,
      });
    }
  }
  return reperes;
}

/** Position de « maintenant » dans la fenêtre. */
export function positionMaintenant(maintenant: Date): number {
  return ((maintenant.getTime() - debutFrise(maintenant).getTime()) / (FENETRE_FRISE_H * 3600_000)) * 100;
}

/** L'empreinte d'une routine, lue dans le dernier accord qui la vise
 *  (`discriminants` est un JSON `{empreinte, id, operation}`). */
export function empreinteDeRoutine(
  approbations: { discriminants: string | null; status: string; decided_at: string | null; action_type: string }[] | undefined,
  idRoutine: string,
): { empreinte: string; decideLe: string | null } | null {
  const candidates = (approbations ?? [])
    .filter((a) => a.action_type === "routine_agent" && ["used", "approved"].includes(String(a.status).toLowerCase()))
    .map((a) => {
      try {
        const d = JSON.parse(a.discriminants ?? "{}") as { empreinte?: string; id?: string };
        return d.id === idRoutine && d.empreinte ? { empreinte: d.empreinte, decideLe: a.decided_at } : null;
      } catch { return null; }
    })
    .filter((x): x is { empreinte: string; decideLe: string | null } => x !== null)
    .sort((x, y) => (y.decideLe ?? "").localeCompare(x.decideLe ?? ""));
  return candidates[0] ?? null;
}

/** `9c41e07b5a2f33d8…` → « 9c41 e07b 5a2f 33d8 » (seize caractères, quatre par quatre). */
export function empreinteLisible(h: string): string {
  return h.slice(0, 16).replace(/(.{4})/g, "$1 ").trim();
}
