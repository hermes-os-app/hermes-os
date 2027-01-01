import { describe, expect, it } from "vitest";
import {
  dernierSeqContinu,
  etatReseau,
  fusionner,
  ICONES_GENRE,
  iconeGenre,
  trous,
} from "./flux-execution";
import type { EntreeJournal, GenreEntree } from "@/types/execution";

const e = (seq: number, titre = `e${seq}`): EntreeJournal => ({
  execution: "x", seq, horodatage: "2026-10-07T10:00:00Z", genre: "cycle", niveau: "info",
  type: "t", titre, attribution: "preuve", donnees: {}, mission_id: "", goal_id: "",
  run_id: "", task_id: "", node_id: "", attempt: 1,
});

/**
 * Relecture et direct se chevauchent par construction : la vue relit le
 * journal pendant que la socket pousse déjà. Sans dédoublonnage par `seq`,
 * chaque reconnexion doublait le fil ; sans détection de trou, une coupure
 * de dix secondes laissait un fil « en direct » auquel il manquait le
 * passage où l'agent avait écrit les fichiers.
 */
describe("fusion du fil", () => {
  it("dédoublonne par seq et trie, la version la plus récente l'emporte", () => {
    const r = fusionner([e(1), e(2), e(3)], [e(3, "neuf"), e(2), e(4)]);
    expect(r.map((x) => x.seq)).toEqual([1, 2, 3, 4]);
    expect(r[2].titre).toBe("neuf");
  });

  it("une entrée arrivée en désordre se range à sa place", () => {
    expect(fusionner([e(1), e(3)], [e(2)]).map((x) => x.seq)).toEqual([1, 2, 3]);
  });

  it("détecte les trous et le dernier seq sûr pour relire avec apres=", () => {
    const fil = [e(1), e(2), e(5), e(6)];
    expect(trous(fil)).toEqual([3, 4]);
    expect(dernierSeqContinu(fil)).toBe(2);
    expect(trous([e(1), e(2)])).toEqual([]);
    expect(dernierSeqContinu([])).toBe(0);
  });
});

describe("état réseau", () => {
  it.each(["terminee", "echouee", "annulee", "interrompue"])(
    "n'est jamais « live » sur une exécution %s, même socket ouverte",
    (phase) => {
      expect(etatReseau({ socket: "open", dejaOuverte: true, phase, vivant: true, manquants: 0 })).toBe("relecture");
    },
  );

  it("n'est pas « live » quand le backend dit qu'aucune marche ne la porte", () => {
    expect(etatReseau({ socket: "open", dejaOuverte: true, phase: "en_cours", vivant: false, manquants: 0 })).toBe("relecture");
  });

  it("distingue live, trou, reconnexion et déconnexion", () => {
    const base = { phase: "en_cours", vivant: true } as const;
    expect(etatReseau({ ...base, socket: "open", dejaOuverte: true, manquants: 0 })).toBe("live");
    expect(etatReseau({ ...base, socket: "open", dejaOuverte: true, manquants: 2 })).toBe("evenements_manquants");
    expect(etatReseau({ ...base, socket: "closed", dejaOuverte: true, manquants: 0 })).toBe("reconnexion");
    expect(etatReseau({ ...base, socket: "connecting", dejaOuverte: false, manquants: 0 })).toBe("deconnecte");
  });
});

describe("icônes de genre", () => {
  it("chaque genre du journal a son icône", () => {
    const attendu: Record<GenreEntree, string> = {
      comprehension: "🧠", plan: "🗺", routage: "🧭", bascule: "🔄", outil: "🔧",
      modification: "✏️", test: "🧪", aegis: "🛡", attente: "⏳", reprise: "↻",
      resultat: "✅", erreur: "⚠️", cycle: "•",
    };
    expect(ICONES_GENRE).toEqual(attendu);
    expect(iconeGenre("inconnu")).toBe("•");
  });
});
