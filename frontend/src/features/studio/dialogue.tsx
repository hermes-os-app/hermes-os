"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Bouton } from "@/components/braise";

/** Les fenêtres ouvertes, la dernière devant : Échap ne ferme qu'elle. */
const OUVERTES: HTMLElement[] = [];

/** Une fenêtre par-dessus le Studio. Portée sur `body` : l'animation d'entrée des écrans laisse un `transform` sur un
 *  parent, qui deviendrait le repère de `fixed`. Échap la ferme, et le clavier y entre. */
export function Dialogue({ titre, large, pied, onFermer, children }: {
  titre: string; large?: boolean; pied?: ReactNode; onFermer: () => void; children: ReactNode;
}) {
  const boite = useRef<HTMLDivElement>(null);
  const fermer = useRef(onFermer);
  fermer.current = onFermer;
  useEffect(() => {
    const avant = document.activeElement as HTMLElement | null;
    const el = boite.current!;
    el.focus();
    OUVERTES.push(el);
    // Écouté sur le document : un bouton qui se désactive rend le focus à la page, et Échap ne faisait plus rien (2026-12-23).
    const touche = (e: KeyboardEvent) => { if (e.key === "Escape" && OUVERTES[OUVERTES.length - 1] === el) { e.stopPropagation(); fermer.current(); } };
    document.addEventListener("keydown", touche, true);
    return () => { document.removeEventListener("keydown", touche, true); OUVERTES.splice(OUVERTES.indexOf(el), 1); avant?.focus?.(); };
  }, []);
  return createPortal(
    <div className="st-voile" onPointerDown={(e) => { if (e.target === e.currentTarget) onFermer(); }}>
      <div ref={boite} role="dialog" aria-modal="true" aria-label={titre} tabIndex={-1} className={`st-dialogue ${large ? "large" : ""}`}>
        <header><h3>{titre}</h3><Bouton petit onClick={onFermer}>Fermer</Bouton></header>
        <div className="st-dialogue-corps">{children}</div>
        {pied && <footer>{pied}</footer>}
      </div>
    </div>, document.body);
}
