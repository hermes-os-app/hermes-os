import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ProjectPicker } from "./project-picker";
import type { ProjectDTO } from "@/services/client";

const projet = (o: Partial<ProjectDTO>): ProjectDTO => ({
  id: "p", name: "P", description: "", root_path: "/tmp/p", repository: null, branch: null,
  status: "active", validation_status: "valid", validated_accessible: true, validated_readable: true,
  validated_writable: true, validation_detail: null, validated_at: null, tags: [], created_at: "", updated_at: "",
  kind: "code", instructions: "",
  ...o,
});

/**
 * Le backend refuse (422) un projet non validé : il ne donnerait aucun outil
 * de fichier, et la mission « réussirait » au-dessus d'un dossier intact.
 * L'ancien formulaire filtrait ces projets en silence — l'opérateur cherchait
 * le sien sans savoir pourquoi il manquait.
 */
describe("ProjectPicker", () => {
  it("montre un projet invalide avec sa raison, sans permettre de le choisir", () => {
    const onChange = vi.fn();
    render(
      <ProjectPicker
        projets={[
          projet({ id: "ok", name: "Valide" }),
          projet({ id: "ko", name: "Cassé", validation_status: "invalid", validation_detail: "dossier absent" }),
          projet({ id: "jamais", name: "Neuf", validation_status: "unvalidated" }),
          projet({ id: "arch", name: "Archivé", status: "archived" }),
        ]}
        value=""
        onChange={onChange}
      />,
    );
    expect(screen.getByText(/validation échouée — dossier absent/)).toBeInTheDocument();
    expect(screen.getByText(/jamais validé/)).toBeInTheDocument();
    expect(screen.getByText(/projet archived/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Cassé"));
    fireEvent.click(screen.getByText("Neuf"));
    fireEvent.click(screen.getByText("Archivé"));
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText("Valide"));
    expect(onChange).toHaveBeenCalledWith("ok");
  });

  it("propose explicitement « Aucun projet », sans accès fichiers", () => {
    const onChange = vi.fn();
    render(<ProjectPicker projets={[]} value="ok" onChange={onChange} />);
    expect(screen.getByText(/pas d'accès aux fichiers/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("Aucun projet"));
    expect(onChange).toHaveBeenCalledWith("");
  });
});
