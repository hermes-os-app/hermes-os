"use client";

import { useState } from "react";
import { FolderOpen, X } from "lucide-react";
import { Bouton } from "@/components/braise";
import { useDossiersLecture, useFermerDossier, useOuvrirDossier } from "@/hooks/use-dossiers-lecture";

/** Les dossiers ouverts à l'assistant, avec de quoi en ajouter et en retirer. */
export function DossiersLecture() {
  const { data, isError } = useDossiersLecture();
  const ouvrir = useOuvrirDossier();
  const fermer = useFermerDossier();
  const [chemin, setChemin] = useState("");
  const erreur = (ouvrir.error ?? fermer.error) as Error | null;

  return (
    <div className="flex w-full flex-col gap-2">
      {isError && <p role="alert" className="text-petit text-hermes-red">La liste des dossiers ne répond pas.</p>}
      <ul className="flex flex-col gap-1">
        {(data?.dossiers ?? []).map((d) => (
          <li key={d.chemin} className="flex min-h-[36px] items-center gap-2 rounded-md border border-hermes-border px-3">
            <FolderOpen size={15} aria-hidden className="shrink-0 text-hermes-muted" />
            <span className="shrink-0 text-corps">{d.nom}</span>
            <span className="min-w-0 flex-1 truncate font-mono text-petit text-hermes-dim" title={d.chemin}>{d.chemin}</span>
            {d.ecriture && <span className="shrink-0 text-petit text-hermes-amber">écriture</span>}
            {!d.present && <span className="shrink-0 text-petit text-hermes-amber">disque absent</span>}
            <button type="button" aria-label={`Retirer l'accès à ${d.nom}`} title="Retirer l'accès" disabled={fermer.isPending}
              onClick={() => fermer.mutate(d.chemin)} className="grid h-8 w-8 shrink-0 place-items-center rounded-md hover:bg-hermes-text/10">
              <X size={15} aria-hidden />
            </button>
          </li>
        ))}
        {data && data.dossiers.length === 0 && <li className="text-petit text-hermes-dim">Aucun dossier ouvert.</li>}
      </ul>
      <form className="flex gap-2" onSubmit={(e) => {
        e.preventDefault();
        if (chemin.trim()) ouvrir.mutate({ chemin: chemin.trim() }, { onSuccess: () => setChemin("") });
      }}>
        <input value={chemin} onChange={(e) => setChemin(e.target.value)} aria-label="Chemin du dossier à ouvrir" placeholder="Chemin complet du dossier"
          className="h-9 min-w-0 flex-1 rounded-md border border-hermes-border bg-transparent px-3 font-mono text-petit" />
        <Bouton petit type="submit" disabled={!chemin.trim() || ouvrir.isPending}>Ouvrir en lecture</Bouton>
      </form>
      {erreur && <p role="alert" className="text-petit text-hermes-red">{erreur.message}</p>}
    </div>
  );
}
