"use client";

import { useEffect, useMemo, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useWebSocket } from "@/hooks/use-websocket";
import { useCockpitStore } from "@/hooks/use-store";
import { clesPourSujet, creerRegroupeur } from "@/lib/cockpit/invalidations";
import type { SystemEvent } from "@/types/hermes";
import type { MesureSysteme } from "@/types/cockpit";

/**
 * La seule souscription au bus d'événements (HOS-182).
 *
 * Le store portait `liveEvents`, `addLiveEvent` et `wsConnected` depuis le
 * début — et **rien ne les alimentait**. `addLiveEvent` n'était appelé que
 * par les tests. Conséquences visibles, et qui étaient là depuis
 * longtemps : le compteur `EVT` de la barre d'état affichait `0` en
 * permanence, et sa ligne d'événement disait « Aucun événement reçu » quoi
 * qu'il arrive. Le Dashboard, lui, ouvrait sa propre socket dans son coin.
 *
 * Ce composant ne rend rien. Il est monté une fois par le shell, hors de
 * l'arbre des Centers, et pousse dans le store ce qui arrive. Trois
 * surfaces s'en servent désormais — la barre d'état, le Dashboard et
 * l'opérateur — pour une seule connexion au lieu d'une par consommateur.
 *
 * Monté inconditionnellement, et c'est le point : l'opérateur n'apparaît
 * que sur certains onglets, mais le flux doit continuer d'arriver quand on
 * regarde ailleurs, sinon la posture affichée à l'arrivée sur l'onglet
 * serait celle d'un système qu'on vient de cesser d'écouter.
 *
 * Deux aiguillages depuis le 2026-10-08 :
 * * `system.metrics` va dans `mesureSysteme`, pas dans le flux — voir le
 *   store ;
 * * chaque autre sujet invalide les lectures qu'il rend périmées
 *   (`lib/cockpit/invalidations.ts`), regroupées par seconde.
 */
export function FluxEvenements() {
  const addLiveEvent = useCockpitStore((s) => s.addLiveEvent);
  const setWsConnected = useCockpitStore((s) => s.setWsConnected);
  const setMesureSysteme = useCockpitStore((s) => s.setMesureSysteme);
  const qc = useQueryClient();

  const regroupeur = useMemo(
    () => creerRegroupeur((cle) => qc.invalidateQueries({ queryKey: cle })),
    [qc],
  );
  useEffect(() => () => regroupeur.arreter(), [regroupeur]);

  const themeVu = useRef<string | null>(null);

  const { connected } = useWebSocket({
    onEvent: (e: SystemEvent) => {
      if (e.type === "system.metrics") {
        // Fenêtre cachée : personne ne regarde, deux rendus par seconde n'apprennent rien.
        if (document.hidden) return;
        const { ressources, puissance, theme, ...mesure } = e.payload as MesureSysteme & { ressources?: unknown; puissance?: unknown; theme?: string };
        setMesureSysteme({ ...mesure, recu_le: e.timestamp });
        if (ressources) qc.setQueryData(["runtime", "resources", "pouls"], ressources);
        if (puissance) qc.setQueryData(["system", "puissance"], puissance);
        if (theme !== undefined && theme !== themeVu.current) {
          if (themeVu.current !== null) void qc.invalidateQueries({ queryKey: ["omarchy", "theme"] });
          themeVu.current = theme;
        }
        return;
      }
      addLiveEvent(e);
      regroupeur.signaler(clesPourSujet(e.type));
    },
  });

  useEffect(() => {
    setWsConnected(connected);
  }, [connected, setWsConnected]);

  return null;
}
