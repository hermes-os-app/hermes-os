"use client";

import { create } from "zustand";
import type { SystemEvent } from "@/types/hermes";
import type { MesureSysteme } from "@/types/cockpit";
import type { EtatOperateur } from "@/lib/operateur-etats";
import { appliquerEvenement, REGISTRE_VIDE, type Registre } from "@/lib/operateur-activites";
import { ALIAS_VUES } from "@/components/nav-model";

interface CockpitStore {
  // Navigation
  activeView: string;
  /** Deep-links into a Center's own sub-tab (e.g. Dashboard's "Bus
   *  d'événements" GoTo needs Runtime Center's "Événements" tab, not just
   *  the Center itself). Cleared on every navigation that doesn't specify
   *  one, so a stale sub-tab hint never survives to the next Center. */
  activeViewParam: string | null;
  setActiveView: (view: string, param?: string | null) => void;
  /** Lives in the store rather than in Rail's local state because the
   *  shell, the instrument bar and the status bar all have to offset by
   *  the same rail width; a local useState would leave them out of sync
   *  with whichever one owns the toggle button. Pinned = the rail is
   *  expanded (labels visible, wider) until unpinned; default false
   *  matches the rail's normal narrow-icon-strip state. */
  railPinned: boolean;
  toggleRailPin: () => void;

  // Events
  liveEvents: SystemEvent[];
  addLiveEvent: (event: SystemEvent) => void;
  clearLiveEvents: () => void;

  // Filters
  eventSeverityFilter: string[];
  setEventSeverityFilter: (filter: string[]) => void;
  eventSourceFilter: string[];
  setEventSourceFilter: (filter: string[]) => void;

  // WebSocket
  wsConnected: boolean;
  setWsConnected: (connected: boolean) => void;
  /** La dernière trame `system.metrics` — à part de `liveEvents`. Elle
   *  arrive toutes les 2 s : rangée parmi les événements, elle en occupait
   *  les 200 places en moins de sept minutes, réduisait le « bus » du
   *  Cockpit à une colonne de `system.metrics` et réveillait chaque lecteur
   *  du flux toutes les deux secondes pour rien. */
  mesureSysteme: MesureSysteme | null;
  setMesureSysteme: (m: MesureSysteme) => void;

  // Selection
  selectedMissionId: string | null;
  selectMission: (id: string | null) => void;
  selectedAgentId: string | null;
  selectAgent: (id: string | null) => void;
  /** L'exécution (Mission ou Objectif) ouverte dans la vue d'exécution.
   *  Le store n'est pas persisté : `EspaceExecutions` la recopie dans le
   *  localStorage pour qu'un rechargement rouvre la même exécution au lieu
   *  d'une page vide pendant qu'elle tourne encore côté serveur. */
  selectedExecutionId: string | null;
  selectExecution: (id: string | null) => void;

  /** Ce que l'onglet actif sait faire à l'instant, et que le bus
   *  d'événements ne dira qu'après coup — l'Assistant sait qu'il streame
   *  avant que le moindre `chat.token` ne revienne.
   *
   *  Porté par le store et non par un contexte React parce que l'opérateur
   *  vit dans le shell, hors de l'arbre des Centers : un Center démonté à
   *  la bascule d'onglet emporterait son contexte avec lui.
   *
   *  `expire` est une date absolue plutôt qu'une durée : le shell ne
   *  cadence rien, il compare. */
  /** L'opérateur est-il affiché. Certains préfèrent un écran muet, et une
   *  figure qu'on ne peut pas éteindre finit par être subie plutôt que lue.
   *  Session seulement : rien à restaurer, rien à migrer. */
  operateurVisible: boolean;
  basculerOperateur: () => void;
  operateurLocal: { etat: EtatOperateur; signal: string; expire: number } | null;
  /** Les activités ouvertes de l'opérateur, tenues à l'arrivée de chaque
   *  événement — pas relues dans `liveEvents`, que 200 événements évincent. */
  activitesOperateur: Registre;
  /** Déclare ce que cet onglet fait maintenant. `ttlMs` borne l'affirmation :
   *  passé ce délai, l'opérateur retombe sur ce que disent les événements.
   *  Un onglet qui oublie de se taire ne peut donc pas mentir longtemps. */
  signalerOperateur: (etat: EtatOperateur, signal: string, ttlMs?: number) => void;
  /** Rend la main aux événements immédiatement (fin de flux, par exemple). */
  tairelOperateur: () => void;
}

export const useCockpitStore = create<CockpitStore>((set) => ({
  // Navigation
  activeView: "dashboard",
  activeViewParam: null,
  setActiveView: (view, param) => {
    const alias = ALIAS_VUES[view];
    set(alias
      ? { activeView: alias[0], activeViewParam: alias[1] ?? param ?? null }
      : { activeView: view, activeViewParam: param ?? null });
  },
  // Déplié par défaut depuis la refonte Facette : huit Centers nommés se
  // lisent d'un coup d'œil, huit icônes seules se devinent.
  railPinned: true,
  toggleRailPin: () => set((s) => ({ railPinned: !s.railPinned })),

  // Events
  liveEvents: [],
  addLiveEvent: (event) =>
    set((s) => ({
      liveEvents: [event, ...s.liveEvents].slice(0, 200),
      activitesOperateur: appliquerEvenement(s.activitesOperateur, event, Date.now()),
    })),
  clearLiveEvents: () => set({ liveEvents: [] }),

  // Filters
  eventSeverityFilter: [],
  setEventSeverityFilter: (filter) => set({ eventSeverityFilter: filter }),
  eventSourceFilter: [],
  setEventSourceFilter: (filter) => set({ eventSourceFilter: filter }),

  // WebSocket
  wsConnected: false,
  setWsConnected: (connected) => set({ wsConnected: connected }),
  mesureSysteme: null,
  setMesureSysteme: (m) => set({ mesureSysteme: m }),

  // Selection
  selectedMissionId: null,
  selectMission: (id) => set({ selectedMissionId: id }),
  selectedAgentId: null,
  selectAgent: (id) => set({ selectedAgentId: id }),
  selectedExecutionId: null,
  selectExecution: (id) => set({ selectedExecutionId: id }),

  operateurVisible: true,
  basculerOperateur: () => set((s) => ({ operateurVisible: !s.operateurVisible })),
  operateurLocal: null,
  activitesOperateur: REGISTRE_VIDE,
  signalerOperateur: (etat, signal, ttlMs = 6000) =>
    set({ operateurLocal: { etat, signal, expire: Date.now() + ttlMs } }),
  tairelOperateur: () => set({ operateurLocal: null }),
}));
