"use client";

/** Overrides KV cache (ctk/ctv) réels pour un tag llama.cpp (2026-09-26,
 *  volet frontend du chantier llama.cpp §2). Les capacités viennent
 *  toujours du backend — jamais une liste hardcodée — et l'apply
 *  invalide `/system/model-runtime` pour que le Runtime Center resynchronise
 *  sur ce que le serveur a réellement rechargé, pas sur un état local
 *  optimiste. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { systemClient } from "@/services/client";

export function useKvCapabilities(tag: string | null) {
  return useQuery({
    queryKey: ["system", "model-runtime", "kv-capabilities", tag],
    queryFn: () => systemClient.kvCapabilities(tag as string),
    enabled: !!tag,
    staleTime: 5_000,
  });
}

export function useSetKvOverride() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, ctk, ctv }: { tag: string; ctk?: string; ctv?: string }) =>
      systemClient.setKvOverride(tag, { ctk, ctv }),
    onSuccess: (_, { tag }) => {
      void queryClient.invalidateQueries({ queryKey: ["system", "model-runtime"] });
      void queryClient.invalidateQueries({
        queryKey: ["system", "model-runtime", "kv-capabilities", tag],
      });
    },
  });
}
