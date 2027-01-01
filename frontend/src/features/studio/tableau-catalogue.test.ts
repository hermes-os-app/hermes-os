import { beforeEach, describe, expect, it } from "vitest";
import type { WorkflowDTO } from "@/services/api/studio";
import { OUTILS, suivreLeCatalogue } from "./tableau";

const NOMS = [...new Set(OUTILS.map((o) => o.workflow)), "recavsr_image"];
const catalogue = (absents: string[] = []) => Object.fromEntries(NOMS.map((n) => [n, { pret: !absents.includes(n), parametres: {}, tailles: [] }])) as unknown as Record<string, WorkflowDTO>;
const outil = (id: string) => OUTILS.find((o) => o.id === id);

describe("les outils du Studio suivent ce que la machine sait rendre", () => {
  beforeEach(() => suivreLeCatalogue(catalogue()));

  it("ne change rien quand tous les modèles sont là", () => {
    const avant = JSON.stringify(OUTILS);
    suivreLeCatalogue(catalogue());
    expect(JSON.stringify(OUTILS)).toBe(avant);
    suivreLeCatalogue({});
    expect(JSON.stringify(OUTILS)).toBe(avant);
  });

  it("sans H3 Image, l'image clé passe par Krea 2, et ce qui manque se dit", () => {
    suivreLeCatalogue(catalogue(["h3_image_cle", "h3_visages"]));
    expect(outil("cle")?.workflow).toBe("krea2_image");
    expect(outil("cle_krea")).toBeUndefined();
    expect(outil("visages")?.nom).toContain("modèle absent");
  });

  it("un modèle installé depuis rend son outil sans recharger la page", () => {
    suivreLeCatalogue(catalogue(["h3_image_cle", "h3_visages"]));
    suivreLeCatalogue(catalogue());
    expect(outil("cle")?.workflow).toBe("h3_image_cle");
    expect(outil("visages")?.nom).toBe("Corriger les visages");
    expect(outil("cle_krea")).toBeDefined();
  });
});
