"use client";

/**
 * La figure de Jarvis, en fond du fil : la Nuée depuis le 2026-12-24.
 *
 * Elle vient telle quelle de l'application (`mobile/js/figure.js`), chargée par le navigateur et non
 * empaquetée. Deux règles de lisibilité (`braise.css`) : le texte du fil relevé d'un cran (`.zone-jarvis`) et un
 * halo de la couleur du fond autour des lettres, qui laisse la figure bien visible entre elles.
 * Elle montre ce que le tour fait, à partir des mêmes activités que le téléphone.
 */
import { useEffect, useRef, useState } from "react";
import { fondClair } from "@/components/operateur";
import type { Activite } from "./orbe-allures";

type Figure = { poser(activite: string): void; detruire(): void };
const MODULE_FIGURE = "/mobile/js/figure.js";
const SILENCE = () => ({ graves: 0, medium: 0, aigus: 0, parle: false });

export function FondJarvis({ activite, accueil }: { activite: Activite; accueil: boolean }) {
  const cadre = useRef<HTMLDivElement>(null);
  const hote = useRef<HTMLDivElement>(null);
  const vivante = useRef<Figure | null>(null);
  const [clair, setClair] = useState(false);
  // Le module arrive après coup : si Hermes s'est mis à répondre entre-temps, la figure doit partir de là, pas du repos.
  const derniere = useRef(activite);
  derniere.current = activite;

  useEffect(() => {
    let abandon = false;
    const place = hote.current;
    if (cadre.current) setClair(fondClair(getComputedStyle(cadre.current).backgroundColor));
    void import(/* webpackIgnore: true */ MODULE_FIGURE).then(({ figure }) => {
      if (abandon || !place) return;
      vivante.current = figure(place, SILENCE) as Figure;
      vivante.current.poser(derniere.current);
    }).catch(() => { /* porte mobile fermée : le fil reste, sans figure */ });
    return () => {
      abandon = true;
      vivante.current?.detruire();
      vivante.current = null;
      place?.replaceChildren();
    };
  }, []);

  useEffect(() => { vivante.current?.poser(activite); }, [activite]);

  const etat = accueil ? "accueil" : activite === "repos" ? "conversation" : "actif";
  return (
    <div ref={cadre} className="fond-jarvis" data-etat={etat} data-clair={clair ? "oui" : undefined} aria-hidden>
      <div ref={hote} className="fond-jarvis-hote" />
    </div>
  );
}
