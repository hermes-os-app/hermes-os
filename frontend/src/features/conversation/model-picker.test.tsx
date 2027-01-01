import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ModelPicker } from "./model-picker";
import type { SystemModelDTO } from "@/services/client";

// The KV control is the Runtime Center's own component (react-query);
// what matters here is that the picker mounts it for the chosen tag.
vi.mock("@/features/runtime/model-runtime-panel", () => ({
  KvOverrideControl: ({ tag }: { tag: string }) => <div data-testid="kv-control">{tag}</div>,
}));

/**
 * Rewritten 2026-09-26 (a80ea41). The operator could not set a model's
 * reasoning effort, could not change the KV cache, and the "effort"
 * presets switched model — one of them to muse-glimmer-64k, not on this
 * machine. The picker now lists the installed llama.cpp models only
 * (GET /system/models `models`) and, for the chosen one, only the
 * controls its own template accepts.
 */
function modele(p: Partial<SystemModelDTO> & { tag: string }): SystemModelDTO {
  return {
    gguf: `${p.tag}.gguf`, roles: [], loaded: false, context_max: 131072, context_native: null, vram_gb: 12,
    vision: false, kv_default: { ctk: "f16", ctv: "f16" }, kv_applied: { ctk: "f16", ctv: "f16" },
    thinking_control: "none", reasoning_efforts: null, reasoning_budget_max: null, note: null,
    num_ctx_applied: 131072, num_ctx_override: null,
    extra_args_default: [], extra_args_applied: [], extra_args_override: null, label: null,
    ...p,
  };
}

const MODELS: SystemModelDTO[] = [
  modele({ tag: "ornith-1.5-9b-192k", roles: ["standard"], context_max: 196608,
           thinking_control: "switch", reasoning_budget_max: 196608, loaded: true }),
  modele({ tag: "qwen3.8-27b-iq3s-64k", roles: ["code", "reasoning"], context_max: 65536,
           kv_default: { ctk: "q4_0", ctv: "f16" }, kv_applied: { ctk: "q4_0", ctv: "f16" },
           thinking_control: "switch", reasoning_efforts: ["low", "medium", "xhigh"],
           reasoning_budget_max: 65536 }),
  modele({ tag: "lfm2.5-2.6b-125k", context_max: 128000, thinking_control: "model",
           reasoning_budget_max: 128000 }),
  modele({ tag: "qwen3-vl-4b-64k", roles: ["vision"], vision: true, context_max: 77824 }),
  modele({ tag: "lightonocr-2-1b", roles: ["ocr"], context_max: 8192 }),
];

function ouvrir(value = { role: "" }, onChange = vi.fn()) {
  render(<ModelPicker models={MODELS} value={value} onChange={onChange} />);
  fireEvent.click(screen.getByRole("button"));
  return onChange;
}

describe("ModelPicker — la liste", () => {
  it("lists every installed model, including one with no role", () => {
    ouvrir();
    for (const m of MODELS) expect(screen.getByText(m.tag)).toBeInTheDocument();
    expect(screen.getByText(/sans rôle/)).toBeInTheDocument();
  });

  it("dit à quoi sert un modèle et s'il sait se servir des outils, avant de le choisir", () => {
    render(<ModelPicker value={{ role: "" }} onChange={vi.fn()} models={[
      modele({ tag: "a-1", roles: ["resume_fond"], outils: true }), modele({ tag: "b-1", outils: null }),
      modele({ tag: "c-1", outils: false }), modele({ tag: "d-1", roles: ["perception"], outils: null })]} />);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByText(/Résumé en arrière-plan · outils vérifiés/)).toBeInTheDocument();
    expect(screen.getByText(/sans rôle · outils jamais essayés/)).toBeInTheDocument();
    expect(screen.getByText(/se sert mal des outils/)).toBeInTheDocument();
    expect(screen.getByText(/Repérage dans l'image · spécialisé/)).toBeInTheDocument();
  });

  it("no longer offers the model-swapping effort presets", () => {
    ouvrir();
    expect(screen.queryByText("Rapide")).toBeNull();
    expect(screen.queryByText("Approfondi")).toBeNull();
    expect(screen.queryByText(/Effort de réflexion/)).toBeNull();
  });

  it("dit qu'un modèle spécialisé ne converse pas, et lui seul", () => {
    // Smoke test 2026-10-07 : l'OCR choisi ici « répondait » en transcrivant
    // le prompt système. Le backend route ce tour en automatique ; la liste
    // le dit avant le clic.
    ouvrir();
    expect(screen.getAllByText(/spécialisé : le chat route en automatique/)).toHaveLength(1);
  });

  it("shows each model's measured window", () => {
    ouvrir();
    expect(screen.getByText(/192k ctx/)).toBeInTheDocument();
  });

  it("selecting a model sends its tag and resets the previous model's settings", () => {
    const onChange = ouvrir({ role: "qwen3.8-27b-iq3s-64k", reasoningEffort: "xhigh" } as never);
    fireEvent.click(screen.getByText("ornith-1.5-9b-192k"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "ornith-1.5-9b-192k" });
  });

  it("Auto sends the empty role", () => {
    const onChange = ouvrir({ role: "ornith-1.5-9b-192k" });
    fireEvent.click(screen.getByText("Hermes choisit le modèle selon la tâche"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "" });
  });
});

describe("ModelPicker — réglages du modèle choisi", () => {
  it("porte aussi la réflexion du modèle choisi : un seul menu pour un seul choix (2026-12-23)", () => {
    ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    expect(screen.getByText("Désactivée")).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();
  });

  it("garde les favoris en tête d'une ouverture à l'autre", () => {
    const garde = new Map<string, string>();
    vi.stubGlobal("localStorage", { getItem: (c: string) => garde.get(c) ?? null, setItem: (c: string, v: string) => garde.set(c, v) });
    ouvrir();
    fireEvent.click(screen.getAllByRole("button", { name: /^Mettre .* en favori$/ })[2]);
    const tags = Array.from(document.querySelectorAll("[title]")).map((e) => e.getAttribute("title"));
    expect(tags.indexOf(MODELS[2].tag)).toBeLessThan(tags.indexOf(MODELS[0].tag));
    expect(JSON.parse(garde.get("hermes.modeles.favoris") ?? "[]")).toEqual([MODELS[2].tag]);
    vi.unstubAllGlobals();
  });

  it("mounts the KV control for the chosen model and names its applied KV", () => {
    ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    expect(screen.getByTestId("kv-control")).toHaveTextContent("qwen3.8-27b-iq3s-64k");
    expect(screen.getByText(/Cache KV q4_0\/f16 — réglage mesuré/)).toBeInTheDocument();
  });

  it("flags a KV override as unmeasured", () => {
    const models = MODELS.map((m) => m.tag === "qwen3.8-27b-iq3s-64k"
      ? { ...m, kv_applied: { ctk: "f16", ctv: "f16" } } : m);
    render(<ModelPicker models={models} value={{ role: "qwen3.8-27b-iq3s-64k" }} onChange={vi.fn()} />);
    fireEvent.click(screen.getByRole("button"));
    expect(screen.getByText(/non mesurées pour ce réglage/)).toBeInTheDocument();
  });
});

/**
 * §9.4 — un modèle cloud se choisit dans le même sélecteur, et un service
 * fermé dit pourquoi au lieu de disparaître : « pas de clé » et « payant
 * sans plafond » ne se règlent pas au même endroit.
 */
describe("ModelPicker — cloud par Hermes Agent", () => {
  const cloud = [
    { service: "openrouter", nom: "OpenRouter (modèles gratuits)", payant: false, configuree: true,
      ouvert: true, raison: "", modeles: [{ id: "openrouter:qwen/qwen3-coder:free", nom: "Qwen3 Coder (free)", contexte: 262144 }] },
    { service: "anthropic", nom: "Anthropic (Claude)", payant: true, configuree: true, ouvert: false,
      raison: "Anthropic (Claude) est payant : fermé tant qu'aucun plafond de dépense n'existe (§9.4, étape 5)", modeles: [] },
  ];

  it("choisir un modèle cloud quitte le rôle local et le chemin direct", () => {
    const onChange = vi.fn();
    render(<ModelPicker models={[modele({ tag: "ornith" })]} value={{ role: "ornith", direct: true }}
      onChange={onChange} cloud={cloud} />);
    fireEvent.click(screen.getByRole("button", { name: /ornith/i }));
    fireEvent.click(screen.getByText("Qwen3 Coder (free)"));
    expect(onChange).toHaveBeenCalledWith({ role: "", cloud: "openrouter:qwen/qwen3-coder:free" });
  });

  it("un service fermé est montré, désactivé, avec sa raison", () => {
    render(<ModelPicker models={[]} value={{ role: "" }} onChange={vi.fn()} cloud={cloud} />);
    fireEvent.click(screen.getByRole("button", { name: /auto/i }));
    expect(screen.getByText(/aucun plafond de dépense/)).toBeTruthy();
    expect(screen.getByText("Anthropic (Claude)").closest("button")?.hasAttribute("disabled")).toBe(true);
  });

  it("le bouton dit le modèle cloud choisi", () => {
    render(<ModelPicker models={[]} value={{ role: "", cloud: "openrouter:qwen/qwen3-coder:free" }}
      onChange={vi.fn()} cloud={cloud} />);
    expect(screen.getByText("qwen/qwen3-coder:free")).toBeTruthy();
    expect(screen.getByText("· cloud")).toBeTruthy();
  });
});
