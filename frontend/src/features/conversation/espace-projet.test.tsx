/** L'espace projet regroupe ses conversations et ses missions (lot 6) —
 *  seulement les siennes : une mission d'un autre projet listée ici ferait
 *  croire à un lien qui n'existe pas. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { EspaceProjet } from "./espace-projet";
import { activitesClient, conversationClient, missionsClient, projectsClient, type ProjectDTO } from "@/services/client";
import type { Mission } from "@/types/hermes";

afterEach(() => vi.restoreAllMocks());

describe("EspaceProjet", () => {
  it("liste les conversations et les missions du projet, ouvrables", async () => {
    vi.spyOn(projectsClient, "documents").mockResolvedValue({ documents: [] } as never);
    vi.spyOn(projectsClient, "contexte").mockResolvedValue({ rapport: null } as never);
    const sessions = vi.spyOn(conversationClient, "sessions").mockResolvedValue({ success: true, total: 1,
      sessions: [{ session_id: "c1", user_id: "u", status: "active", title: "Plan du livre",
                   message_count: 3, created_at: "", updated_at: "" }] });
    vi.spyOn(missionsClient, "list").mockResolvedValue([
      { id: "m1", title: "Relire le chapitre 2", status: "COMPLETED", project_id: "p1" },
      { id: "m2", title: "Autre projet", status: "RUNNING", project_id: "p2" },
    ] as unknown as Mission[]);
    vi.spyOn(activitesClient, "duProjet").mockResolvedValue({ en_cours: [], illisibles: [], finies: [{ id: "atelier:f1", cible: "f1", source: "atelier",
      titre: "Mettre en page", etat: "fini", preuve: "non_verifie", detail: "aucun contrôle n'a tourné", debut: 1, fin: 2, vue: "execution", onglet: "f1", dossier: true }] });
    const ouvrir = vi.fn();
    render(<EspaceProjet project={{ id: "p1", name: "Livre", kind: "documentaire" } as ProjectDTO}
                         onOuvrirConversation={ouvrir} />);
    fireEvent.click(await screen.findByText("Plan du livre"));
    expect(ouvrir).toHaveBeenCalledWith("c1");
    expect(sessions).toHaveBeenCalledWith(expect.objectContaining({ projet: "p1" }));
    expect(await screen.findByText("Relire le chapitre 2")).toBeTruthy();
    expect(screen.queryByText("Autre projet")).toBeNull();
    // Un travail fini dit s'il a été contrôlé ; un statut brut (`completed`) ne s'affiche plus.
    expect(await screen.findByText("Mettre en page")).toBeTruthy();
    expect(screen.getByText("Non vérifié")).toBeTruthy();
    expect(screen.getByText("finie")).toBeTruthy();
  });

  it("choisit l'autonomie de ce projet, ou revient à celle de la Garde", async () => {
    vi.spyOn(projectsClient, "documents").mockResolvedValue({ documents: [] } as never);
    vi.spyOn(projectsClient, "contexte").mockResolvedValue({ rapport: null } as never);
    vi.spyOn(conversationClient, "sessions").mockResolvedValue({ success: true, total: 0, sessions: [] });
    vi.spyOn(missionsClient, "list").mockResolvedValue([]);
    const poser = vi.spyOn(projectsClient, "setAutonomie").mockResolvedValue({} as never);
    render(<EspaceProjet project={{ id: "p1", name: "Site", kind: "code", autonomie: "low" } as ProjectDTO} />);
    const choix = await screen.findByLabelText("Autonomie dans ce projet");
    expect((choix as HTMLSelectElement).value).toBe("low");
    fireEvent.change(choix, { target: { value: "" } });
    await vi.waitFor(() => expect(poser).toHaveBeenCalledWith("p1", null));
  });
});
