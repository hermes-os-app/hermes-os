import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TravailFactory } from "@/services/client";

const fetchJSON = vi.fn();
vi.mock("@/services/api/base", async (original) => ({ ...(await original<typeof import("@/services/api/base")>()), fetchJSON: (...a: unknown[]) => fetchJSON(...a) }));

import { AttenteView } from "./attente-view";
import { raisonDeBlocage, rangerAttente } from "./blocage";
import { motifClair, nomRole, titreClair } from "./noms";
import { surveillerLesNoms } from "./accessibilite.testing";

surveillerLesNoms();

// Audit du 2026-12-23 (B9) : « T'attend » comptait 18 décisions ; c'étaient 18 essais de banc, avec pour raison
// « increment_en_echec · t1-1 (Implémenter le module…) : échecs répétés - .FF. ».

const travail = (p: Partial<TravailFactory> & { archive?: boolean }): TravailFactory => ({
  id: "fact_1", titre: "API de notes", demande: "", projet_id: "p", workspace: "/home/x/qualif/artefacts/m4_api-1",
  statut: "BLOCKED", raison_blocage: "ressource", detail_blocage: "", modifie_le: 1, decision: null, changements: {}, ...p,
} as TravailFactory);
const vrai = travail({ id: "fact_v", titre: "Page de réservation", workspace: "/home/x/Projects/site", modifie_le: 9 });

const rendre = (travaux: TravailFactory[], onVoir = vi.fn()) => {
  render(<QueryClientProvider client={new QueryClient()}><AttenteView travaux={travaux} onVoir={onVoir} /></QueryClientProvider>);
  return onVoir;
};
// Accolades voulues : rendu tel quel, le mock deviendrait la fonction de nettoyage de vitest, qui l'appellerait.
beforeEach(() => { fetchJSON.mockReset(); });
afterEach(cleanup);

describe("Raison d'un blocage", () => {
  it("dit en une phrase ce qui a échoué, sans identifiant ni sortie de test brute", () => {
    for (const [raison, detail] of [
      ["increment_en_echec", "t1-1 (Implémenter le module de tri des versions…) : échecs répétés - .FF. (1 verts, 2 rouges)"],
      ["verdict_invalide", "CODE_REVIEW : aucun verdict lisible"],
      ["service_indisponible", "FACTORY_BUILDER n'a pas rendu en 30 min"],
      ["ressource", "pas de place pour 'qwen3.8-flash-gyro-s-262k' : VRAM"],
      ["raison_inconnue_demain", ""],
    ]) {
      const phrase = raisonDeBlocage(travail({ raison_blocage: raison, detail_blocage: detail }));
      expect(phrase, raison).toMatch(/^[A-ZÀ-Ý].*[.!?…]$/);
      expect(phrase, raison).not.toMatch(/_|\.FF|\bt1-1\b/);
    }
  });
});

describe("Ce qui t'attend", () => {
  it("sépare les décisions des essais de banc, et regroupe ceux qui portent le même nom", () => {
    const r = rangerAttente([vrai, travail({ id: "a" }), travail({ id: "b", modifie_le: 5 }), travail({ id: "c", titre: "Module de tri" })]);
    expect(r.aDecider.map((t) => t.id)).toEqual(["fact_v"]);
    expect(r.groupes.map((g) => [g.titre, g.travaux.map((t) => t.id)])).toEqual([["API de notes", ["b", "a"]], ["Module de tri", ["c"]]]);
  });

  it("un banc qui attend un accord reste une vraie décision : il n'est jamais rangé avec les essais", () => {
    const r = rangerAttente([travail({ statut: "WAITING_APPROVAL" })]);
    expect(r.aDecider).toHaveLength(1);
    expect(r.essais).toHaveLength(0);
  });

  it("archiver demande confirmation, n'envoie que les essais, et ne propose jamais de supprimer", () => {
    fetchJSON.mockResolvedValue({ faits: ["a", "b"], gardes: [] });
    rendre([vrai, travail({ id: "a" }), travail({ id: "b" })]);
    fireEvent.click(screen.getByRole("button", { name: "Archiver les essais" }));
    expect(fetchJSON).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Archiver 2 essais" }));
    return vi.waitFor(() => {
      expect(fetchJSON).toHaveBeenCalledWith("/factory/travaux/archiver", { method: "POST", body: JSON.stringify({ ids: ["a", "b"], archiver: true }) });
      expect(screen.queryByText(/supprim/i)).toBeNull();
    });
  });

  it("un serveur d'avant la route (405) : l'écran le dit et garde sa liste", async () => {
    fetchJSON.mockRejectedValue(new Error("405 Method Not Allowed"));
    rendre([travail({ id: "a" })]);
    fireEvent.click(screen.getByRole("button", { name: "Archiver les essais" }));
    fireEvent.click(screen.getByRole("button", { name: "Archiver 1 essai" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Redémarre Hermes OS");
    expect(screen.getByText("API de notes")).toBeTruthy();
  });

  it("un essai archivé quitte la liste et se ressort", async () => {
    fetchJSON.mockResolvedValue({ faits: ["a"], gardes: [] });
    rendre([travail({ id: "a", archive: true })]);
    expect(screen.queryByText(/bloqué/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Archives/ }));
    fireEvent.click(screen.getByRole("button", { name: "Tout ressortir" }));
    await vi.waitFor(() => expect(fetchJSON.mock.calls[0][1].body).toBe(JSON.stringify({ ids: ["a"], archiver: false })));
  });
});

describe("Noms à la place des identifiants", () => {
  it("traduit les rôles, quelle que soit leur écriture", () => {
    for (const id of ["SPEC_WRITER", "spec_writer", "spec_writer_v2"]) expect(nomRole(id)).toBe("Spécification");
    expect(nomRole("role_de_demain")).toBe("Role de demain");
    expect(titreClair("[CODE_REVIEW] Module Node")).toBe("Revue du code · Module Node");
  });
  it("traduit le motif d'un point de reprise", () => {
    expect(motifClair("Software Factory fact_12ab/t2 : tâche réussie")).toBe("Étape 2 du plan : tâche réussie");
    expect(motifClair("avant la mission : [CODE_REVIEW] Module")).toBe("Avant la mission « Revue du code · Module »");
    expect(motifClair("")).toBe("Sans motif");
  });
});
