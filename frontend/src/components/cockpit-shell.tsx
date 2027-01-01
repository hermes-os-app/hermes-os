"use client";

import { useEffect, useState } from "react";
import { Rail } from "@/components/rail";
import { InstrumentBar } from "@/components/instrument-bar";
import { StatusBar } from "@/components/statusbar";
import { CommandPalette } from "@/components/command-palette";
import { useCockpitStore } from "@/hooks/use-store";
import { useLangue } from "@/hooks/use-langue";
import { usePreferences } from "@/hooks/use-preferences";
import { CenterBoundary } from "@/components/center-boundary";
import { FluxEvenements } from "@/components/flux-evenements";
import { NouvelleVersion } from "@/components/nouvelle-version";
import { NotificationsLegeres } from "@/components/notifications-legeres";
import { useUrlVue } from "@/hooks/use-url-vue";
import { ReconnexionBackend } from "@/components/reconnexion-backend";
import { VUES } from "@/components/vues";
import { ModeRendu } from "@/components/mode-rendu";
import { NAV_GROUPS, navGroupForView } from "@/components/nav-model";
import { bilanClient } from "@/services/api/bilan";

/** The registered view ids, exposed separately so a navigation-coherence
 * test can assert `nav targets ⊆ registry` without importing every Center
 * component (and everything each of them fetches) just to read its keys. */
export const VIEW_IDS: readonly string[] = Object.keys(VUES);

export default function CockpitShell() {
  const { activeView, activeViewParam } = useCockpitStore();
  useUrlVue(VIEW_IDS);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const View = Object.entries(VUES).find(([id]) => id === activeView)?.[1] ?? VUES.dashboard;
  const isConversation = activeView === "conversation";

  // Pour dire dans le bilan de la semaine quels écrans ne servent pas. Un serveur d'avant la route répond 404 : sans effet.
  const ecran = NAV_GROUPS.some((g) => g.items.some((i) => i.id === activeView)) ? activeView : navGroupForView(activeView)?.defaultView ?? activeView;
  useEffect(() => { void bilanClient.ecranOuvert(ecran).catch(() => undefined); }, [ecran]);

  const chargerPreferences = usePreferences((p) => p.charger);
  useEffect(() => chargerPreferences(), [chargerPreferences]);
  useLangue();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="min-h-screen text-hermes-text">
      <a className="b-passer" href="#contenu" onClick={(e) => { e.preventDefault(); document.getElementById("contenu")?.focus(); }}>Aller au contenu</a>
      <Rail onOpenPalette={() => setPaletteOpen(true)} />
      <InstrumentBar onOpenPalette={() => setPaletteOpen(true)} />

      <main
        id="contenu"
        tabIndex={-1}
        className={`h-screen overflow-hidden transition-[margin-left] duration-200 ease-out `}
        style={{
          marginLeft: "var(--rail-w)",
          paddingTop: "var(--bar-h)",
          paddingBottom: "var(--foot-h)",
        }}
      >
        <div className="h-full overflow-y-auto px-6 py-5 2xl:px-8">
          {/* Plus de largeur maximale : sur l'écran 21:9 de la machine
              (3440 px), elle laissait un tiers de l'écran vide. */}
          <div className="h-full w-full">
            <CenterBoundary viewKey={activeView}>
              <div
                key={`${activeView}:${activeViewParam ?? ""}`}
                className={
                  // Seule la conversation gère son propre défilement. La Garde y était restée après sa refonte en page : tout
                  // ce qui dépassait l'écran devenait inaccessible, au téléphone comme en 1920 × 1080 (2026-12-24).
                  isConversation
                    ? "h-full relative overflow-hidden center-enter"
                    : "min-h-full relative center-enter"
                }
              >
                <View />
              </div>
            </CenterBoundary>
          </div>
        </div>
      </main>

      <StatusBar />
      <FluxEvenements />
      <NouvelleVersion />
      <NotificationsLegeres />
      <ReconnexionBackend />
      <ModeRendu />
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}