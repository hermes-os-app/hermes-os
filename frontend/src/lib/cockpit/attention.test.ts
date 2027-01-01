import { describe, expect, it } from "vitest";
import { deriverAttention } from "./attention";
import type { ApprobationAegis } from "@/types/hermes";
import type { ExecutionSituation, SituationCockpit } from "@/types/cockpit";

/** La file d'attention : sévérité réelle, corrélation par identifiant. */

const demande = (p: Partial<ApprobationAegis> = {}): ApprobationAegis => ({
  id: "a1", action_type: "file_write", description: "Approve edit", target_path: "/x", requesting_agent: "agent",
  reason: "validation humaine", status: "pending", task_id: null, project_id: null, created_at: "2026-10-08T10:00:00Z",
  decided_at: null, expires_at: null, portee: "action", portee_racine: null, usages_restants: 1, discriminants: null, expired: false, ...p,
});
const exec = (p: Partial<ExecutionSituation>): ExecutionSituation => ({
  id: "m1", mode: "mission", mission_id: "m1", goal_id: "", titre: "M", statut: "x", phase: "en_cours", vivant: true, raison: "",
  cree_le: null, demarre_le: null, fini_le: null, projet: null,
  progression: { total: 3, terminees: 1, echouees: 0, en_cours: 1, en_attente: 1, bloquees: 0, pct: 33 },
  tache: null, approbation_en_attente: null, approbations: [], porte_previsionnelle: null, qualite: "non_mesuree",
  verification: null, budget: null, recuperation: [], erreurs: 0, routage: null, ...p,
});
const situation = (travail: Partial<SituationCockpit["travail"]>, liees: Record<string, string> = {}): SituationCockpit => ({
  genere_le: "", travail: { actives: [], interrompues: [], preparation: [], recentes: [], ...travail },
  compte: { executions: 0, actives: 0, interrompues: 0, preparation: 0 }, approbations_liees: liees, dernier_routage_mission: null, seuils: null,
});

describe("file d'attention", () => {
  it("une demande expirée ou décidée n'appelle plus personne", () => {
    expect(deriverAttention({ approbations: [demande({ expired: true }), demande({ id: "a2", status: "refused" })] })).toEqual([]);
  });

  it("approbation + exécution suspendue = un seul élément, rattaché par identifiant", () => {
    const x = exec({ id: "m9", phase: "attente_approbation", approbation_en_attente: demande() as never });
    const items = deriverAttention({ approbations: [demande()], situation: situation({ actives: [x] }, { a1: "m9" }) });
    expect(items).toHaveLength(1);
    expect(items[0]).toMatchObject({ severite: "action", cle: "execution:m9", execution: "m9" });
    expect(items[0].approbation?.id).toBe("a1");
  });

  it("sans lien prouvé, l'approbation reste seule — jamais rattachée au hasard", () => {
    const items = deriverAttention({ approbations: [demande()], situation: situation({ actives: [exec({ id: "m9" })] }) });
    expect(items).toHaveLength(1);
    expect(items[0].cle).toBe("approbation:a1");
    expect(items[0].execution).toBeUndefined();
  });

  it("interrompue, contredite, échouée : des alertes ; non mesurée avec workspace : une info", () => {
    const items = deriverAttention({ situation: situation({
      interrompues: [exec({ id: "i", phase: "interrompue", vivant: false })],
      recentes: [
        exec({ id: "c", phase: "terminee", qualite: "contredite" }),
        exec({ id: "e", phase: "echouee", recuperation: [{ tache: "t", titre: "T", cause: "capacite", indice: "", remede: "un modèle plus grand", raison: "" }] }),
        exec({ id: "n", phase: "terminee", qualite: "non_mesuree", projet: { id: "p", nom: "P", racine: "/p", validation: "valid" } }),
        exec({ id: "s", phase: "terminee", qualite: "non_mesuree" }),
        exec({ id: "v", phase: "terminee", qualite: "verifiee" }),
      ],
    }) });
    const par = Object.fromEntries(items.map((i) => [i.cle, i.severite]));
    expect(par).toEqual({ "execution:i": "alerte", "execution:c": "alerte", "execution:e": "alerte", "execution:n": "info" });
    expect(items.find((i) => i.cle === "execution:e")!.pourquoi).toBe("un modèle plus grand");
  });

  it("l'ordre suit la sévérité : critique, action, alerte, info", () => {
    const items = deriverAttention({
      approbations: [demande()],
      sante: { total: 2, sains: 1, degrades: 0, enPanne: 1, nonInstrumentes: 0, problemes: [{ nom: "x", statut: "UNHEALTHY" }] },
      situation: situation({ interrompues: [exec({ phase: "interrompue" })] }),
      harnais: { actif: true, pret: false, explication: "agent absent", prerequis: { agent_installe: false, backend_joignable: true, mcp_declare: true }, sessions_ouvertes: 0 },
    });
    expect(items.map((i) => i.severite)).toEqual(["critique", "action", "alerte", "alerte"]);
  });

  it("des sous-systèmes non instrumentés ne sont pas un incident", () => {
    expect(deriverAttention({ sante: { total: 33, sains: 20, degrades: 0, enPanne: 0, nonInstrumentes: 13, problemes: [] } })).toEqual([]);
  });

  it("le flux coupé n'alerte qu'après avoir été ouvert une fois", () => {
    expect(deriverAttention({ fluxConnecte: false, fluxDejaOuvert: false })).toEqual([]);
    expect(deriverAttention({ fluxConnecte: false, fluxDejaOuvert: true })[0].quoi).toBe("Flux temps réel coupé");
  });

  it("menaces non traitées : critique ; violations : alerte", () => {
    const items = deriverAttention({ securite: {
      permissions: { total_permissions: 0, total_policies: 0 },
      trust: { total_agents: 1, average_score: 50, by_level: {}, total_violations: 2 },
      threats: { total_threats: 1, unmitigated: 1 }, isolation: { total_violations: 0 },
    } });
    expect(items.map((i) => [i.cle, i.severite])).toEqual([["securite:menaces", "critique"], ["securite:violations", "alerte"]]);
  });
});
