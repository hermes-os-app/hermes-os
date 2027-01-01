/**
 * Le journal en épisodes (refonte v2, 2026-11-14). 150 lignes dont la moitié répétaient « Agent avg duration high »
 * noyaient les missions : on vérifie que les étapes d'une mission forment un épisode, que les alertes sont repliées
 * et comptées, et qu'aucune note ne disparaît.
 */
import { describe, expect, it } from "vitest";
import type { NoteKnowledge } from "@/types/hermes";
import { raconter } from "./journal-view";

const note = (titre: string, famille: string, h: number): NoteKnowledge => ({
  hos_id: `${famille}:${titre}:${h}`, famille, nature: "synthese", source_id: "", titre, chemin: "", projet: "",
  jour: "2026-11-14", statut: "a_jour", erreur: "", maj_source: `2026-11-14T${String(h).padStart(2, "0")}:00:00Z`, maj_le: "",
} as NoteKnowledge);

describe("raconter", () => {
  it("regroupe les étapes d'une mission, replie les alertes, garde le reste", () => {
    const notes = [
      note("[CODE_REVIEW] API de notes", "missions", 11),
      note("Agent avg duration high: 596475ms", "evolution", 11),
      note("Décisions de routage", "decisions", 10),
      note("[FACTORY_BUILDER] API de notes", "missions", 9),
      note("Agent avg duration high: 12ms", "evolution", 9),
      note("Agent success rate low: 55.6%", "evolution", 8),
    ];
    const { episodes, bruit } = raconter(notes);
    expect(episodes.map((e) => (e.genre === "mission" ? e.titre : e.note.titre))).toEqual(["API de notes", "Décisions de routage"]);
    const mission = episodes[0];
    expect(mission.genre === "mission" && mission.notes.length).toBe(2);
    expect(bruit).toEqual([
      expect.objectContaining({ motif: "Agent avg duration high", notes: expect.arrayContaining([expect.anything(), expect.anything()]) }),
      expect.objectContaining({ motif: "Agent success rate low" }),
    ]);
    const comptees = episodes.reduce((n, e) => n + (e.genre === "mission" ? e.notes.length : e.semblables.length), 0) + bruit.reduce((n, b) => n + b.notes.length, 0);
    expect(comptees).toBe(notes.length);
  });

  it("replie une même question relancée à la suite, sans en perdre une, et sans fusionner ce qui est séparé", () => {
    const q = (h: number) => note("Combien font 17 fois 23 ?", "conversations", h);
    const { episodes } = raconter([q(12), q(11), q(10), note("Autre", "conversations", 9), q(8)]);
    expect(episodes.map((e) => (e.genre === "note" ? [e.note.titre, e.semblables.length] : null)))
      .toEqual([["Combien font 17 fois 23 ?", 3], ["Autre", 1], ["Combien font 17 fois 23 ?", 1]]);
  });
});
