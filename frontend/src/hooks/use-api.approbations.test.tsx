import { describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";

/** Approuver ou refuser doit relire la file que l'écran affiche.
 *
 *  Les deux mutations invalidaient `["approvals"]` alors que `useApprovals`
 *  lit `["approbations-aegis"]` (G-36) : la demande décidée restait « en
 *  attente » quinze secondes, et invitait à décider une seconde fois. */

vi.mock("@/services/client", async (orig) => {
  const vrai = await orig<typeof import("@/services/client")>();
  return {
    ...vrai,
    governanceClient: {
      ...vrai.governanceClient,
      approve: vi.fn(async (id: string) => ({ id, status: "approved" })),
      reject: vi.fn(async (id: string) => ({ id, status: "refused" })),
    },
  };
});

import { useApproveAction, useRejectAction, CLE_APPROBATIONS_AEGIS, CLE_COCKPIT } from "@/hooks/use-api";

function avecClient() {
  const qc = new QueryClient();
  const espion = vi.spyOn(qc, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  return { espion, wrapper };
}

const clesInvalidees = (espion: ReturnType<typeof avecClient>["espion"]) =>
  espion.mock.calls.map((c) => JSON.stringify(c[0]?.queryKey));

describe.each([
  ["approuver", useApproveAction],
  ["refuser", useRejectAction],
])("%s", (_nom, hook) => {
  it("invalide la file Aegis lue par l'écran, la situation et la vue d'exécution", async () => {
    const { espion, wrapper } = avecClient();
    const { result } = renderHook(() => hook(), { wrapper });
    result.current.mutate({ id: "a1" });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const cles = clesInvalidees(espion);
    expect(cles).toContain(JSON.stringify(CLE_APPROBATIONS_AEGIS));
    expect(cles).toContain(JSON.stringify(CLE_COCKPIT));
    expect(cles).toContain(JSON.stringify(["vue-executions"]));
    expect(cles).not.toContain(JSON.stringify(["approvals"]));
  });
});
