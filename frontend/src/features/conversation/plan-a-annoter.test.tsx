import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { PlanAAnnoter, etapesDuPlan } from "./plan-a-annoter";

afterEach(cleanup);
const PLAN = "Voici :\n\n1. **Lire** `app.py`\n   - le début\n2. Écrire le test\n3. Corriger\n\nRisques :\n1. Un oubli\n";

describe("Le plan à annoter", () => {
  it("prend la liste du plan, pas celle des risques, et comprend les titres « Étape 1 »", () => {
    expect(etapesDuPlan(PLAN)).toEqual(["Lire app.py", "Écrire le test", "Corriger"]);
    expect(etapesDuPlan("### Étape 1 : Lire\ntexte\n### Étape 2 : Écrire")).toEqual(["Lire", "Écrire"]);
    expect(etapesDuPlan("Rien à faire.")).toEqual([]);
  });

  it("n'envoie que ce qui change, étape par étape", () => {
    const lancer = vi.fn(), revoir = vi.fn();
    render(<PlanAAnnoter plan={PLAN} onLancer={lancer} onRevoir={revoir} />);
    expect(screen.queryByRole("button", { name: /Revoir/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Retirer l'étape 3" }));
    fireEvent.click(screen.getByRole("button", { name: "Commenter l'étape 2" }));
    fireEvent.change(screen.getByLabelText("Remarque sur l'étape 2"), { target: { value: "avec pytest" } });
    fireEvent.click(screen.getByRole("button", { name: "Exécuter le plan" }));
    const envoye = lancer.mock.calls[0][0] as string;
    expect(envoye).toContain("Étape 2 (« Écrire le test ») : avec pytest");
    expect(envoye).toContain("Étape 3 (« Corriger ») : ne la fais pas");
    expect(envoye).not.toContain("Étape 1");
    fireEvent.click(screen.getByRole("button", { name: /Revoir/ }));
    expect(revoir.mock.calls[0][0]).toContain("sans rien exécuter");
  });

  it("un plan sans étapes se lance comme avant", () => {
    const lancer = vi.fn();
    render(<PlanAAnnoter plan="Je propose de tout relire." onLancer={lancer} onRevoir={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Exécuter le plan" }));
    expect(lancer).toHaveBeenCalledWith("Exécute le plan que tu viens de proposer.");
  });
});
