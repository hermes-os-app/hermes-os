"use client";

import { createContext, useContext } from "react";
import { MessageSquarePlus } from "lucide-react";

/** Cite une ligne dans le message en cours d'écriture. Absent hors du chat : les lignes restent alors du texte. */
export const Commenter = createContext<((fichier: string, ligne: string) => void) | null>(null);

/** Ce qui part dans le message : le fichier, la ligne, et la place pour la remarque. */
export const citation = (fichier: string, ligne: string) => `Dans \`${fichier}\`, à la ligne \`${ligne.trim().replace(/`/g, "'")}\` : `;

const TON = (l: string) => l.startsWith("+") && !l.startsWith("+++") ? "text-hermes-green"
  : l.startsWith("-") && !l.startsWith("---") ? "text-hermes-red" : l.startsWith("@@") ? "text-hermes-violet" : "";

/** Un fichier ou ses différences, ligne par ligne : un clic sur une ligne la cite dans le message (2026-12-24).
 *
 *  Pour corriger un détail, il fallait recopier la ligne et nommer le fichier à la main. */
export function LignesCommentables({ texte, fichier = "", diff }: { texte: string; fichier?: string; diff?: boolean }) {
  const commenter = useContext(Commenter);
  let courant = fichier;
  return texte.split("\n").map((l, i) => {
    if (diff && l.startsWith("+++ ")) courant = l.slice(4).replace(/^b\//, "").trim();
    const entete = diff && /^(\+\+\+|---|@@)/.test(l);
    const vise = courant;
    if (!commenter || !vise || entete || !l.trim()) return <span key={i} className={diff ? TON(l) : ""}>{l}{"\n"}</span>;
    const nue = diff ? l.replace(/^[+\- ]/, "") : l;
    return (
      <button key={i} type="button" onClick={() => commenter(vise, nue)} title="Commenter cette ligne"
        className={`group/ligne block w-full whitespace-pre-wrap break-words text-left hover:bg-hermes-amber/10 focus-visible:bg-hermes-amber/10 ${diff ? TON(l) : ""}`}>
        {l}<MessageSquarePlus size={13} aria-hidden className="ml-2 hidden align-[-2px] text-hermes-amber group-hover/ligne:inline group-focus-visible/ligne:inline" />
      </button>
    );
  });
}
