"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CLE_FACTORY } from "@/hooks/use-factory";
import { fetchJSON } from "@/services/api/base";

export interface ReponseArchivage { faits: string[]; gardes: { id: string; raison: string }[] }

/** `POST /factory/travaux/archiver` (2026-12-23) : ranger des travaux bloqués, ou les ressortir. Réversible. */
export function useArchiverTravaux() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ids, archiver }: { ids: string[]; archiver: boolean }) =>
      fetchJSON<ReponseArchivage>("/factory/travaux/archiver", { method: "POST", body: JSON.stringify({ ids, archiver }) }),
    onSettled: () => qc.invalidateQueries({ queryKey: [CLE_FACTORY, "travaux"] }),
  });
}

/** Un serveur d'avant la route répond 404 ou 405 : ce n'est pas une panne, il suffit de le redémarrer. */
export function erreurArchivage(e: unknown): string {
  const m = e instanceof Error ? e.message : String(e ?? "");
  return /^40[45]\b/.test(m) ? "Cette version du serveur ne sait pas encore archiver. Redémarre Hermes OS, puis réessaie." : `L'archivage a échoué : ${m}`;
}
