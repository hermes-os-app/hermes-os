import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { postureDOutil } from "@/lib/operateur-activites";
import { creerTraducteur } from "@/lib/langue";
import en from "@/langues/en.json";
import { activiteDOutil, nomDOutil } from "./orbe-allures";
import { familleDe, RenduOutil } from "./rendu-outils";

afterEach(cleanup);

describe("les outils tels que l'agent les nomme", () => {
  it("sépare l'outil de ce qu'il fait, serveur MCP compris", () => {
    expect(nomDOutil("mcp__hermes_ollama__files_apply: /a/b.html")).toEqual({ base: "files_apply", detail: "/a/b.html" });
    expect(nomDOutil("mcp_hermes-ollama_files_delete").base).toBe("files_delete");
    expect(nomDOutil("mcp__graphify__query_graph").base).toBe("query_graph");
  });

  it("ne classe jamais sur le texte de la commande (2026-12-26 : un grep de « delete » passait pour une suppression)", () => {
    expect(activiteDOutil("terminal: grep -rn delete backend/tests")).toBe("execution");
    expect(activiteDOutil("delegate_task: Relis les tests du dossier")).toBe("delegation");
    expect(familleDe("delegate_task: Trouver dans backend/tests")).toBe("delegation");
    expect(familleDe("terminal: cat memory.md")).toBe("terminal");
    expect(postureDOutil("terminal: cat list.txt")).toBe("reflexion");
  });
});

describe("RenduOutil", () => {
  it("laisse la commande telle quelle et donne le reste à traduire", () => {
    const { container } = render(<RenduOutil entry={{ name: "terminal: for m in 2026-09 2026-10 + 7 commands", arguments: {}, result: "a" }} />);
    const bouts = [...container.querySelector(".cible")!.childNodes].map((n) => creerTraducteur(en)(n.textContent ?? ""));
    expect(bouts.join("")).toBe("for m in 2026-09 2026-10, and 7 other commands");
  });

  it("montre la commande quand l'agent n'a transmis aucun argument", () => {
    render(<RenduOutil entry={{ name: "terminal: ls -1A /workspace + 1 command", arguments: {}, result: "a" }} />);
    expect(screen.getByText("Exécuté")).toBeTruthy();
    expect(screen.getByText("ls -1A /workspace, et une autre commande")).toBeTruthy();
  });

  it("est vivant pendant le geste, posé après, et son détail s'ouvre", () => {
    const { container, rerender } = render(<RenduOutil entry={{ name: "read_file: a.md", arguments: { path: "/p/a.md" } }} />);
    expect(container.querySelector("canvas[data-vif]")).toBeTruthy();
    rerender(<RenduOutil entry={{ name: "read_file: a.md", arguments: { path: "/p/a.md" }, result: "bonjour" }} />);
    expect(container.querySelector("canvas")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Lu/ }));
    expect(screen.getByText("bonjour")).toBeTruthy();
  });
});
