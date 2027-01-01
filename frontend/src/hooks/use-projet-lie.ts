"use client";

import { useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { conversationClient, type ProjectDTO } from "@/services/client";
import { useProjects } from "./use-api";

/** Le projet de **cette** conversation, tel que le serveur le tient (2026-12-23).
 *
 *  Il était retenu par le navigateur, pour toutes les conversations à la fois : en ouvrir une la rattachait au dernier
 *  projet choisi ailleurs, ou la détachait du sien. */
export function useProjetLie(sessionId: string | null | undefined): {
  projet: ProjectDTO | null; projetId: string | null; lier: (id: string | null) => Promise<void>;
} {
  const cache = useQueryClient();
  const contexte = useQuery({
    queryKey: ["conversation", sessionId, "projet"], enabled: Boolean(sessionId), refetchInterval: false, staleTime: 30_000,
    queryFn: () => conversationClient.context(sessionId!),
  });
  const projetId = contexte.data?.context?.active_project_id || null;
  const { data: projets } = useProjects({ essais: true });
  const lier = useCallback(async (id: string | null) => {
    if (!sessionId) return;
    await conversationClient.bindProject(sessionId, id);
    await cache.invalidateQueries({ queryKey: ["conversation", sessionId] });
  }, [sessionId, cache]);
  return { projet: projets?.find((p) => p.id === projetId) ?? null, projetId, lier };
}
