import { describe, expect, it } from "vitest";
import { lireSuite } from "./suites-commandes";

const travail = (m: string) => { const s = lireSuite(m); return s?.genre === "travail" ? s.travail : s; };

describe("les commandes qui ouvrent quelque chose à côté", () => {
  it("les volets et le contrôle de sécurité s'ouvrent, sans partir comme un message", () => {
    for (const genre of ["encours", "pages", "securite", "document"]) expect(lireSuite(`/${genre}`)).toEqual({ genre });
  });

  it("laisse partir à l'agent ce qui n'en est pas une", () => {
    expect(lireSuite("/compress")).toBeNull();
    expect(lireSuite("parle-moi de /fond")).toBeNull();
    expect(lireSuite("/fondations du projet")).toBeNull();
  });
  it("lit une cadence ou une heure", () => {
    expect(travail("/repete 2 h vérifie")).toEqual({ genre: "repete", minutes: 120, texte: "vérifie" });
    expect(travail("/repete 08:00 prépare ma journée")).toEqual({ genre: "repete", heure: "08:00", texte: "prépare ma journée" });
    expect(lireSuite("/repete vérifie")?.genre).toBe("aide");
  });
  it("reconnaît ce qu'on surveille", () => {
    expect(travail('/surveille "C:\\Mes documents\\a.txt"')).toMatchObject({ quoi: "fichier" });
    expect(travail("/surveille ~/notes.txt")).toMatchObject({ quoi: "fichier" });
    expect(travail("/surveille carte")).toMatchObject({ quoi: "carte" });
    expect(travail("/surveille https://a.fr/x « en stock »")).toMatchObject({ quoi: "page", cible: "https://a.fr/x", contient: "en stock" });
    expect(travail("/surveille ~/Mes notes/a.txt")).toMatchObject({ quoi: "fichier", cible: "~/Mes notes/a.txt" });
    expect(lireSuite("/surveille le chat")?.genre).toBe("aide");
  });
  it("dit comment faire quand la demande manque", () => {
    expect(lireSuite("/fond")?.genre).toBe("aide");
    expect(lireSuite("/objectif tests verts")).toMatchObject({ travail: { genre: "objectif", texte: "tests verts" } });
  });

  it("ouvre le chat parallèle, avec ou sans question", () => {
    expect(lireSuite("/btw")).toEqual({ genre: "aparte", question: "" });
    expect(lireSuite("/btw c'est quoi un zip ?")).toEqual({ genre: "aparte", question: "c'est quoi un zip ?" });
    expect(lireSuite("/aparte et ça ?")).toEqual({ genre: "aparte", question: "et ça ?" });
  });
});
