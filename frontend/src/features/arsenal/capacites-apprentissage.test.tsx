/**
 * Items 22 et 24 — les routes de découverte et d'import avaient été
 * livrées sans un seul appelant frontend (`test_pas_de_backend_orphelin`
 * l'a relevé). Ces gardes tiennent la moitié produit : proposer envoie la
 * seule clé (le serveur recalcule la séquence), la pose d'un import vise
 * l'examen relu en quarantaine, et un examen non installable ne s'offre
 * pas à la pose.
 *
 * Item 23 — le banc d'impact : il envoie l'épreuve telle que saisie (les
 * fichiers de vérification à part, pour que l'agent ne les voie pas), un
 * seul à la fois, et un banc trop petit se lit « non concluant ».
 */

import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { EpreuveBanc, ExamenImport, ResumeBanc } from "@/services/client";

const d = vi.hoisted(() => ({
  proposees: [] as string[],
  installes: [] as string[],
  examen: {} as ExamenImport,
  lances: [] as EpreuveBanc[],
  bancs: [] as ResumeBanc[],
}));

vi.mock("@/services/client", () => ({
  skillsClient: {
    candidates: () => Promise.resolve({
      base: { tours_consignes: 12, tours_aboutis: 12, appels: 40, sources: 2, depuis: null },
      seuils: { longueur_min: 2, longueur_max: 5, tours_min: 3, sources_min: 2 },
      candidates: [{ cle: "c1", sequence: ["search_files", "read_file"], tours: 4,
                     occurrences: 5, sources: ["chat", "mission"], workspaces: 1,
                     premiere: "", derniere: "", preuves: [] }],
      retenues: [],
    }),
    proposerCandidate: (cle: string) => {
      d.proposees.push(cle);
      return Promise.resolve({ statut: "approbation_requise", raison: "r" });
    },
    examinerImport: () => Promise.resolve({ statut: "examinee", id: "ex-1" }),
    lireImport: () => Promise.resolve(d.examen),
    bancs: () => Promise.resolve({ bancs: d.bancs }),
    lireBanc: () => Promise.resolve({ essais: [] }),
    lancerBanc: (e: EpreuveBanc) => {
      d.lances.push(e);
      return Promise.resolve({ id: "b1", statut: "en_cours" });
    },
    installerImport: (id: string) => {
      d.installes.push(id);
      return Promise.resolve({ statut: "approbation_requise", raison: "r" });
    },
  },
}));

import { BancImpact, Candidates, ImportTiers } from "./capacites-apprentissage";
import { surveillerLesNoms } from "@/features/atelier/accessibilite.testing";

surveillerLesNoms();

function rendre() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <Candidates /><ImportTiers /><BancImpact />
    </QueryClientProvider>,
  );
}

async function examiner() {
  fireEvent.change(screen.getByLabelText("Dépôt"),
    { target: { value: "owner/repo" } });
  fireEvent.click(screen.getByText("Examiner"));
  await screen.findByText(/1 fichier gardé/);
}

describe("candidates et import", () => {
  beforeEach(() => {
    d.proposees = [];
    d.installes = [];
    d.examen = { statut: "examinee", id: "ex-1", nom: "demo", nom_agent: "demo",
                 fichiers: { "SKILL.md": "a" }, empreinte: "abc", installable: true,
                 raisons: [], outils: { outils: [], traduits: {}, inconnus: [] } };
  });

  it("propose une candidate par sa seule clé", async () => {
    rendre();
    fireEvent.click(await screen.findByText("Garder l'idée"));
    await screen.findByText(/Ton accord est nécessaire/);
    expect(d.proposees).toEqual(["c1"]);
  });

  it("demande la pose de l'examen relu, sous Aegis", async () => {
    rendre();
    await examiner();
    fireEvent.click(screen.getByText("Demander l'installation"));
    await waitFor(() => expect(d.installes).toEqual(["ex-1"]));
  });

  it("n'offre pas la pose d'un examen non installable", async () => {
    d.examen = { ...d.examen, installable: false,
                 raisons: ["1 script(s) exclu(s)"], scripts_exclus: ["run.sh"] };
    rendre();
    await examiner();
    expect(screen.getByText("Demander l'installation").closest("button")).toBeDisabled();
  });
});

const BANC_FINI: ResumeBanc = {
  id: "20261001-120000-abcdef", statut: "termine", competence: "jq-helper", modele: "m",
  debut: 0, fin: 1, essais_faits: 6, essais_prevus: 6,
  bilan: { verdict: "non_concluant", lecture: "3/3 avec, 0/3 sans. ne pouvait rien conclure.",
           avec: { reussis: 3, comptes: 3 }, sans: { reussis: 0, comptes: 3 }, p: 0.1, p_minimal: 0.1,
           essais_en_erreur: [], delais_depasses: [], avec_sans_ouverture: [] },
};

describe("banc d'impact", () => {
  beforeEach(() => { d.lances = []; d.bancs = []; });

  it("envoie l'épreuve, fichiers de vérification à part", async () => {
    rendre();
    fireEvent.change(await screen.findByLabelText("Compétence à évaluer"), { target: { value: "jq-helper" } });
    fireEvent.change(screen.getByLabelText("Ce que l'agent doit faire"), { target: { value: "fais" } });
    fireEvent.change(screen.getByLabelText("Commande qui vérifie le résultat"), { target: { value: "python3 v.py" } });
    fireEvent.click(screen.getByText("Tous les réglages"));
    fireEvent.change(screen.getByLabelText(/cachés à l'agent/), { target: { value: '{"v.py": "x"}' } });
    fireEvent.change(screen.getByLabelText("Essais de chaque côté"), { target: { value: "5" } });
    fireEvent.click(screen.getByText("Lancer l'évaluation"));
    await waitFor(() => expect(d.lances).toHaveLength(1));
    expect(d.lances[0]).toEqual({ competence: "jq-helper", consigne: "fais", verification: "python3 v.py",
                                  fichiers: undefined, fichiers_verification: { "v.py": "x" }, essais: 5 });
  });

  it("refuse des fichiers qui ne sont pas un objet JSON, sans rien envoyer", async () => {
    rendre();
    fireEvent.change(await screen.findByLabelText("Compétence à évaluer"), { target: { value: "jq-helper" } });
    fireEvent.change(screen.getByLabelText("Ce que l'agent doit faire"), { target: { value: "fais" } });
    fireEvent.change(screen.getByLabelText("Commande qui vérifie le résultat"), { target: { value: "true" } });
    fireEvent.click(screen.getByText("Tous les réglages"));
    fireEvent.change(screen.getByLabelText(/donnés avant l'essai/), { target: { value: "[1]" } });
    fireEvent.click(screen.getByText("Lancer l'évaluation"));
    await screen.findByText(/Fichiers illisibles :/);
    expect(d.lances).toHaveLength(0);
  });

  it("un seul banc à la fois", async () => {
    d.bancs = [{ ...BANC_FINI, statut: "en_cours", bilan: null, essais_faits: 1 }];
    rendre();
    await screen.findByText(/une seule à la fois/);
    expect(screen.getByText("Lancer l'évaluation").closest("button")).toBeDisabled();
  });

  it("un banc trop petit se lit non concluant", async () => {
    d.bancs = [BANC_FINI];
    rendre();
    expect(await screen.findByText("non concluant")).toBeInTheDocument();
    expect(screen.getByText(/ne pouvait rien conclure/)).toBeInTheDocument();
  });
});
