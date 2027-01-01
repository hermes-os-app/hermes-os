"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { securityClient, type ModeAccord } from "@/services/api/securite";

const CLE = ["autorisations"];

/** Ce que l'opérateur a accordé pour durer, et les modifications qu'il peut encore annuler. */
export function useAutorisations() {
  return useQuery({ queryKey: CLE, queryFn: securityClient.autorisations, refetchInterval: 30_000 });
}

/** Un geste sur ces autorisations : la liste et les dossiers se relisent derrière. */
export function useGesteAutorisation<T>(geste: (v: T) => Promise<unknown>) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: geste,
    onSettled: () => { for (const cle of [CLE, ["dossiers-lecture"], ["modifications"]]) void cache.invalidateQueries({ queryKey: cle }); },
  });
}

export function useModifications(conversationId: string, actif: boolean) {
  return useQuery({ queryKey: ["modifications", conversationId], queryFn: () => securityClient.modifications(conversationId), enabled: actif && !!conversationId });
}

export function useModeAccord(conversationId: string) {
  const cache = useQueryClient();
  const cle = ["mode-accord", conversationId];
  const lu = useQuery({ queryKey: cle, queryFn: () => securityClient.modeAccord(conversationId), enabled: !!conversationId, staleTime: 60_000 });
  const choisir = useMutation({
    mutationFn: (mode: ModeAccord) => securityClient.choisirModeAccord(conversationId, mode),
    onSuccess: (d) => cache.setQueryData(cle, d),
  });
  return { mode: lu.data?.mode ?? "modifier", choisir };
}
