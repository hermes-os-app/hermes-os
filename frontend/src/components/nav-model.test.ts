import { describe, expect, it } from "vitest";

import { ALIAS_VUES, ALL_NAV_ITEMS, NAV_GROUPS, NOEUDS_ARSENAL, RACCOURCIS, TIROIRS_GARDE, VUES_HORS_LIEUX, navGroupForView } from "./nav-model";
import { useCockpitStore } from "@/hooks/use-store";
import { lireVueDepuisUrl } from "@/hooks/use-url-vue";

/** Refonte Braise (2026-10-23, structure validée par l'opérateur) : sept
 *  lieux, onglets épurés, aucune fonction en double. Remplace le contrat à huit
 *  Centers (§15), dont les onglets Missions et Code sont supprimés : la Factory
 *  prend les petites comme les longues missions. */
describe("Navigation en sept lieux", () => {
  it("expose exactement les sept lieux, dans l'ordre", () => {
    expect(NAV_GROUPS.map((g) => g.label)).toEqual([
      "Foyer", "Dialogue", "Atelier", "Arsenal", "Mémoire", "Studio", "Garde",
    ]);
    expect(NAV_GROUPS.map((g) => g.ref)).toEqual(["01", "02", "03", "04", "05", "06", "07"]);
  });

  it("range chaque onglet sous le lieu que la maquette validée lui assigne", () => {
    const sous = (id: string) => ALL_NAV_ITEMS.filter((i) => i.groupId === id).map((i) => i.label);
    // 2026-12-23 : l'agenda, les menus et les courses du foyer (audit E2).
    expect(sous("foyer")).toEqual(["Foyer", "Quotidien"]);
    expect(sous("dialogue")).toEqual(["Conversation", "Voix"]);
    // 2026-11-14 : l'Atelier tient sur une page, en canevas (maquette validée) ; ses anciens sous-onglets sont des nœuds.
    expect(sous("atelier")).toEqual(["Atelier"]);
    expect(sous("arsenal")).toEqual(["Arsenal"]);
    // 2026-11-14 : la Mémoire tient sur une page en couches (maquette B validée) ; ses anciens sous-onglets sont des couches.
    expect(sous("memoire")).toEqual(["Mémoire"]);
    expect(sous("studio")).toEqual(["Studio"]);
    // 2026-11-15 : la Garde tient sur une page (maquette A validée) ; ses six anciens onglets sont des tiroirs.
    expect(sous("garde")).toEqual(["Garde"]);
  });

  it("ne garde ni onglet Missions ni onglet Code", () => {
    const labels = ALL_NAV_ITEMS.map((i) => i.label.toLowerCase());
    expect(labels).not.toContain("missions");
    expect(labels).not.toContain("code");
    expect(ALL_NAV_ITEMS.map((i) => i.id)).not.toContain("code_intelligence");
  });

  it("une vue fusionnée mène à son onglet, jamais à une vue disparue", () => {
    const ids = new Set(ALL_NAV_ITEMS.map((i) => i.id));
    const atteignables = new Set<string>([...ids, ...NOEUDS_ARSENAL, ...TIROIRS_GARDE]);
    for (const [ancienne, [cible]] of Object.entries(ALIAS_VUES)) {
      expect(ids.has(ancienne), `${ancienne} est encore dans la navigation`).toBe(false);
      expect(atteignables.has(cible), `${cible} n'existe pas`).toBe(true);
    }
    useCockpitStore.getState().setActiveView("autonomous");
    expect(useCockpitStore.getState().activeView).toBe("factory");
    expect(useCockpitStore.getState().activeViewParam).toBeNull();
    // Missions devient le Chantier ; Skills et Outils tombent dans Capacités.
    useCockpitStore.getState().setActiveView("missions");
    expect(useCockpitStore.getState().activeView).toBe("factory");
    useCockpitStore.getState().setActiveView("tools");
    expect(useCockpitStore.getState().activeView).toBe("capacites");
    expect(useCockpitStore.getState().activeViewParam).toBe("outils");
  });

  it("les anciens onglets de l'Atelier mènent encore au canevas (liens persistés, palette)", () => {
    for (const ancien of ["commande", "programmes", "execution", "workspace"]) {
      expect(ALL_NAV_ITEMS.some((i) => i.id === ancien), `${ancien} est encore un onglet`).toBe(false);
      expect(ALIAS_VUES[ancien], `${ancien} ne doit pas être redirigé : il centre son nœud`).toBeUndefined();
    }
  });

  it("n'offre aucune vue deux fois — pas de navigation doublonnée", () => {
    const ids = ALL_NAV_ITEMS.map((i) => i.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).not.toContain("deployment");
  });

  it("chaque Center ouvre sur une de ses propres sous-vues", () => {
    for (const g of NAV_GROUPS) {
      expect(g.items.map((i) => i.id)).toContain(g.defaultView);
    }
  });
});

describe("navGroupForView", () => {
  // 2026-12-23 : « registre complet » titrait la page « HERMES OS » et n'allumait aucun lieu.
  it("rattache chaque tiroir et chaque nœud à son lieu", () => {
    for (const v of TIROIRS_GARDE) expect(navGroupForView(v)?.id).toBe("garde");
    for (const v of NOEUDS_ARSENAL) expect(navGroupForView(v)?.id).toBe("arsenal");
    expect(navGroupForView("execution")?.id).toBe("atelier");
    expect(navGroupForView("inconnue")).toBeUndefined();
  });
});

describe("Liens profonds (§16)", () => {
  it("relit la vue et le sous-onglet depuis l'URL", () => {
    expect(lireVueDepuisUrl("?vue=runtime&onglet=evenements")).toEqual({ vue: "runtime", onglet: "evenements" });
    expect(lireVueDepuisUrl("?vue=missions")).toEqual({ vue: "missions", onglet: null });
    expect(lireVueDepuisUrl("")).toBeNull();
  });
});

describe("RACCOURCIS (palette → onglet d'un lieu)", () => {
  // 2026-09-30 : les mesures du §9.3 Lot A étaient livrées mais jugées
  // invisibles — l'onglet Benchmark est sous le tableau de flotte. Un
  // raccourci qui viserait une vue inexistante ramènerait au Cockpit.
  it("ne visent que des vues réelles, sans doublon d'identifiant", () => {
    const vues = new Set<string>([...ALL_NAV_ITEMS.map((i) => i.id), ...NOEUDS_ARSENAL, ...TIROIRS_GARDE, ...VUES_HORS_LIEUX]);
    for (const r of RACCOURCIS) expect(vues.has(r.vue)).toBe(true);
    const ids = [...ALL_NAV_ITEMS, ...RACCOURCIS].map((i) => i.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("rend la qualification et les routes trouvables par leurs propres mots", () => {
    // CONTRAT REMPLACÉ (2026-10-15) : ce test affirmait que l'ancien onglet
    // Benchmark (énergie, MBU, régime) et le raccourci « suites reconnues »
    // étaient trouvables. L'ancienne batterie S1-S8 n'est plus affichée : le
    // raccourci « reconnues » est retiré, « benchmark » pointe la qualification.
    const trouve = (mot: string) =>
      RACCOURCIS.filter((r) => `${r.label} ${r.keywords}`.toLowerCase().includes(mot)).map((r) => r.id);
    expect(trouve("qualification")).toContain("raccourci:benchmark");
    expect(trouve("toolcall")).not.toContain("raccourci:reconnues");
    expect(RACCOURCIS.map((r) => r.id)).not.toContain("raccourci:reconnues");
    expect(trouve("économies")).toContain("raccourci:routes");
  });
});
