"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Etiquette } from "@/components/braise";
import { useMemoryCycle } from "@/hooks/use-api";
import { memoryClient } from "@/services/client";

const MOTIF = { lie_a_l_actuel: "lié au travail en cours", decision_sans_suite: "décision sans suite", dormante: "dormante", a_reverifier: "à revérifier" } as const;

/** « Ça revient » : ce qui mérite qu'on y revienne, calculé par règles (aucun modèle). */
export function CaRevient({ onChoisir }: { onChoisir: (idNoeud: string) => void }) {
  const q = useQuery({ queryKey: ["memory", "rappel"], queryFn: memoryClient.rappel });
  const liste = q.data ?? [];
  if (liste.length === 0) return null;
  return (
    <section className="mb-5 border-b border-[var(--line)] pb-4" aria-label="Ça revient">
      <Etiquette>Ça revient · {liste.length}</Etiquette>
      {liste.map((r) => (
        <button key={r.id} type="button" onClick={() => onChoisir(`memory:long:${r.id}`)}
          className="mt-2 grid w-full grid-cols-[1fr_auto] gap-2 text-left text-petit text-hermes-text hover:text-[var(--ember)]">
          <span translate="no" className="truncate">{r.content}</span>
          <small className="b-mono text-mini text-hermes-dim">{MOTIF[r.motif]} · {r.age_jours} j</small>
        </button>
      ))}
    </section>
  );
}

/** Étoile « Toi » : le profil que l'agent tient dans USER.md, une ligne par entrée avec sa source.
 *  Corriger ou retirer passe par l'écriture de l'agent (verrou, plafond, sauvegarde). */
export function Toi({ onChoisir }: { onChoisir?: (idNoeud: string) => void }) {
  const q = useQuery({ queryKey: ["memory", "toi"], queryFn: memoryClient.toi });
  const ded = useQuery({ queryKey: ["memory", "toi", "deductions"], queryFn: memoryClient.toiDeductions });
  const cycle = useMemoryCycle();
  const [edit, setEdit] = useState<{ index: number; texte: string } | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const lignes = q.data ?? [];
  const deduits = ded.data ?? [];
  if (lignes.length === 0 && deduits.length === 0) return null;
  const agir = (action: () => Promise<unknown>) => {
    setErreur(null);
    cycle.mutate(action, { onSuccess: () => setEdit(null), onError: (e) => setErreur(e instanceof Error ? e.message : "Refusé") });
  };
  return (
    <section className="mb-5 border-b border-[var(--line)] pb-4" aria-label="Toi">
      <Etiquette>Toi · {lignes.length} lignes</Etiquette>
      {lignes.map((l) => (
        <div key={l.index} className="mt-2.5 text-petit">
          {edit?.index === l.index ? (
            <div>
              <textarea aria-label="Corriger cette ligne" rows={3} value={edit.texte}
                onChange={(e) => setEdit({ index: l.index, texte: e.target.value })}
                className="w-full rounded border border-[var(--line)] bg-transparent p-2 text-hermes-text-bright" />
              <div className="mt-1 flex gap-2">
                <Bouton petit variante="p" disabled={cycle.isPending || !edit.texte.trim()}
                  onClick={() => agir(() => memoryClient.toiModifier(l.index, l.texte, edit.texte))}>Enregistrer</Bouton>
                <Bouton petit onClick={() => setEdit(null)}>Annuler</Bouton>
              </div>
            </div>
          ) : (
            <>
              <p translate="no" className="text-hermes-text">{l.texte}</p>
              <div className="flex items-center gap-3">
                <small className="b-mono text-mini text-hermes-dim">{l.source}</small>
                <button type="button" className="b-etiquette !text-mini" onClick={() => setEdit({ index: l.index, texte: l.texte })}>Corriger</button>
                <button type="button" className="b-etiquette !text-mini hover:!text-[var(--alarm)]" disabled={cycle.isPending}
                  onClick={() => { if (window.confirm("Retirer cette ligne du profil de l'agent ?")) agir(() => memoryClient.toiModifier(l.index, l.texte, null)); }}>Retirer</button>
              </div>
            </>
          )}
        </div>
      ))}
      {deduits.length > 0 && (
        <div className="mt-4">
          <Etiquette>Déduit de tes souvenirs · {deduits.length}</Etiquette>
          {deduits.map((d) => (
            <button key={d.id} type="button" onClick={() => onChoisir?.(`memory:long:${d.id}`)}
              className="mt-2 block w-full text-left text-petit text-hermes-text hover:text-[var(--ember)]">
              <span translate="no">{d.texte}</span><small className="b-mono block text-mini text-hermes-dim">{d.source} · déduit, pas écrit par l&apos;agent</small>
            </button>
          ))}
        </div>
      )}
      {erreur && <p role="alert" className="b-mono mt-2 text-mini text-[var(--alarm)]">{erreur}</p>}
    </section>
  );
}
