import { act, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ReconnexionBackend } from "./reconnexion-backend";

let ok = true;
const sonde = vi.fn(async () => {
  if (!ok) throw new Error("connexion refusée");
  return { ok: true } as Response;
});
let client: QueryClient;

const avancer = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  ok = true;
  sonde.mockClear();
  vi.useFakeTimers();
  vi.stubGlobal("fetch", sonde);
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><ReconnexionBackend /></QueryClientProvider>);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("sonde du backend", () => {
  it("reste lente quand tout va bien (40 sondes par minute auparavant)", async () => {
    await avancer(60_000);
    expect(sonde.mock.calls.length).toBeLessThanOrEqual(5);
    expect(screen.queryByTestId("reconnexion-backend")).toBeNull();
  });

  it("voit la coupure dès qu'une requête échoue, sans attendre le tour lent, puis se retire au retour", async () => {
    await avancer(2_000);
    ok = false;
    await act(async () => { await client.fetchQuery({ queryKey: ["x"], queryFn: () => Promise.reject(new Error("502")) }).catch(() => null); });
    await avancer(1_600);
    expect(screen.getByTestId("reconnexion-backend")).toBeTruthy();
    ok = true;
    await avancer(1_600);
    expect(screen.queryByTestId("reconnexion-backend")).toBeNull();
  });
});
