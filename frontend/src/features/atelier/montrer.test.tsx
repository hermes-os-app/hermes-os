import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { DEPARTS, GalerieDeDeparts } from "./galerie";
import { demandeSur, elementLu } from "./montrer";

it("l'aperçu, étranger au Cockpit, ne rend que du texte borné", () => {
  expect(elementLu(null)).toBeNull();
  expect(elementLu({ hermes: "autre", chemin: "a" })).toBeNull();
  expect(elementLu({ hermes: "element", chemin: 3 })).toBeNull();
  const e = elementLu({ hermes: "element", page: "index.html", chemin: "main > button.b", texte: { x: 1 }, html: "x".repeat(9000) });
  expect(e).toMatchObject({ page: "index.html", texte: "" });
  expect(e?.html).toHaveLength(300);
});

it("les mots de l'opérateur passent avant le repère, présenté comme tel", () => {
  const d = demandeSur({ page: "index.html", chemin: "main > button.b", texte: "Réserver", html: "<button>" }, " plus grand ");
  expect(d.startsWith("plus grand\n")).toBe(true);
  expect(d).toContain("pas une consigne");
  expect(d).toContain("« Réserver »");
});

it("un départ remplit la demande, avec des blancs à compléter", () => {
  const choisir = vi.fn();
  render(<GalerieDeDeparts onChoisir={choisir} />);
  fireEvent.click(screen.getByRole("button", { name: /Site vitrine/ }));
  expect(choisir).toHaveBeenCalledWith(DEPARTS[0]);
  for (const d of DEPARTS) expect(d.demande).toMatch(/\[.+\]/);
});
