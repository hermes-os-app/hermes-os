"use client";

import { useState } from "react";
import { ArrowDown, ArrowUp, CornerDownLeft, Pencil, X } from "lucide-react";
import { pluriel } from "@/lib/noms";

/** Un message écrit pendant que l'agent travaille. */
export interface EnFile { id: string; texte: string }

/** La file des messages à venir : relisible, modifiable, ordonnable (2026-12-23).
 *
 *  Un message mis en file partait tel quel, dans l'ordre d'écriture, et rien ne permettait de corriger l'agent en route :
 *  le 21/12 il a travaillé deux fois 13 minutes sur le mauvais projet avant de pouvoir recevoir la correction.
 *  « Corriger maintenant » interrompt le tour et envoie ce message en premier ; ce qui est déjà fait reste fait. */
export function FileAttente({ file, onChange, onMaintenant }: {
  file: EnFile[]; onChange: (f: EnFile[]) => void; onMaintenant: (m: EnFile) => void;
}) {
  const [edition, setEdition] = useState<EnFile | null>(null);
  if (!file.length) return null;
  const deplacer = (i: number, pas: number) => {
    const suite = [...file];
    [suite[i], suite[i + pas]] = [suite[i + pas], suite[i]];
    onChange(suite);
  };
  const valider = () => {
    if (!edition) return;
    onChange(edition.texte.trim() ? file.map((m) => (m.id === edition.id ? edition : m)) : file.filter((m) => m.id !== edition.id));
    setEdition(null);
  };
  return (
    <section aria-label="Messages en attente" data-testid="file-attente" className="chat-file">
      <p className="text-petit text-hermes-muted">{pluriel(file.length, "message envoyé", "messages envoyés")} dès que l&apos;agent a fini</p>
      <ol>
        {file.map((m, i) => (
          <li key={m.id}>
            {edition?.id === m.id ? (
              <textarea autoFocus rows={2} value={edition.texte} aria-label="Modifier le message en attente" onBlur={valider}
                onChange={(e) => setEdition({ ...m, texte: e.target.value })}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); valider(); }
                  if (e.key === "Escape") { e.stopPropagation(); setEdition(null); }
                }} />
            ) : (
              <button type="button" className="texte" onClick={() => setEdition(m)} title="Modifier" translate="no">{m.texte}</button>
            )}
            <span className="gestes">
              <button type="button" onClick={() => onMaintenant(m)} className="maintenant" title="Remettre ce message à l'agent tout de suite, en l'interrompant s'il le faut">
                <CornerDownLeft size={14} aria-hidden /> Corriger maintenant
              </button>
              <button type="button" onClick={() => setEdition(m)} aria-label="Modifier" title="Modifier"><Pencil size={14} aria-hidden /></button>
              {file.length > 1 && <>
                <button type="button" disabled={i === 0} onClick={() => deplacer(i, -1)} aria-label="Monter d'une place" title="Monter d'une place"><ArrowUp size={14} aria-hidden /></button>
                <button type="button" disabled={i === file.length - 1} onClick={() => deplacer(i, 1)} aria-label="Descendre" title="Descendre"><ArrowDown size={14} aria-hidden /></button>
              </>}
              <button type="button" onClick={() => onChange(file.filter((x) => x.id !== m.id))} aria-label="Retirer de la file" title="Retirer"><X size={14} aria-hidden /></button>
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
