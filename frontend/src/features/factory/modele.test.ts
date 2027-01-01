import { describe, expect, it } from "vitest";
import type { TravailFactory } from "@/services/client";
import { actionsPermises, avancement, etapeDe, interventionCourante, jaugeFenetre, libellePanne, LIBELLE_BLOCAGE, resumeActivite, modelesParEtape, occupation, porteQualite, problemesOuverts, stationDe, STATIONS, tonDe } from "./modele";

function travail(p: Partial<TravailFactory>): TravailFactory {
  return {
    id: "f1", titre: "T", projet_id: "p", workspace: "/w", statut: "RECEIVED",
    etat_avant_blocage: "", raison_blocage: "", detail_blocage: "", cycle: 0, reprises: 0,
    max_reprises: 2, approbation_id: "", checkpoint: "", version: 1,
    cree_le: 0, modifie_le: 0, fini_le: null, changements: null, decision: null, en_cours: false,
    transitions_permises: [], ...p,
  };
}

describe("Projection des états sur les six stations", () => {
  it("place chaque état actif sur exactement une station", () => {
    expect(STATIONS).toHaveLength(6);
    const actifs = ["RECEIVED", "TRIAGED", "SPECIFIED", "PLANNED", "BUILDING", "VERIFYING", "REVIEWING",
      "NEEDS_REPAIR", "AUDITING", "WAITING_APPROVAL"] as const;
    for (const s of actifs) expect(stationDe(travail({ statut: s }))).not.toBeNull();
  });

  it("un travail bloqué reste sur la station où il s'est arrêté", () => {
    expect(stationDe(travail({ statut: "BLOCKED", etat_avant_blocage: "REVIEWING" }))).toBe("controle");
  });

  it("un travail terminé quitte la chaîne — aucune station ne le montre", () => {
    const occ = occupation([travail({ statut: "COMPLETED" }), travail({ id: "f2", statut: "CANCELLED" })]);
    expect(occ.every((s) => s.travaux.length === 0)).toBe(true);
  });

  it("sans travail, aucune station n'est occupée (rien de simulé)", () => {
    expect(occupation([]).flatMap((s) => s.travaux)).toEqual([]);
  });

  it("une attente de ressource se montre bloquée, pas réussie ni échouée", () => {
    const t = travail({ statut: "BLOCKED", raison_blocage: "ressource", etat_avant_blocage: "BUILDING" });
    expect(tonDe(t)).toBe("bad");
    expect(occupation([t]).find((s) => s.id === "construction")?.travaux[0].bloque).toBe(true);
  });
});

describe("Un vieux blocage", () => {
  it("se distingue d'un blocage du jour : le dieu de la forge ne reste pas prostré pour lui", () => {
    const occ = occupation([
      travail({ id: "vieux", statut: "BLOCKED", etat_avant_blocage: "BUILDING", modifie_le: Date.now() / 1000 - 90_000 }),
      travail({ id: "neuf", statut: "BLOCKED", etat_avant_blocage: "BUILDING", modifie_le: Date.now() / 1000 - 60 }),
    ]).find((s) => s.id === "construction")?.travaux;
    expect(occ?.map((t) => [t.id, t.ancien])).toEqual([["vieux", true], ["neuf", false]]);
  });
});

describe("Actions offertes selon l'état", () => {
  it("bloqué : débloquer ; en attente : vérifier Aegis ; terminé : rien", () => {
    expect(actionsPermises(travail({ statut: "BLOCKED" }))).toEqual(["debloquer", "annuler"]);
    expect(actionsPermises(travail({ statut: "WAITING_APPROVAL" }))).toEqual(["approbation", "annuler"]);
    expect(actionsPermises(travail({ statut: "COMPLETED" }))).toEqual(["supprimer"]);
    // Incident 2026-10-22 : un travail annulé ne pouvait plus rien devenir, la liste ne se nettoyait pas.
    expect(actionsPermises(travail({ statut: "CANCELLED" }))).toEqual(["supprimer"]);
    expect(actionsPermises(travail({ statut: "BUILDING" }))).not.toContain("supprimer");
    expect(actionsPermises(travail({ statut: "BUILDING", en_cours: true }))).toEqual(["pauser", "annuler"]);
    expect(actionsPermises(travail({ statut: "BUILDING", en_cours: false }))).toEqual(["demarrer", "pauser", "annuler"]);
    // Suspendu : reprendre, pas « reprendre le déroulement » ni débloquer.
    expect(actionsPermises(travail({ statut: "PAUSED" }))).toEqual(["reprendre", "annuler"]);
  });

  it("un travail suspendu reste à la station où il a été suspendu", () => {
    const t = travail({ statut: "PAUSED", etat_avant_blocage: "REVIEWING" });
    expect(stationDe(t)).toBe("controle");
  });
});

describe("Lecture de l'avancement", () => {
  it("l'étape suit la station ; un travail terminé n'en a plus", () => {
    expect(etapeDe(travail({ statut: "BUILDING" }))).toBe(3);
    expect(etapeDe(travail({ statut: "BLOCKED", etat_avant_blocage: "REVIEWING" }))).toBe(4);
    expect(etapeDe(travail({ statut: "COMPLETED" }))).toBeNull();
  });

  it("l'avancement est la position dans la chaîne : une réparation fait reculer la jauge", () => {
    expect(avancement(travail({ statut: "RECEIVED" }))).toBe(0);
    expect(avancement(travail({ statut: "REVIEWING" }))).toBe(67);
    expect(avancement(travail({ statut: "NEEDS_REPAIR" }))).toBe(50);
    expect(avancement(travail({ statut: "COMPLETED" }))).toBe(100);
  });

  it("l'intervention courante est celle qui travaille, pas la dernière terminée", () => {
    const i = (role: string, debut: number, fin: number | null, statut = "ok") =>
      ({ id: role, role, debut, fin, statut, findings: [] }) as never;
    expect(interventionCourante([])).toBeNull();
    expect(interventionCourante([i("A", 1, 5), i("B", 6, null, "en_cours"), i("C", 3, 4)])?.role).toBe("B");
    expect(interventionCourante([i("A", 1, 5), i("C", 3, 9)])?.role).toBe("C");
  });

  it("la porte qualité n'existe qu'une fois la décision rendue (l'API sérialise {} sans décision)", () => {
    expect(porteQualite({ decision: null })).toBeNull();
    expect(porteQualite({ decision: {} as never })).toBeNull();
    expect(porteQualite({ decision: { conditions: [{ nom: "a", ok: true, detail: "" }, { nom: "b", ok: false, detail: "" }] } as never })).toEqual({ ok: 1, total: 2 });
  });

  it("seuls les problèmes bloquants comptent", () => {
    const f = (bloquant: boolean) => ({ n: 1, texte: "x", emplacement: "", bloquant });
    expect(problemesOuverts([{ findings: [f(true), f(false)] }, { findings: [f(true)] }] as never)).toBe(2);
  });
});

describe("Modèles prévus par étape", () => {
  const roles = [
    { id: "SPEC_WRITER", etat: "TRIAGED" as const },
    { id: "FACTORY_BUILDER", etat: "BUILDING" as const },
    { id: "TARGETED_REPAIR", etat: "BUILDING" as const },
    { id: "CODE_REVIEW", etat: "REVIEWING" as const },
  ];
  it("range chaque rôle sous l'étape de son état et marque le modèle résident", () => {
    const r = modelesParEtape(roles, [
      { role: "SPEC_WRITER", model: "a" }, { role: "FACTORY_BUILDER", model: "b" },
      { role: "TARGETED_REPAIR", model: "b" }, { role: "CODE_REVIEW", model: null },
    ], ["b"]);
    expect(r.specification).toEqual([{ role: "SPEC_WRITER", modele: "a", charge: false }]);
    expect(r.construction.map((x) => x.charge)).toEqual([true, true]);
    expect(r.controle[0]).toEqual({ role: "CODE_REVIEW", modele: null, charge: false });
    expect(r.reception).toEqual([]);
  });
  it("un modèle absent de la liste n'est jamais déclaré chargé", () => {
    expect(modelesParEtape(roles, [], ["x"]).specification).toEqual([{ role: "SPEC_WRITER", modele: null, charge: false }]);
  });
});

describe("lecture des mesures de contexte (rejeu fact_5fc1b42e3c38)", () => {
  it("dit la part de fenêtre occupée et son ton, jamais une jauge à zéro quand rien n'est mesuré", () => {
    expect(jaugeFenetre(undefined)).toBeNull();
    expect(jaugeFenetre(0)).toBeNull();
    expect(jaugeFenetre(0.42)).toEqual({ pourcent: 42, ton: "ok" });
    expect(jaugeFenetre(0.6)).toEqual({ pourcent: 60, ton: "warn" });
    expect(jaugeFenetre(0.93)).toEqual({ pourcent: 93, ton: "bad" });
  });

  it("nomme une panne d'inférence au lieu de la laisser passer pour un avis", () => {
    expect(libellePanne("fenetre_depassee : request (68013 tokens) exceeds")).toBe("fenêtre de contexte dépassée");
    expect(libellePanne("panne_fournisseur : custom didn't answer")).toBe("le fournisseur n'a pas répondu");
    expect(libellePanne("sortie illisible : rien")).toBe("sortie illisible : rien");
  });

  it("résume l'activité mesurée, et se tait quand elle ne l'est pas", () => {
    expect(resumeActivite(undefined)).toBeNull();
    expect(resumeActivite({})).toBeNull();
    expect(resumeActivite({ appels: 1, echecs: 0 })).toBe("1 appel d'outils");
    expect(resumeActivite({ appels: 12, echecs: 2 })).toBe("12 appels d'outils · 2 échecs");
  });

  it("dit le blocage sur stagnation en clair", () => {
    expect(LIBELLE_BLOCAGE.stagnation).toContain("reviennent");
  });
});
