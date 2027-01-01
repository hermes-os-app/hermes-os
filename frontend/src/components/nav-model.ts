import {
  LayoutDashboard, MessageSquare, BrainCircuit,
  Database, ShieldCheck, Settings2, MonitorCog,
  AudioLines, Clapperboard, Brain,
  Scale, CheckCircle2,
  Network, Gauge, Factory, CalendarDays, Download,
} from "lucide-react";
import type { ComponentType } from "react";

export type NavItem = {
  id: string;
  label: string;
  icon: ComponentType<{ size?: number; strokeWidth?: number; className?: string }>;
  keywords?: string;
};

export type NavGroup = {
  id: string;
  label: string;
  shortLabel: string;
  ref: string;
  icon: NavItem["icon"];
  description: string;
  defaultView: string;
  items: NavItem[];
};

/** Sept lieux, pas un de plus (refonte « Braise », 2026-10-23).
 *
 *  Un lieu est une intention de l'opérateur ; ses éléments sont les onglets
 *  qui la servent, affichés sous l'en-tête — jamais aussi dans le rail : « pas
 *  de navigation doublonnée ». Chaque identifiant d'élément est un identifiant
 *  de vue ; les anciens (missions, skills, tools, runtime, operations…)
 *  survivent dans `ALIAS_VUES` pour que les liens persistés arrivent au bon
 *  onglet.
 *
 *  Règle d'épure : une fonction utile vit à un seul endroit. L'onglet Missions
 *  et les onglets Code sont supprimés (la Factory prend les petites comme les
 *  longues missions). */
export const NAV_GROUPS: NavGroup[] = [
  {
    id: "foyer", label: "Foyer", shortLabel: "Foyer", ref: "01", icon: LayoutDashboard,
    description: "Ta journée : ce qui t'attend et ce qui tourne.", defaultView: "dashboard",
    items: [
      { id: "dashboard", label: "Foyer", icon: LayoutDashboard, keywords: "accueil overview activité santé attention disques cockpit vue d'ensemble" },
      { id: "quotidien", label: "Quotidien", icon: CalendarDays, keywords: "agenda semaine rendez-vous anniversaire menu repas dîner recette restes courses liste budget famille foyer" },
    ],
  },
  {
    id: "dialogue", label: "Dialogue", shortLabel: "Dialogue", ref: "02", icon: MessageSquare,
    description: "Parler à Hermes, par écrit ou à voix haute.", defaultView: "conversation",
    items: [
      { id: "conversation", label: "Conversation", icon: MessageSquare, keywords: "chat prompt assistant conversation" },
      { id: "voice", label: "Voix", icon: AudioLines, keywords: "voix vocal micro dictee tts stt pocket mot eveil multimodal réglages vocaux" },
    ],
  },
  {
    id: "atelier", label: "Atelier", shortLabel: "Atelier", ref: "03", icon: Factory,
    description: "Faire construire un site, un outil ou un script.", defaultView: "factory",
    items: [
      { id: "factory", label: "Atelier", icon: Factory, keywords: "factory usine chantier canevas travaux bloqués t'attend en cours résultats vitrine file d'attente apprentissage leçons projets commande nouveau travail programme jalons registre historique workspace fichiers aperçu diff fusion essai réel" },
    ],
  },
  {
    id: "arsenal", label: "Arsenal", shortLabel: "Arsenal", ref: "04", icon: Brain,
    description: "Tes modèles : lequel fait quoi, et ce qu'il vaut.", defaultView: "models",
    items: [
      { id: "models", label: "Arsenal", icon: Brain, keywords: "vue d'ensemble modèles flotte llama.cpp vram kv contexte charger décharger fournisseurs cloud openrouter rôles personnalisation affectation recommander réflexion factory benchmark qualification campagne banc classement scores catalogue skills outils mcp connecteurs compétences versioning provenance rollback plugins atlas aegis echo kronos veritas agents registre évolution auto amélioration propositions dérive réglages appris routage shadow trace décision canevas chaîne" },
    ],
  },
  {
    id: "memoire", label: "Mémoire", shortLabel: "Mémoire", ref: "05", icon: Database,
    description: "Ce que Hermes sait de toi et de tes projets.", defaultView: "neural",
    items: [
      // Une seule page depuis le 2026-11-14 ; les anciens sous-onglets en sont les volets (2026-12-24).
      { id: "neural", label: "Mémoire", icon: Network, keywords: "neural core graphe galaxie mémoire spectrographe entités à trancher contradictions rappel quarantaine explorer rag documents recherche provenance vault souvenirs journal activité notes frise obsidian sources export backfill index santé gouvernance conflits mémoire permanente promouvoir" },
    ],
  },
  {
    id: "studio", label: "Studio", shortLabel: "Studio", ref: "06", icon: Clapperboard,
    description: "Créer des images, des voix et des vidéos.", defaultView: "studio",
    items: [
      { id: "studio", label: "Studio", icon: Clapperboard, keywords: "video image comfyui minimax h3 krea film scène plan montage voix off rendu multimédia pipelines assets nuit file" },
    ],
  },
  {
    id: "garde", label: "Garde", shortLabel: "Garde", ref: "07", icon: ShieldCheck,
    description: "Ta sécurité : ce que Hermes a le droit de faire.", defaultView: "garde",
    items: [
      { id: "garde", label: "Garde", icon: ShieldCheck, keywords: "garde aegis approbations accords autonomie égide athéna services ronde bunker arrêt d'urgence" },
    ],
  },
];

export const ALL_NAV_ITEMS: (NavItem & { group: string; groupId: string })[] = NAV_GROUPS.flatMap((group) =>
  group.items.map((item) => ({ ...item, group: group.label, groupId: group.id })),
);

export function navLabel(id: string): string {
  return ALL_NAV_ITEMS.find((item) => item.id === id)?.label ?? id;
}

export function navGroupOf(id: string): string {
  return ALL_NAV_ITEMS.find((item) => item.id === id)?.group ?? "";
}

/** Le lieu d'une vue, y compris celles qui n'ont plus d'entrée au rail (tiroirs de la Garde, nœuds de l'Arsenal
 *  et de l'Atelier). Sans elles, « registre complet » titrait la page « HERMES OS » et n'allumait aucun lieu. */
export function navGroupForView(id: string): NavGroup | undefined {
  const lieu = NAV_GROUPS.find((group) => group.items.some((item) => item.id === id))?.id ?? LIEU_DES_VUES_INTERNES[id];
  return NAV_GROUPS.find((group) => group.id === lieu);
}

/** Raccourcis de la palette vers un *onglet* d'un Center (2026-09-30).
 *
 *  Pas des éléments de navigation : ils n'ajoutent rien au rail ni aux
 *  onglets d'en-tête (« pas de navigation doublonnée »). Ils existent parce
 *  que les mesures du §9.3 Lot A (énergie, MBU, régime, suites reconnues,
 *  routes et économies) étaient livrées, servies… et introuvables :
 *  l'onglet Benchmark vit sous le tableau de flotte, hors de l'écran à
 *  l'ouverture d'Intelligence, et l'opérateur a conclu qu'elles n'étaient
 *  pas visibles. */
export type Raccourci = NavItem & { vue: string; onglet: string | null; group: string; groupId: string };

/** Anciens onglets de la Garde devenus des tiroirs de sa page unique (2026-11-15) : le shell les rend par
 *  `GardeView`, qui ouvre le tiroir correspondant. Ils restent dans la palette par `RACCOURCIS`. */
export const TIROIRS_GARDE = ["governance", "security", "validation", "system", "cerveau", "omarchy"] as const;

/** Une vue qui n'est pas un lieu : elle s'ouvre par le bas du rail et par la palette. */
export const VUES_HORS_LIEUX = ["reglages"] as const;

export const RACCOURCIS: Raccourci[] = [
  { id: "raccourci:reglages", vue: "reglages", onglet: null, label: "Réglages", icon: Settings2, group: "Hermes OS", groupId: "reglages", keywords: "réglages préférences paramètres options thème couleur taille texte animations voix notifications autonomie téléphone mises à jour sauvegardes" },
  { id: "raccourci:registre", vue: "governance", onglet: null, label: "Registre d'Aegis", icon: Scale, group: "Garde", groupId: "garde", keywords: "approbations gouvernance audit policy règles aegis accords décisions" },
  { id: "raccourci:securite", vue: "security", onglet: null, label: "Sécurité · frontière", icon: ShieldCheck, group: "Garde", groupId: "garde", keywords: "aegis permissions frontière appareils mobiles portées protection clés api" },
  { id: "raccourci:validation", vue: "validation", onglet: null, label: "Autonomie et vérification des projets", icon: CheckCircle2, group: "Garde", groupId: "garde", keywords: "autonomie niveaux tests vérification runners preuves qualité" },
  { id: "raccourci:services", vue: "system", onglet: null, label: "Services et sous-systèmes", icon: Settings2, group: "Garde", groupId: "garde", keywords: "santé services systemd redémarrer runtime modèle ressources installation composants dépendances llama-server kv" },
  { id: "raccourci:agent", vue: "cerveau", onglet: null, label: "Hermes Agent", icon: BrainCircuit, group: "Garde", groupId: "garde", keywords: "hermes agent routines briefing sessions acp passerelle gateway mise à jour sauvegarde audit recette tools toolsets bots délégation" },
  { id: "raccourci:omarchy", vue: "omarchy", onglet: null, label: "Omarchy · nuancier et configuration", icon: MonitorCog, group: "Garde", groupId: "garde", keywords: "omarchy thème hyprland shell plugins config nuancier" },
  {
    id: "raccourci:catalogue", vue: "catalogue", onglet: null,
    label: "Catalogue de modèles", icon: Download,
    group: "Arsenal", groupId: "arsenal",
    keywords: "télécharger ajouter installer essayer nouveau modèle hugging face github gguf catalogue",
  },
  {
    id: "raccourci:benchmark", vue: "bancs", onglet: null,
    label: "Bancs d'essai & qualification des modèles", icon: Gauge,
    group: "Arsenal", groupId: "arsenal",
    keywords: "benchmark qualification campagne banc modèles rôles score ifbench bfcl livecodebench agentdojo",
  },
  {
    id: "raccourci:routes", vue: "system", onglet: "routes",
    label: "Routes & économies équivalent cloud", icon: Gauge,
    group: "Garde", groupId: "garde",
    keywords: "openjarvis lot a routes agent modèle économies cloud openrouter coût ttft p50 p95",
  },
];

/** Anciens onglets de l'Arsenal devenus des nœuds de son canevas (2026-11-15) : ils restent des vues que le
 *  shell rend (le canevas centre leur nœud), sans entrée propre dans le rail. Un alias ou un raccourci peut
 *  donc encore les viser. */
export const NOEUDS_ARSENAL = ["catalogue", "roles", "bancs", "capacites", "agents", "evolution"] as const;

/** Anciens onglets de l'Atelier : le canevas centre leur nœud. */
export const NOEUDS_ATELIER = ["commande", "programmes", "execution", "workspace"] as const;

const LIEU_DES_VUES_INTERNES: Readonly<Record<string, string>> = Object.fromEntries([
  ...TIROIRS_GARDE.map((v) => [v, "garde"]),
  ...NOEUDS_ARSENAL.map((v) => [v, "arsenal"]),
  ...NOEUDS_ATELIER.map((v) => [v, "atelier"]),
]);

/** Vues fusionnées dans une autre ou supprimées : un lien, un favori ou un
 *  appel `setActiveView` qui les nomme encore arrive au bon onglet au lieu de
 *  tomber sur une vue qui n'existe plus. */
export const ALIAS_VUES: Readonly<Record<string, readonly [string, string | null]>> = {
  autonomous: ["factory", null],
  missions: ["factory", null],
  code_intelligence: ["conversation", null],
  skills: ["capacites", "skills"],
  tools: ["capacites", "outils"],
  runtime: ["system", null],
  operations: ["factory", null],
  knowledge: ["neural", "savoir"],
  alexandrie: ["neural", "savoir"],
  memory: ["neural", "savoir"],
  journal: ["neural", "journal"],
  sources: ["neural", "machines"],
  sante_memoire: ["neural", "a-toi"],
  policy: ["governance", null],
};
