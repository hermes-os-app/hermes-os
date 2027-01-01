// Les textes français de l'interface, tirés du code par son arbre syntaxique : les clés de `src/langues/en.json`.
// `node scripts/extraire-textes.cjs` les écrit en JSON sur la sortie ; `--manquants` ne rend que ceux qui n'ont pas de traduction.
const ts = require("typescript"), fs = require("fs"), path = require("path");
const SRC = path.join(__dirname, "../src");
const JAMAIS = /^(className|data-.*|id|href|src|type|name|role|htmlFor|key|d|viewBox|style|xmlns)$/;
const plat = (s) => s.replace(/\s+/g, " ").trim();

const fichiers = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => e.isDirectory() ? fichiers(path.join(d, e.name))
  : /\.tsx?$/.test(e.name) && !/\.(test|testing|d)\.tsx?$/.test(e.name) ? [path.join(d, e.name)] : []);

function estTexte(t, jsx) {
  if (!/\p{L}{2}/u.test(t.replace(/\{\}/g, "")) || t.length > 600) return false;
  if (jsx) return true;
  if (/^(https?:|\/|\.{0,2}\/|@|#|--)/.test(t) || /[;{}]\s*$/.test(t.replace(/\{\}/g, ""))) return false;
  if (/^[\w\-.:/[\]%()#,=*]+$/.test(t) && !/^[A-Z][a-z]+$/.test(t)) return false; // identifiant, classe, chemin
  // Une liste de classes CSS n'a ni accent, ni ponctuation de phrase, et porte presque toujours un tiret ou un crochet.
  if (!/[À-ÿ’'«»?!…]/.test(t) && !/^[A-Z{]/.test(t) && t.split(" ").some((m) => /[-[\]:_]/.test(m))) return false;
  return /\s/.test(t) || /^[A-ZÀ-Ý]/.test(t) || /[à-ÿ]/.test(t);
}

function extraire() {
  const vus = new Set();
  const garder = (t, jsx) => { const p = plat(t); if (p && estTexte(p, jsx)) vus.add(p); };
  for (const f of fichiers(SRC)) {
    const s = ts.createSourceFile(f, fs.readFileSync(f, "utf8"), ts.ScriptTarget.Latest, true, f.endsWith("x") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
    const visiter = (n) => {
      if (ts.isImportDeclaration(n) || ts.isTypeNode(n) || ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n)) return;
      if (ts.isJsxAttribute(n) && JAMAIS.test(n.name.getText())) return;
      if (ts.isJsxText(n)) garder(n.text.replace(/&apos;/g, "'").replace(/&nbsp;/g, " ").replace(/&quot;/g, '"').replace(/&amp;/g, "&"), true);
      else if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) garder(n.text, false);
      else if (ts.isTemplateExpression(n)) garder(n.head.text + n.templateSpans.map((x) => "{}" + x.literal.text).join(""), false);
      ts.forEachChild(n, visiter);
    };
    visiter(s);
  }
  return [...vus].sort((a, b) => a.localeCompare(b, "fr"));
}

/** Les textes de l'application du téléphone (`mobile/js`, sans construction ni JSX). Ce qui n'est pas du texte se nomme ici : un oubli
 *  demande une traduction de trop, jamais l'inverse. */
const MOBILE = path.join(__dirname, "../../mobile/js");
const PAS_MOBILE = new RegExp(String.raw`^(M\d|[/?;.(&]|\{\}+/|\{\}//|\{\}\{\}/|\{\}px|j-|m (moi|hermes)$|HTTP|[Bb]earer|Authorization|var\(|rgb\(|color-mix|meta|audio/|dictee|aegis:`
  + String.raw`|flex|width|position|\{"|connexion |pastille|discret |doux |rang |noopener|microphone;|(Escape|Enter|Android)$)|hors-ligne$`);
function extraireMobile() {
  const vus = new Set();
  for (const f of fs.readdirSync(MOBILE).filter((f) => /\.js$/.test(f) && !["nuee.js", "langue.js", "anglais.js"].includes(f))) {
    const s = ts.createSourceFile(f, fs.readFileSync(path.join(MOBILE, f), "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.JS);
    const garder = (brut) => {
      const t = plat(brut);
      if (!/\p{L}{2}/u.test(t.replace(/\{\}/g, "")) || PAS_MOBILE.test(t)) return;
      if (!/^[\w\-.:/[\]%()#,=*]+$/.test(t) || /^[A-Z][a-z]+(-[a-z]+)*$/.test(t)) vus.add(t);
    };
    const visiter = (n) => {
      if (ts.isImportDeclaration(n)) return;
      // « a, » + « b » sur deux lignes : l'écran montre une seule phrase, c'est elle qu'il faut traduire.
      if (ts.isBinaryExpression(n) && n.operatorToken.kind === ts.SyntaxKind.PlusToken && ts.isStringLiteral(n.left) && ts.isStringLiteral(n.right)) { garder(n.left.text + n.right.text); return; }
      if (ts.isStringLiteral(n) || ts.isNoSubstitutionTemplateLiteral(n)) garder(n.text);
      else if (ts.isTemplateExpression(n)) garder(n.head.text + n.templateSpans.map((x) => "{}" + x.literal.text).join(""));
      ts.forEachChild(n, visiter);
    };
    visiter(s);
  }
  return [...vus].sort((a, b) => a.localeCompare(b, "fr"));
}

if (require.main === module) {
  const cles = [...new Set([...extraire(), ...extraireMobile()])];
  const en = JSON.parse(fs.readFileSync(path.join(SRC, "langues/en.json"), "utf8"));
  process.stdout.write(JSON.stringify(process.argv.includes("--manquants") ? cles.filter((c) => !(c in en)) : cles, null, 0) + "\n");
}
module.exports = { extraire, extraireMobile };
