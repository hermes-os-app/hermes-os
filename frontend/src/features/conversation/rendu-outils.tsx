"use client";

import { useEffect, useState, type ReactNode } from "react";

import { Essaim, type Forme } from "@/components/braise/essaim";
import { LignesCommentables } from "./commenter-ligne";
import { nomDOutil } from "./orbe-allures";

/**
 * Le rendu d'un appel d'outil réel, par famille (2026-10-08).
 *
 * Jusqu'ici, tout outil autre que la recherche web s'affichait pareil : un
 * nom brut et un bloc de texte. Lire un fichier, en écrire un, lancer des
 * tests ou toucher à Omarchy n'ont pourtant ni le même risque ni la même
 * chose à montrer. Chaque famille a ici sa forme, une ligne de résumé
 * lisible fermée, et le détail à la demande.
 *
 * Depuis le 2026-12-26, plus de boîte colorée par outil : quarante cadres
 * de quatre couleurs criaient plus fort que la réponse. Une ligne, l'essaim
 * qui prend la forme du geste, le verbe, la cible ; seul un échec se colore.
 *
 * Les noms couvrent les deux chemins : les outils de Hermes OS
 * (`workspace_*`, `memory_*`, `verification_*`, `omarchy_*`, chemin direct)
 * et ceux de Hermes Agent par ACP (`read_file`, `write_file`, `patch`,
 * `terminal`… dont le nom est souvent un titre lisible). Rien n'est
 * inventé : sans résultat, l'outil est « en cours » ; le résultat affiché
 * est celui que le backend a rapporté.
 */

export interface AppelOutil {
  name: string;
  arguments: Record<string, unknown>;
  result?: string;
}

type Famille = "lecture" | "ecriture" | "dossier" | "recherche" | "memoire" | "web" | "delegation" | "image" | "savoir"
  | "verification" | "omarchy" | "terminal" | "cockpit" | "autre";

export function familleDe(nom: string): Famille {
  const n = nomDOutil(nom).base;
  if (n.includes("cockpit_")) return "cockpit";
  if (/delegate|subagent/.test(n)) return "delegation";
  if (/^web_|^browser|fetch_url/.test(n)) return "web";
  if (/vision|image|screenshot|capture|^studio_/.test(n)) return "image";
  if (/^skill|^tool_/.test(n)) return "savoir";
  if (/memory|memoire|knowledge|session_search/.test(n)) return "memoire";
  if (n.startsWith("verification_") || n.includes("verify") || n.includes("test")) return "verification";
  if (n.startsWith("omarchy_")) return "omarchy";
  if (n.includes("terminal") || n.includes("execute") || n.includes("process")) return "terminal";
  if (n.includes("write") || n.includes("patch") || n.includes("apply") || n.includes("append")
      || n.includes("edit") || n.includes("delete") || n.includes("move") || n.includes("copy")) return "ecriture";
  if (n.includes("search") || n.includes("grep") || n.includes("find") || n.includes("query")) return "recherche";
  if (n.includes("list") || n.includes("mkdir") || n.includes("stat") || n.includes("exists")) return "dossier";
  if (n.includes("read")) return "lecture";
  return "autre";
}

const FORMES: Record<Famille, Forme> = {
  lecture: "lit", ecriture: "modifie", dossier: "lit", recherche: "cherche", memoire: "memoire", web: "cherche",
  delegation: "delegue", image: "image", savoir: "lit", verification: "fini", omarchy: "execute", terminal: "execute",
  cockpit: "travail", autre: "travail",
};

/** Le verbe pendant, puis après. */
const VERBES: Record<Famille, [string, string]> = {
  lecture: ["Lit", "Lu"], ecriture: ["Modifie", "Modifié"], dossier: ["Parcourt", "Parcouru"], recherche: ["Cherche", "Cherché"],
  memoire: ["Se souvient", "Mémoire"], web: ["Va sur le web", "Vu sur le web"], delegation: ["Confie à un sous-agent", "Fait par un sous-agent"],
  image: ["Travaille une image", "Image"], savoir: ["Se documente", "Documenté"], verification: ["Vérifie", "Vérifié"],
  omarchy: ["Règle Omarchy", "Omarchy"], terminal: ["Exécute", "Exécuté"], cockpit: ["Agit dans Hermes OS", "Hermes OS"], autre: ["Utilise", "Utilisé"],
};

/** Le chemin visé, quel que soit le nom de l'argument. */
export function cheminDe(args: Record<string, unknown>): string {
  for (const cle of ["path", "file_path", "target", "filename", "source"]) {
    const v = args[cle];
    if (typeof v === "string" && v) return v;
  }
  return "";
}

/** Un résultat d'échec, tel que les adaptateurs l'écrivent — jamais deviné
 *  au-delà de ces formes connues. */
function echoue(result: string): boolean {
  return /^(Écriture refusée|Refusé|Introuvable|Tool '.*' failed|Recherche refusée)|n'a PAS pu être vérifiée/.test(result);
}

/** Sur quoi porte le geste. L'agent donne souvent un titre et aucun argument : 115 appels de terminal sur 115 relevés. */
function resume(famille: Famille, entry: AppelOutil): string {
  const { base, detail } = nomDOutil(entry.name);
  const args = entry.arguments;
  const dit = famille === "recherche" ? args.pattern ?? args.query ?? args.regex
    : famille === "memoire" ? args.query ?? args.contenu ?? args.content ?? args.cle
    : famille === "terminal" ? args.command ?? args.cmd
    : famille === "cockpit" ? String(args.action ?? args.domaine ?? "").replace(".", ", ").replace(/_/g, " ")
    : famille === "omarchy" ? base.replace(/^omarchy_/, "").replace(/_/g, " ")
    : undefined;
  const reste = detail.replace(/ \+ (\d+) commands?$/, (_, n) => (n === "1" ? ", et une autre commande" : `, et ${n} autres commandes`));
  const chemin = cheminDe(args), morceaux = chemin.split(/[\\/]/);
  // La fin du chemin dit de quel fichier il s'agit ; le chemin entier est dans le détail.
  const court = morceaux.length > 3 ? morceaux.slice(-2).join("/") : chemin;
  return String(dit || court || reste || base.replace(/_/g, " ")).replace(/\s+/g, " ").slice(0, 160);
}

/** « réfléchit… » en tête de ligne : « Réfléchit ». */
export const enVerbe = (libelle: string): string => {
  const mot = libelle.replace(/…$/, "") || "prépare la réponse";
  return mot[0].toUpperCase() + mot.slice(1);
};

/** Une durée lisible, sans dixième : « 12 s », « 3 min 05 ». */
export function dureeDite(s: number): string {
  const n = Math.round(s);
  return n < 60 ? `${n} s` : `${Math.floor(n / 60)} min ${String(n % 60).padStart(2, "0")}`;
}

/** Le temps passé sur un geste, compté ici tant qu'il a lieu. Un geste relu dans l'historique n'en a pas : rien n'est
 *  inventé pour lui. */
function useDuree(enCours: boolean): number | null {
  const [debut] = useState(() => (enCours ? Date.now() : null));
  const [s, setS] = useState(0);
  useEffect(() => {
    if (!enCours || debut === null) return;
    const compter = () => setS((Date.now() - debut) / 1000);
    const t = setInterval(compter, 1000);
    return () => { clearInterval(t); compter(); };
  }, [enCours, debut]);
  return debut !== null && s >= 1 ? s : null;
}

/** Une ligne de l'essaim : la forme du geste, ce qui se fait, sur quoi, depuis combien de temps. Le détail est dessous. */
export function LigneDeGeste({ forme, verbe, cible = "", enCours, rate = false, apercu, children }: {
  forme: Forme; verbe: string; cible?: string; enCours: boolean; rate?: boolean;
  /** Montré sous la ligne tant que le geste a lieu et que le détail est fermé. */
  apercu?: string;
  children?: ReactNode;
}) {
  const [ouvert, setOuvert] = useState(false);
  const duree = useDuree(enCours);
  const trouvee = cible.search(/, et (une autre commande|\d+ autres commandes)$/), suite = trouvee < 0 ? cible.length : trouvee;
  return (
    <div className="chat-geste" data-etat={enCours ? "cours" : rate ? "rate" : "fait"}>
      <button type="button" onClick={() => setOuvert((v) => !v)} aria-expanded={ouvert} title={cible || undefined}>
        <Essaim forme={rate ? "defaut" : forme} vif={enCours} />
        <b>{verbe}</b>
        {/* Deux textes : la commande reste telle quelle, « , et 7 autres commandes » se traduit. Collés, rien n'était reconnu. */}
        <span className="cible">{cible.slice(0, suite)}{cible.slice(suite)}</span>
        {rate && <span className="echec">échec</span>}
        {duree !== null && <time>{dureeDite(duree)}</time>}
      </button>
      {ouvert ? <div className="detail">{children}</div> : enCours && apercu ? <p className="apercu">{apercu}</p> : null}
    </div>
  );
}

export function RenduOutil({ entry }: { entry: AppelOutil }) {
  const famille = familleDe(entry.name);
  const enCours = entry.result === undefined;
  const rate = !enCours && echoue(entry.result ?? "");
  const contenuEcrit = famille === "ecriture" && typeof entry.arguments.content === "string"
    ? String(entry.arguments.content) : "";
  return (
    <LigneDeGeste forme={FORMES[famille]} verbe={VERBES[famille][enCours || rate ? 0 : 1]} cible={resume(famille, entry)}
      enCours={enCours} rate={rate}>
      <div className="font-mono text-mini text-hermes-dim">{cheminDe(entry.arguments) || entry.name}</div>
      {contenuEcrit && <Bloc titre="Contenu écrit" texte={contenuEcrit} fichier={cheminDe(entry.arguments)} />}
      {famille === "terminal" && typeof entry.arguments.command === "string" && (
        <Bloc titre="Commande" texte={String(entry.arguments.command)} />
      )}
      {entry.result !== undefined && (
        <Bloc titre={famille === "lecture" ? "Contenu lu" : "Résultat"} texte={entry.result}
          diff={/^(---|\+\+\+|@@)/m.test(entry.result)} />
      )}
    </LigneDeGeste>
  );
}

export function Bloc({ titre, texte, diff, fichier }: { titre: string; texte: string; diff?: boolean; fichier?: string }) {
  return (
    <div>
      <div className="mb-0.5 font-mono text-mini libelle text-hermes-dim">{titre}</div>
      <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap rounded border border-hermes-border/50
        bg-hermes-bg-deep/60 px-2 py-1.5 font-mono text-petit leading-relaxed text-hermes-muted">
        {diff || fichier ? <LignesCommentables texte={texte} fichier={fichier} diff={diff} /> : texte}
      </pre>
    </div>
  );
}

/** Les fichiers qu'un tour a écrits, d'après ses appels d'outils réussis —
 *  la seule source : ni texte du modèle, ni supposition. */
export function fichiersProduits(appels: AppelOutil[] | undefined): string[] {
  const chemins = (appels ?? [])
    .filter((a) => familleDe(a.name) === "ecriture" && a.result !== undefined && !echoue(a.result ?? ""))
    .filter((a) => !/delete|supprim/i.test(a.name))
    .map((a) => cheminDe(a.arguments))
    .filter(Boolean);
  return [...new Set(chemins)];
}


const COMPTES: Record<Famille, [string, string]> = {
  lecture: ["lecture", "lectures"], ecriture: ["écriture", "écritures"], dossier: ["dossier parcouru", "dossiers parcourus"],
  web: ["page web", "pages web"], delegation: ["sous-agent", "sous-agents"], image: ["image", "images"], savoir: ["documentation", "documentations"],
  recherche: ["recherche", "recherches"], memoire: ["accès mémoire", "accès mémoire"], verification: ["vérification", "vérifications"],
  omarchy: ["action Omarchy", "actions Omarchy"], cockpit: ["action dans Hermes OS", "actions dans Hermes OS"], terminal: ["commande", "commandes"], autre: ["autre outil", "autres outils"],
};
/** Ce qui reste déplié pendant que l'agent travaille : ce qu'il fait maintenant, et d'où il vient. */
const VISIBLES = 3;

/** Les appels d'outils d'un tour (2026-12-23) : les derniers en clair, les précédents en une phrase.
 *
 *  Un tour de 48 outils repoussait la réponse à plusieurs écrans. Un échec reste toujours visible : c'est lui qu'on cherche. */
export function AppelsOutils({ appels, enCours }: { appels: AppelOutil[]; enCours: boolean }) {
  const [tout, setTout] = useState(false);
  const garde = enCours ? VISIBLES : 0;
  const plies = appels.length > VISIBLES + 1 ? appels.slice(0, appels.length - garde) : [];
  if (!plies.length || tout) {
    return (
      <>
        {tout && <button type="button" onClick={() => setTout(false)} aria-expanded className="chat-gestes-plies">Replier les étapes</button>}
        {appels.map((a, i) => <RenduOutil key={`${a.name}-${i}`} entry={a} />)}
      </>
    );
  }
  const comptes = new Map<Famille, number>();
  for (const a of plies) comptes.set(familleDe(a.name), (comptes.get(familleDe(a.name)) ?? 0) + 1);
  const phrase = [...comptes].sort(([, a], [, b]) => b - a).map(([f, n]) => `${n} ${COMPTES[f][n > 1 ? 1 : 0]}`).join(", ");
  return (
    <>
      <button type="button" onClick={() => setTout(true)} aria-expanded={false} className="chat-gestes-plies">
        <span className="formes" aria-hidden>{[...comptes.keys()].slice(0, 4).map((f) => <Essaim key={f} forme={FORMES[f]} taille={20} />)}</span>
        {phrase}
      </button>
      {plies.filter((a) => a.result !== undefined && echoue(a.result)).map((a, i) => <RenduOutil key={`echec-${i}`} entry={a} />)}
      {appels.slice(plies.length).map((a, i) => <RenduOutil key={`${a.name}-${plies.length + i}`} entry={a} />)}
    </>
  );
}
