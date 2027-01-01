/** Audit du 2026-12-23, B10 : 40 champs sans nom, des tableaux en `<div role="table">` et des jauges muettes dans l'Atelier et
 *  l'Arsenal. Un lecteur d'écran annonçait « zone de texte », sans dire laquelle.
 *
 *  Le code source de tous les écrans est lu, y compris ce qu'un volet fermé ne rend pas ; `surveillerLesNoms` contrôle en plus
 *  chaque état rendu par les autres tests des deux dossiers. */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";
import { sansNom } from "./accessibilite.testing";

const DOSSIERS = ["atelier", "arsenal", "factory"].map((d) => join(process.cwd(), "src/features", d));
const ECRANS = DOSSIERS.flatMap((d) => readdirSync(d).filter((f) => f.endsWith(".tsx") && !f.includes(".test.")).map((f) => join(d, f)));

type Balise = ts.JsxOpeningElement | ts.JsxSelfClosingElement;

function defauts(source: string, fichier = "essai.tsx"): string[] {
  const arbre = ts.createSourceFile(fichier, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const trouves: string[] = [];
  const attribut = (b: Balise, nom: string) => b.attributes.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText(arbre) === nom);
  const texte = (a?: ts.JsxAttribute) => (a?.initializer && ts.isStringLiteral(a.initializer) ? a.initializer.text : a ? "…" : "");
  // Un composant du même fichier qui pose ses enfants dans un `<label>` (« Champ ») vaut un `<label>`.
  const etiquettes = new Set(["label", ...arbre.statements.filter(ts.isFunctionDeclaration)
    .filter((d) => /<label[^>]*>[\s\S]*\{children\}[\s\S]*<\/label>/.test(d.getText(arbre))).map((d) => d.name?.text ?? "")]);
  const dansUnLabel = (n: ts.Node): boolean => {
    for (let p = n.parent; p; p = p.parent) if (ts.isJsxElement(p) && etiquettes.has(p.openingElement.tagName.getText(arbre))) return true;
    return false;
  };
  const visiter = (n: ts.Node) => {
    if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
      const nom = n.tagName.getText(arbre);
      const role = texte(attribut(n, "role"));
      const nomme = ["aria-label", "aria-labelledby", "id"].some((a) => attribut(n, a));
      const dire = (quoi: string) => trouves.push(`${fichier.split("/").slice(-2).join("/")}:${arbre.getLineAndCharacterOfPosition(n.getStart()).line + 1} ${quoi}`);
      if (["input", "select", "textarea"].includes(nom) && texte(attribut(n, "type")) !== "hidden" && !nomme && !dansUnLabel(n)) dire(`<${nom}> sans nom`);
      if (["meter", "progressbar", "slider", "img", "table"].includes(role) && !nomme) dire(`role="${role}" sans nom`);
      if (["table", "row", "cell", "columnheader", "rowheader"].includes(role)) dire(`role="${role}" à la place d'un vrai tableau`);
      if (nom === "th" && !attribut(n, "scope")) dire("<th> sans scope");
      if (nom === "table" && !nomme) dire("<table> sans nom");
    }
    ts.forEachChild(n, visiter);
  };
  visiter(arbre);
  return trouves;
}

describe("Atelier et Arsenal : chaque champ, chaque jauge et chaque tableau porte un nom", () => {
  it("aucun écran ne laisse un champ sans nom ni un tableau sans en-têtes", () => {
    expect(ECRANS.length).toBeGreaterThan(30);
    expect(ECRANS.flatMap((f) => defauts(readFileSync(f, "utf8"), f))).toEqual([]);
  });

  it("le contrôle voit vraiment un défaut : sinon il resterait vert pour rien", () => {
    expect(defauts('const a = <div><input placeholder="Nom" /></div>;')).toHaveLength(1);
    expect(defauts("const a = <table aria-label='x'><thead><tr><th>Nom</th></tr></thead></table>;")).toHaveLength(1);
    expect(defauts('const a = <div role="table" aria-label="x" />;')).toHaveLength(1);
    expect(defauts('const a = <label>Nom<input /></label>;')).toEqual([]);

    document.body.innerHTML = '<input placeholder=""><button><svg></svg></button><label>Nom<input></label>';
    expect(sansNom(document.body)).toHaveLength(2);
    document.body.innerHTML = "";
  });
});
