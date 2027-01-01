"use client";

/** Overrides num_ctx / extra_args / label (onglet Personnalisation,
 *  2026-10-09) — même discipline que `use-kv-override.ts` : chaque mutation
 *  invalide `["system","models"]` pour que l'UI resynchronise sur ce que
 *  le serveur a réellement appliqué, jamais sur un état local optimiste. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { factoryClient, systemClient } from "@/services/client";

export function useSetContextOverride() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, num_ctx, clear }: { tag: string; num_ctx?: number; clear?: boolean }) =>
      systemClient.setContextOverride(tag, { num_ctx, clear }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["system", "models"] });
      void queryClient.invalidateQueries({ queryKey: ["system", "model-runtime"] });
    },
  });
}

export function useSetArgsOverride() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, extra_args, clear }: { tag: string; extra_args?: string[]; clear?: boolean }) =>
      systemClient.setArgsOverride(tag, { extra_args, clear }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["system", "models"] });
      void queryClient.invalidateQueries({ queryKey: ["system", "model-runtime"] });
    },
  });
}

export function useSetModelLabel() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ tag, label }: { tag: string; label: string | null }) =>
      systemClient.setModelLabel(tag, label),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["system", "models"] });
    },
  });
}

/** Assignation modèle↔rôle (2026-10-14). Une réassignation vaut tout de
 *  suite côté serveur ; on invalide les rôles et la flotte (dont la
 *  colonne « rôles » change), jamais un état optimiste local. */
export function useRolesAssignation() {
  return useQuery({ queryKey: ["system", "roles"], queryFn: systemClient.roles });
}

function invaliderRoles(queryClient: ReturnType<typeof useQueryClient>) {
  void queryClient.invalidateQueries({ queryKey: ["system", "roles"] });
  void queryClient.invalidateQueries({ queryKey: ["system", "models"] });
}

export function useAssignerRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ role, model }: { role: string; model: string }) =>
      systemClient.assignerRole(role, model),
    onSuccess: () => invaliderRoles(queryClient),
  });
}

export function useRetablirRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (role: string) => systemClient.retablirRole(role),
    onSuccess: () => invaliderRoles(queryClient),
  });
}

/** Modèle imposé à un rôle de la Software Factory — même discipline que les
 *  rôles ci-dessus : on resynchronise sur ce que le serveur a appliqué. */
export function useModelesRolesFactory() {
  return useQuery({ queryKey: ["factory", "roles-modeles"], queryFn: factoryClient.modelesDesRoles });
}

export function useAssignerRoleFactory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ role, model }: { role: string; model: string }) =>
      factoryClient.assignerModele(role, model),
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: ["factory", "roles-modeles"] }); },
  });
}

export function useRetablirRoleFactory() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (role: string) => factoryClient.retablirModele(role),
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: ["factory", "roles-modeles"] }); },
  });
}
