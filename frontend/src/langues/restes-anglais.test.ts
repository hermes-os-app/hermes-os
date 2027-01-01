import { expect, it } from "vitest";
import { creerTraducteur } from "../lib/langue";
import en from "./en.json";

/** Vus à l'écran en tournant la démonstration anglaise (2027-01-01) : « 9 repas to choose », « verification contredite », « Pass in shot mode ». */
it.each([
  ["9 repas à choisir. ", "9 meals to choose. "], ["1 repas à choisir. ", "1 meal to choose. "], ["7 articles à acheter.", "7 items to buy."],
  ["5 fichiers", "5 files"], ["1 fichier", "1 file"], ["contredite", "contradicted"], ["verifiee", "passed"], ["Passer en mode plan", "Switch to plan mode"],
  ["12 fichiers créés", "12 files created"], ["12 fichiers supprimés", "12 files deleted"], ["4 commandes, 3 dossiers parcourus, 12 lectures", "4 commands, 3 folders scanned, 12 reads"],
  ["35 °C, point chaud 36 °C", "35 °C, hot spot 36 °C"], ["77 Gio libres sur 645 Gio", "77 Gio free of 645 Gio"], ["Facture d'eau : dans 9 jours.", "Facture d'eau: in 9 days."],
])("« %s » ne reste pas à moitié en français", (de, vers) => {
  expect(creerTraducteur(en)(de)).toBe(vers);
});
