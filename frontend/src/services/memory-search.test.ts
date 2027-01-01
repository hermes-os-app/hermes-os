import { beforeEach, describe, expect, it, vi } from "vitest";
import { memoryClient } from "./client";

/** 2026-09-27 : `/memory/search` rend `{results, total}`, pas un tableau.
 * Le client annonçait `SearchResult[]` et le Memory Center appelait `.map`
 * sur l'objet — plantage dès le premier résultat réel, invisible tant que
 * la mémoire était vide.
 *
 * Réécrit le 2026-10-16 (Knowledge) : le client ne fabrique plus de
 * `SearchResult` (faux identifiant `type-i`, portée « GLOBAL », score en
 * pourcentage) ; il rend le contrat canonique `ReponseRecherche` tel quel,
 * et envoie le mode, que la route ignorait. */

const fetchMock = vi.fn();
vi.stubGlobal("fetch", fetchMock);

beforeEach(() => fetchMock.mockReset());

describe("memoryClient.search", () => {
  it("rend le contrat canonique tel quel, identifiant et source réels", async () => {
    const resultat = { id: "mem-7", genre: "souvenir", titre: "preference", extrait: "thème Osaka Jade",
                       source: { magasin: "souvenirs", memory_id: "mem-7" },
                       provenance: { origine: "humain", fiable: true, quarantaine: false },
                       score: null, score_genre: null, rang: 1 };
    fetchMock.mockResolvedValue({
      ok: true,
      json: async () => ({ results: [resultat], total: 1, mode: "mots", classement: "bm25_puis_souvenirs",
                           sources_indisponibles: [] }),
    });
    const r = await memoryClient.search("thème", { mode: "mots" });
    expect(r.results).toEqual([resultat]);
    expect(r.classement).toBe("bm25_puis_souvenirs");
    expect(String(fetchMock.mock.calls[0][0])).toContain("mode=mots");
  });

  it("une enveloppe vide est une liste vide, pas un objet", async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ results: [], total: 0 }) });
    const r = await memoryClient.search("x");
    expect(r.results).toEqual([]);
    expect(r.total).toBe(0);
    expect(r.mode).toBe("hybride");
  });
});
