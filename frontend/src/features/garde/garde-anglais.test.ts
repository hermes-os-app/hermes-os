import { expect, it } from "vitest";
import en from "@/langues/en.json";
import { creerTraducteur } from "@/lib/langue";
import { GESTES, phraseDeDecision } from "./garde-logique";

/** 2026-12-31 : en anglais, la Garde demandait « The agent: supprimer duplicates ». */
it("dit chaque geste en anglais, pour tous ceux qui peuvent demander", () => {
  const t = creerTraducteur(en as Record<string, string>);
  const reste = [];
  for (const requesting_agent of ["atlas", "hermes-agent", "conversation", "omarchy", "hermes-os.cockpit", "hermes-os.stockage"]) {
    for (const [action_type, geste] of Object.entries(GESTES)) {
      if (!geste || action_type === "cockpit_action") continue;
      const dite = t(phraseDeDecision({ action_type, requesting_agent, description: "", target_path: "/home/you/Pictures/duplicates", portee_racine: null }));
      if (dite.includes(geste) || !dite.endsWith(" duplicates") || / : /.test(dite)) reste.push(dite);
    }
  }
  expect(reste).toEqual([]);
});
