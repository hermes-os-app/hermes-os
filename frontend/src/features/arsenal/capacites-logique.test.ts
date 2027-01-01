import { describe, expect, it } from "vitest";
import type { AgentSkills, IntelCapabilitiesDTO } from "@/services/client";
import { budget, construireLignes, filtrer, filtreDemande, groupes, signables } from "./capacites-logique";

const caps: IntelCapabilitiesDTO = {
  skills: [{ id: "skill:a", kind: "skill", name: "a", provider: "hermes-agent", available: true, context_cost_tokens: 800,
    context_cost_basis: "ESTIMATED", risk: null, risk_basis: "NOT_MEASURED", success_rate: null, latency_ms: null, evidence: {} }],
  tools: [{ id: "tool:git_status", kind: "tool", name: "git_status", provider: "hermes-os MCP", available: true, family: "git",
    context_cost_tokens: 120, context_cost_basis: "ESTIMATED", risk: null, risk_basis: "NOT_MEASURED", success_rate: null, latency_ms: null, evidence: {} }],
  totals: { skills: 1, tools: 1, tools_context_tokens: 8362, skills_context_tokens: 176305 },
  not_measured: ["success_rate", "latency_ms"],
};
const agent: AgentSkills = {
  total: 2, racine: "/s", correlation_impossible: "G-27",
  domaines: [{ nom: "dev", competences: [
    { nom: "a", description: "fait a", provenance: "systeme_intacte", provenance_preuve: "m", confiance: "empreinte_connue" },
    { nom: "b", description: "", provenance: "generee_par_l_agent", provenance_preuve: "m", confiance: "empreinte_divergente" },
  ] }],
};

describe("capacités — dérivations", () => {
  it("le paramètre de navigation des anciennes vues choisit le filtre (ALIAS_VUES skills/outils)", () => {
    expect(filtreDemande("skills")).toBe("skills");
    expect(filtreDemande("outils")).toBe("outils");
    expect(filtreDemande(null)).toBe("skills");
  });

  it("une skill sans coût lu garde un coût null, jamais 0 (un 0 se lirait « gratuit »)", () => {
    const l = construireLignes({ agent, caps });
    expect(l.find((x) => x.nom === "a")?.jetons).toBe(800);
    expect(l.find((x) => x.nom === "b")?.jetons).toBeNull();
    expect(l.every((x) => x.reussite === null)).toBe(true);
  });

  it("le budget reste absent tant que le coût n'est pas lu", () => {
    expect(budget(undefined)).toBeNull();
    const b = budget(caps)!;
    expect(Math.round(b.partOutils)).toBe(13);
    expect(b.fenetresSkills).toBeCloseTo(2.69, 1);
  });

  it("filtre par genre, domaine et texte sans mélanger les genres", () => {
    const l = construireLignes({ agent, caps, outilsAgent: { success: true, total: 1, familles: [] } });
    expect(filtrer(l, { filtre: "outils", texte: "", groupe: null }).map((x) => x.nom)).toEqual(["git_status"]);
    expect(filtrer(l, { filtre: "tout", texte: "", groupe: { genre: "skill", nom: "dev" } })).toHaveLength(2);
    expect(filtrer(l, { filtre: "mcp", texte: "", groupe: null }).map((x) => x.nom)).toEqual(["hermes-os"]);
    expect(groupes(l, "outil")).toEqual([{ nom: "git", n: 1 }]);
  });

  it("le lot de signature exclut une skill en alerte", () => {
    expect(signables(agent)).toEqual(["a"]);
  });
});
