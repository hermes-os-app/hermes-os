/**
 * Le plan de contrôle de l'Assistant (2026-10-08).
 *
 * « Stop », « silence », « répète », « autorise »… ne sont pas des
 * questions pour le modèle : les envoyer au LLM coûtait un tour entier
 * pour obtenir, au mieux, une phrase d'acquiescement — et « autorise »
 * envoyé comme message n'autorisait rien du tout. Ces commandes sont
 * reconnues ici, localement, et exécutées par l'interface.
 *
 * La reconnaissance est **stricte et déterministe** : l'énoncé entier doit
 * être une des formes listées (à une politesse près). « Oui », « vas-y »
 * ou « d'accord » ne sont pas des autorisations : un acquiescement dit à
 * la volée n'approuve rien. Ambiguïté = aucune action ; l'énoncé part
 * alors au modèle comme n'importe quelle phrase.
 *
 * Les mêmes commandes s'écrivent au clavier sous forme de slash
 * (`/stop`, `/autorise`…) : un mot tapé seul reste un message.
 */

import type { ModeVocal } from "@/services/client";
export type { ModeVocal };

export type CommandeControle =
  | { genre: "stop" }
  | { genre: "silence" }
  | { genre: "repete" }
  | { genre: "continue" }
  | { genre: "autorise" }
  | { genre: "refuse" }
  | { genre: "mode"; mode: ModeVocal }
  | { genre: "debit"; sens: "plus_lent" | "plus_vite" }
  | { genre: "mission" };

/** L'énoncé ramené à sa forme comparable : minuscules, sans accents ni
 *  ponctuation, sans l'apostrophe des élisions. */
export function normaliser(texte: string): string {
  return texte
    .toLowerCase()
    .normalize("NFD").replace(/[̀-ͯ]/g, "")
    .replace(/['’-]/g, " ")
    .replace(/[^a-z0-9 ]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** Ce qui entoure une commande sans en changer le sens. */
const APPELS = /^(ok |hey |dis |eh )?hermes /;
const POLITESSES = / (s il te plait|s il vous plait|stp|svp|merci)$/;

const FORMES: [string[], CommandeControle][] = [
  [["stop", "stoppe", "arrete", "arrete toi", "arrete tout", "annule", "interromps", "interrompre"],
    { genre: "stop" }],
  [["silence", "tais toi", "taisez vous", "chut"], { genre: "silence" }],
  [["repete", "repeter", "redis", "redis le", "repete ca", "tu peux repeter", "encore une fois"],
    { genre: "repete" }],
  [["continue", "continuer", "poursuis", "reprends la lecture", "continue la lecture"],
    { genre: "continue" }],
  [["autorise", "autoriser", "j autorise", "oui autorise", "accorde", "j accorde", "approuve",
    "j approuve", "autorise l action"], { genre: "autorise" }],
  [["refuse", "refuser", "je refuse", "non refuse", "rejette", "n autorise pas", "refuse l action"],
    { genre: "refuse" }],
  [["mode silencieux", "muet", "sourdine", "coupe la voix", "ne parle plus"],
    { genre: "mode", mode: "silencieux" }],
  [["mode vocal", "reponses vocales", "reactive la voix", "parle moi", "remets la voix"],
    { genre: "mode", mode: "reponses" }],
  [["mains libres", "mode mains libres", "conversation vocale"],
    { genre: "mode", mode: "mains_libres" }],
  [["parle plus lentement", "plus lentement", "moins vite", "ralentis", "parle moins vite"],
    { genre: "debit", sens: "plus_lent" }],
  [["parle plus vite", "plus vite", "accelere", "parle plus rapidement", "plus rapidement"],
    { genre: "debit", sens: "plus_vite" }],
  [["convertis en mission", "convertir en mission", "fais en une mission", "transforme en mission",
    "lance une mission"], { genre: "mission" }],
];

const TABLE = new Map<string, CommandeControle>();
for (const [formes, commande] of FORMES) for (const f of formes) TABLE.set(f, commande);

/** La commande de contrôle que l'énoncé entier exprime, ou `null`. */
export function reconnaitre(enonce: string): CommandeControle | null {
  let n = normaliser(enonce);
  n = n.replace(APPELS, "").replace(POLITESSES, "").trim();
  return TABLE.get(n) ?? null;
}

/** Le même plan, au clavier : `/stop`, `/autorise`… Un mot tapé sans
 *  barre oblique reste un message pour le modèle. */
const SLASH: Record<string, CommandeControle> = {
  "/stop": { genre: "stop" },
  "/silence": { genre: "silence" },
  "/repete": { genre: "repete" },
  "/continue": { genre: "continue" },
  "/autorise": { genre: "autorise" },
  "/refuse": { genre: "refuse" },
  "/muet": { genre: "mode", mode: "silencieux" },
  "/voix": { genre: "mode", mode: "reponses" },
  "/mainslibres": { genre: "mode", mode: "mains_libres" },
  "/lent": { genre: "debit", sens: "plus_lent" },
  "/vite": { genre: "debit", sens: "plus_vite" },
  "/mission": { genre: "mission" },
};

export function reconnaitreSlash(texte: string): CommandeControle | null {
  return SLASH[normaliserSlash(texte)] ?? null;
}

function normaliserSlash(texte: string): string {
  const t = texte.trim().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  return t.startsWith("/") ? t.replace(/\s+/g, "") : "";
}

/** Pour le menu des commandes : la forme écrite et ce qu'elle fait. */
export const COMMANDES_SLASH: { cmd: string; description: string }[] = [
  { cmd: "/stop", description: "Arrête le tour en cours et la voix" },
  { cmd: "/silence", description: "Coupe la voix, le tour continue" },
  { cmd: "/repete", description: "Relit la dernière réponse" },
  { cmd: "/continue", description: "Reprend la lecture coupée" },
  { cmd: "/autorise", description: "Accorde l'action en attente (une seule à la fois)" },
  { cmd: "/refuse", description: "Refuse l'action en attente" },
  { cmd: "/muet", description: "Mode silencieux" },
  { cmd: "/voix", description: "Réponses lues à voix haute" },
  { cmd: "/mainslibres", description: "Conversation vocale mains libres" },
  { cmd: "/lent", description: "Voix plus lente" },
  { cmd: "/vite", description: "Voix plus rapide" },
  { cmd: "/mission", description: "Convertir la dernière demande en mission" },
];
