import { describe, expect, it } from "vitest";
import { VIEW_IDS } from "./cockpit-shell";
import { NAV_GROUPS, ALL_NAV_ITEMS, ALIAS_VUES, NOEUDS_ARSENAL, NOEUDS_ATELIER, RACCOURCIS } from "./nav-model";

/** Guards a real defect: Dashboard called `setActiveView("events")` and
 * `setActiveView("health")`, neither of which was a registered view in
 * cockpit-shell.tsx — the click silently fell back to Dashboard instead of
 * navigating anywhere. This asserts navigation targets ⊆ the view registry
 * so a future dead/ghost reference fails a test instead of a click. */

// Static setActiveView(...) string literals used outside the nav-model
// registry (rail.tsx and command-palette.tsx derive their ids dynamically
// from NAV_GROUPS/ALL_NAV_ITEMS, already covered below).
const OTHER_STATIC_TARGETS = [
  // dashboard-view.tsx
  "missions", "agents", "governance", "runtime", "system",
  // omarchy-center.tsx
  "governance",
];

/** Une cible statique est bonne si elle est une vue enregistrée, ou un ancien
 *  identifiant que `ALIAS_VUES` redirige vers une vue enregistrée (le store
 *  applique l'alias avant d'afficher). */
const resout = (id: string) => VIEW_IDS.includes(id) || (id in ALIAS_VUES && VIEW_IDS.includes(ALIAS_VUES[id][0]));

describe("cockpit navigation targets stay inside the view registry", () => {
  it("every NAV_GROUPS item id resolves to a registered view", () => {
    for (const item of ALL_NAV_ITEMS) {
      expect(VIEW_IDS).toContain(item.id);
    }
  });

  it("every NAV_GROUPS defaultView resolves to a registered view", () => {
    for (const group of NAV_GROUPS) {
      expect(VIEW_IDS).toContain(group.defaultView);
    }
  });

  it("every other static setActiveView(...) target resolves to a registered view", () => {
    for (const id of OTHER_STATIC_TARGETS) {
      expect(resout(id), `${id} ne mène nulle part`).toBe(true);
    }
  });

  it("chaque nœud de l'Arsenal, de l'Atelier et chaque raccourci de la palette ouvre son écran", () => {
    // 2026-12-31 : « Catalogue de modèles » menait au Foyer, absent de la table des vues sans qu'aucun test ne le dise.
    for (const id of [...NOEUDS_ARSENAL, ...NOEUDS_ATELIER, ...RACCOURCIS.map((r) => r.vue)]) {
      expect(resout(id), `${id} ne mène nulle part`).toBe(true);
    }
  });

  it("keeps legacy aliases (persisted links) resolvable, not dropped silently", () => {
    // Refonte Braise : les anciens identifiants ne sont plus des vues, ils
    // sont redirigés — un lien persisté arrive au bon onglet.
    for (const alias of ["policy", "knowledge", "alexandrie", "missions", "skills", "tools", "runtime", "operations"]) {
      expect(resout(alias), `${alias} ne mène nulle part`).toBe(true);
    }
  });

  it("no longer registers the dead 'events' or 'health' ids Dashboard used to target", () => {
    // They were never real views; the fix routes through "runtime" (with a
    // sub-tab param) and "system" instead of inventing these as new views.
    expect(VIEW_IDS).not.toContain("events");
    expect(VIEW_IDS).not.toContain("health");
  });
});
