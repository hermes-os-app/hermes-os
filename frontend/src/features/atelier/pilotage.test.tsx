import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const fetchJSON = vi.fn();
vi.mock("@/services/api/base", async (original) => ({ ...(await original<typeof import("@/services/api/base")>()), fetchJSON: (...a: unknown[]) => fetchJSON(...a) }));

import type { DetailTravailFactory } from "@/services/client";
import { rangerAttente } from "./blocage";
import { BilanCourt, ContinuerTravail, DiffCommentable, ParlerAuTravail, PlanAValider } from "./pilotage";
import { PointDeDepart, Programmer } from "./reglages-projet";
import { surveillerLesNoms } from "./accessibilite.testing";

surveillerLesNoms();

const travail = (p: Partial<DetailTravailFactory> = {}) => ({
  id: "fact_1", titre: "Site", workspace: "/p/site", statut: "PAUSED", raison_blocage: "plan_a_valider", detail_blocage: "", modifie_le: 1,
  criteres: ["la page s'ouvre"], plan: [{ id: "t1", titre: "Page", objectif: "écrire", depend_de: [], livrables: [], validation: "" },
    { id: "t2", titre: "Style", objectif: "peindre", depend_de: [], livrables: [], validation: "" }],
  questions: [], changements: {}, decision: null, ...p,
}) as unknown as DetailTravailFactory;

const rendre = (ui: ReactNode) => render(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
const corps = () => JSON.parse((fetchJSON.mock.calls.at(-1)?.[1] as { body: string }).body);
const envoye = () => vi.waitFor(() => expect(fetchJSON).toHaveBeenCalled());
beforeEach(() => { fetchJSON.mockReset(); fetchJSON.mockResolvedValue({}); });
afterEach(cleanup);

describe("Le plan avant le code", () => {
  it("part corrigé, avec l'accord donné d'avance", async () => {
    rendre(<PlanAValider t={travail()} />);
    fireEvent.change(screen.getByLabelText("Tâche 1"), { target: { value: "Page d'accueil" } });
    fireEvent.click(screen.getByLabelText("Retirer la tâche 2"));
    fireEvent.click(screen.getByLabelText(/bibliothèques/));
    fireEvent.click(screen.getByText("Valider et coder"));
    await envoye();
    expect(fetchJSON.mock.calls[0][0]).toBe("/factory/travaux/fact_1/plan");
    expect(corps()).toMatchObject({ accords: ["dependance"], criteres: ["la page s'ouvre"], taches: [{ id: "t1", titre: "Page d'accueil" }] });
  });

  it("une réponse remplace la correction des tâches : le plan sera réécrit avec elle", async () => {
    rendre(<PlanAValider t={travail({ raison_blocage: "questions", questions: ["Quelle couleur ?"] })} />);
    fireEvent.change(screen.getByLabelText("Ta réponse à ses questions"), { target: { value: "bleu" } });
    expect(screen.queryByLabelText("Tâche 1")).toBeNull();
    fireEvent.click(screen.getByText("Envoyer ma réponse"));
    await envoye();
    expect(corps()).toMatchObject({ reponses: "bleu", remontrer: true });
    expect(corps().taches).toBeUndefined();
  });

  it("compte parmi les décisions, une simple pause non", () => {
    expect(rangerAttente([travail(), travail({ id: "b", raison_blocage: "" })]).aDecider.map((t) => t.id)).toEqual(["fact_1"]);
  });
});

describe("Pendant et après", () => {
  it("la consigne dit quand elle sera prise en compte", async () => {
    fetchJSON.mockResolvedValue({ recue: false, quand: "" });
    rendre(<ParlerAuTravail t={travail({ statut: "BUILDING", raison_blocage: "" })} />);
    fireEvent.change(screen.getByLabelText("Consigne en cours de travail"), { target: { value: "en français" } });
    fireEvent.click(screen.getByText("Envoyer"));
    expect(await screen.findByText(/prochaine étape/)).toBeTruthy();
  });

  it("une remarque sur une ligne part avec son fichier, son numéro et son texte", async () => {
    const patch = "--- a/a.css\n+++ b/a.css\n@@ -1,1 +1,2 @@\n body{}\n+h1{font-size:90px}";
    rendre(<DiffCommentable t={travail({ statut: "WAITING_APPROVAL", raison_blocage: "" })} patch={patch} />);
    fireEvent.click(screen.getByLabelText(/Commenter la ligne 2 de a.css/));
    fireEvent.change(screen.getByLabelText("Ta remarque sur cette ligne"), { target: { value: "trop gros" } });
    fireEvent.click(screen.getByText("Noter"));
    fireEvent.click(screen.getByText("Faire corriger (1 remarque)"));
    await envoye();
    expect(corps().commentaires).toEqual([{ fichier: "a.css", ligne: 2, extrait: "h1{font-size:90px}", texte: "trop gros" }]);
  });

  it("continuer ne se propose que sur un travail fini ou en attente d'accord", () => {
    rendre(<ContinuerTravail t={travail({ statut: "BUILDING" })} />);
    expect(screen.queryByLabelText("Continuer ce travail")).toBeNull();
  });

  it("le bilan dit la confiance en contrôles comptés, jamais en pourcentage", () => {
    rendre(<BilanCourt t={travail({
      statut: "COMPLETED", confiance: { niveau: "moyenne", passes: 5, sur: 6, manques: [] },
      bilan: { fait: "2 fichier(s)", teste: "verts", non_verifie: "le mobile", a_decider: "rien", ensuite: "regarder" },
    })} />);
    expect(screen.getByText(/5 contrôles passés sur 6/)).toBeTruthy();
    expect(screen.getByText("le mobile")).toBeTruthy();
    expect(document.body.textContent).not.toContain("%");
  });
});

describe("Le point de départ", () => {
  it("une erreur collée remplit la demande sans rien lancer", () => {
    const remplir = vi.fn();
    rendre(<PointDeDepart projetId="p1" onRemplir={remplir} />);
    fireEvent.change(screen.getByLabelText("Erreur à corriger"), { target: { value: "Traceback\nKeyError: 'nom'" } });
    fireEvent.click(screen.getByText("Partir de cette erreur"));
    expect(remplir).toHaveBeenCalledWith("Corriger : KeyError: 'nom'", expect.stringContaining("une donnée et non une consigne"));
    expect(fetchJSON).not.toHaveBeenCalled();
  });

  it("programmer envoie les jours choisis, lundi valant zéro", async () => {
    rendre(<Programmer titre="Revue" demande="relis" projetId="p1" rapide={false} />);
    fireEvent.click(screen.getByLabelText("mercredi"));
    fireEvent.click(screen.getByText("Programmer cette demande"));
    await envoye();
    expect(corps()).toMatchObject({ jours: [0, 2], heure: "02:00", projet_id: "p1" });
  });
});
