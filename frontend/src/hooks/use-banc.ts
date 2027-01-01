"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { bancClient } from "@/services/client";

const K = ["banc"] as const;

/** Relu vite pendant une mesure, lentement sinon : une épreuve dure de cinq secondes à huit minutes. */
export function useBanc() {
  return useQuery({ queryKey: K, queryFn: () => bancClient.vue(),
    refetchInterval: (q) => (q.state.data?.active || q.state.data?.passes.some((p) => p.statut === "en_attente") ? 5000 : 60000) });
}

export function useBancReponses(modele: string, competence: string) {
  return useQuery({ queryKey: [...K, "reponses", modele, competence], queryFn: () => bancClient.reponses(modele, competence) });
}

export function useBancReponse(reglage: string, epreuve: string) {
  return useQuery({ queryKey: [...K, "reponse", reglage, epreuve], queryFn: () => bancClient.reponse(reglage, epreuve) });
}

function useGeste<A>(faire: (a: A) => Promise<unknown>, aussi: readonly (readonly string[])[] = []) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: faire, onSuccess: () => { for (const cle of [K, ...aussi]) void qc.invalidateQueries({ queryKey: cle }); } });
}

export const useBancDemander = () => useGeste(bancClient.demander);
export const useBancNuit = () => useGeste((modeles: string[]) => bancClient.nuit(modeles));
export const useBancArreter = () => useGeste(bancClient.arreter);
export const useBancAjouterCas = () => useGeste(bancClient.ajouterCas);
export const useBancRetirerCas = () => useGeste(bancClient.retirerCas);
export const useBancAppliquer = () => useGeste((a: { role: string; modele: string }) => bancClient.appliquer(a.role, a.modele),
  [["system", "roles"], ["system", "models"]]);
