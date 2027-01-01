"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { securityClient } from "@/services/api/securite";

const CLE = ["dossiers-lecture"];

/** Les dossiers que l'assistant peut lire, en plus du projet lié. Chaque geste rend la liste à jour. */
export function useDossiersLecture() {
  return useQuery({ queryKey: CLE, queryFn: securityClient.dossiersLecture, staleTime: 60_000, refetchInterval: false });
}

export function useOuvrirDossier() {
  const cache = useQueryClient();
  return useMutation({ mutationFn: (d: { chemin: string; ecriture?: boolean }) => securityClient.ouvrirDossier(d.chemin, d.ecriture), onSuccess: (d) => cache.setQueryData(CLE, d) });
}

export function useFermerDossier() {
  const cache = useQueryClient();
  return useMutation({ mutationFn: (chemin: string) => securityClient.fermerDossier(chemin), onSuccess: (d) => cache.setQueryData(CLE, d) });
}
