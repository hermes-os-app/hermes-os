"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, Square, X } from "lucide-react";
import { assistantClient, raisonDuRefus, type EchangeAparte } from "@/services/api/assistant";
import { MarkdownMessage } from "./markdown-message";

/**
 * La discussion d'à côté (`/btw`, `/aparte`) : LFM3 y répond sur le processeur pendant que le modèle de la carte continue.
 * Elle vit dans cette page et nulle part ailleurs : fermer le volet la garde, recharger la page l'efface.
 */
const fils = new Map<string, EchangeAparte[]>();

export function Aparte({ sessionId, demande, onFermer, onCiter, onAuGrand }: {
  sessionId: string; demande: { question: string; n: number }; onFermer: () => void;
  onCiter: (texte: string) => void; onAuGrand: (question: string) => void;
}) {
  const [echanges, setEchanges] = useState<EchangeAparte[]>(() => fils.get(sessionId) ?? []);
  const [enCours, setEnCours] = useState<string | null>(null);
  const [erreur, setErreur] = useState("");
  const [saisie, setSaisie] = useState("");
  const arret = useRef<AbortController | null>(null);
  const bas = useRef<HTMLDivElement>(null);
  const champ = useRef<HTMLTextAreaElement>(null);

  const poser = useCallback(async (brute: string) => {
    const question = brute.trim();
    if (!question || arret.current) return;
    const avant = fils.get(sessionId) ?? [];
    const garder = (l: EchangeAparte[]) => { fils.set(sessionId, l); setEchanges(l); };
    garder([...avant, { role: "user", content: question }]);
    setSaisie(""); setErreur(""); setEnCours("");
    const c = new AbortController();
    arret.current = c;
    let recu = "";
    try {
      await assistantClient.aparte(sessionId, question, avant, (t) => { recu += t; if (!c.signal.aborted) setEnCours(recu); }, c.signal);
    } catch (e) {
      if (!c.signal.aborted) setErreur(raisonDuRefus(e));
    }
    // Arrêtée en route, la partie écrite reste : elle peut suffire.
    if (recu.trim()) garder([...avant, { role: "user", content: question }, { role: "assistant", content: recu.trim() }]);
    if (arret.current === c) arret.current = null;
    setEnCours(null);
  }, [sessionId]);

  const poserRef = useRef(poser);
  poserRef.current = poser;
  const faite = useRef(0);
  useEffect(() => {
    if (demande.question && faite.current !== demande.n) { faite.current = demande.n; void poserRef.current(demande.question); }
    champ.current?.focus();
  }, [demande]);
  useEffect(() => { bas.current?.scrollIntoView?.({ block: "end" }); }, [echanges, enCours]);
  useEffect(() => () => { arret.current?.abort(); }, []);

  const derniereQuestion = [...echanges].reverse().find((e) => e.role === "user")?.content ?? "";
  const occupe = enCours !== null;
  return (
    <aside aria-label="Chat parallèle" onKeyDown={(e) => { if (e.key === "Escape") onFermer(); }}
      className="chat-panneau chat-aparte flex max-lg:fixed max-lg:inset-0 max-lg:z-40 max-lg:w-full max-lg:bg-hermes-bg-deep max-lg:px-4 max-lg:pb-[max(12px,env(safe-area-inset-bottom))] max-lg:pt-[max(12px,env(safe-area-inset-top))]">
      <header className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h2 className="text-corps font-semibold text-hermes-text-bright">Chat parallèle</h2>
          <p className="text-petit text-hermes-dim">Petit modèle, sur le processeur : rapide, mais il peut se tromper. Rien n&apos;entre dans la conversation.</p>
        </div>
        <button type="button" onClick={onFermer} aria-label="Fermer le chat parallèle"
          className="grid min-h-[44px] min-w-[44px] place-items-center text-hermes-muted hover:text-hermes-text"><X size={18} aria-hidden /></button>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto" aria-live="polite">
        {echanges.length === 0 && !occupe && (
          <p className="text-petit text-hermes-muted">Une question en passant : une définition, une traduction, une phrase à reformuler, un détail de la conversation.</p>
        )}
        {echanges.map((e, i) => e.role === "user" ? (
          <p key={i} className="whitespace-pre-wrap break-words border-r-2 border-hermes-border pr-3 text-right text-corps text-hermes-text" translate="no">{e.content}</p>
        ) : (
          <div key={i} className="text-corps">
            <MarkdownMessage content={e.content} />
            <button type="button" onClick={() => onCiter(e.content)}
              className="mt-1 min-h-[32px] text-petit text-hermes-muted hover:text-hermes-text hover:underline">Ajouter à la conversation</button>
          </div>
        ))}
        {occupe && (enCours ? <div className="text-corps"><MarkdownMessage content={enCours} /></div>
          : <p className="text-petit text-hermes-dim">Il lit ta question…</p>)}
        {erreur && <p role="alert" className="text-petit text-hermes-amber">{erreur}</p>}
        <div ref={bas} />
      </div>

      {derniereQuestion && !occupe && (
        <button type="button" onClick={() => onAuGrand(derniereQuestion)}
          className="min-h-[32px] self-start text-petit text-hermes-cyan hover:underline">Demander au grand modèle</button>
      )}
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); void poser(saisie); }}>
        <textarea ref={champ} value={saisie} rows={2} aria-label="Ta question au petit modèle" placeholder="Une question en passant…"
          onChange={(e) => setSaisie(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void poser(saisie); } }}
          className="min-w-0 flex-1 resize-none border border-hermes-border bg-hermes-surface px-3 py-2 text-corps text-hermes-text outline-none focus:border-hermes-cyan" />
        {occupe ? (
          <button type="button" onClick={() => arret.current?.abort()} aria-label="Arrêter la réponse"
            className="grid min-h-[44px] min-w-[44px] place-items-center text-hermes-text"><Square size={16} aria-hidden /></button>
        ) : (
          <button type="submit" disabled={!saisie.trim()} aria-label="Poser la question"
            className="grid min-h-[44px] min-w-[44px] place-items-center text-hermes-cyan disabled:text-hermes-dim"><ArrowUp size={18} aria-hidden /></button>
        )}
      </form>
    </aside>
  );
}
