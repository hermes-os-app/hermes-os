"use client";

import { useEffect, useRef, useState } from "react";
import { usePreferences } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import { toucheRail } from "@/components/rail-touches";
import { NAV_GROUPS, navGroupForView } from "@/components/nav-model";
import { NueeRail } from "@/components/braise/nuee-rail";
import { prechargerVue } from "@/components/vues";
import { useApprovals, useCockpitOverview, useStudioNight } from "@/hooks/use-api";
import { aMettreAJour, useMaj } from "@/features/system/mises-a-jour";
import { nomModele, pluriel } from "@/lib/noms";
import { useTravauxModeles } from "@/hooks/use-travaux-modeles";

const CLE_REPLI = "hermes.rail.replie";

/** Le rail, en terminal : les sept lieux et les réglages, chacun derrière sa touche. Les onglets d'un lieu vivent dans la
 *  barre du haut, jamais ici, « pas de
 *  navigation doublonnée ».
 *
 *  Une pastille chiffrée = quelque chose t'attend ou tourne, dit au survol et au lecteur d'écran. Un point sans
 *  chiffre = une information qui ne presse pas (une mise à jour) : l'avis flottant qui la portait recouvrait la
 *  carte du canevas et le bas des colonnes (2026-12-23). */
export function Rail({ onOpenPalette }: { onOpenPalette: () => void }) {
  const { activeView, setActiveView } = useCockpitStore();
  const actif = navGroupForView(activeView)?.id;
  const { mode, regler } = usePreferences();
  const simple = mode === "simple";
  const { data: situation } = useCockpitOverview();
  const { data: accords } = useApprovals();
  const { data: nuit } = useStudioNight();
  const { data: maj } = useMaj();

  const travaux = situation?.compte?.actives ?? 0;
  const attente = (accords ?? []).filter((a) => a.status === "pending" && !a.expired).length;
  const majs = aMettreAJour(maj).length;
  const modeles = useTravauxModeles();
  const auTravail = (lieu: string) => modeles.find((t) => t.lieu === lieu && (t.etat === "calcule" || t.etat === "attend"));
  const signaux: Record<string, { n?: number; dit: string } | undefined> = {
    atelier: travaux ? { n: travaux, dit: `${pluriel(travaux, "travail en cours", "travaux en cours")}` } : undefined,
    studio: nuit?.en_cours ? { dit: "un rendu en cours" } : undefined,
    garde: attente
      ? { n: attente, dit: pluriel(attente, "accord attendu", "accords attendus") }
      : majs ? { dit: pluriel(majs, "mise à jour disponible", "mises à jour disponibles") } : undefined,
  };

  const [replie, setReplie] = useState(false);
  useEffect(() => { try { setReplie(localStorage.getItem(CLE_REPLI) === "1"); } catch { /* stockage refusé : barre ouverte */ } }, []);
  useEffect(() => { document.documentElement.toggleAttribute("data-rail-replie", replie); }, [replie]);
  const plier = () => {
    try { localStorage.setItem(CLE_REPLI, replie ? "0" : "1"); } catch { /* le choix ne vaut que pour cette page */ }
    setReplie(!replie);
  };

  const touches = useRef<(e: KeyboardEvent) => void>(() => undefined);
  useEffect(() => {
    touches.current = (e) => {
      if (e.defaultPrevented || e.repeat) return;
      const voulu = toucheRail(e);
      if (typeof voulu === "number") setActiveView(NAV_GROUPS[voulu - 1].defaultView);
      else if (voulu === "reglages") setActiveView("reglages");
      else if (voulu === "replier") plier();
      // L'Arsenal a sa propre recherche sur cette touche (arsenal-nuee.tsx).
      else if (voulu === "chercher" && activeView !== "models") onOpenPalette();
      else return;
      e.preventDefault();
    };
  });
  useEffect(() => {
    const touche = (e: KeyboardEvent) => touches.current(e);
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  }, []);

  // Au téléphone la barre défile : le lieu ouvert doit rester sous les yeux.
  const barre = useRef<HTMLElement>(null);
  useEffect(() => {
    const b = barre.current;
    const ici = b?.querySelector<HTMLElement>("[aria-current=page]");
    if (b && ici && b.scrollWidth > b.clientWidth) b.scrollLeft = ici.offsetLeft - (b.clientWidth - ici.offsetWidth) / 2;
  }, [activeView]);

  return (
    <aside className="b-rail" aria-label="Lieux" ref={barre}>
      <button onClick={plier} aria-expanded={!replie} aria-label={replie ? "Déplier la barre des lieux" : "Replier la barre des lieux"}
        title={`${replie ? "Déplier" : "Replier"} (touche b)`} className={`b-sceau ${travaux || nuit?.en_cours || modeles.some((t) => t.etat === "calcule") ? "vif" : ""}`}>
        {replie ? "H" : "Hermes"}<i aria-hidden="true" />{replie ? null : "OS"}
      </button>
      <nav aria-label={simple ? "Les lieux" : "Les sept lieux"} className="b-lieux">
        {NAV_GROUPS.map((groupe, rang) => {
          // Replié, pas retiré : la recherche et la touche du lieu l'ouvrent, et il se montre tant qu'on y est.
          if (simple && groupe.id === "arsenal" && actif !== "arsenal") return null;
          const modele = auTravail(groupe.id);
          // Un modèle au travail se voit devant tous les lieux, pas seulement l'Atelier et le Studio (2026-12-26).
          const s = signaux[groupe.id] ?? (modele && { dit: `${modele.nom.toLowerCase()}, ${nomModele(modele.modele)} ${modele.etat === "attend" ? "attend la carte" : "au travail"}` });
          const tourne = groupe.id !== "garde" || (!attente && Boolean(modele));
          return (
            <button
              key={groupe.id}
              onClick={() => setActiveView(groupe.defaultView)}
              onPointerEnter={() => prechargerVue(groupe.defaultView)}
              onFocus={() => prechargerVue(groupe.defaultView)}
              aria-label={s ? `${groupe.label}, ${s.dit}` : groupe.label}
              aria-current={actif === groupe.id ? "page" : undefined}
              title={s ? `${groupe.description} (${s.dit})` : groupe.description}
              className={`b-lieu ${actif === groupe.id ? "actif" : ""}`}
            >
              <u aria-hidden="true">{rang + 1}</u>
              <span>{replie ? groupe.label.slice(0, 3) : groupe.label}</span>
              {s ? <i className={`badge ${tourne ? "vif" : ""}`} aria-hidden="true">{s.n ?? (tourne ? "" : "•")}</i> : null}
            </button>
          );
        })}
      </nav>
      <NueeRail travaux={modeles} />
      <div className="bas">
        {simple ? (
          <button onClick={() => regler({ mode: "complet" })} className="b-lieu" title="Montrer l'Arsenal, les mesures et le détail de la Garde">
            <u aria-hidden="true">+</u><span>{replie ? "+" : "Mode complet"}</span>
          </button>
        ) : null}
        <button onClick={() => setActiveView("reglages")} onPointerEnter={() => prechargerVue("reglages")}
          aria-current={activeView === "reglages" ? "page" : undefined}
          aria-label="Réglages" title="Apparence, voix, notifications, autonomie, sauvegardes" className={`b-lieu ${activeView === "reglages" ? "actif" : ""}`}>
          <u aria-hidden="true">,</u>
          <span>{replie ? "Rég" : "Réglages"}</span>
        </button>
      </div>
    </aside>
  );
}
