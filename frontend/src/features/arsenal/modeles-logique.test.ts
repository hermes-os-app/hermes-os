import { describe, expect, it } from "vitest";
import { carteMemoire, lignesDuRatelier, fenetre, gioFr } from "./modeles-logique";
import type { SystemModelDTO, SystemModelRoleDTO } from "@/services/client";

const modele = (p: Partial<SystemModelDTO>): SystemModelDTO => ({
  tag: "m", gguf: "m.gguf", roles: [], loaded: false, context_max: 65536, context_native: 65536, vram_gb: 10,
  vision: false, kv_default: { ctk: "f16", ctv: "f16" }, kv_applied: { ctk: "q4_0", ctv: "q4_0" },
  thinking_control: "switch", reasoning_efforts: null, reasoning_budget_max: null, note: null,
  num_ctx_applied: 65536, num_ctx_override: null, extra_args_default: [], extra_args_applied: [],
  extra_args_override: null, label: null, ...p,
});
const role = (p: Partial<SystemModelRoleDTO>) => ({ role: "r", model: "m", tier: "", vram_gb: null, always_loaded: false,
  loaded: false, installe: true, description: "", benchmarked: true, reasoning_efforts: null, ...p }) as SystemModelRoleDTO;

describe("râtelier des modèles", () => {
  it("une empreinte non mesurée reste null (jamais 0) et passe après les mesurées", () => {
    const l = lignesDuRatelier([modele({ tag: "a", vram_gb: null }), modele({ tag: "b", vram_gb: 5 })], []);
    expect(l.map((x) => x.tag)).toEqual(["b", "a"]);
    expect(l[1]!.gio).toBeNull();
    expect(gioFr(l[1]!.gio)).toBe("non mesuré");
  });

  it("un modèle Ollama qui sert un rôle apparaît, sans fenêtre ni KV inventés", () => {
    const l = lignesDuRatelier([modele({ tag: "a" })], [role({ role: "reranker", model: "rr" })]);
    const rr = l.find((x) => x.tag === "rr")!;
    expect(rr.moteur).toBe("Ollama");
    expect(rr.fenetre).toBeNull();
    expect(rr.kv).toBeNull();
    expect(fenetre(rr.fenetre)).toBe("—");
  });

  it("le résident passe en tête", () => {
    const l = lignesDuRatelier([modele({ tag: "a", vram_gb: 12 }), modele({ tag: "b", vram_gb: 3, loaded: true })], []);
    expect(l[0]!.tag).toBe("b");
  });
});

describe("carte mémoire", () => {
  it("occupation non mesurée : pas de pourcentage, jamais une carte vide", () => {
    const c = carteMemoire({ vram_total_bytes: 16 * 1024 ** 3, vram_used_bytes: 0, vram_free_bytes: 0, available: true, occupation_mesuree: false });
    expect(c?.pctOccupe).toBeNull();
    expect(c?.occupeGio).toBeNull();
  });
  it("sans carte : null", () => {
    expect(carteMemoire(null)).toBeNull();
  });
});
