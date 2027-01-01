"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Etiquette } from "@/components/braise";
import { useMemoryCycle } from "@/hooks/use-api";
import { memoryClient } from "@/services/client";

const jour = (iso: string | null) => (iso ? iso.slice(0, 10) : "sans date");

/** « À trancher » : deux souvenirs en vigueur qui s'opposent. Garder l'un périme l'autre
 *  (daté, restaurable) ; « Pas une contradiction » les laisse tous deux en vigueur. */
export function ATrancher({ tuile = false }: { tuile?: boolean } = {}) {
  const q = useQuery({ queryKey: ["memory", "contradictions"], queryFn: memoryClient.contradictions });
  const cycle = useMemoryCycle();
  const [etat, setEtat] = useState<string>("");
  const liste = q.data ?? [];
  const chercher = () => {
    setEtat("Recherche en cours (le modèle local peut prendre une minute)…");
    cycle.mutate(() => memoryClient.detecter().then((r) => setEtat(`${r.juges} paire(s) jugée(s), ${r.signales} signalée(s)${r.illisibles ? `, ${r.illisibles} illisible(s)` : ""}`)),
      { onError: () => setEtat("Recherche impossible : le modèle n'a pas répondu") });
  };
  return (
    <section className={tuile ? "" : "mb-5 border-b border-[var(--line)] pb-4"} aria-label="À trancher">
      <div className="flex items-center justify-between">
        {!tuile && <Etiquette>À trancher · {liste.length}</Etiquette>}
        <button type="button" className={tuile ? "surface-lien" : "b-etiquette !text-mini"} disabled={cycle.isPending} onClick={chercher}>Chercher les contradictions</button>
      </div>
      {etat && <p role="status" className="b-mono mt-1 text-mini text-hermes-dim">{etat}</p>}
      {liste.map((c) => (
        <div key={c.id} className="mt-3">
          {c.raison && <p className="mb-1.5 text-petit text-hermes-dim">{c.raison}</p>}
          <div className="grid grid-cols-2 gap-2">
            {[c.a, c.b].map((m, i) => m && (
              <button key={m.id} type="button" disabled={cycle.isPending}
                onClick={() => cycle.mutate(() => memoryClient.trancher(c.id, m.id))}
                className="border border-[var(--line)] p-2 text-left text-petit text-hermes-text hover:border-[var(--ember)]">
                <span translate="no" className="block text-hermes-text-bright">{m.content}</span>
                <small className="b-mono text-mini text-hermes-dim">{jour(m.created_at)}{m.verifie_le ? " · vérifié" : ""}</small>
                <small className="b-mono block text-mini text-[var(--ember)]">Garder {i === 0 ? "A" : "B"}</small>
              </button>
            ))}
          </div>
          <Bouton petit onClick={() => cycle.mutate(() => memoryClient.ecarter(c.id))}>Pas une contradiction</Bouton>
        </div>
      ))}
    </section>
  );
}
