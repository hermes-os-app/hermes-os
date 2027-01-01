import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { citation, Commenter } from "./commenter-ligne";
import { Bloc } from "./rendu-outils";

const DIFF = "--- a/src/x.ts\n+++ b/src/x.ts\n@@ -1 +1 @@\n-const a = 1;\n+const a = 2;";

describe("commenter une ligne", () => {
  it("cite le fichier du diff et la ligne sans son signe", () => {
    const dire = vi.fn();
    render(<Commenter.Provider value={dire}><Bloc titre="Diff" texte={DIFF} diff /></Commenter.Provider>);
    expect(screen.getAllByRole("button")).toHaveLength(2);  // les en-têtes ne se commentent pas
    fireEvent.click(screen.getByRole("button", { name: /const a = 2/ }));
    expect(dire).toHaveBeenCalledWith("src/x.ts", "const a = 2;");
    expect(citation("src/x.ts", "  const a = 2;")).toBe("Dans `src/x.ts`, à la ligne `const a = 2;` : ");
  });

  it("reste du texte hors du chat, ou pour une sortie qui n'est pas un fichier", () => {
    render(<Bloc titre="Diff" texte={DIFF} diff />);
    render(<Commenter.Provider value={vi.fn()}><Bloc titre="Résultat" texte="ok" /></Commenter.Provider>);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
