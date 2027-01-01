import { describe, expect, it } from "vitest";
import { lireDiff, versionDe } from "./diff";
import { filtrer, lignesRegistre, ROLE_DE_TRAVAIL } from "./registre-modele";
import type { TravailFactory } from "@/services/client";
import type { ResumeExecution } from "@/types/execution";

const DIFF = [
  "--- a/site/index.html", "+++ b/site/index.html", "@@ -12,3 +12,3 @@", " <header>", "-<nav>vieux</nav>", "+<nav>neuf</nav>", " </header>",
  "--- /dev/null", "+++ b/README.md", "@@ -0,0 +1,2 @@", "+# Titre", "+texte",
  "", "# Non détaillés ici (à lire dans le workspace) :", "# - assets/hero.png (binaire)",
].join("\n");

describe("lecture du diff de la Factory", () => {
  it("numérote les lignes, compte les ajouts et dit ce que le backend a omis", () => {
    const d = lireDiff(DIFF);
    expect(d.fichiers.map((f) => [f.chemin, f.nature, f.ajouts, f.retraits])).toEqual([
      ["site/index.html", "modifie", 1, 1], ["README.md", "cree", 2, 0]]);
    expect(d.fichiers[0].lignes.find((l) => l.nature === "ajout")).toMatchObject({ nouveau: 13, ancien: null });
    expect(d.omis).toEqual([{ chemin: "assets/hero.png", raison: "binaire" }]);
  });
  it("avant et après ne reprennent que ce que le diff porte", () => {
    const f = lireDiff(DIFF).fichiers[0];
    expect(versionDe(f, "avant")).toContain("vieux");
    expect(versionDe(f, "avant")).not.toContain("neuf");
    expect(versionDe(f, "apres")).toContain("neuf");
  });
  it("un diff vide ne produit rien, sans erreur", () => {
    expect(lireDiff("")).toEqual({ fichiers: [], omis: [] });
    expect(lireDiff(undefined).fichiers).toEqual([]);
  });
});

describe("registre", () => {
  const travail = { id: "t1", titre: "Long", projet_id: "p", workspace: "/x/proj", statut: "COMPLETED", cycle: 2, reprises: 0,
    cree_le: 100, modifie_le: 400, fini_le: 400, changements: { qualite: "contredite" } } as unknown as TravailFactory;
  const mission = (id: string, titre: string, extra: Partial<ResumeExecution> = {}) => ({ id, mode: "mission", titre, statut: "completed", phase: "terminee",
    vivant: false, cree_le: "2026-10-22T10:00:00Z", fini_le: "2026-10-22T10:05:00Z", progression: 100, taches: 1, projet: "/a/b", ...extra }) as ResumeExecution;

  it("les missions de rôle d'un travail long ne sont pas des travaux : elles sont ses exécutions", () => {
    expect(ROLE_DE_TRAVAIL.test("[UX_REVIEW] Site vitrine")).toBe(true);
    const l = lignesRegistre([travail], [mission("m1", "[UX_REVIEW] Site"), mission("m2", "Note de version")], [], []);
    expect(l.map((x) => x.titre).sort()).toEqual(["Long", "Note de version"]);
    expect(l.some((x) => x.titre.startsWith("[UX_REVIEW]"))).toBe(false);
  });
  it("le verdict vient de la preuve disque ; sans mesure, « non mesuré », jamais « vérifié »", () => {
    const l = lignesRegistre([travail], [mission("m2", "Sans qualité")], [], []);
    expect(l.find((x) => x.id === "t1")?.verdict).toBe("contredit");
    expect(l.find((x) => x.id === "m2")?.verdict).toBe("non_mesure");
    expect(filtrer(l, "contredit", "tous", "")).toHaveLength(1);
    expect(filtrer(l, "tous", "petit", "sans")).toHaveLength(1);
  });
});
