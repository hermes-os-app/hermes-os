/**
 * Les états de l'opérateur et leur métadonnée d'affichage.
 *
 * Séparés du dessin : le rendu (3D, repli statique) change, ce contrat ne
 * bouge pas — `use-operateur.ts`, `instrument-bar.tsx`, le Cockpit et le
 * store ne lisent que lui.
 *
 * Une seule table, un état = une animation. Les sept derniers n'existaient
 * pas avant le robot 3D : la compaction du contexte, l'indexation, une
 * évolution, une mise à jour, une routine, une compétence et une délégation
 * se jouaient sous un état voisin, si bien qu'on ne voyait pas *quelle*
 * tâche travaillait.
 */

export type EtatOperateur =
  | "repos"
  | "lancement"
  | "reflexion"
  | "lecture"
  | "ecriture"
  | "verification"
  | "tests"
  | "reussite"
  | "chargement"
  | "debordement"
  | "defaut"
  | "alerte"
  | "decision"
  | "ecoute"
  | "parole"
  | "compaction"
  | "indexation"
  | "evolution"
  | "miseajour"
  | "routine"
  | "competence"
  | "delegation";

/**
 * Les couleurs de l'opérateur — les valeurs SODIUM d'origine, **figées**.
 *
 * Elles ne lisent plus les tokens du thème : le pont Omarchy les réécrit
 * (`--hermes-sodium`, `--hermes-gold`…) et certains thèmes en confondent ou
 * en coupent — sur Osaka Jade le jaune est un vert, et un avertissement
 * vert ne se lit plus comme un avertissement. Une posture se reconnaît à sa
 * couleur : celle-ci ne doit pas suivre le fond d'écran (demande de
 * l'opérateur, 2026-10-22). Alignées sur `app/globals.css` ; le test
 * `operateur.test.ts` le vérifie.
 */
export const TEINTES_OPERATEUR = {
  sodium: "#ff6a26",
  glacier: "#9aa3ad",
  gold: "#ffb03a",
  arc: "#d8b45a",
  alarm: "#ff3b2f",
  muted: "#a8998f",
} as const;

export interface Posture {
  libelle: string;
  /** Une couleur de `TEINTES_OPERATEUR`, figée : jamais un token du thème. */
  teinte: string;
  /** Nom de l'animation de l'état. */
  classe: string;
  /** Durée d'un tour complet de la boucle. */
  cycle: string;
}

export const POSTURES: Record<EtatOperateur, Posture> = {
  repos: { libelle: "Au repos", teinte: TEINTES_OPERATEUR.muted, classe: "repos", cycle: "7.6s" },
  lancement: { libelle: "Tâche lancée", teinte: TEINTES_OPERATEUR.sodium, classe: "lancement", cycle: "2.6s" },
  reflexion: { libelle: "Réflexion", teinte: TEINTES_OPERATEUR.sodium, classe: "reflexion", cycle: "1.7s" },
  lecture: { libelle: "Lecture", teinte: TEINTES_OPERATEUR.glacier, classe: "lecture", cycle: "2.4s" },
  ecriture: { libelle: "Écriture", teinte: TEINTES_OPERATEUR.sodium, classe: "ecriture", cycle: "3.6s" },
  verification: { libelle: "Vérification", teinte: TEINTES_OPERATEUR.gold, classe: "verification", cycle: "3.2s" },
  tests: { libelle: "Tests", teinte: TEINTES_OPERATEUR.sodium, classe: "tests", cycle: "3.6s" },
  reussite: { libelle: "Réussi", teinte: TEINTES_OPERATEUR.arc, classe: "reussite", cycle: "4.2s" },
  chargement: { libelle: "Chargement du modèle", teinte: TEINTES_OPERATEUR.sodium, classe: "chargement", cycle: "4s" },
  debordement: { libelle: "Débordement · chemin CPU", teinte: TEINTES_OPERATEUR.alarm, classe: "debordement", cycle: "2.6s" },
  defaut: { libelle: "Défaut relevé", teinte: TEINTES_OPERATEUR.gold, classe: "defaut", cycle: "1.6s" },
  alerte: { libelle: "Alerte", teinte: TEINTES_OPERATEUR.alarm, classe: "alerte", cycle: "0.62s" },
  decision: { libelle: "Décision attendue", teinte: TEINTES_OPERATEUR.glacier, classe: "decision", cycle: "2.4s" },
  ecoute: { libelle: "À l'écoute", teinte: TEINTES_OPERATEUR.glacier, classe: "ecoute", cycle: "1.8s" },
  parole: { libelle: "Synthèse vocale", teinte: TEINTES_OPERATEUR.sodium, classe: "parole", cycle: "0.62s" },
  compaction: { libelle: "Compaction du contexte", teinte: TEINTES_OPERATEUR.glacier, classe: "compaction", cycle: "4.4s" },
  indexation: { libelle: "Indexation", teinte: TEINTES_OPERATEUR.glacier, classe: "indexation", cycle: "3.2s" },
  evolution: { libelle: "Évolution", teinte: TEINTES_OPERATEUR.arc, classe: "evolution", cycle: "5s" },
  miseajour: { libelle: "Mise à jour", teinte: TEINTES_OPERATEUR.gold, classe: "miseajour", cycle: "3.8s" },
  routine: { libelle: "Routine", teinte: TEINTES_OPERATEUR.sodium, classe: "routine", cycle: "4s" },
  competence: { libelle: "Compétence", teinte: TEINTES_OPERATEUR.arc, classe: "competence", cycle: "3.6s" },
  delegation: { libelle: "Délégation", teinte: TEINTES_OPERATEUR.glacier, classe: "delegation", cycle: "3.2s" },
};

/** Les neuf formes de la Nuée (`mobile/js/figure.js`). */
/** Le signal local du chat pendant que la réponse s'écrit : la Nuée y parle, comme dans Jarvis, au lieu de forger un fichier. */
export const REPONSE_EN_COURS = "réponse en cours";

export type FormeNuee = "repos" | "ecoute" | "reflechit" | "cherche" | "lit" | "forge" | "parle" | "verifie" | "alerte";

/**
 * Ce que chaque état devient en braises. Neuf formes pour vingt-deux états : le libellé, à côté, garde la précision.
 * Le bronze (`verifie`) n'appartient qu'à `reussite` et n'affirme rien de plus que ce libellé : une vérification en cours reste en braises.
 */
export const FORMES_NUEE: Record<EtatOperateur, FormeNuee> = {
  repos: "repos",
  ecoute: "ecoute", decision: "ecoute",
  reflexion: "reflechit", chargement: "reflechit", compaction: "reflechit",
  lecture: "lit", verification: "lit", competence: "lit",
  indexation: "cherche", delegation: "cherche",
  lancement: "forge", ecriture: "forge", tests: "forge", evolution: "forge", miseajour: "forge", routine: "forge",
  parole: "parle",
  reussite: "verifie",
  defaut: "alerte", alerte: "alerte", debordement: "alerte",
};
