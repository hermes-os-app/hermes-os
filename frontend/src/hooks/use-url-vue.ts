"use client";

import { useEffect } from "react";
import { useCockpitStore } from "@/hooks/use-store";
import { ALIAS_VUES } from "@/components/nav-model";

/** L'URL porte la vue active et son sous-onglet (méga-prompt §16).
 *
 *  Le store reste l'autorité : cette synchronisation ne fait que le
 *  refléter dans `?vue=…&onglet=…` et le relire. Sans elle, un lien
 *  partagé, un rechargement ou le bouton « Précédent » retombaient tous
 *  sur la Vue d'ensemble — l'historique du navigateur ne voyait qu'une
 *  seule page. */
export function lireVueDepuisUrl(recherche: string): { vue: string; onglet: string | null } | null {
  const params = new URLSearchParams(recherche);
  const vue = params.get("vue");
  if (!vue) return null;
  return { vue, onglet: params.get("onglet") };
}

export function urlPourVue(vue: string, onglet: string | null): string {
  const params = new URLSearchParams();
  params.set("vue", vue);
  if (onglet) params.set("onglet", onglet);
  return `${window.location.pathname}?${params.toString()}`;
}

export function useUrlVue(vuesConnues: readonly string[]) {
  useEffect(() => {
    const appliquer = (): void => {
      const lue = lireVueDepuisUrl(window.location.search);
      if (lue && (vuesConnues.includes(lue.vue) || lue.vue in ALIAS_VUES)) {
        const { activeView, activeViewParam } = useCockpitStore.getState();
        if (lue.vue !== activeView || lue.onglet !== activeViewParam) {
          useCockpitStore.getState().setActiveView(lue.vue, lue.onglet);
        }
        // Une vue fusionnée : l'URL prend le nom canonique, sans ajouter
        // d'entrée d'historique qui ramènerait à l'ancien nom.
        if (lue.vue in ALIAS_VUES) {
          const { activeView, activeViewParam } = useCockpitStore.getState();
          window.history.replaceState(null, "", urlPourVue(activeView, activeViewParam));
        }
      }
    };
    appliquer();

    const desabonner = useCockpitStore.subscribe((etat, avant) => {
      if (etat.activeView === avant.activeView && etat.activeViewParam === avant.activeViewParam) return;
      const cible = urlPourVue(etat.activeView, etat.activeViewParam);
      if (cible !== `${window.location.pathname}${window.location.search}`) {
        window.history.pushState(null, "", cible);
      }
    });
    window.addEventListener("popstate", appliquer);
    return () => {
      desabonner();
      window.removeEventListener("popstate", appliquer);
    };
  }, [vuesConnues]);
}
