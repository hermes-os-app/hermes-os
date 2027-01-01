"use client";

import { useEffect, useState } from "react";
import { History } from "lucide-react";
import { conversationClient } from "@/services/client";
import type { ResumeEtat } from "@/services/conversation-stream";

/** Relecture pendant qu'un résumé tourne : il prend une à deux minutes sur
 *  le CPU, et le badge doit passer à « résumés » sans attendre le tour
 *  suivant. */
const RELECTURE_MS = 10_000;

/** Le passé que le modèle voit (2026-09-28). Le résumé des anciens tours
 *  travaillait sans que rien ne le montre : une conversation résumée et
 *  une conversation coupée se ressemblaient. Rien n'est affiché tant que
 *  toute la conversation tient dans la fenêtre gardée. */
export function ResumeBadge({
  sessionId, etat, onOpen,
}: {
  sessionId: string;
  etat: ResumeEtat;
  onOpen?: () => void;
}) {
  const [courant, setCourant] = useState(etat);
  useEffect(() => setCourant(etat), [etat]);

  useEffect(() => {
    if (!courant.en_cours || !sessionId) return;
    const t = setTimeout(async () => {
      try {
        const res = await conversationClient.context(sessionId);
        if (res.resume) setCourant(res.resume);
      } catch {
        /* le prochain tour rapportera l'état */
      }
    }, RELECTURE_MS);
    return () => clearTimeout(t);
  }, [courant, sessionId]);

  if (!courant.anciens) return null;

  let libelle: string;
  let ton = "text-hermes-dim";
  let detail: string;
  if (courant.en_cours) {
    libelle = "résumé en cours…";
    ton = "text-hermes-cyan";
    detail = `${courant.anciens} anciens messages en cours de résumé (CPU, en arrière-plan)`;
  } else if (courant.tronques) {
    libelle = `${courant.tronques} coupés`;
    ton = "text-hermes-amber";
    detail = `${courant.tronques} anciens messages ne sont plus transmis au modèle : aucun résumé `
      + "n'a pu être produit (service de résumé arrêté ?)";
  } else {
    libelle = `${courant.resumes} résumés`;
    detail = `${courant.resumes} anciens messages résumés, ${courant.gardes} derniers transmis mot pour mot`
      + (courant.en_attente ? `, ${courant.en_attente} en attente du prochain résumé (transmis tels quels)` : "");
  }

  return (
    <button
      type="button"
      onClick={onOpen}
      title={`${detail} — /context pour lire le résumé`}
      className={`flex items-center gap-1 font-mono text-mini tabular-nums ${ton}
        transition-colors hover:text-hermes-cyan`}
    >
      <History size={10} className={courant.en_cours ? "animate-pulse" : ""} />
      {libelle}
    </button>
  );
}
