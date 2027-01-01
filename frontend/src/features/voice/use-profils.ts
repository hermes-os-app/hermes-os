"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { voiceClient, type TacheVoixDTO } from "@/services/client";

const CLE = ["voice", "profils"] as const;

export function useProfils() {
  return useQuery({ queryKey: CLE, queryFn: voiceClient.profils, staleTime: 10_000 });
}

/** Une mutation qui rafraîchit la bibliothèque, quelle que soit l'issue : une
 *  erreur serveur ne doit pas laisser l'écran sur un état périmé. */
function useMutationProfils<A, R>(fn: (a: A) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => qc.invalidateQueries({ queryKey: CLE }) });
}

export const useCreerProfil = () => useMutationProfils(voiceClient.creerProfil);
export const useRenommerProfil = () =>
  useMutationProfils((a: { id: string; nom: string }) => voiceClient.renommerProfil(a.id, a.nom));
export const useProfilParDefaut = () => useMutationProfils(voiceClient.profilParDefaut);
export const useDupliquerProfil = () => useMutationProfils(voiceClient.dupliquerProfil);
export const useImporterProfil = () => useMutationProfils(voiceClient.importerProfil);
export const useSupprimerProfil = () => useMutationProfils(voiceClient.supprimerProfil);
export const usePoserReference = () =>
  useMutationProfils((a: { id: string; fichier: Blob; transcription: string }) =>
    voiceClient.poserReference(a.id, a.fichier, a.transcription));
export const usePreparerRendu = () => useMutationProfils((id: string) => voiceClient.preparerRendu(id));
export const useCreerLaVoix = () =>
  useMutationProfils((a: { id: string; texte: string }) => voiceClient.creerLaVoix(a.id, a.texte));

/** Suivre une tâche longue jusqu'à son terme (2 s tant qu'elle court). */
export function useTache(id: string | null) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["voice", "tache", id],
    enabled: !!id,
    queryFn: async (): Promise<TacheVoixDTO> => {
      const t = (await voiceClient.tache(id as string)).tache;
      if (t.statut !== "en_cours") void qc.invalidateQueries({ queryKey: CLE });
      return t;
    },
    refetchInterval: (q) => (q.state.data?.statut === "en_cours" || !q.state.data ? 2000 : false),
  });
}

export function useInstallation(moteur: string, suivre: boolean) {
  return useQuery({
    queryKey: ["voice", "installation", moteur],
    queryFn: () => voiceClient.installation(moteur),
    refetchInterval: (q) => (suivre || q.state.data?.statut === "en_cours" ? 3000 : false),
  });
}

export const useInstaller = (moteur: string) => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accord: boolean) => voiceClient.installer(moteur, accord),
    onSettled: () => qc.invalidateQueries({ queryKey: ["voice", "installation", moteur] }),
  });
};
