/** Contrats de dérivation de l'onglet Bancs : un chiffre absent reste
 *  « non mesuré », jamais 0 ; « 100 % » sur un seul pouce ne s'affiche pas
 *  (incident §9.3 Lot D, item 20). */
import { describe, expect, it } from "vitest";
import { avisParModele, fmtAvis, fmtDebit, fmtDuree, fmtPremierJeton, latencesParModele, metriquesLues } from "./bancs-logique";

describe("bancs-logique", () => {
  it("médianes de latence par modèle, sur les seuls tours qui les portent", () => {
    const m = latencesParModele([
      { result: "success", first_token_ms: 1000, tokens_per_second: 40, routing_decision: { model_selected: "a", switch_cost_s: 3 } },
      { result: "failure", first_token_ms: 3000, routing_decision: { model_selected: "a" } },
      { result: "success", routing_decision: { model_selected: "b" } },
      { result: "success", first_token_ms: 10 },
    ]);
    expect(m.get("a")).toEqual({ tours: 2, premierJetonMs: 3000, debit: 40, recharges: 1, echecs: 1 });
    expect(m.get("b")?.premierJetonMs).toBeNull();
    expect(fmtPremierJeton(m.get("b")?.premierJetonMs)).toBe("non mesuré");
    expect(fmtDebit(null)).toBe("non mesuré");
    expect(m.size).toBe(2);
  });

  it("un taux d'avis seulement à partir de cinq, un décompte en dessous", () => {
    const a = avisParModele([
      { modele: "m5", avis: 3, utiles: 2 }, { modele: "m5", avis: 2, utiles: 2 },
      { modele: "m1", avis: 1, utiles: 1 },
    ]);
    expect(fmtAvis(a.get("m5"))).toBe("80 %");
    expect(fmtAvis(a.get("m1"))).toBe("1/1");
    expect(fmtAvis(undefined)).toBe("aucun");
  });

  it("aucune durée ni métrique inventée", () => {
    expect(fmtDuree(null)).toBe("non estimée");
    expect(fmtDuree(6720)).toBe("1 h 52");
    expect(metriquesLues({ score: 0.5, absent: null }, ["score", "absent", "autre"])).toEqual([["score", "0.500"]]);
  });

  it("une métrique par palier se lit, sans [object Object]", () => {
    const lues = metriquesLues({ rappel_par_palier: { "0": 1, "75": null }, positions_perdues: { "75": [0, 25] } },
      ["rappel_par_palier", "positions_perdues"]);
    expect(lues).toEqual([["rappel_par_palier", "0 : 1 · 75 : —"], ["positions_perdues", "75 : 0, 25"]]);
  });
});
