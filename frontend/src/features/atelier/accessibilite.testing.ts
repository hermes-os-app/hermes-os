import { afterEach, expect } from "vitest";
import { queryAllByRole } from "@testing-library/react";

/** Outil de test : ce qui, à l'écran, se manipule ou se lit sans porter de nom. */
const ROLES = ["textbox", "searchbox", "combobox", "listbox", "spinbutton", "checkbox", "radio", "slider", "switch", "button", "link", "tab", "meter", "progressbar", "img", "table"];

export function sansNom(racine: HTMLElement): string[] {
  return ROLES.flatMap((role) => {
    // `hidden: true` évite de recalculer la visibilité de chaque élément ; un volet fermé est écarté ensuite.
    const nommes = new Set(queryAllByRole(racine, role, { name: /\S/, hidden: true }));
    return queryAllByRole(racine, role, { hidden: true })
      .filter((e) => !nommes.has(e) && !e.closest("[hidden],[aria-hidden=true]"))
      .map((e) => `${role} : ${e.outerHTML.slice(0, 160)}`);
  });
}

/** À poser en tête d'un fichier de test : chaque état rendu par ses tests est contrôlé avant d'être démonté. */
export function surveillerLesNoms() {
  afterEach(() => { expect(sansNom(document.body)).toEqual([]); });
}
