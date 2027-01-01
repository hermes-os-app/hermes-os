/** Lecture des états de la Factory pour l'affichage — fonctions pures.
 *
 *  Partagé par la vue 2D et la scène 3D : les deux montrent **le même**
 *  état persisté, projeté de la même façon. Aucune animation ne représente
 *  un travail qui n'existe pas ; une station vide est vide. */
import type { DetailTravailFactory, EtatFactory, InterventionFactory, RoleFactory, RoleFactoryModeleDTO, TravailFactory } from "@/services/client";

export type StationId = "reception" | "specification" | "planification" | "construction" | "controle" | "decision";

export const STATIONS: { id: StationId; label: string; etats: EtatFactory[] }[] = [
  { id: "reception", label: "Réception", etats: ["RECEIVED"] },
  // En TRIAGED, c'est SPEC_WRITER qui travaille.
  { id: "specification", label: "Spécification", etats: ["TRIAGED"] },
  { id: "planification", label: "Planification", etats: ["SPECIFIED", "PLANNED"] },
  { id: "construction", label: "Construction", etats: ["BUILDING", "NEEDS_REPAIR"] },
  { id: "controle", label: "Contrôle et revues", etats: ["VERIFYING", "REVIEWING"] },
  { id: "decision", label: "Audit et décision", etats: ["AUDITING", "WAITING_APPROVAL"] },
];

export const LIBELLE_ETAT: Record<EtatFactory, string> = {
  RECEIVED: "Reçu",
  TRIAGED: "Trié · spécification",
  SPECIFIED: "Spécifié · planification",
  PLANNED: "Planifié",
  BUILDING: "Construction",
  VERIFYING: "Vérification",
  REVIEWING: "Revues",
  NEEDS_REPAIR: "Réparation",
  AUDITING: "Audit des preuves",
  WAITING_APPROVAL: "Attend une approbation",
  COMPLETED: "Terminé",
  FAILED: "Échoué",
  BLOCKED: "Bloqué",
  PAUSED: "Suspendu",
  CANCELLED: "Annulé",
};

/** Les raisons de blocage dites en clair : une attente de ressource n'est
 *  pas un échec du modèle, et la vue ne doit pas le laisser croire. */
export const LIBELLE_BLOCAGE: Record<string, string> = {
  ressource: "la carte graphique ou la mémoire est occupée",
  information: "information manquante",
  approbation: "approbation refusée ou absente",
  contexte_obligatoire: "contexte obligatoire manquant ou trop grand",
  verdict_invalide: "verdict de revue illisible",
  sortie_illisible: "sortie de rôle illisible",
  reprises_epuisees: "réparations épuisées",
  ecriture_interdite: "rôle en lecture seule ayant écrit",
  service_indisponible: "exécution du rôle impossible",
  interrompu: "interrompu par un redémarrage",
  stagnation: "les mêmes problèmes reviennent après réparation",
  erreur_interne: "erreur interne de l'orchestrateur",
  increment_en_echec: "une tâche échoue encore après plusieurs essais",
  sans_progression: "plus aucun fichier écrit pendant trop longtemps",
};

export type Ton = "ok" | "warn" | "bad" | "neutre" | "actif";

export function tonDe(t: Pick<TravailFactory, "statut">): Ton {
  switch (t.statut) {
    case "COMPLETED": return "ok";
    case "FAILED": return "bad";
    case "BLOCKED": return "bad";
    case "WAITING_APPROVAL": return "warn";
    case "NEEDS_REPAIR": return "warn";
    case "CANCELLED": return "neutre";
    case "PAUSED": return "neutre";
    default: return "actif";
  }
}

export function estTerminal(statut: EtatFactory): boolean {
  return statut === "COMPLETED" || statut === "FAILED" || statut === "CANCELLED";
}

/** La station où se trouve un travail. Bloqué : celle de l'état où il
 *  s'est arrêté. Terminé : aucune (il est sorti de la chaîne). */
export function stationDe(t: Pick<TravailFactory, "statut" | "etat_avant_blocage">): StationId | null {
  const etat = (t.statut === "BLOCKED" || t.statut === "PAUSED" ? t.etat_avant_blocage : t.statut) as EtatFactory;
  return STATIONS.find((s) => s.etats.includes(etat))?.id ?? null;
}

export interface OccupationStation {
  id: StationId;
  label: string;
  travaux: { id: string; titre: string; bloque: boolean; enCours: boolean; attente: boolean; ancien?: boolean }[];
}

export function occupation(travaux: TravailFactory[]): OccupationStation[] {
  return STATIONS.map((s) => ({
    id: s.id,
    label: s.label,
    travaux: travaux
      .filter((t) => stationDe(t) === s.id)
      .map((t) => ({
        id: t.id,
        titre: t.titre,
        bloque: t.statut === "BLOCKED",
        enCours: t.en_cours,
        attente: t.statut === "WAITING_APPROVAL",
        ancien: t.statut === "BLOCKED" && Date.now() / 1000 - t.modifie_le > 86_400,
      })),
  }));
}

/** Les actions que l'état permet — le serveur revérifie de toute façon. */
export type ActionTravail = "demarrer" | "annuler" | "debloquer" | "approbation" | "pauser" | "reprendre" | "supprimer";

export function actionsPermises(t: TravailFactory): ActionTravail[] {
  const a: ActionTravail[] = [];
  // Un travail terminé ne se rouvre pas, mais il se retire de la liste (le workspace n'est pas touché).
  if (estTerminal(t.statut)) return ["supprimer"];
  if (t.statut === "BLOCKED") a.push("debloquer");
  else if (t.statut === "PAUSED") a.push("reprendre");
  else if (t.statut === "WAITING_APPROVAL") a.push("approbation");
  else {
    if (!t.en_cours) a.push("demarrer");
    // Suspendre : tout état où le travail travaille (le serveur revérifie).
    a.push("pauser");
  }
  a.push("annuler");
  return a;
}

export function duree(debut: number, fin: number | null, maintenant = Date.now() / 1000): string {
  const s = Math.max(0, Math.round((fin ?? maintenant) - debut));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

/** Noms lisibles des conditions du Quality Gate (`porte_qualite.py`). */
export const LIBELLE_CONDITION: Record<string, string> = {
  changements_sur_disque: "changements sur le disque",
  validations: "validations",
  revues_completes: "revues complètes",
  revues_pass: "revues favorables",
  findings_resolus: "problèmes bloquants résolus",
  audit_preuves: "audit des preuves",
  restaurable: "restaurable",
};

export const LIBELLE_ORIGINE: Record<string, string> = {
  controles_deterministes: "contrôles déterministes",
};

/** L'étape (0 à 5) où se trouve un travail, `null` s'il est sorti de la chaîne. */
export function etapeDe(t: Pick<TravailFactory, "statut" | "etat_avant_blocage">): number | null {
  const id = stationDe(t);
  return id === null ? null : STATIONS.findIndex((s) => s.id === id);
}

/** Avancement de la mission en pourcentage : une étape franchie vaut 1/6, un travail terminé vaut 100.
 *  C'est la position dans la chaîne, pas un temps estimé : une réparation fait donc reculer la jauge, et c'est voulu. */
export function avancement(t: Pick<TravailFactory, "statut" | "etat_avant_blocage">): number {
  if (t.statut === "COMPLETED") return 100;
  const e = etapeDe(t);
  return e === null ? 0 : Math.round((e / STATIONS.length) * 100);
}

/** L'intervention de rôle qui travaille réellement, sinon la dernière lancée. Jamais une ligne inventée. */
export function interventionCourante(interventions: InterventionFactory[]): InterventionFactory | null {
  if (!interventions.length) return null;
  const en = interventions.filter((i) => i.fin == null && i.statut !== "non_applicable" && i.statut !== "reporte");
  const pool = en.length ? en : interventions;
  return [...pool].sort((a, b) => b.debut - a.debut)[0] ?? null;
}

/** Les conditions du Quality Gate satisfaites sur le total, ou `null` tant qu'aucune décision n'est rendue. */
export function porteQualite(t: Pick<DetailTravailFactory, "decision">): { ok: number; total: number } | null {
  const c = t.decision?.conditions;
  if (!c?.length) return null;
  return { ok: c.filter((x) => x.ok).length, total: c.length };
}

/** Problèmes bloquants encore ouverts sur le dernier cycle de chaque rôle. */
export function problemesOuverts(interventions: InterventionFactory[]): number {
  return interventions.reduce((n, i) => n + i.findings.filter((f) => f.bloquant).length, 0);
}

export interface ModelePrevu {
  role: string;
  /** Le modèle qui servira ce rôle (override compris) ; `null` si le routeur n'en propose aucun. */
  modele: string | null;
  /** Déjà résident en VRAM (lecture de `/api/ps`, qui ne dit que les poids). */
  charge: boolean;
}

/** Les rôles de chaque étape avec le modèle prévu et son état de chargement. Les rôles se rangent sous l'étape de
 *  leur état déclencheur (`factory_roles.yaml`) ; une étape sans rôle (réception) reste vide. Sur cette machine un
 *  seul modèle tient à la fois : « chargé » est l'exception, « prévu » la règle — d'où les deux notions. */
export function modelesParEtape(
  roles: Pick<RoleFactory, "id" | "etat">[],
  modeles: Pick<RoleFactoryModeleDTO, "role" | "model">[],
  residents: string[],
): Record<StationId, ModelePrevu[]> {
  const parRole = new Map(modeles.map((m) => [m.role, m.model]));
  const charges = new Set(residents);
  const sortie = Object.fromEntries(STATIONS.map((s) => [s.id, [] as ModelePrevu[]])) as Record<StationId, ModelePrevu[]>;
  for (const r of roles) {
    const station = STATIONS.find((s) => s.etats.includes(r.etat));
    if (!station) continue;
    const modele = parRole.get(r.id) ?? null;
    sortie[station.id].push({ role: r.id, modele, charge: modele !== null && charges.has(modele) });
  }
  return sortie;
}

/** Les pannes d'inférence se disent en clair : ce n'est pas l'avis du modèle (`backend/factory/revues.py`). */
export const LIBELLE_PANNE: Record<string, string> = {
  fenetre_depassee: "fenêtre de contexte dépassée",
  panne_fournisseur: "le fournisseur n'a pas répondu",
};

/** `fenetre_depassee : …` → « fenêtre de contexte dépassée » ; une erreur sans code reste telle quelle. */
export function libellePanne(erreur: string): string {
  const code = Object.keys(LIBELLE_PANNE).find((c) => erreur.includes(c));
  return code ? LIBELLE_PANNE[code] : erreur;
}

export type TonJauge = "ok" | "warn" | "bad";

/** La part de fenêtre occupée avant la réponse : au-delà de 60 % le rôle n'a plus la place de lire, de raisonner et de
 *  répondre (la Factory bascule alors sur la variante de fenêtre double, quand il en existe une). */
export function jaugeFenetre(part: number | undefined): { pourcent: number; ton: TonJauge } | null {
  if (part == null || !Number.isFinite(part) || part <= 0) return null;
  const pourcent = Math.round(part * 100);
  return { pourcent, ton: part >= 0.8 ? "bad" : part >= 0.6 ? "warn" : "ok" };
}

/** « 12 appels · 2 échecs » ; `null` quand l'activité n'a pas été mesurée (jamais zéro à la place). */
export function resumeActivite(a: InterventionFactory["contexte"]["activite"]): string | null {
  if (!a || a.appels == null) return null;
  return `${a.appels} appel${a.appels > 1 ? "s" : ""} d'outils${a.echecs ? ` · ${a.echecs} échec${a.echecs > 1 ? "s" : ""}` : ""}`;
}
