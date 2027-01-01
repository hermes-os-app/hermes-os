import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { KvOverrideControl } from "./model-runtime-panel";

/** Rend le contrôle KV d'un tag (le panneau qui le portait est devenu la
 *  section « Moteur des modèles » de Garde › Services, testée dans
 *  features/garde/garde.test.tsx ; le contrôle, lui, sert aussi au sélecteur
 *  de modèle et à la personnalisation des rôles). */
function renderWithQuery(_payload: unknown, fetchImpl?: typeof fetch) {
  vi.stubGlobal("fetch", fetchImpl ?? vi.fn());
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <KvOverrideControl tag="qwen3.8-27b-iq3s-64k" />
    </QueryClientProvider>,
  );
}

const BASE_PAYLOAD = {
  ollama_url: "http://127.0.0.1:11434", reachable: true, parallelism: 1, max_loaded_models: null,
  keep_alive: "10m", profiles: [], loaded_models: [], loaded_count: 0,
};

/**
 * 2026-09-26 (volet frontend, chantier llama.cpp §2): the KV-override
 * control — capabilities always come from the backend, apply never
 * claims success without a real server response, and the four states
 * (applied / pending reload / reload-needed / failed) are distinguished.
 */
describe("KvOverrideControl — édition KV cache", () => {
  const RESIDENT_PAYLOAD = {
    ...BASE_PAYLOAD,
    loaded_models: [{
      name: "qwen3.8-27b-iq3s-64k", size_vram_bytes: null, size_bytes: null,
      context_length: 65536, expires_at: null, backend: "llamacpp",
      ctk: "f16", ctv: "f16", device: "ROCm0", flash_attn: "on",
      gpu_layers: 999, slots: 1, load_time_s: 12.3,
    }],
    loaded_count: 1,
  };

  function routedFetch(overridePostResponse: unknown, overridePostOk = true) {
    return vi.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/kv-capabilities/")) {
        return {
          ok: true,
          json: async () => ({
            tag: "qwen3.8-27b-iq3s-64k", ctk_options: ["f16", "q8_0", "q4_0"],
            ctv_options: ["f16", "q8_0", "q4_0"], ctk_applied: "f16",
            ctv_applied: "f16", context_max: 65536, resident: true,
            resident_matches: true,
          }),
        };
      }
      if (url.includes("/kv-override/") && init?.method === "POST") {
        return {
          ok: overridePostOk,
          json: async () => overridePostResponse,
          text: async () => JSON.stringify(overridePostResponse),
        };
      }
      return { ok: true, json: async () => RESIDENT_PAYLOAD };
    }) as unknown as typeof fetch;
  }

  it("fetches capabilities from the backend — never a hardcoded list", async () => {
    renderWithQuery(RESIDENT_PAYLOAD, routedFetch({}));

    fireEvent.click(await screen.findByText("Modifier KV"));

    const selects = await screen.findAllByRole("combobox");
    expect(selects).toHaveLength(2);
    expect(screen.getAllByText("q8_0").length).toBeGreaterThan(0);
  });

  it("applying on the resident tag shows the real reload outcome", async () => {
    renderWithQuery(RESIDENT_PAYLOAD, routedFetch({
      tag: "qwen3.8-27b-iq3s-64k", ctk_applied: "q4_0", ctv_applied: "f16",
      reload_triggered: true, reloaded: true, status: "applique",
    }));

    fireEvent.click(await screen.findByText("Modifier KV"));
    const [ctkSelect] = await screen.findAllByRole("combobox");
    fireEvent.change(ctkSelect, { target: { value: "q4_0" } });
    fireEvent.click(screen.getByText("Appliquer"));

    expect(await screen.findByText(/llama-server a rechargé/)).toBeInTheDocument();
  });

  it("applying on a non-resident tag shows pending, never a fake success", async () => {
    renderWithQuery(RESIDENT_PAYLOAD, routedFetch({
      tag: "qwen3.8-27b-iq3s-64k", ctk_applied: "q4_0", ctv_applied: "f16",
      reload_triggered: false, reloaded: false, status: "en_attente",
    }));

    fireEvent.click(await screen.findByText("Modifier KV"));
    const [ctkSelect] = await screen.findAllByRole("combobox");
    fireEvent.change(ctkSelect, { target: { value: "q4_0" } });
    fireEvent.click(screen.getByText("Appliquer"));

    expect(await screen.findByText(/En attente/)).toBeInTheDocument();
  });

  it("a failed reload is shown as a real error, not silently dropped", async () => {
    renderWithQuery(RESIDENT_PAYLOAD, routedFetch(
      { detail: "le rechargement llama-server a échoué" }, false,
    ));

    fireEvent.click(await screen.findByText("Modifier KV"));
    const [ctkSelect] = await screen.findAllByRole("combobox");
    fireEvent.change(ctkSelect, { target: { value: "q4_0" } });
    fireEvent.click(screen.getByText("Appliquer"));

    expect(await screen.findByText(/Échec/)).toBeInTheDocument();
  });
});
