"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { useCockpitStore } from "@/hooks/use-store";

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // Chaque lecture affichée se refaisait toutes les 10 s, flux temps réel ou non. Avec le flux, les
            // événements invalident ce qui change (`lib/cockpit/invalidations.ts`) : la relecture n'est plus
            // qu'un filet.
            refetchInterval: () => (useCockpitStore.getState().wsConnected ? 45_000 : 10_000),
            staleTime: 5_000,
            retry: 2,
          },
        },
      })
  );

  return (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}
