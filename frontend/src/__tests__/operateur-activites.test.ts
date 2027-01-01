import { describe, it, expect } from "vitest";
import {
  appliquerEvenement,
  choisirEtat,
  PLAFOND_BENCHMARK,
  REGISTRE_VIDE,
  type Charge,
  type Registre,
  type Sources,
} from "@/lib/operateur-activites";

const MIN = 60_000;
const T0 = 1_000_000_000_000;

function jouer(evs: Array<[string, Charge, number]>, depart: Registre = REGISTRE_VIDE): Registre {
  return evs.reduce((reg, [type, payload, t]) => appliquerEvenement(reg, { type, payload }, t), depart);
}
const etat = (reg: Registre, t: number, src: Sources = {}) => choisirEtat(reg, src, t).etat;

describe("Un benchmark dure jusqu'à sa fin réelle", () => {
  it("reste en « tests » plus de dix minutes sans un seul événement (l'opérateur retombait au repos après sa tenue)", () => {
    const reg = jouer([["qualification.campagne.started", { campagne_id: "c1", modele: "qwen" }, T0]]);
    expect(etat(reg, T0 + 1000)).toBe("tests");
    expect(etat(reg, T0 + 45 * MIN)).toBe("tests");
    expect(etat(reg, T0 + 2.9 * 60 * MIN)).toBe("tests");
  });

  it("se ferme à campagne.completed, sur un geste de réussite qui passe ensuite", () => {
    let reg = jouer([["qualification.campagne.started", { modele: "qwen" }, T0]]);
    reg = jouer([["qualification.campagne.completed", { statut: "terminee" }, T0 + 20 * MIN]], reg);
    expect(etat(reg, T0 + 20 * MIN + 1000)).toBe("reussite");
    expect(etat(reg, T0 + 20 * MIN + 30_000)).toBe("repos");
  });

  it("une campagne annulée se tait sans fanfare", () => {
    let reg = jouer([["qualification.campagne.started", { modele: "qwen" }, T0]]);
    reg = jouer([["qualification.campagne.completed", { statut: "annulee" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 500)).toBe("repos");
  });

  it("un benchmark qui échoue le dit", () => {
    let reg = jouer([["qualification.campagne.started", { modele: "qwen" }, T0]]);
    reg = jouer([["qualification.campagne.completed", { statut: "echouee" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 500)).toBe("alerte");
  });

  it("une page rechargée en cours de campagne reprend au premier item reçu", () => {
    const reg = jouer([["qualification.item", { index: 12, total: 40 }, T0]]);
    const c = choisirEtat(reg, {}, T0 + 100);
    expect(c.etat).toBe("tests");
    expect(c.signal).toBe("benchmark · 12/40");
  });

  it("la campagne active interrogée suffit quand l'événement de début est perdu", () => {
    const src: Sources = { qualification: { vu: T0, actifs: 1, libelle: "benchmark · 3/10" } };
    const c = choisirEtat(REGISTRE_VIDE, src, T0 + 5 * MIN);
    expect(c.etat).toBe("tests");
    expect(c.signal).toBe("benchmark · 3/10");
  });

  it("la suite reconnue suit le même chemin", () => {
    let reg = jouer([["benchmark.reconnue.started", { run_id: "r1", suite: "toolcall15" }, T0]]);
    expect(etat(reg, T0 + 30 * MIN)).toBe("tests");
    reg = jouer([["benchmark.reconnue.completed", { run_id: "r1", statut: "failed" }, T0 + 31 * MIN]], reg);
    expect(etat(reg, T0 + 31 * MIN + 100)).toBe("alerte");
  });
});

describe("L'éviction du journal ne ferme rien", () => {
  it("deux cents événements bruyants après le début ne font pas oublier le benchmark", () => {
    let reg = jouer([["qualification.campagne.started", { modele: "qwen" }, T0]]);
    // `chat.token` n'a rien à voir avec le benchmark : il évinçait le début de la fenêtre de 200.
    for (let i = 0; i < 400; i++) reg = jouer([["chat.token", {}, T0 + 1000 + i]], reg);
    expect(choisirEtat(reg, {}, T0 + 5000).signal).not.toBe("aucune activité signalée");
    expect(etat(reg, T0 + 5000)).toBe("tests");
  });
});

describe("Un événement de fin perdu ne bloque pas l'opérateur", () => {
  it("l'activité expire à son plafond faute de nouvelles", () => {
    const reg = jouer([["maj.etape", { etape: "télécharger" }, T0]]);
    expect(etat(reg, T0 + 10 * MIN)).toBe("miseajour");
    expect(etat(reg, T0 + 31 * MIN)).toBe("repos");
  });

  it("le plafond d'un benchmark est repoussé par chaque item", () => {
    let reg = jouer([["qualification.campagne.started", {}, T0]]);
    reg = jouer([["qualification.item", { index: 1, total: 9 }, T0 + PLAFOND_BENCHMARK - MIN]], reg);
    expect(etat(reg, T0 + PLAFOND_BENCHMARK + 10 * MIN)).toBe("tests");
  });

  it("une source qui répond « rien d'actif » après le début ferme l'activité (fin perdue)", () => {
    const reg = jouer([["qualification.campagne.started", {}, T0]]);
    const src: Sources = { qualification: { vu: T0 + 30_000, actifs: 0 } };
    expect(etat(reg, T0 + 31_000, src)).toBe("repos");
  });

  it("mais une lecture plus ancienne que le début ne le dément pas", () => {
    const reg = jouer([["qualification.campagne.started", {}, T0]]);
    const src: Sources = { qualification: { vu: T0 - 3000, actifs: 0 } };
    expect(etat(reg, T0 + 1000, src)).toBe("tests");
  });
});

describe("Compaction", () => {
  it("dure de compression_demarree à compresse", () => {
    let reg = jouer([["agent.contexte.compression_demarree", { session: "s1" }, T0]]);
    expect(etat(reg, T0 + 4 * MIN)).toBe("compaction");
    reg = jouer([["agent.contexte.compresse", { session: "s1", abouti: true }, T0 + 5 * MIN]], reg);
    expect(etat(reg, T0 + 5 * MIN + 100)).toBe("repos");
  });

  it("une compaction non aboutie laisse un défaut, pas un succès", () => {
    let reg = jouer([["agent.contexte.compression_demarree", { session: "s1" }, T0]]);
    reg = jouer([["agent.contexte.compresse", { session: "s1", abouti: false }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 100)).toBe("defaut");
  });
});

describe("Factory", () => {
  const travail = { travail_id: "t1" };

  it("chaque rôle joue le geste de sa responsabilité, pour toute sa durée", () => {
    let reg = jouer([["factory.travail.cree", travail, T0]]);
    expect(etat(reg, T0 + 1000)).toBe("reflexion");
    reg = jouer([["factory.role.demarre", { ...travail, role: "FACTORY_BUILDER" }, T0 + 2000]], reg);
    expect(etat(reg, T0 + 20 * MIN)).toBe("ecriture");
    reg = jouer([["factory.role.termine", { ...travail, role: "FACTORY_BUILDER", statut: "termine" }, T0 + 21 * MIN]], reg);
    reg = jouer([["factory.role.demarre", { ...travail, role: "CODE_REVIEW" }, T0 + 22 * MIN]], reg);
    expect(etat(reg, T0 + 30 * MIN)).toBe("verification");
    reg = jouer([["factory.role.demarre", { ...travail, role: "TEST_DESIGNER" }, T0 + 31 * MIN]], reg);
    expect(etat(reg, T0 + 32 * MIN)).toBe("tests");
  });

  it("entre deux rôles, le travail reste actif", () => {
    let reg = jouer([["factory.travail.cree", travail, T0]]);
    reg = jouer([["factory.role.demarre", { ...travail, role: "SPEC_WRITER" }, T0 + 1000]], reg);
    reg = jouer([["factory.role.termine", { ...travail, role: "SPEC_WRITER", statut: "termine" }, T0 + 5 * MIN]], reg);
    expect(etat(reg, T0 + 6 * MIN)).toBe("reflexion");
  });

  it("un accord attendu prime, et la reprise le lève", () => {
    let reg = jouer([["factory.travail.cree", travail, T0]]);
    reg = jouer([["factory.travail.transition", { ...travail, vers: "WAITING_APPROVAL" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + 5 * MIN)).toBe("decision");
    reg = jouer([["factory.travail.transition", { ...travail, vers: "BUILDING" }, T0 + 6 * MIN]], reg);
    expect(etat(reg, T0 + 6 * MIN + 100)).not.toBe("decision");
  });

  it("la fin du travail ferme tout : réussite puis repos", () => {
    let reg = jouer([["factory.travail.cree", travail, T0]]);
    reg = jouer([["factory.travail.transition", { ...travail, vers: "COMPLETED" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 100)).toBe("reussite");
    expect(etat(reg, T0 + MIN + 30_000)).toBe("repos");
  });

  it("un échec de travail alerte", () => {
    let reg = jouer([["factory.travail.cree", travail, T0]]);
    reg = jouer([["factory.travail.transition", { ...travail, vers: "FAILED" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 100)).toBe("alerte");
  });

  it("la Factory interrogée garde un travail actif sans événement", () => {
    const src: Sources = { factory: { vu: T0, actifs: 2, attente: 0 } };
    expect(choisirEtat(REGISTRE_VIDE, src, T0 + 40 * MIN).etat).toBe("reflexion");
    expect(choisirEtat(REGISTRE_VIDE, { factory: { vu: T0, actifs: 0, attente: 1 } }, T0).etat).toBe("decision");
  });
});

describe("Outils réels et priorités", () => {
  it("l'outil tient pendant l'appel, puis cède à la réflexion de la mission", () => {
    let reg = jouer([["execution.started", { execution_id: "e1" }, T0]]);
    reg = jouer([["agent.tool.started", { name: "write_file", tool_call_id: "c1" }, T0 + 1000]], reg);
    expect(etat(reg, T0 + 3 * MIN)).toBe("ecriture");
    reg = jouer([["agent.tool.completed", { name: "write_file", tool_call_id: "c1", status: "completed" }, T0 + 4 * MIN]], reg);
    expect(etat(reg, T0 + 4 * MIN + 100)).toBe("reflexion");
  });

  it("un outil qui échoue laisse un défaut bref", () => {
    let reg = jouer([["agent.tool.started", { name: "read_file", tool_call_id: "c1" }, T0]]);
    reg = jouer([["agent.tool.completed", { name: "read_file", tool_call_id: "c1", status: "failed" }, T0 + 1000]], reg);
    expect(etat(reg, T0 + 1500)).toBe("defaut");
  });

  it("une réussite de tâche ne masque qu'un instant un benchmark encore ouvert", () => {
    let reg = jouer([["qualification.campagne.started", {}, T0]]);
    reg = jouer([["task.completed", {}, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 500)).toBe("reussite");
    expect(etat(reg, T0 + MIN + 3000)).toBe("tests");
  });

  it("une alerte passe devant une activité longue, le temps de sa tenue seulement", () => {
    let reg = jouer([["qualification.campagne.started", {}, T0]]);
    reg = jouer([["runtime.failed", {}, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 1000)).toBe("alerte");
    expect(etat(reg, T0 + MIN + 13_000)).toBe("tests");
  });

  it("l'accord attendu prime sur tout, et la décision humaine le lève", () => {
    let reg = jouer([["qualification.campagne.started", {}, T0]]);
    reg = jouer([["security.validation.requested", { approval_id: "a1" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + 2 * MIN)).toBe("decision");
    reg = jouer([["security.validation.granted", { approval_id: "a1" }, T0 + 3 * MIN]], reg);
    expect(etat(reg, T0 + 3 * MIN + 100)).toBe("tests");
  });

  it("une mission en pause se pose, la reprise la rouvre", () => {
    let reg = jouer([["execution.started", { execution_id: "e1" }, T0]]);
    reg = jouer([["execution.pause", { execution_id: "e1" }, T0 + MIN]], reg);
    expect(etat(reg, T0 + MIN + 100)).toBe("repos");
    reg = jouer([["execution.reprise", { execution_id: "e1" }, T0 + 2 * MIN]], reg);
    expect(etat(reg, T0 + 2 * MIN + 100)).toBe("reflexion");
  });
});

describe("Les autres tâches ont leur animation", () => {
  it("évolution, mise à jour, délégation, chargement : ouvertes puis fermées", () => {
    const cas: Array<[string, Charge, string, string, Charge]> = [
      ["evolution.approved", {}, "evolution", "evolution.verified", {}],
      ["maj.etape", { etape: "x" }, "miseajour", "maj.terminee", {}],
      ["delegation.requested", { delegation_id: "d" }, "delegation", "delegation.completed", { delegation_id: "d" }],
      ["model.switch_started", { model: "m" }, "chargement", "model.loaded", {}],
    ];
    for (const [debut, pd, attendu, fin, pf] of cas) {
      let reg = jouer([[debut, pd, T0]]);
      expect(etat(reg, T0 + 2 * MIN), debut).toBe(attendu);
      reg = jouer([[fin, pf, T0 + 2.5 * MIN]], reg);
      expect(etat(reg, T0 + 2.5 * MIN + 20_000), fin).toBe("repos");
    }
  });

  it("indexation, routine et compétence sont des gestes qui passent", () => {
    for (const [topic, attendu] of [["knowledge.indexed", "indexation"], ["agent.routine.passage", "routine"], ["skill.generated", "competence"]] as const) {
      const reg = jouer([[topic, {}, T0]]);
      expect(etat(reg, T0 + 1000), topic).toBe(attendu);
      expect(etat(reg, T0 + 7000), topic).toBe("repos");
    }
  });

  it("un événement inconnu ne change rien, et rend le même registre", () => {
    const reg = jouer([["qualification.campagne.started", {}, T0]]);
    expect(appliquerEvenement(reg, { type: "systeme.inconnu", payload: {} }, T0 + 1)).toBe(reg);
  });
});
