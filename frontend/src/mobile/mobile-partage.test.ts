/**
 * La sphère de Jarvis et les couleurs du téléphone sont celles du Cockpit
 * (§9.3b, demandes de l'opérateur du 2026-10-08). `mobile/js/` en porte une version
 * transpilée ; si la source change sans régénération, le téléphone
 * dessinerait une autre orbe que le Cockpit sans que rien ne le dise.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { CIBLE, SOURCES, anglais, transpiler } from "../../scripts/mobile-partage.mjs";
import en from "@/langues/en.json";
import { ALLURES } from "@/features/conversation/orbe-allures";
import { creerTraducteur } from "@/lib/langue";

describe("modules partagés avec le client mobile", () => {
  for (const [nom, source] of Object.entries(SOURCES as Record<string, string>)) {
    it(`mobile/js/${nom} est à jour — sinon : npm run build:mobile-partage`, () => {
      expect(readFileSync(resolve(CIBLE, nom), "utf8")).toBe(transpiler(source));
    });
  }
});

describe("l'anglais du téléphone", () => {
  // 2027-01-01 : Hermes OS était en anglais, son écran de voix restait en français dans la même vidéo.
  it("a la traduction de chaque texte de mobile/js, et son dictionnaire est à jour", () => {
    const { extraireMobile } = createRequire(import.meta.url)("../../scripts/extraire-textes.cjs") as { extraireMobile: () => string[] };
    const cles = extraireMobile();
    expect(cles.length).toBeGreaterThan(300);
    expect(cles.filter((c) => !(c in en))).toEqual([]);
    expect(readFileSync(resolve(CIBLE, "anglais.js"), "utf8")).toBe(anglais());
  });

  it("dit chaque activité de Hermes avec son sujet, durée comprise", () => {
    const t = creerTraducteur(JSON.parse(anglais().split("export default ")[1].replace(/;\s*$/, "")) as Record<string, string>);
    for (const { libelle } of Object.values(ALLURES)) {
      if (!libelle || /^(erreur|interrompu|Hermes )/.test(libelle)) continue;
      const dit = t(`Hermes ${libelle}`);
      expect(dit, libelle).toMatch(/^(Hermes is |Approved|Refused)/);
    }
    expect(t("Hermes réfléchit… 12 s sur 40 environ")).toBe("Hermes is thinking… 12 s of about 40");
    expect(t("2 décisions t'attendent")).toBe("2 decisions waiting for you");
    expect(t("Maintiens pour parler. Voix simple : délai dépassé")).toBe("Hold to talk. Simple voice: timed out");
  });
});
