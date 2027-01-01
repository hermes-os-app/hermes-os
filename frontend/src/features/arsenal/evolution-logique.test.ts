/** Évolution : approuvé n'est pas appliqué, une décision sans issue n'est
 *  pas « en cours », un compteur inconnu n'est pas 0. */
import { describe, expect, it } from "vitest";
import type { IntelDecisionSummaryDTO, IntelEvolutionDTO } from "@/services/client";
import { constat, ecluses, fmt, gestes, grouperSignaux, jugement, lireSignal } from "./evolution-logique";

const prop = (o: Partial<IntelEvolutionDTO>): IntelEvolutionDTO => ({
  proposal_id: "p", created_at: 0, kind: "system_detection", applicable: false, status: "detected",
  title: "t", description: "d", target: "x", provenance: "e", ...o,
});
const dec = (outcome: IntelDecisionSummaryDTO["outcome"]): IntelDecisionSummaryDTO => ({
  decision_id: "d", created_at: 0, kind: "primary", task: {}, model: "m", runtime: null, num_ctx: null,
  policy_version: 0, confidence: null, calibrated_confidence: null, estimates_source: null, outcome,
});

describe("evolution-logique", () => {
  it("le constat ne dit « appliqué » que d'un statut appliqué ou vérifié", () => {
    expect(constat([])).toBe("Aucun signal détecté");
    expect(constat([prop({ status: "approved" }), prop({}), prop({})])).toBe("3 signaux détectés, aucun encore appliqué");
    expect(constat([prop({ status: "verified" })])).toBe("1 signal détecté, 1 appliqué");
  });

  it("les écluses comptent des faits du dossier ; des runs inconnus restent inconnus", () => {
    const e = ecluses([prop({}), prop({ status: "rejected" }), prop({ status: "simulated", simulation: { verdict: "ok" } })], null);
    expect(e.map((x) => x.n)).toEqual([null, 3, 2, 1, 0, 0]);
  });

  it("une détection sans applicateur ne propose jamais « appliquer »", () => {
    expect(gestes(prop({ status: "approved", applicable: false }))).toEqual(["reject"]);
    expect(gestes(prop({ status: "approved", applicable: true }))).toEqual(["apply", "reject"]);
  });

  // Le 2026-12-23, 200 signaux affichaient 400 boutons pour deux constats, en anglais et en millisecondes.
  it("le même constat relevé plusieurs fois fait une ligne, la dernière valeur en clair", () => {
    const g = grouperSignaux([
      prop({ title: "Agent avg duration high: 185066ms", created_at: 1 }), prop({ title: "Agent avg duration high: 234402ms", created_at: 9 }),
      prop({ title: "Agent success rate low: 35.0%" }), prop({ title: "Agent avg duration high: 1ms", status: "rejected" }),
    ]);
    expect(g.map((x) => [x.phrase, x.statut, x.propositions.length])).toEqual([
      ["Les agents mettent trop de temps", "detected", 2], ["Les agents ratent trop de tâches", "detected", 1], ["Les agents mettent trop de temps", "rejected", 1],
    ]);
    expect(lireSignal(g[0].propositions[0].title).valeur).toBe("3 min 54 en moyenne");
    expect(lireSignal("Something new: 3")).toEqual({ phrase: "Something new: 3", valeur: null });
  });

  it("sans issue : « non jugée », jamais « en cours »", () => {
    expect(jugement(dec(null))).toBe("non jugée");
    expect(jugement(dec({ success: true, executed_model: "m", override: true, duration_ms: 1, regret: null, regret_basis: null }))).toBe("dérogation");
    expect(fmt(null)).toBe("non mesuré");
  });
});
