// Transpile ce que Hermes Mobile partage avec le Cockpit (§9.3b) : la
// sphère de l'Assistant, ses allures, la palette du thème Omarchy.
//
// `mobile/` n'a pas d'étape de construction : il charge des modules ES tels
// quels. Ces modules, eux, sont écrits en TypeScript ici. On la transpile —
// types retirés, rien d'autre — plutôt que de la recopier : une copie
// divergerait au premier réglage. `src/mobile/mobile-partage.test.ts` refait
// cette transpilation et échoue si le fichier engagé n'est plus à jour.
//
//   npm run build:mobile-partage
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const ICI = dirname(fileURLToPath(import.meta.url));
export const SOURCES = {
  "orbe-allures.js": resolve(ICI, "../src/features/conversation/orbe-allures.ts"),
  "omarchy-palette.js": resolve(ICI, "../src/features/theme/omarchy-palette.ts"),
  "noms.js": resolve(ICI, "../src/lib/noms.ts"),
  "langue.js": resolve(ICI, "../src/lib/langue.ts"),
};
export const CIBLE = resolve(ICI, "../../mobile/js");

export function transpiler(source) {
  // Un JSON importé s'écrit sur place : sans construction, le navigateur du téléphone ne sait pas l'importer.
  const lu = readFileSync(source, "utf8").replace(/^import (\w+) from "([^"]+\.json)";$/gm,
    (_, nom, chemin) => `const ${nom} = ${JSON.stringify(JSON.parse(readFileSync(resolve(dirname(source), chemin), "utf8")))};`);
  const sortie = ts.transpileModule(lu, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022,
      verbatimModuleSyntax: false, removeComments: false },
  }).outputText;
  const relatif = source.slice(source.indexOf("/frontend/") + 1);
  return `// @ts-nocheck\n// GÉNÉRÉ depuis ${relatif} par \`npm run build:mobile-partage\`.\n`
    + `// Ne pas éditer ici : modifier la source, puis régénérer.\n${sortie}`;
}

/** L'anglais du téléphone : les phrases du dictionnaire du Cockpit que `mobile/js` affiche, pas ses 500 Ko. */
export function anglais() {
  const { extraireMobile } = createRequire(import.meta.url)("./extraire-textes.cjs");
  const en = JSON.parse(readFileSync(resolve(ICI, "../src/langues/en.json"), "utf8"));
  // L'activité s'affiche avec son sujet (« Hermes » + « lit… »), puis sa durée (« 12 s » + « sur 40 environ ») : la phrase entière a sa propre
  // traduction. Et deux phrases à la suite se traduisent l'une après l'autre.
  const cles = extraireMobile().flatMap((t) => [t, `Hermes ${t}`, `{} s ${t}`, ...t.replace(/\{\}$/, "").split(/(?<=[.!?…]) /)]).filter((t) => t in en);
  return "// @ts-nocheck\n// GÉNÉRÉ depuis frontend/src/langues/en.json par `npm run build:mobile-partage`.\n"
    + `export default ${JSON.stringify(Object.fromEntries(cles.map((t) => [t, en[t]])), null, 0).replaceAll('","', '",\n"')};\n`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  for (const [nom, source] of Object.entries(SOURCES)) {
    writeFileSync(resolve(CIBLE, nom), transpiler(source));
    console.log(`mobile/js/${nom} ← ${source}`);
  }
  writeFileSync(resolve(CIBLE, "anglais.js"), anglais());
}
