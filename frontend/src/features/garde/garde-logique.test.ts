import { describe, expect, it } from "vitest";
import { AUTONOMIE, CATEGORIES } from "./garde.fixtures";
import {
  cadrans, classerDecision, couchesDuBornier, empreinteDeRoutine, empreinteLisible, enAttente, friseDeVie,
  historique, messageAction, passeSeule, perteDeTransport, phraseDeDecision, porteesVivantes, positionMaintenant,
} from "./garde-logique";

const approbation = (o: Partial<{ status: string; expired: boolean; decided_at: string | null; created_at: string; portee: string; action_type: string; discriminants: string | null }>) => ({
  id: "x", action_type: "file_write", description: "", target_path: null, requesting_agent: "a", reason: "", status: "pending",
  task_id: null, project_id: null, created_at: "2026-10-23T08:00:00Z", decided_at: null, expires_at: null, portee: "action",
  portee_racine: null, usages_restants: null, discriminants: null, expired: false, ...o,
});

describe("une décision en une phrase", () => {
  const dire = (o: { action_type: string; requesting_agent: string; description: string; target_path?: string }) =>
    phraseDeDecision({ target_path: null, portee_racine: null, ...o });
  it("une demande du chat dit le geste, pas l'identifiant de la conversation (2026-12-26)", () => {
    expect(dire({ action_type: "cockpit_action", requesting_agent: "cockpit:75e748d1bb88af76e042689c",
      description: "Créer ou modifier un fichier hors du projet (chemin = /tmp/essai/hors.txt)" }))
      .toBe("Le chat : créer ou modifier un fichier hors du projet : hors.txt");
  });
  it("une règle de l'opérateur se nomme, sans son identifiant", () => {
    expect(dire({ action_type: "regle_operateur", requesting_agent: "regle:90bc1f2810b34adeab10eb9a", description: "lancer une commande : echo lion" }))
      .toBe("Ta règle : lancer une commande : echo lion");
  });
  it("une commande dit la commande, pas son exécutable", () => {
    expect(dire({ action_type: "system_command", requesting_agent: "omarchy", description: "Run omarchy plugin clone omarchy.browser", target_path: "/usr/bin/omarchy" }))
      .toBe("Hermes OS : lancer omarchy plugin clone omarchy.browser");
  });
});

describe("registre : classer les décisions d'Aegis", () => {
  it("une demande consommée est accordée ; une accordée jamais servie et expirée n'autorise plus rien", () => {
    expect(classerDecision({ status: "used", expired: true })).toBe("accordee");
    expect(classerDecision({ status: "approved", expired: true })).toBe("expiree");
    expect(classerDecision({ status: "approved", expired: false })).toBe("accordee");
    expect(classerDecision({ status: "refused", expired: false })).toBe("refusee");
  });

  it("une demande expirée n'est jamais « en attente » : la laisser au guichet ferait croire qu'une décision sert encore", () => {
    const liste = [approbation({ status: "pending", expired: true }), approbation({ status: "pending" }), approbation({ status: "used", expired: true })];
    expect(enAttente(liste)).toHaveLength(1);
    expect(historique(liste)).toHaveLength(2);
  });

  it("l'historique va du plus récent au plus ancien", () => {
    const h = historique([
      approbation({ status: "used", decided_at: "2026-10-21T10:00:00Z" }), approbation({ status: "refused", decided_at: "2026-10-23T10:00:00Z" }),
    ]);
    expect(h[0].decided_at).toBe("2026-10-23T10:00:00Z");
  });

  it("une portée vivante est un accord d'arborescence encore valable, jamais un accord d'action unique", () => {
    const liste = [
      approbation({ status: "approved", portee: "arborescence" }), approbation({ status: "approved", portee: "action" }),
      approbation({ status: "approved", portee: "arborescence", expired: true }),
    ];
    expect(porteesVivantes(liste)).toHaveLength(1);
  });
});

describe("validation : les cadrans disent ce qu'Aegis fait vraiment", () => {
  it("la comparaison locale rend exactement l'effet que le backend déclare au niveau en vigueur", () => {
    // Si ce test casse, le cadran et le moteur divergent : le cadran mentirait.
    for (const c of CATEGORIES) {
      expect(passeSeule(c, "full") ? "autorise" : "humain", c.nom).toBe(c.effet_courant);
    }
  });

  it("le secteur §17.3 est le même à tous les niveaux : 18 catégories qu'aucun niveau ne débloque", () => {
    const c = cadrans(AUTONOMIE);
    expect(c.map((n) => n.bloquees)).toEqual([18, 18, 18, 18]);
    expect(c.map((n) => n.total)).toEqual([32, 32, 32, 32]);
  });

  it("full = high côté seuils, et seul le niveau en vigueur est marqué", () => {
    const c = cadrans(AUTONOMIE);
    expect(c.map((n) => n.seules)).toEqual([3, 11, 14, 14]);
    expect(c.filter((n) => n.enVigueur).map((n) => n.niveau)).toEqual(["full"]);
  });

  it("sans donnée, aucun cadran n'est inventé", () => expect(cadrans(undefined)).toEqual([]));
});

describe("services : le message d'une action sur un service", () => {
  it("redémarrer le backend est « planifié », jamais « fait » ni une erreur (incident des redémarrages du 2026-10-23)", () => {
    const m = messageAction({ ok: true, planned: true, label: "Hermes OS · Backend", action: "restart" });
    expect(m).toMatch(/redémarrage planifié dans 2 s/);
    expect(m).not.toMatch(/échec|accepté/);
  });
  it("une action ordinaire acceptée, un échec avec sa cause", () => {
    expect(messageAction({ ok: true, label: "Decide", action: "start" })).toMatch(/démarrage accepté/);
    expect(messageAction({ ok: false, label: "Laya", error: "unit failed", action: "start" })).toBe("Laya : unit failed.");
  });
  it("la coupure du transport pendant un redémarrage n'est pas une panne de l'action", () => {
    expect(perteDeTransport(new TypeError("Failed to fetch"))).toBe(true);
    expect(perteDeTransport(new Error("409 Conflict: busy"))).toBe(false);
  });
});

describe("services : le bornier", () => {
  it("range par couche, et un sous-système inconnu tombe dans « Autres » au lieu de disparaître", () => {
    const couches = couchesDuBornier([
      { nom: "event_hub", statut: "unknown", detail: "" }, { nom: "resource_manager", statut: "healthy", detail: "" },
      { nom: "futur_service", statut: "healthy", detail: "" },
    ]);
    expect(couches.map((c) => c.couche)).toEqual(["Événements", "Modèles", "Autres"]);
    expect(couches[2].bornes[0].nom).toBe("futur_service");
  });
});

describe("hermes agent : la frise de vie", () => {
  const maintenant = new Date(2026, 9, 23, 12, 0, 0);
  it("place chaque événement à son heure, et ignore ce qui sort de la fenêtre hier → demain midi", () => {
    const passage = new Date(2026, 9, 23, 6, 0, 0).getTime() / 1000;
    const trop_vieux = new Date(2026, 9, 20, 6, 0, 0).getTime() / 1000;
    const r = friseDeVie({
      maintenant, passages: [{ a: passage, statut: "passee", duree_s: 2280, routines_verifiees: [{ executee: true, statut: "ok" }] }, { a: trop_vieux, statut: "passee" }],
      accords: [], sauvegarde: null, prochain: new Date(2026, 9, 24, 5, 0, 0),
    });
    expect(r.filter((x) => x.piste === "passages" && !x.futur)).toHaveLength(1);
    const p = r.find((x) => x.id.startsWith("passage-"))!;
    expect(p.x).toBeCloseTo(((24 + 6) / 60) * 100, 1);
    expect(p.ton).toBe("ok");
    expect(p.detail).toMatch(/38 min/);
    expect(r.find((x) => x.id === "prochain")!.detail).toBe("dans 17 h 00");
  });
  it("un passage dont la routine n'a pas été exécutée n'est pas un succès", () => {
    const a = new Date(2026, 9, 23, 5, 0, 0).getTime() / 1000;
    const [p] = friseDeVie({ maintenant, passages: [{ a, statut: "passee", routines_verifiees: [{ executee: false, statut: "ok" }] }], accords: [], sauvegarde: null, prochain: null });
    expect(p.ton).toBe("a");
  });
  it("« maintenant » est à 24 h + l'heure, sur 60 h", () => expect(positionMaintenant(maintenant)).toBeCloseTo((36 / 60) * 100, 5));
  it("l'empreinte vient du dernier accord qui vise la routine, pas d'une autre", () => {
    const liste = [
      approbation({ status: "used", action_type: "routine_agent", decided_at: "2026-10-22T05:00:00Z", discriminants: JSON.stringify({ id: "r1", empreinte: "aaaabbbbccccdddd1111" }) }),
      approbation({ status: "used", action_type: "routine_agent", decided_at: "2026-10-23T05:00:00Z", discriminants: JSON.stringify({ id: "r1", empreinte: "9c41e07b5a2f33d8ffff" }) }),
      approbation({ status: "used", action_type: "routine_agent", decided_at: "2026-10-23T06:00:00Z", discriminants: JSON.stringify({ id: "autre", empreinte: "0000" }) }),
    ];
    const e = empreinteDeRoutine(liste, "r1");
    expect(e && empreinteLisible(e.empreinte)).toBe("9c41 e07b 5a2f 33d8");
    expect(empreinteDeRoutine(liste, "inconnue")).toBeNull();
  });
});
