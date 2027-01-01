"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { studioClient, type FideliteDTO } from "@/services/api/studio";
import { Erreur } from "./champs";
import { useProjetCourant } from "./projets";

const cle = (chemin: string) => ["studio", "fidelite", chemin];

export function useComparerALaPlanche(projet: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (chemin: string) => {
      const r = await studioClient.comparerFidelite(projet, chemin);
      if (!r.success) throw new Error(r.error || "comparaison impossible");
      return r;
    },
    onSuccess: (r, chemin) => qc.setQueryData(cle(chemin), r),
  });
}

export function Ecarts({ f }: { f: FideliteDTO }) {
  if (!f.fait) return null;
  if (!f.ecarts?.length) return <p className="st-note">Rien de différent de la planche ({(f.planches ?? []).join(", ")}). À confirmer à l&apos;œil.</p>;
  return (
    <ul className="space-y-1" aria-label="Écarts avec la planche">
      {f.ecarts.map((e, i) => (
        <li key={i}><b>{[e.personnage, e.sujet].filter(Boolean).join(", ")}</b>{e.image ? <span className="st-note"> image {e.image}</span> : null}
          <br />{e.vu}{e.attendu ? <span className="st-note"> · sur la planche : {e.attendu}</span> : null}</li>
      ))}
    </ul>
  );
}

/** Le plan à côté de la planche de ses personnages (proposition 42). Signale ; le verdict reste celui de l'opérateur. */
export function FideliteDuPlan({ chemin }: { chemin: string }) {
  const [projet] = useProjetCourant();
  const { data } = useQuery({ queryKey: cle(chemin), queryFn: () => studioClient.fidelite(chemin), retry: false });
  const comparer = useComparerALaPlanche(projet);
  return (
    <div className="space-y-2">
      <Bouton petit disabled={comparer.isPending} title="Le modèle qui voit compare visage, costume et accessoires. Il prend la carte une minute environ."
        onClick={() => comparer.mutate(chemin)}>{comparer.isPending ? "Comparaison…" : data?.fait ? "Comparer de nouveau à la planche" : "Comparer à la planche"}</Bouton>
      {data ? <Ecarts f={data} /> : null}
      <Erreur texte={comparer.error?.message} />
    </div>
  );
}

export const resumeEcarts = (n: number) => (n ? pluriel(n, "écart") : "rien à signaler");
