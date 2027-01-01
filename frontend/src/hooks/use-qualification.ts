"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { qualificationClient, type QualifLancementDTO } from "@/services/client";

const K = ["qualification"] as const;

export function useQualifCatalogue(modele = "") {
  return useQuery({ queryKey: [...K, "catalogue", modele], queryFn: () => qualificationClient.catalogue(modele) });
}

export function useQualifModeles() {
  return useQuery({ queryKey: [...K, "modeles"], queryFn: () => qualificationClient.modeles() });
}

/** Le plan se recalcule à chaque changement de sélection : il dit ce qui
 *  sera joué, ce qui est exclu et pourquoi, avant tout lancement. */
export function useQualifPlan(corps: QualifLancementDTO | null) {
  return useQuery({
    queryKey: [...K, "plan", corps],
    queryFn: () => qualificationClient.plan(corps as QualifLancementDTO),
    enabled: !!corps?.modele,
  });
}

/** Repli et état initial ; la progression vive arrive par WebSocket. Sans campagne en cours, il n'y a rien à suivre :
 *  un lancement d'ici relit aussitôt (`useQualifDemarrer`), un lancement d'ailleurs se voit au tour lent. */
export function useQualifActive(pollMs: number = 4000) {
  return useQuery({
    queryKey: [...K, "active"],
    queryFn: () => qualificationClient.active(),
    refetchInterval: (q) => (q.state.data?.active ? pollMs : 20_000),
  });
}

export function useQualifDemarrer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (corps: QualifLancementDTO) => qualificationClient.demarrer(corps),
    onSuccess: () => qc.invalidateQueries({ queryKey: K }),
  });
}

export function useQualifAnnuler() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (cid: string) => qualificationClient.annuler(cid),
    onSuccess: () => qc.invalidateQueries({ queryKey: [...K, "active"] }),
  });
}

export function useQualifCampagnes(modele = "", pollMs: number | false = false) {
  return useQuery({
    queryKey: [...K, "campagnes", modele],
    queryFn: () => qualificationClient.campagnes(modele),
    refetchInterval: pollMs,
  });
}

export function useQualifCampagne(cid: string | null, pollMs: number | false = false) {
  return useQuery({
    queryKey: [...K, "campagne", cid ?? ""],
    queryFn: () => qualificationClient.campagne(cid as string),
    enabled: !!cid,
    refetchInterval: pollMs,
  });
}

export function useQualifExecution(eid: string | null) {
  return useQuery({
    queryKey: [...K, "execution", eid ?? ""],
    queryFn: () => qualificationClient.execution(eid as string),
    enabled: !!eid,
  });
}

export function useQualifComparer(ids: string[]) {
  return useQuery({
    queryKey: [...K, "comparer", ...ids],
    queryFn: () => qualificationClient.comparer(ids),
    enabled: ids.length >= 2,
  });
}

export function useQualifRoles(modele: string) {
  return useQuery({
    queryKey: [...K, "roles", modele],
    queryFn: () => qualificationClient.roles(modele),
    enabled: !!modele,
  });
}

export function useQualifMatrice() {
  return useQuery({ queryKey: [...K, "matrice"], queryFn: () => qualificationClient.matrice() });
}

/** Catalogue, classement et recommandation lisent la même synthèse : une
 *  seule source (les campagnes de qualification), rafraîchie pendant qu'une
 *  campagne écrit. */
export function useQualifSynthese() {
  return useQuery({
    queryKey: [...K, "synthese"],
    queryFn: () => qualificationClient.synthese(),
    refetchInterval: 30_000,
  });
}

export function useQualifLicence() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ bench, raison }: { bench: string; raison: string | null }) =>
      raison === null ? qualificationClient.retirerLicence(bench) : qualificationClient.accepterLicence(bench, raison),
    onSuccess: () => qc.invalidateQueries({ queryKey: K }),
  });
}

export function useQualifPreparer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (bench: string) => qualificationClient.preparer(bench),
    onSuccess: () => qc.invalidateQueries({ queryKey: [...K, "catalogue"] }),
  });
}

/** Surcharge locale d'un seuil : toujours avec sa raison, et le verdict
 *  affiche « surcharge locale » ensuite. */
export function useQualifSeuil() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (corps: { role: string; cle: string; valeur: number; raison: string }) =>
      qualificationClient.poserSeuil(corps),
    onSuccess: () => qc.invalidateQueries({ queryKey: K }),
  });
}
