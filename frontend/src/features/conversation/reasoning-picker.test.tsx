import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { ReflexionParModele, ReglagesReflexion, libelleReflexion } from "./reasoning-picker";
import type { ModelSelection } from "./model-picker";
import type { SystemModelDTO } from "@/services/client";

/**
 * Le bouton « Réflexion » du chat (2026-10-01). L'opérateur : « pouvoir les
 * modifier directement depuis l'interface chat … en fonction des
 * possibilités des modèles », et une limite de jetons comme celle du
 * Qwen3.8 27B. Les réglages vivaient au fond du menu des modèles.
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
  modele({ tag: "ornith-1.5-9b-192k", thinking_control: "switch", reasoning_budget_max: 196608 }),
  modele({ tag: "qwen3.8-27b-iq3s-64k", thinking_control: "switch",
           reasoning_efforts: ["low", "medium", "xhigh"], reasoning_budget_max: 65536 }),
  modele({ tag: "lfm2.5-2.6b-125k", thinking_control: "model", reasoning_budget_max: 128000 }),
  modele({ tag: "qwen3-vl-4b-64k", vision: true }),
];

function ouvrir(value: ModelSelection = { role: "" }) {
  const onChange = vi.fn();
  render(<ReglagesReflexion models={MODELS} value={value} onChange={onChange} />);
  return { onChange, menu: within(screen.getByTestId("reasoning-menu")) };
}

describe("Réflexion — selon le modèle choisi", () => {
  it("offers the on/off switch where the template honours enable_thinking", () => {
    const { onChange, menu } = ouvrir({ role: "ornith-1.5-9b-192k" });
    fireEvent.click(menu.getByText("Désactivée"));
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ role: "ornith-1.5-9b-192k", thinking: false }));
  });

  it("shows effort levels only for a model that declares them", () => {
    const { menu } = ouvrir({ role: "ornith-1.5-9b-192k" });
    expect(menu.queryByText("xhigh")).toBeNull();
  });

  it("picking an effort keeps the same model", () => {
    const { onChange, menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    fireEvent.click(menu.getByText("medium"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "qwen3.8-27b-iq3s-64k", reasoningEffort: "medium" });
  });

  it("a model that decides on its own gets no switch, but a limit", () => {
    const { menu } = ouvrir({ role: "lfm2.5-2.6b-125k" });
    expect(menu.queryByText("Désactivée")).toBeNull();
    expect(menu.getByText(/décide lui-même/)).toBeInTheDocument();
    expect(menu.getByLabelText("Limite de jetons de réflexion")).toBeInTheDocument();
  });

  it("a model with no reasoning channel gets no reasoning control at all", () => {
    const { menu } = ouvrir({ role: "qwen3-vl-4b-64k" });
    expect(menu.getByText(/ne raisonne pas/)).toBeInTheDocument();
    expect(menu.queryByLabelText("Limite de jetons de réflexion")).toBeNull();
  });
});

describe("Réflexion — limite de jetons", () => {
  it("a preset sets the limit, Auto returns to the role's own", () => {
    const { onChange, menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    fireEvent.click(menu.getByText("1k"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "qwen3.8-27b-iq3s-64k", reasoningBudgetTokens: 1024 });
  });

  it("a typed limit is bounded by the model's window", () => {
    const { onChange, menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    fireEvent.change(menu.getByLabelText("Limite de jetons de réflexion"), { target: { value: "999999" } });
    expect(onChange).toHaveBeenLastCalledWith({ role: "qwen3.8-27b-iq3s-64k", reasoningBudgetTokens: 65536 });
  });

  it("presets above the window are not offered", () => {
    const { menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k" });
    expect(menu.getByText("8k")).toBeInTheDocument();
    render(<ReglagesReflexion models={[modele({ tag: "petit", thinking_control: "model", reasoning_budget_max: 2048 })]}
      value={{ role: "petit" }} onChange={vi.fn()} />);
    const petit = within(screen.getAllByTestId("reasoning-menu")[1]);
    expect(petit.getByText("2k")).toBeInTheDocument();
    expect(petit.queryByText("4k")).toBeNull();
  });

  it("turning reflection off clears effort and limit", () => {
    const { onChange, menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k", reasoningEffort: "low", reasoningBudgetTokens: 512 });
    fireEvent.click(menu.getByText("Désactivée"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "qwen3.8-27b-iq3s-64k", thinking: false });
  });
});

describe("Réflexion — en Auto", () => {
  it("offers the switch and the limit, but not effort, and says why", () => {
    const { onChange, menu } = ouvrir({ role: "" });
    expect(menu.queryByText("Effort")).toBeNull();
    expect(menu.getByText(/se règle sur un modèle choisi/)).toBeInTheDocument();
    fireEvent.click(menu.getByText("2k"));
    expect(onChange).toHaveBeenLastCalledWith({ role: "", reasoningBudgetTokens: 2048 });
  });

  it("the button says what is set", () => {
    expect(libelleReflexion({ role: "qwen3.8-27b-iq3s-64k", reasoningEffort: "low", reasoningBudgetTokens: 900 }, MODELS[1])).toBe("low · ≤ 900 jetons");
  });
});

describe("Réflexion — état affiché", () => {
  it("the chosen limit is the highlighted one, not Auto", () => {
    const { menu } = ouvrir({ role: "qwen3.8-27b-iq3s-64k", reasoningBudgetTokens: 512 });
    expect(menu.getByText("512").className).toContain("bg-hermes-cyan");
    const autos = menu.getAllByText("Auto");
    expect(autos[autos.length - 1].className).not.toContain("bg-hermes-cyan");
  });
});

describe("Réflexion — réflexion par modèle, durable", () => {
  function ouvrirAvec(models: SystemModelDTO[]) {
    const onSet = vi.fn();
    render(<ReflexionParModele models={models} onSet={onSet} />);
    return { onSet, section: within(screen.getByTestId("reflexion-par-modele")) };
  }

  it("lists only the models with a switch, and sets one without choosing it", () => {
    const { onSet, section } = ouvrirAvec(MODELS);
    expect(section.getByText("ornith-1.5-9b-192k")).toBeInTheDocument();
    expect(section.queryByText("lfm2.5-2.6b-125k")).toBeNull();
    expect(section.queryByText("qwen3-vl-4b-64k")).toBeNull();
    fireEvent.click(within(section.getByRole("group", { name: "Réflexion de ornith-1.5-9b-192k" })).getByText("Non"));
    expect(onSet).toHaveBeenLastCalledWith("ornith-1.5-9b-192k", false);
  });

  it("shows the stored state and can hand back to the task policy", () => {
    const models = MODELS.map((m) => m.tag === "ornith-1.5-9b-192k" ? { ...m, reflexion: false } : m);
    const { onSet, section } = ouvrirAvec(models);
    const groupe = within(section.getByRole("group", { name: "Réflexion de ornith-1.5-9b-192k" }));
    expect(groupe.getByText("Non").className).toContain("bg-hermes-cyan");
    fireEvent.click(groupe.getByText("Tâche"));
    expect(onSet).toHaveBeenLastCalledWith("ornith-1.5-9b-192k", null);
  });

  it("the button says when the model's own setting applies", () => {
    const models = MODELS.map((m) => m.tag === "ornith-1.5-9b-192k" ? { ...m, reflexion: false } : m);
    const modele = models.find((m) => m.tag === "ornith-1.5-9b-192k");
    expect(libelleReflexion({ role: "ornith-1.5-9b-192k" }, modele)).toBe("sans réflexion (modèle)");
  });
});
