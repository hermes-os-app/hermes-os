import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

/** Audit du 2026-12-23 : des champs de la Garde n'avaient que leur texte d'exemple. Il disparaît à la première lettre
 *  tapée, et un lecteur d'écran n'annonçait que « zone de texte ». La source est lue plutôt que l'écran rendu : un champ
 *  dans un pli fermé ou derrière une panne échapperait à un test de rendu. `title` et `placeholder` ne nomment rien. */
const DOSSIERS = ["src/features/garde", "src/features/system"];
const CHAMPS = new Set(["input", "select", "textarea"]);

type Element = ts.JsxOpeningElement | ts.JsxSelfClosingElement;
const nomDe = (e: Element) => e.tagName.getText();
const attribut = (e: Element, nom: string) =>
  e.attributes.properties.find((a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && a.name.getText() === nom);
const texteDe = (a?: ts.JsxAttribute) => a?.initializer?.getText().replace(/^["'{]+|["'}]+$/g, "").trim() ?? "";

/** Une étiquette dit quelque chose si elle porte du texte ou une expression, hors le champ lui-même. */
function ditQuelqueChose(etiquette: ts.JsxElement, champ: ts.Node): boolean {
  let trouve = false;
  const voir = (n: ts.Node) => {
    if (trouve || n === champ) return;
    if (ts.isJsxText(n) && n.text.trim()) trouve = true;
    else if (ts.isJsxExpression(n) && n.expression && !contient(n, champ)) trouve = true;
    else if (ts.isJsxElement(n)) n.children.forEach(voir);
    else if (ts.isJsxExpression(n) || ts.isJsxFragment(n)) n.forEachChild(voir);
  };
  etiquette.children.forEach(voir);
  return trouve;
}
const contient = (n: ts.Node, cible: ts.Node): boolean => n === cible || !!n.forEachChild((e) => contient(e, cible) || undefined);

function champsSansNom(source: string, fichier = "essai.tsx"): string[] {
  const f = ts.createSourceFile(fichier, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const cibles = new Set<string>();
  const champs: Element[] = [];
  const voir = (n: ts.Node) => {
    if (ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) {
      if (nomDe(n) === "label") cibles.add(texteDe(attribut(n, "htmlFor")));
      if (CHAMPS.has(nomDe(n)) && texteDe(attribut(n, "type")) !== "hidden") champs.push(n);
    }
    n.forEachChild(voir);
  };
  voir(f);
  cibles.delete("");
  const nomme = (c: Element) => {
    if (texteDe(attribut(c, "aria-label")) || texteDe(attribut(c, "aria-labelledby"))) return true;
    if (cibles.has(texteDe(attribut(c, "id")))) return true;
    const noeud = ts.isJsxOpeningElement(c) ? c.parent : c;
    for (let p: ts.Node | undefined = noeud.parent; p; p = p.parent) {
      if (!ts.isJsxElement(p)) continue;
      const balise = nomDe(p.openingElement);
      // `<Champ nom="…">` : l'étiquette commune aux formulaires de la Garde, vérifiée au rendu plus bas.
      if (balise === "Champ" && texteDe(attribut(p.openingElement, "nom"))) return true;
      if (balise === "label" && ditQuelqueChose(p, noeud)) return true;
    }
    return false;
  };
  return champs.filter((c) => !nomme(c)).map((c) => `${fichier}:${f.getLineAndCharacterOfPosition(c.getStart()).line + 1} <${nomDe(c)}>`);
}

describe("Champs nommés", () => {
  it("aucun champ de la Garde ne compte sur son seul texte d'exemple", () => {
    const fichiers = DOSSIERS.flatMap((d) => readdirSync(d).filter((f) => f.endsWith(".tsx") && !f.includes(".test.")).map((f) => join(d, f)));
    const lus = fichiers.map((f) => readFileSync(f, "utf8"));
    // Un dossier déplacé rendrait la liste vide, et le test vert sans rien avoir lu.
    expect(lus.filter((s) => /<(input|select|textarea)\b/.test(s)).length).toBeGreaterThan(5);
    expect(fichiers.flatMap((f, i) => champsSansNom(lus[i], f))).toEqual([]);
  });

  it("le contrôle voit bien un champ anonyme, et accepte les quatre façons de nommer", () => {
    expect(champsSansNom(`const a = <input placeholder="Chercher" title="Chercher" />;`)).toHaveLength(1);
    expect(champsSansNom(`const a = <label><input type="checkbox" /></label>;`)).toHaveLength(1);
    expect(champsSansNom(`const a = <Champ><select /></Champ>;`)).toHaveLength(1);
    expect(champsSansNom(`const a = <input aria-label="" />;`)).toHaveLength(1);
    expect(champsSansNom(`const a = <input aria-label="Chercher" />;`)).toEqual([]);
    expect(champsSansNom(`const a = <label><input type="checkbox" /> Tout</label>;`)).toEqual([]);
    expect(champsSansNom(`const a = <><label htmlFor="x">Fichier</label><textarea id="x" /></>;`)).toEqual([]);
    expect(champsSansNom(`const a = <Champ nom="Heure"><input type="time" /></Champ>;`)).toEqual([]);
  });
});
