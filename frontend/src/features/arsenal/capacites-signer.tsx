"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { skillsClient } from "@/services/client";
import { messageErreur } from "./capacites-pieces";

const SUITE: Record<string, string> = {
  signees: "C'est signé.",
  approbation_requise: "Rien n'est signé encore : donne ton accord dans la Garde, puis clique à nouveau.",
  refusee: "Aegis a refusé.",
  indisponible: "Aegis ne répond pas.",
};

/** Signer les compétences non signées et sans alerte (ou une seule, depuis son détail). Le premier clic dépose la demande chez
 *  Aegis ; le second, après accord, signe. Rien n'est signé en silence. */
export function BoutonSigner({ noms, libelle }: { noms: string[]; libelle?: string }) {
  const qc = useQueryClient();
  const demande = useMutation({
    mutationFn: (n: string[]) => skillsClient.signer(n),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["skills", "agent"] });
      qc.invalidateQueries({ queryKey: ["approbations-aegis"] });
    },
  });
  if (noms.length === 0 && !demande.data) return null;
  const r = demande.data;
  return (
    <span className="flex flex-wrap items-center gap-3">
      <Bouton disabled={noms.length === 0 || demande.isPending} onClick={() => demande.mutate(noms)}>
        {demande.isPending ? "Envoi…" : libelle ?? `Signer ${pluriel(noms.length, "compétence")}`}
      </Bouton>
      {r ? <span role="status" className="text-petit text-hermes-muted" title={r.raison ?? ""}>{SUITE[r.statut] ?? r.statut}</span> : null}
      {demande.isError ? <span role="alert" className="text-petit text-hermes-alarm">{messageErreur(demande.error)}</span> : null}
    </span>
  );
}
