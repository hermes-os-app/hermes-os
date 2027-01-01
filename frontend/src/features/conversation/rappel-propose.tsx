"use client";

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { BellPlus } from "lucide-react";
import { Bouton } from "@/components/braise";
import { quotidienClient } from "@/services/api/quotidien";

/** Une échéance dite dans la conversation : un bouton, sous la réponse. Rien n'est créé sans lui. */
export function RappelPropose({ message }: { message: string }) {
  const [ecarte, setEcarte] = useState(false);
  const { data } = useQuery({ queryKey: ["rappel-propose", message], queryFn: () => quotidienClient.proposerRappel(message), staleTime: Infinity, retry: false });
  const ajouter = useMutation({ mutationFn: quotidienClient.rappel });
  const p = data?.proposition;
  if (!p || ecarte) return null;
  if (ajouter.isSuccess) return <p role="status" className="mt-2 text-corps text-hermes-muted">Rappel posé {p.quand}. Il se retrouve dans Quotidien.</p>;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-[var(--line)] pt-2">
      <BellPlus size={15} aria-hidden className="text-hermes-muted" />
      <span className="min-w-0 flex-1 basis-[200px] text-corps text-hermes-text"><span translate="no">{p.texte}</span>, {p.quand}</span>
      <Bouton petit disabled={ajouter.isPending} onClick={() => ajouter.mutate({ texte: p.texte, echeance: p.echeance })}>Me le rappeler</Bouton>
      <Bouton petit variante="f" onClick={() => setEcarte(true)}>Non merci</Bouton>
      {ajouter.isError && <span role="alert" className="text-corps text-[var(--alarm)]">Le rappel n&apos;a pas pu être posé.</span>}
    </div>
  );
}
