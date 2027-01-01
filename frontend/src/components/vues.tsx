"use client";

import dynamic from "next/dynamic";

/** Les écrans du Cockpit, chargés à la demande (2026-12-23).
 *
 *  Importés d'un bloc par la coquille, les huit écrans partaient ensemble au premier affichage, galaxie 3D et
 *  canevas du Studio compris, même pour lire l'heure du briefing. Chacun a maintenant son propre morceau.
 *
 *  `ssr: false` : la page est construite une fois puis servie telle quelle. Le Foyer y laissait la date de la
 *  construction (« Dimanche 20 décembre · 17:28 »), React la trouvait différente de l'heure réelle et jetait
 *  tout le rendu (erreur 418 sur les dix-neuf vues). Rien de ce qui dépend de l'instant ne se rend au serveur. */

function Attente() {
  return (
    <div role="status" aria-label="Ouverture de l'écran" className="b-attente">
      <span className="sk" style={{ width: "34%", height: 30 }} />
      <span className="sk" style={{ width: "100%", height: 120 }} />
      <span className="sk" style={{ width: "100%", height: 220 }} />
    </div>
  );
}

const FoyerView = dynamic(() => import("@/features/foyer/foyer-view").then((m) => m.FoyerView), { ssr: false, loading: () => <Attente /> });
const ConversationView = dynamic(() => import("@/features/dialogue/conversation-view").then((m) => m.ConversationView), { ssr: false, loading: () => <Attente /> });
const VoixView = dynamic(() => import("@/features/dialogue/voix-view").then((m) => m.VoixView), { ssr: false, loading: () => <Attente /> });
const AtelierCanevasView = dynamic(() => import("@/features/atelier/atelier-canevas").then((m) => m.AtelierCanevasView), { ssr: false, loading: () => <Attente /> });
const ArsenalView = dynamic(() => import("@/features/arsenal/arsenal-nuee").then((m) => m.ArsenalView), { ssr: false, loading: () => <Attente /> });
const MemoirePage = dynamic(() => import("@/features/memoire/memoire-page").then((m) => m.MemoirePage), { ssr: false, loading: () => <Attente /> });
const StudioCanevasView = dynamic(() => import("@/features/studio/studio-canevas").then((m) => m.StudioCanevasView), { ssr: false, loading: () => <Attente /> });
const GardeView = dynamic(() => import("@/features/garde/garde-view").then((m) => m.GardeView), { ssr: false, loading: () => <Attente /> });

const QuotidienView = dynamic(() => import("@/features/quotidien/quotidien-view").then((m) => m.QuotidienView), { ssr: false, loading: () => <Attente /> });
const ReglagesView = dynamic(() => import("@/features/reglages/reglages-view").then((m) => m.ReglagesView), { ssr: false, loading: () => <Attente /> });

/** Chaque identifiant offert par le rail ou la palette doit résoudre vers un
 *  écran ici. Les anciens identifiants (missions, skills, tools, runtime…)
 *  passent par `ALIAS_VUES` : ils n'ont plus d'entrée propre. */
export const VUES = {
  dashboard: FoyerView,
  quotidien: QuotidienView,
  conversation: ConversationView,
  voice: VoixView,
  // Atelier = la Factory, sur une seule page en canevas (2026-11-14) ; les anciens onglets centrent leur nœud.
  factory: AtelierCanevasView,
  commande: AtelierCanevasView,
  programmes: AtelierCanevasView,
  execution: AtelierCanevasView,
  workspace: AtelierCanevasView,
  // Arsenal = une page en canevas (2026-11-15) ; les anciens onglets centrent leur nœud.
  models: ArsenalView,
  catalogue: ArsenalView,
  roles: ArsenalView,
  bancs: ArsenalView,
  capacites: ArsenalView,
  agents: ArsenalView,
  evolution: ArsenalView,
  neural: MemoirePage,
  studio: StudioCanevasView,
  // Garde : la page unique ; les anciens onglets ouvrent leur tiroir.
  garde: GardeView,
  governance: GardeView,
  security: GardeView,
  validation: GardeView,
  system: GardeView,
  cerveau: GardeView,
  omarchy: GardeView,
  reglages: ReglagesView,
} satisfies Record<string, React.ComponentType>;

const MORCEAUX: Record<string, () => Promise<unknown>> = {
  dashboard: () => import("@/features/foyer/foyer-view"),
  quotidien: () => import("@/features/quotidien/quotidien-view"),
  conversation: () => import("@/features/dialogue/conversation-view"),
  voice: () => import("@/features/dialogue/voix-view"),
  factory: () => import("@/features/atelier/atelier-canevas"),
  models: () => import("@/features/arsenal/arsenal-nuee"),
  neural: () => import("@/features/memoire/memoire-page"),
  studio: () => import("@/features/studio/studio-canevas"),
  garde: () => import("@/features/garde/garde-view"),
  reglages: () => import("@/features/reglages/reglages-view"),
};

/** Au survol ou au focus d'un lieu : le morceau arrive avant le clic, l'écran s'ouvre sans attente. Un échec
 *  réseau ici ne compte pas, l'ouverture refera la demande et dira l'erreur. */
export function prechargerVue(id: string): void {
  void MORCEAUX[id]?.().catch(() => undefined);
}
