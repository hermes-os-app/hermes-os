"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { nomModele } from "@/lib/noms";
import { systemClient } from "@/services/client";

/** Un modèle pour le chat et l'Atelier : aucun rechargement en route. Les choix par rôle, dessous, sont gardés. */
export function ModeleUnique() {
  const client = useQueryClient();
  const { data } = useQuery({ queryKey: ["system", "modele-unique"], queryFn: systemClient.modeleUnique });
  const regler = useMutation({
    mutationFn: systemClient.reglerModeleUnique,
    onSuccess: (vue) => {
      client.setQueryData(["system", "modele-unique"], vue);
      void client.invalidateQueries({ queryKey: ["system", "roles"] });
      void client.invalidateQueries({ queryKey: ["factory", "roles-modeles"] });
    },
  });
  if (!data?.candidats) return null;
  const tags = data.modele && !data.candidats.includes(data.modele) ? [data.modele, ...data.candidats] : data.candidats;
  return (
    <div className="border-b border-hermes-border pb-5">
      <label className="flex flex-wrap items-center gap-3 text-corps text-hermes-text">
        Modèle pour le chat et l&apos;Atelier
        <select value={data.modele} disabled={regler.isPending} onChange={(e) => regler.mutate(e.target.value)}
          className="border border-hermes-border bg-hermes-surface px-2 py-1 text-corps text-hermes-text">
          <option value="">Le meilleur pour chaque tâche</option>
          {tags.map((t) => <option key={t} value={t}>Toujours {nomModele(t)}</option>)}
        </select>
      </label>
      <p className="mt-1.5 text-petit text-hermes-muted">
        {data.modele ? "Aucun changement de modèle en route. Tes choix par rôle sont gardés et reviennent si tu l'éteins."
          : "Hermes peut changer de modèle entre deux demandes. En fixer un évite l'attente du chargement."}
      </p>
      {data.modele && !data.servable && <p role="alert" className="mt-1.5 text-petit text-hermes-alarm">Ce modèle n&apos;est plus disponible : les choix par rôle s&apos;appliquent.</p>}
      {regler.isError && <p role="alert" className="mt-1.5 text-petit text-hermes-alarm">{regler.error.message}</p>}
    </div>
  );
}
