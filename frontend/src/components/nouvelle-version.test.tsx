import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { NouvelleVersion, peutRecharger, REPOS_MS } from "./nouvelle-version";

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("ne recharge jamais sur un texte en cours, ni sous les yeux de l'opérateur", () => {
  expect(peutRecharger({ cachee: true, inactifMs: 0, brouillon: true })).toBe(false);
  expect(peutRecharger({ cachee: false, inactifMs: 1000, brouillon: false })).toBe(false);
  expect(peutRecharger({ cachee: true, inactifMs: 0, brouillon: false })).toBe(true);
  expect(peutRecharger({ cachee: false, inactifMs: REPOS_MS, brouillon: false })).toBe(true);
});

it("propose de recharger quand le serveur sert une autre version (fenêtre de trois jours, 2026-12-26)", async () => {
  let version = "a";
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ version }) })));
  render(<NouvelleVersion />);
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
  expect(screen.queryByTestId("nouvelle-version")).toBeNull();
  version = "b";
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
  expect(screen.getByTestId("nouvelle-version")).toBeTruthy();
});
