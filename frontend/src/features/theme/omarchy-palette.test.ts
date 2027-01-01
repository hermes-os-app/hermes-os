/** Le contraste mesuré le 2026-12-23 : 2,16:1 sur Matte Black, 36 à 51 textes par écran. Chaque thème installé est contrôlé ;
 *  sans Omarchy (CI, autre machine), les deux thèmes recopiés ici suffisent à tenir la règle. */
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { contraste, variablesDePalette, type OmarchyThemePalette } from "./omarchy-palette";

const MATTE_BLACK = { accent: "#e68e0d", background: "#121212", dark_background: "#0d0d0d", darker_background: "#090909",
  lighter_background: "#1e1e1e", foreground: "#bebebe", light_foreground: "#8a8a8d", bright_foreground: "#bebebe",
  red: "#D35F5F", green: "#FFC107", bright_yellow: "#b90a0a", bright_green: "#FFC107", cyan: "#bebebe" };
const CLAIR = { accent: "#1e66f5", background: "#eff1f5", dark_background: "#e6e9ef", darker_background: "#dce0e8",
  lighter_background: "#ccd0da", foreground: "#4c4f69", light_foreground: "#5c5f77", bright_foreground: "#4c4f69",
  red: "#d20f39", green: "#40a02b", bright_yellow: "#df8e1d", bright_green: "#40a02b", cyan: "#179299" };

function installes(): [string, "dark" | "light", Record<string, string>][] {
  const racine = "/usr/share/omarchy/themes";
  if (!existsSync(racine)) return [];
  return readdirSync(racine).filter((t) => existsSync(join(racine, t, "colors.toml"))).map((t) => {
    const texte = readFileSync(join(racine, t, "colors.toml"), "utf8");
    const c = Object.fromEntries([...texte.matchAll(/^(\w+)\s*=\s*"([^"]+)"/gm)].map((m) => [m[1], m[2]]));
    return [t, c.mode === "light" ? "light" : "dark", c];
  });
}

const THEMES: [string, "dark" | "light", Record<string, string>][] = [["matte-black", "dark", MATTE_BLACK], ["clair", "light", CLAIR], ...installes()];

describe("palette Omarchy lisible", () => {
  it.each(THEMES)("%s : chaque texte se lit sur la page et sur une tuile", (theme, mode, colors) => {
    const v = variablesDePalette({ theme, mode, colors, source: null, available: true, reason: "" } as OmarchyThemePalette);
    const fond = v["--hermes-bg"]!;
    for (const nom of ["--hermes-dim", "--hermes-muted", "--hermes-text", "--hermes-sodium", "--hermes-alarm", "--hermes-gold", "--hermes-arc"]) {
      expect(contraste(v[nom]!, fond), `${theme} ${nom} ${v[nom]} sur ${fond}`).toBeGreaterThanOrEqual(4.5);
    }
    // Le texte discret reste plus discret que le texte courant.
    expect(contraste(v["--hermes-dim"]!, fond)).toBeLessThanOrEqual(contraste(v["--hermes-text"]!, fond) + .01);
  });

  it("prend le texte le plus lisible du thème, pas celui que son nom promet", () => {
    const v = variablesDePalette({ theme: "m", mode: "dark", colors: MATTE_BLACK, source: null, available: true, reason: "" } as OmarchyThemePalette);
    expect(v["--hermes-text"]).toBe("#bebebe");
  });
});
