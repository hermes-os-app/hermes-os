import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useCockpitStore } from "@/hooks/use-store";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { FORMES_NUEE, POSTURES, TEINTES_OPERATEUR, type EtatOperateur } from "@/lib/operateur-etats";
import { TOPICS_SUIVIS, ETATS_DEDUITS } from "@/hooks/use-operateur";
import { ALIAS_VUES, ALL_NAV_ITEMS } from "@/components/nav-model";

beforeEach(() => {
  useCockpitStore.setState({
    activeView: "dashboard",
    liveEvents: [],
    operateurLocal: null,
    activitesOperateur: {},
    operateurVisible: true,
  });
});

describe("Postures", () => {
  it("chaque état déclaré a un profil d'animation complet", () => {
    const etats = Object.keys(POSTURES) as EtatOperateur[];
    expect(etats.length).toBe(22);
    for (const e of etats) {
      const p = POSTURES[e];
      expect(p.libelle, `${e} sans libellé`).toBeTruthy();
      expect(p.teinte, `${e} sans teinte`).toBeTruthy();
      expect(p.classe, `${e} sans classe d'animation`).toBeTruthy();
      expect(p.cycle, `${e} sans durée de boucle`).toMatch(/^[0-9.]+s$/);
    }
  });

  it("les teintes sont figées : aucune ne suit le thème Omarchy", () => {
    // 2026-10-22 : le pont Omarchy réécrit les tokens SODIUM et certains
    // thèmes en coupent ou en confondent — l'état ne se lisait plus.
    const PALETTE = new Set<string>(Object.values(TEINTES_OPERATEUR));
    for (const [etat, p] of Object.entries(POSTURES)) {
      expect(p.teinte, `${etat} lit le thème`).not.toContain("var(");
      expect(PALETTE.has(p.teinte), `${etat} : ${p.teinte} hors palette`).toBe(true);
    }
  });

  it("les teintes figées sont celles de BRAISE dans globals.css", () => {
    const css = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf-8");
    for (const [nom, hex] of Object.entries(TEINTES_OPERATEUR)) {
      expect(css, `--hermes-${nom}`).toMatch(new RegExp(`--hermes-${nom}:\\s*${hex}`, "i"));
    }
  });

  // CONTRAT REMPLACÉ (2026-12-24) : le robot recevait ses teintes par `lireTeintes()` ; la Nuée garde ses braises et dit l'état par sa forme.
  it("le bronze « vérifié » n'appartient qu'à la réussite, et une alerte se voit toujours", () => {
    const de = (f: string) => Object.entries(FORMES_NUEE).filter(([, v]) => v === f).map(([e]) => e).sort();
    expect(Object.keys(FORMES_NUEE).sort()).toEqual(Object.keys(POSTURES).sort());
    expect(de("verifie")).toEqual(["reussite"]);
    expect(de("alerte")).toEqual(["alerte", "debordement", "defaut"]);
    expect(de("repos")).toEqual(["repos"]);
  });

  it("le repos est la seule posture neutre", () => {
    const neutres = Object.entries(POSTURES).filter(([, p]) => p.teinte === TEINTES_OPERATEUR.muted);
    expect(neutres.map(([e]) => e)).toEqual(["repos"]);
  });
});

describe("Signal local", () => {
  afterEach(() => vi.useRealTimers());

  it("un onglet peut déclarer ce qu'il fait, avec une échéance", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.signalerOperateur("ecriture", "réponse en cours", 5000));
    const local = result.current.operateurLocal;
    expect(local?.etat).toBe("ecriture");
    expect(local?.signal).toBe("réponse en cours");
    expect(local?.expire).toBeGreaterThan(Date.now());
  });

  it("l'échéance est absolue, pas une durée", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-26T12:00:00Z"));
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.signalerOperateur("lecture", "test", 3000));
    expect(result.current.operateurLocal?.expire).toBe(Date.parse("2026-08-26T12:00:03Z"));
  });

  it("rendre la main efface l'affirmation", () => {
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.signalerOperateur("parole", "synthèse", 60000));
    act(() => result.current.tairelOperateur());
    expect(result.current.operateurLocal).toBeNull();
  });

  it("un onglet qui oublie de se taire ne ment pas indéfiniment", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-08-26T12:00:00Z"));
    const { result } = renderHook(() => useCockpitStore());
    act(() => result.current.signalerOperateur("reflexion", "flux ouvert"));
    const expire = result.current.operateurLocal!.expire;
    expect(expire - Date.now()).toBeLessThanOrEqual(30000);
    expect(expire).toBeGreaterThan(Date.now());
  });
});

describe("Table des signaux", () => {
  it("ne contient que des topics pointés", () => {
    for (const t of TOPICS_SUIVIS) {
      expect(t, `${t} n'a pas la forme d'un topic`).toMatch(/^[a-z_]+\.[a-z_.]+$/);
    }
  });

  it("couvre les familles qui décrivent une activité de mission", () => {
    const familles = new Set(TOPICS_SUIVIS.map((t) => t.split(".")[0]));
    for (const f of ["filesystem", "execution", "task", "model", "runtime"]) {
      expect(familles.has(f), `aucun topic ${f}.*`).toBe(true);
    }
  });

  it("n'invente pas de posture pour la voix", () => {
    expect(ETATS_DEDUITS.has("ecoute")).toBe(false);
    expect(ETATS_DEDUITS.has("parole")).toBe(false);
  });

  it("vérification et tests sont désormais déduits d'un vrai signal", () => {
    expect(ETATS_DEDUITS.has("verification")).toBe(true);
    expect(ETATS_DEDUITS.has("tests")).toBe(true);
    expect(TOPICS_SUIVIS).toContain("verification.test.started");
    expect(TOPICS_SUIVIS).toContain("verification.check.started");
  });

  it("les sept animations nées avec le robot 3D sont atteintes par un vrai signal", () => {
    for (const e of ["compaction", "indexation", "evolution", "miseajour", "routine", "competence", "delegation"] as const) {
      expect(ETATS_DEDUITS.has(e), `${e} n'est déduite d'aucun événement`).toBe(true);
    }
  });

  it("toute posture déduite d'un événement est dessinable", () => {
    for (const e of ETATS_DEDUITS) {
      expect(POSTURES[e], `${e} déduite mais non dessinée`).toBeDefined();
    }
  });
});
