"use client";

/** Ce que la relecture de la nuit propose de retenir. Lu dans la Mémoire et dans le chat ; rien n'est retenu sans un geste. */
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { assistantClient, type PropositionCorrection } from "@/services/api/assistant";

export function PropositionsDeCorrection({ propositions }: { propositions: PropositionCorrection[] }) {
  const client = useQueryClient();
  const [erreur, setErreur] = useState("");
  const [enCours, setEnCours] = useState("");
  const repondre = (id: string, accepter: boolean) => {
    setErreur("");
    setEnCours(id);
    assistantClient.repondreProposition(id, accepter).catch((e: Error) => setErreur(e.message))
      .finally(() => { setEnCours(""); void client.invalidateQueries({ queryKey: ["assistant", "corrections"] }); });
  };
  if (!propositions.length) return null;
  return (
    <div className="mb-3">
      <p className="mb-2 text-petit text-hermes-muted">Relevé cette nuit dans tes conversations. Rien n&apos;est retenu sans toi.</p>
      <ul className="space-y-3 text-corps">
        {propositions.map((p) => (
          <li key={p.id} className="border-t border-[var(--line)] pt-2.5 first:border-t-0">
            <p className="text-hermes-text-bright" translate="no">{p.texte}</p>
            <p className="break-words text-petit text-hermes-muted">« {p.citation} »</p>
            <p className="mt-1 flex gap-4">
              <button type="button" disabled={enCours === p.id} className="min-h-10 text-hermes-text-bright underline underline-offset-4" aria-label={`Retenir : ${p.texte}`} onClick={() => repondre(p.id, true)}>Retenir</button>
              <button type="button" disabled={enCours === p.id} className="min-h-10 text-hermes-muted" aria-label={`Écarter : ${p.texte}`} onClick={() => repondre(p.id, false)}>Écarter</button>
            </p>
          </li>
        ))}
      </ul>
      {erreur ? <p role="alert" className="mt-1 text-petit text-[var(--alarm)]">{erreur}</p> : null}
    </div>
  );
}

/** Les consignes relevées la nuit dans les conversations : à valider ici, appliquées ensuite dans toutes. */
export function LeconsDeLaNuit() {
  const { data } = useQuery({ queryKey: ["assistant", "corrections", ""], queryFn: () => assistantClient.corrections(""), retry: false });
  if (!data?.propositions?.length) return null;
  return (
    <section className="mb-6">
      <h3 className="mb-1 text-lu font-semibold text-hermes-text-bright">Consignes à retenir</h3>
      <PropositionsDeCorrection propositions={data.propositions} />
    </section>
  );
}
