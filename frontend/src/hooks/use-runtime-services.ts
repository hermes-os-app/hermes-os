"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  runtimeServicesClient,
  type RuntimeServiceAction,
  type RuntimeServiceId,
} from "@/services/runtime-services-client";

const QUERY_KEY = ["runtime", "services"];

export function useRuntimeServices() {
  return useQuery({
    queryKey: QUERY_KEY,
    queryFn: runtimeServicesClient.list,
    refetchInterval: 4000,
  });
}

export function useRuntimeServiceAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ serviceId, action }: { serviceId: RuntimeServiceId; action: RuntimeServiceAction }) =>
      runtimeServicesClient.action(serviceId, action),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    },
  });
}

export function useRuntimeServicesActionAll() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (action: RuntimeServiceAction) => runtimeServicesClient.actionAll(action),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: QUERY_KEY });
    },
  });
}
