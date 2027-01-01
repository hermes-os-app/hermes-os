/**
 * Ce que l'orbe montre pour chaque activité d'un tour — partagé par
 * le fil du Cockpit (`fond-jarvis.tsx`) et Jarvis sur le téléphone
 * (`mobile/js/orbe-allures.js`, transpilé par `npm run build:mobile-partage`).
 * Sans import de valeur : le téléphone le charge tel quel.
 */
import type { OrbLook } from "@/components/ui/thinking-orbs-core";

export type Activite =
  | "repos" | "chargement" | "vision" | "raisonnement" | "lecture" | "recherche"
  | "ecriture_fichier" | "execution" | "delegation" | "compactage" | "redaction"
  | "accord" | "boucle" | "erreur" | "interrompu"
  | "ecoute" | "transcription" | "parole" | "routage" | "memoire" | "verification"
  | "suppression" | "accorde" | "refuse";

export type Allure = { look: OrbLook; couleur: string; libelle: string; vitesse?: number; figee?: boolean };

/** Ce que chaque activité montre. Le libellé est ce que l'opérateur lit à
 *  côté de l'orbe ; la couleur vient du thème (`text-hermes-*`). */
export const ALLURES: Record<Activite, Allure> = {
  repos: { look: { state: "base" }, couleur: "text-hermes-cyan", libelle: "", vitesse: 0.6 },
  chargement: { look: { state: "waiting" }, couleur: "text-hermes-cyan", libelle: "prépare le modèle…" },
  vision: { look: { state: "searching", variant: "lighthouse" }, couleur: "text-hermes-cyan", libelle: "Hermes Eyes regarde l'image…" },
  raisonnement: { look: { state: "reasoning" }, couleur: "text-hermes-cyan", libelle: "réfléchit…" },
  lecture: { look: { state: "searching" }, couleur: "text-hermes-cyan", libelle: "lit…" },
  recherche: { look: { state: "searching", variant: "lighthouse" }, couleur: "text-hermes-cyan", libelle: "cherche sur le web…" },
  ecriture_fichier: { look: { state: "working", variant: "gyro" }, couleur: "text-hermes-cyan", libelle: "écrit un fichier…" },
  execution: { look: { state: "working" }, couleur: "text-hermes-cyan", libelle: "exécute…" },
  delegation: { look: { state: "background", variant: "spiral" }, couleur: "text-hermes-cyan", libelle: "délègue une sous-tâche…" },
  compactage: { look: { state: "compacting", variant: "squeeze" }, couleur: "text-hermes-cyan", libelle: "compacte le contexte…" },
  redaction: { look: { state: "writing" }, couleur: "text-hermes-cyan", libelle: "écrit la réponse…" },
  accord: { look: { state: "awaiting" }, couleur: "text-hermes-gold", libelle: "attend ton accord" },
  boucle: { look: { state: "retrying", variant: "surge" }, couleur: "text-hermes-amber", libelle: "tourne en rond — signalé" },
  ecoute: { look: { state: "listening" }, couleur: "text-hermes-cyan", libelle: "t'écoute…" },
  transcription: { look: { state: "waiting" }, couleur: "text-hermes-cyan", libelle: "transcrit ta voix…", vitesse: 1.8 },
  parole: { look: { state: "speaking" }, couleur: "text-hermes-cyan", libelle: "parle…" },
  routage: { look: { state: "background" }, couleur: "text-hermes-cyan", libelle: "choisit le modèle…", vitesse: 1.6 },
  memoire: { look: { state: "reasoning", variant: "twins" }, couleur: "text-hermes-cyan", libelle: "consulte la mémoire…" },
  verification: { look: { state: "verifying" }, couleur: "text-hermes-cyan", libelle: "vérifie…" },
  suppression: { look: { state: "erasing" }, couleur: "text-hermes-amber", libelle: "supprime…" },
  accorde: { look: { state: "base" }, couleur: "text-hermes-gold", libelle: "accordé — l'action reprend", vitesse: 2.4 },
  refuse: { look: { state: "erasing" }, couleur: "text-hermes-red", libelle: "refusé" },
  erreur: { look: { state: "base" }, couleur: "text-hermes-red", libelle: "erreur", figee: true },
  interrompu: { look: { state: "base" }, couleur: "text-hermes-dim", libelle: "interrompu", figee: true },
};

/** Le nom reçu de l'agent est un titre : « terminal: grep test… », « mcp__graphify__query_graph ». Classer sur le titre
 *  entier lisait la commande : un `grep` qui cherchait « delete » s'affichait en suppression (2026-12-26). */
export function nomDOutil(titre: string): { base: string; detail: string } {
  const [, tete, detail = ""] = titre.match(/^([^:]*)(?::\s*([\s\S]*))?$/) ?? [];
  return { base: (tete ?? titre).trim().toLowerCase().replace(/^mcp__.+?__|^mcp_[a-z0-9-]+_/, ""), detail: detail.trim() };
}

/** Le complément que le libellé gagne à porter : le fichier visé, ou
 *  « Omarchy » quand c'est le bureau de la machine qu'on touche. */
export function detailDOutil(nom: string, args: Record<string, unknown> | undefined): string {
  const brut = String(args?.relative_path ?? args?.path ?? args?.file_path ?? args?.query ?? args?.command ?? "");
  const court = (brut ? brut.split(/[\\/]/).filter(Boolean).pop() : nomDOutil(nom).detail) ?? "";
  const omarchy = /omarchy/i.test(nom) ? "Omarchy" : "";
  return [omarchy, court.length > 40 ? `${court.slice(0, 39)}…` : court].filter(Boolean).join(" · ");
}

/** L'activité qu'un appel d'outil révèle, d'après son nom — `mcp_…_files_read`
 *  est une lecture quel que soit le serveur qui l'expose. L'ordre compte :
 *  `files_delete` est une suppression avant d'être une écriture. */
export function activiteDOutil(nom: string): Activite {
  const n = nomDOutil(nom).base;
  if (/compress|compact/.test(n)) return "compactage";
  if (/web_|browse|fetch_url/.test(n)) return "recherche";
  if (/delegate|subagent|sous_tache|spawn/.test(n)) return "delegation";
  if (/vision|image|eyes/.test(n)) return "vision";
  if (/memory|memoire|recall|knowledge|souvenir|session_search/.test(n)) return "memoire";
  if (/delete|remove|unlink|\brm\b|purge/.test(n)) return "suppression";
  if (/verif|verify|test|pytest|lint|check|diff/.test(n)) return "verification";
  if (/write|patch|edit|apply|append|create|mkdir|copy|move|clone|install|theme_set|restore/.test(n)) return "ecriture_fichier";
  if (/terminal|exec|run|shell|command|process|gradle/.test(n)) return "execution";
  if (/read|view|describe|list|search|grep|query|find|stat|exists|layout|inventory|show|get|current|health/.test(n)) return "lecture";
  return "raisonnement";
}

/** Le modèle qu'une étape du serveur prépare (« mise en service de X (… jetons) », « réservation de la carte pour X »). Une étape
 *  n'annonce jamais un compactage, que les mesures du tour signalent : « compact » n'y venait que d'un nom de modèle, et charger
 *  `qwen4-35b-a3b-compact-1m` s'affichait « Compacte le contexte » (2026-12-26). */
export const modeleDEtape = (texte: string): string => texte.match(/pour (\S+)|de (\S+) \(/)?.slice(1).find(Boolean) ?? "";
