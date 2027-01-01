"use client";

import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ListOrdered } from "lucide-react";
import { MarkdownMessage } from "./markdown-message";
import { RailPanel } from "./rail-primitives";

/** Lire une réponse et un long fil : la conclusion d'abord, un sommaire, et des gestes sur le passage choisi. */

/** Coupe entre deux paragraphes, jamais au milieu d'un bloc de code : dessiner la moitié d'un bloc casserait les deux morceaux. */
export function separerFinal(contenu: string, debut?: number): { recit: string; final: string } {
  if (!debut || debut <= 0 || debut >= contenu.length) return { recit: "", final: contenu };
  const recit = contenu.slice(0, debut), final = contenu.slice(debut);
  if (!final.trim() || (recit.match(/^\s*```/gm)?.length ?? 0) % 2) return { recit: "", final: contenu };
  return { recit: recit.trim(), final: final.trim() };
}

export function CorpsDeReponse({ contenu, debutFinal }: { contenu: string; debutFinal?: number }) {
  const { recit, final } = separerFinal(contenu, debutFinal);
  return (
    <>
      {recit && (
        <details className="mb-3 text-petit text-hermes-muted">
          <summary className="cursor-pointer hover:text-hermes-text">Ce qu&apos;il a dit en travaillant</summary>
          <div className="mt-2 border-l border-hermes-border pl-4 opacity-80"><MarkdownMessage content={recit} /></div>
        </details>
      )}
      <MarkdownMessage content={final} />
    </>
  );
}

const ECHANGES_MIN = 5;

export function Sommaire({ messages }: { messages: { id: string; role: string; content: string }[] }) {
  const questions = messages.filter((m) => m.role === "user");
  if (questions.length < ECHANGES_MIN) return null;
  return (
    <RailPanel title="Dans cette conversation" icon={<ListOrdered size={14} />}>
      <ol className="max-h-64 space-y-1 overflow-y-auto text-petit">
        {questions.map((q) => (
          <li key={q.id}>
            <button type="button" className="line-clamp-2 w-full text-left text-hermes-muted hover:text-hermes-text"
              onClick={() => document.getElementById(`msg-${q.id}`)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
              {q.content.replace(/\s+/g, " ").slice(0, 120)}
            </button>
          </li>
        ))}
      </ol>
    </RailPanel>
  );
}

const GESTES: { nom: string; demande?: string }[] = [
  { nom: "Expliquer", demande: "Explique ce passage plus simplement :" },
  { nom: "Raccourcir", demande: "Réécris ce passage en plus court, sans rien perdre d'important :" },
  { nom: "Vérifier", demande: "Vérifie ce passage et dis-moi ce qui le prouve ou le contredit :" },
  { nom: "Citer" },
];
export const citer = (passage: string) => passage.trim().split("\n").map((l) => `> ${l}`).join("\n");

/** Une barre au-dessus du texte sélectionné dans une réponse. Au clavier, elle suit la sélection et s'atteint par Tab. */
export function PassageSelectionne({ zone, onDemander, onCiter }: {
  zone: React.RefObject<HTMLElement | null>; onDemander: (texte: string) => void; onCiter: (texte: string) => void;
}) {
  const [choix, setChoix] = useState<{ texte: string; x: number; y: number } | null>(null);
  useEffect(() => {
    let minuteur = 0;
    const lire = () => {
      const s = window.getSelection();
      const texte = s?.toString().trim() ?? "";
      const noeud = s?.anchorNode instanceof Element ? s.anchorNode : s?.anchorNode?.parentElement;
      if (!s || !s.rangeCount || texte.length < 3 || !noeud?.closest(".hermes-md") || !zone.current?.contains(noeud)) { setChoix(null); return; }
      const r = s.getRangeAt(0).getBoundingClientRect();
      setChoix({ texte: texte.slice(0, 4000), x: Math.min(Math.max(r.left + r.width / 2, 170), window.innerWidth - 170), y: Math.max(r.top - 44, 8) });
    };
    // Après un court repos : pendant qu'on étire la sélection, une barre qui saute gêne la main.
    const attendre = () => { window.clearTimeout(minuteur); minuteur = window.setTimeout(lire, 250); };
    const cacher = () => setChoix(null);
    const conteneur = zone.current;
    document.addEventListener("selectionchange", attendre);
    conteneur?.addEventListener("scroll", cacher, { passive: true });
    return () => { window.clearTimeout(minuteur); document.removeEventListener("selectionchange", attendre); conteneur?.removeEventListener("scroll", cacher); };
  }, [zone]);
  if (!choix) return null;
  const agir = (demande?: string) => {
    if (demande) onDemander(`${demande}\n\n${citer(choix.texte)}`); else onCiter(`${citer(choix.texte)}\n\n`);
    window.getSelection()?.removeAllRanges();
    setChoix(null);
  };
  // Dans `body` : l'animation des pages transforme leur conteneur, et « fixed » s'y mesure alors depuis lui, pas depuis l'écran.
  return createPortal(
    <div role="toolbar" aria-label="Agir sur ce passage" style={{ left: choix.x, top: choix.y }}
      className="fixed z-40 flex -translate-x-1/2 overflow-hidden rounded-lg border border-hermes-border bg-hermes-surface text-petit shadow-lg">
      {GESTES.map((g) => (
        <button key={g.nom} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => agir(g.demande)}
          className="px-3 py-2 text-hermes-text hover:bg-hermes-elevated hover:text-hermes-cyan">{g.nom}</button>
      ))}
    </div>, document.body);
}
