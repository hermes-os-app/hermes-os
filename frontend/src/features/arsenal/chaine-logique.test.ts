import { describe, expect, it } from "vitest";
import { agentsParModele, etSi, lirePalette, propositionsParModele, servisLeJour, shadowParModele } from "./chaine-logique";

const carte = { totalGio: 16, occupeGio: 13, libreGio: 3, pctOccupe: 81, pctLibre: 19 };

describe("etSi", () => {
  it("ne conclut pas qu'un modèle tient quand l'occupation n'est pas mesurée", () => {
    expect(etSi({ loaded: false, gio: 1 }, { ...carte, occupeGio: null })).toEqual({
      genre: "inconnu", raison: "occupation de la carte non mesurée",
    });
  });
  it("compare l'empreinte à la place restante, pas à la VRAM libre", () => {
    expect(etSi({ loaded: false, gio: 2 }, carte).genre).toBe("tient");
    expect(etSi({ loaded: false, gio: 3.5 }, carte).genre).toBe("deborde");
  });
  it("un modèle non mesuré reste inconnu, jamais 0", () => {
    expect(etSi({ loaded: false, gio: null }, carte).genre).toBe("inconnu");
    expect(etSi({ loaded: true, gio: null }, carte).genre).toBe("resident");
  });
});

describe("propositionsParModele", () => {
  it("ignore une proposition qui est déjà en place ou absente", () => {
    const m = propositionsParModele([
      { role_config: "code", en_place: "a", proposition: "b" },
      { role_config: "swift", en_place: "b", proposition: "b" },
      { role_config: "vision", en_place: "c", proposition: null },
    ]);
    expect([...m.keys()]).toEqual(["b"]);
    expect(m.get("b")).toEqual([{ role: "code", enPlace: "a", propose: "b" }]);
  });
});

describe("agentsParModele", () => {
  it("ne relie un agent qu'à son modèle préféré déclaré", () => {
    const { parModele, routes } = agentsParModele([{ name: "Atlas", preferred_model: "q" }, { name: "Echo" }]);
    expect(parModele.get("q")?.map((a) => a.name)).toEqual(["Atlas"]);
    expect(routes.map((a) => a.name)).toEqual(["Echo"]);
  });
});

describe("shadowParModele", () => {
  it("compte les essais par alternative et nomme la production, sans conclure", () => {
    const m = shadowParModele([
      { model: "oss", status: "completed", production_model: "q27" },
      { model: "oss", status: "failed", production_model: "q27" },
      { status: "completed" },
    ]);
    expect(m.get("oss")).toEqual({ essais: 2, termines: 1, contre: ["q27"] });
    expect(m.size).toBe(1);
  });
});

describe("servisLeJour", () => {
  const maintenant = 10 * 86_400 + 3600;
  const d = (jour: number, model: string, exec: string | null = null) =>
    ({ created_at: jour * 86_400 + 100, model, outcome: exec ? { executed_model: exec } : null });
  it("rejoue le modèle exécuté du jour demandé, pas celui choisi", () => {
    const decisions = [d(10, "a", "b"), d(10, "a"), d(9, "c")];
    expect([...servisLeJour(decisions, 0, maintenant)]).toEqual([["b", 1], ["a", 1]]);
    expect([...servisLeJour(decisions, 1, maintenant)]).toEqual([["c", 1]]);
    expect(servisLeJour(decisions, 2, maintenant).size).toBe(0);
  });
});

describe("lirePalette", () => {
  const ctx = { roles: ["code", "code_agentic", "vision"], modeles: ["gpt-oss-20b-128k", "qwen3.8-27b"], noeuds: ["bancs", "rôles", "capacités"] };
  it("comprend servir, rétablir, mesurer et aller, accents ignorés", () => {
    expect(lirePalette("servir code avec gpt-oss", ctx)).toEqual({ genre: "servir", role: "code", modele: "gpt-oss-20b-128k" });
    expect(lirePalette("Rétablir vision", ctx)).toEqual({ genre: "retablir", role: "vision" });
    expect(lirePalette("mesurer qwen", ctx)).toEqual({ genre: "mesurer", modele: "qwen3.8-27b" });
    expect(lirePalette("roles", ctx)).toEqual({ genre: "aller", noeud: "rôles" });
  });
  it("refuse une phrase dont un nom ne correspond à rien", () => {
    expect(lirePalette("servir code avec inexistant", ctx)).toBeNull();
    expect(lirePalette("", ctx)).toBeNull();
  });
});
