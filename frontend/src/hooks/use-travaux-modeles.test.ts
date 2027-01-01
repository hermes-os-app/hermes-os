import { describe, expect, it } from "vitest";

import { braise, formeDuRail, gesteDe } from "@/components/braise/gestes-nuee";
import { REPONSE_EN_COURS } from "@/lib/operateur-etats";
import { lieuDuBail, travauxDesBaux } from "./use-travaux-modeles";

const bail = (source: string, model = "m", accorde_a = 1000) => ({ lease_id: `${source}-${model}`, source, model, accorde_a });

describe("les travaux qui tiennent un modèle", () => {
  it("rend chaque source réelle à son lieu", () => {
    const lieux = Object.fromEntries(["qualification", "banc_skill", "campagne_catalogue", "assistant:harnais", "relais_agent:hors_tour", "agent:swift",
      "jarvis_voix", "jarvis_cerveau", "studio", "candidat", "embedding", "task_executor", "routines_agent", "maj", "implicite:reranker"].map((s) => [s, lieuDuBail(s).lieu]));
    expect(lieux).toEqual({
      qualification: "arsenal", banc_skill: "arsenal", campagne_catalogue: "arsenal", "assistant:harnais": "dialogue", "relais_agent:hors_tour": "dialogue",
      "agent:swift": "dialogue", jarvis_voix: "dialogue", jarvis_cerveau: "dialogue", studio: "studio", candidat: "arsenal", embedding: "memoire", task_executor: "atelier",
      routines_agent: "foyer", maj: "garde", "implicite:reranker": "memoire",
    });
  });

  it("ne dit pas au travail un bail qui n'est pas encore accordé (2026-12-26 : 0,8 Gio occupés pendant un banc « en cours »)", () => {
    expect(travauxDesBaux({ actifs: [bail("qualification", "m", 0)] })[0]).toMatchObject({ etat: "attend", depuis: null });
  });

  it("Jarvis ouvert est prêt, pas au travail ; un vrai calcul passe devant lui", () => {
    const t = travauxDesBaux({ actifs: [bail("jarvis_cerveau"), bail("studio", "comfyui")] });
    expect(t.map((x) => x.etat)).toEqual(["calcule", "reserve"]);
    expect(gesteDe("repos", t)).toBe("image");
    expect(gesteDe("repos", [t[1]])).toBe("repos");
  });

  it("dix appels d'un même banc n'en font qu'un, depuis le premier", () => {
    const t = travauxDesBaux({ actifs: [bail("qualification", "m", 1200), bail("qualification", "m", 1100)] });
    expect(t).toHaveLength(1);
    expect(t[0].depuis).toBe(1100);
  });

  it("montre un refus une minute, avec sa raison", () => {
    const refus = [{ source: "qualification", model: "m", raison: "VRAM à 97 %", a: 1000 }];
    expect(travauxDesBaux({ actifs: [], refus }, 1030)[0]).toMatchObject({ etat: "refuse", raison: "VRAM à 97 %" });
    expect(travauxDesBaux({ actifs: [], refus }, 1090)).toHaveLength(0);
  });
});

describe("la vraie Nuée de la barre", () => {
  const chat = travauxDesBaux({ actifs: [bail("assistant:harnais")] });
  it("prend les formes de Jarvis pour les mêmes gestes (2026-12-30 : la barre ne changeait pas d'état comme lui)", () => {
    expect(formeDuRail("reflexion", "raisonnement en cours", chat)).toBe("reflechit");
    expect(formeDuRail("ecriture", REPONSE_EN_COURS, chat)).toBe("parle");
    expect(formeDuRail("ecriture", "write_file", chat)).toBe("forge");
    expect(formeDuRail("lecture", "read_file", chat)).toBe("lit");
    expect(formeDuRail("lecture", "web_search", chat)).toBe("cherche");
    expect(formeDuRail("defaut", "", [])).toBe("alerte");
  });
  it("au repos, montre le travail qui tient un modèle, son attente et son refus", () => {
    expect(formeDuRail("repos", "", [])).toBe("repos");
    expect(formeDuRail("repos", "", travauxDesBaux({ actifs: [bail("studio")] }))).toBe("forge");
    expect(formeDuRail("repos", "", travauxDesBaux({ actifs: [bail("jarvis_cerveau")] }))).toBe("repos");
    expect(formeDuRail("tests", "", travauxDesBaux({ actifs: [bail("qualification", "m", 0)] }))).toBe("ecoute");
    expect(formeDuRail("repos", "", travauxDesBaux({ actifs: [], refus: [{ source: "studio", model: "m", raison: "x", a: 1000 }] }, 1030))).toBe("alerte");
  });
});

describe("les gestes de la Nuée", () => {
  it("ce que fait l'agent à la seconde près passe avant le bail", () => {
    expect(gesteDe("lecture", travauxDesBaux({ actifs: [bail("assistant:harnais")] }))).toBe("lit");
  });
  it("chaque geste rend des nombres finis, à tout instant", () => {
    for (const g of ["repos", "charge", "pense", "cherche", "lit", "forge", "execute", "ecrit", "parle", "ecoute", "image", "equipe", "attend", "fini", "defaut"] as const) {
      for (const s of [0, 0.3, 7.7, 1e5]) expect(braise(g, { i: 20, j: 30, l: 0.5, z: 0.9 }, s).every(Number.isFinite), g).toBe(true);
    }
  });
});
