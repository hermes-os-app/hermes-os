import { describe, expect, it, vi } from "vitest";
import { repartirAgents, recenserSante, libelleCouverture, lireRuntime, nomDisque } from "./etats";
import { niveau, lirePression } from "./pression";
import { clesPourSujet, creerRegroupeur } from "./invalidations";
import { lireEvenement, activiteSignificative } from "./activite";
import type { DisqueDTO } from "@/services/client";
import type { ResourceStatus } from "@/types/hermes";

/** Les lectures du Cockpit, chacune sur le défaut qu'elle empêche. */

const GIO = 1024 ** 3;

describe("agents", () => {
  it("un agent en échec, en pause ou en reprise n'est pas « hors ligne »", () => {
    const r = repartirAgents(["READY", "BUSY", "FAILED", "PAUSED", "RECOVERING", "STOPPED"]);
    expect(r.disponibles).toBe(2);
    expect(Object.fromEntries(r.etats.map((e) => [e.cle, e.n]))).toEqual({ BUSY: 1, READY: 1, RECOVERING: 1, PAUSED: 1, FAILED: 1, STOPPED: 1 });
    expect(r.inconnus).toEqual([]);
  });
  it("un statut que le front ne connaît pas est compté sous son nom, pas jeté", () => {
    expect(repartirAgents(["HIBERNATING"]).inconnus).toEqual([{ cle: "HIBERNATING", n: 1 }]);
  });
});

describe("santé", () => {
  it("13 sous-systèmes sans télémétrie ne sont ni sains ni en panne", () => {
    const sous: Record<string, { status: "HEALTHY" | "NOT_INSTRUMENTED" | "DEGRADED" | "UNHEALTHY" }> = {};
    for (let i = 0; i < 20; i++) sous[`s${i}`] = { status: "HEALTHY" };
    for (let i = 0; i < 13; i++) sous[`n${i}`] = { status: "NOT_INSTRUMENTED" };
    const r = recenserSante(sous)!;
    expect(libelleCouverture(r)).toBe("20 sains · 0 en panne · 13 non instrumentés");
    expect(r.problemes).toEqual([]);
  });
  it("les pannes passent avant les dégradés", () => {
    const r = recenserSante({ a: { status: "DEGRADED" }, b: { status: "UNHEALTHY", message: "x" } })!;
    expect(r.problemes.map((p) => p.nom)).toEqual(["b", "a"]);
    expect(libelleCouverture(r)).toBe("0 sains · 1 dégradé · 1 en panne");
  });
  it("sans réponse, pas de recensement — pas « 0 en panne »", () => {
    expect(recenserSante(undefined)).toBeNull();
  });
});

describe("runtime", () => {
  it("démarré ne veut pas dire sain : sans sonde, la santé est non mesurée", () => {
    const r = lireRuntime({ name: "hermes-agent", status: "started", is_active: true, health: null, metrics: null });
    expect(r).toMatchObject({ cycle: "démarré", sante: "non mesurée", fiabilite: null });
  });
  it("la sonde de l'adaptateur (`healthy`) est lue, la fiabilité ne l'est qu'après des tâches", () => {
    expect(lireRuntime({ name: "x", status: "started", healthy: true }).sante).toBe("saine");
    expect(lireRuntime({ name: "x", status: "started", healthy: false }).sante).toBe("en défaut");
  });
});

describe("disques", () => {
  const disque = (partitions: Partial<DisqueDTO["partitions"][number]>[], type: DisqueDTO["type"] = "nvme"): DisqueDTO => ({
    nom: "nvme1n1", modele: null, type, taille_octets: 1, utilise_octets: 0, taille_mesuree_octets: 1, occupation_mesuree: true,
    partitions: partitions.map((p) => ({ nom: "p", etiquette: null, systeme_fichiers: null, chiffre: false, taille_octets: 1, monte_sur: null, utilise_octets: null, occupation_mesuree: false, ...p })),
  });
  it("« Système » est le disque qui porte `/`, pas n'importe quel NVMe", () => {
    expect(nomDisque(disque([{ etiquette: "OMARCHY_EFI", monte_sur: "/boot" }, { etiquette: "OMARCHY", monte_sur: "/" }])).nom).toBe("Système");
    expect(nomDisque(disque([{ etiquette: "JEUX", monte_sur: "/mnt/jeux" }])).nom).toBe("JEUX");
    expect(nomDisque(disque([]))).toMatchObject({ nom: "nvme1n1", racine: false });
  });
});

describe("pression", () => {
  const seuils = { vram: { alerte_pct: 85, critique_pct: 95 }, ram: { alerte_pct: 85, critique_pct: 95 }, temperature_alerte_c: 85 };
  const res = (used: number, mesuree = true): ResourceStatus => ({
    gpu: { name: "AMD", vendor: "AMD", vram_total_bytes: 16 * GIO, vram_used_bytes: used * GIO, vram_free_bytes: (16 - used) * GIO,
      temperature_celsius: 40, temperature_hotspot_celsius: 42, utilization_pct: null, available: true, occupation_mesuree: mesuree },
    ram: { total_bytes: 32 * GIO, used_bytes: 8 * GIO, free_bytes: 24 * GIO, usage_pct: 25, status: "healthy" },
    allocations: 0, allocated_bytes: 0,
  });
  const flotte = [
    { tag: "resident-9b", loaded: true, vram_gb: 14.2, roles: ["standard"] },
    { tag: "ocr-1b", loaded: false, vram_gb: 2.2, roles: ["ocr"] },
  ] as never;

  it("le niveau suit les seuils servis par le backend, et n'existe pas sans eux", () => {
    expect(niveau(84.9, seuils.vram)).toBe("normale");
    expect(niveau(85, seuils.vram)).toBe("elevee");
    expect(niveau(95, seuils.vram)).toBe("critique");
    expect(niveau(90, undefined)).toBeNull();
    expect(niveau(null, seuils.vram)).toBeNull();
  });
  it("une occupation non mesurée n'a pas de niveau, et dit pourquoi", () => {
    const p = lirePression(res(0, false), null, seuils, flotte);
    expect(p.vram).toMatchObject({ pct: null, niveau: null, sansNiveau: "occupation non mesurée (aucune sonde physique)" });
  });
  it("la lecture explique : seuil franchi → modèle résident → ce qui tiendrait encore", () => {
    const p = lirePression(res(14.6), null, seuils, flotte);
    expect(p.vram.niveau).toBe("elevee");
    expect(p.chaine[0]).toMatch(/au-delà du seuil d'alerte \(85 %\)/);
    expect(p.chaine[1]).toMatch(/resident-9b \(14\.20 Gio déclarés\)/);
    expect(p.chaine[2]).toMatch(/aucun autre modèle de la flotte n'y tient .* second modèle déconseillé/);
    expect(p.tiennentACote).toEqual([]);
  });
  it("CPU et GPU viennent de system.metrics, jamais inventés", () => {
    expect(lirePression(res(4), null, seuils, flotte)).toMatchObject({ cpuPct: null, gpuPct: null });
    expect(lirePression(res(4), { cpu_load_pct: 12, gpu: { load_pct: 3 } }, seuils, flotte)).toMatchObject({ cpuPct: 12, gpuPct: 3 });
  });
});

describe("invalidations", () => {
  it("chaque domaine relit ses propres clés, et les jetons de chat rien du tout", () => {
    expect(clesPourSujet("approval.requested")).toContainEqual(["approbations-aegis"]);
    expect(clesPourSujet("mission.completed")).toEqual(expect.arrayContaining([["cockpit"], ["vue-executions"], ["missions"]]));
    expect(clesPourSujet("security.threat.detected")).toEqual([["security"]]);
    expect(clesPourSujet("model.loaded")).toContainEqual(["system", "models"]);
    expect(clesPourSujet("chat.token")).toEqual([]);
    expect(clesPourSujet("system.metrics")).toEqual([]);
  });
  it("une rafale n'invalide chaque clé qu'une fois par fenêtre", () => {
    vi.useFakeTimers();
    const invalider = vi.fn();
    const r = creerRegroupeur(invalider, 1000);
    for (let i = 0; i < 20; i++) r.signaler(clesPourSujet("execution.journal"));
    expect(invalider).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1000);
    const appels = invalider.mock.calls.map((c) => JSON.stringify(c[0]));
    expect(new Set(appels).size).toBe(appels.length);
    expect(appels).toContain(JSON.stringify(["cockpit"]));
    vi.useRealTimers();
  });
});

describe("activité", () => {
  const ev = (type: string, payload: Record<string, unknown> = {}) => ({ type, payload, timestamp: "2026-10-08T10:00:00Z" }) as never;
  it("les appels d'outils et les jetons restent dans le flux complet", () => {
    expect(lireEvenement(ev("execution.journal", { genre: "outil", titre: "read_file" }))).toBeNull();
    expect(lireEvenement(ev("chat.token"))).toBeNull();
    expect(lireEvenement(ev("memory.created"))).toBeNull();
  });
  it("le texte vient de la trame, la tonalité du niveau posé ou du verbe du sujet", () => {
    const l = lireEvenement(ev("execution.journal", { genre: "test", titre: "Succès annoncé contredit par le disque", niveau: "error", execution: "m1" }))!;
    expect(l).toMatchObject({ domaine: "exécution", tonalite: "probleme", texte: "Succès annoncé contredit par le disque", cible: { genre: "execution", id: "m1" } });
    expect(lireEvenement(ev("approval.requested", { description: "x" }))!.tonalite).toBe("attention");
    expect(lireEvenement(ev("runtime.unavailable"))!.tonalite).toBe("probleme");
  });
  it("un objectif s'ouvre comme un objectif", () => {
    expect(lireEvenement(ev("mission.completed", { goal_id: "goal_1" }))!.cible).toEqual({ genre: "execution", id: "goal_1", mode: "objectif" });
  });
  it("limite au nombre demandé de lignes significatives", () => {
    const flux = [ev("chat.token"), ...Array.from({ length: 30 }, () => ev("mission.completed"))];
    expect(activiteSignificative(flux, 5)).toHaveLength(5);
  });
});
