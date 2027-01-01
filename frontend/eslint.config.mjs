import { defineConfig, globalIgnores } from "eslint/config";
import { FlatCompat } from "@eslint/eslintrc";

// eslint-config-next@15.5.24 still ships ESLintRC-shaped configs (`{
// extends: [...], rules: {...} }`, see node_modules/eslint-config-next/
// core-web-vitals.js), not flat-config arrays — importing them directly
// and spreading them into `defineConfig` silently broke `next build`'s
// lint step ("nextVitals is not iterable"/"Cannot find module"). FlatCompat
// is the documented bridge for exactly this shape mismatch.
const compat = new FlatCompat({ baseDirectory: import.meta.dirname });

const eslintConfig = defineConfig([
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  {
    rules: {
      // `next/typescript` leaves this at "error". src/services/client.ts
      // uses `Record<string, any>` deliberately in its raw-payload
      // normalizers (toMission/toAgent/statistics) — the backend payload
      // shape varies and giving it a real type is a design task of its
      // own, not something to rush through while fixing the unrelated
      // "Cannot find module" bug that had silently disabled lint checking
      // during `next build` (see the FlatCompat comment above). Warned
      // rather than silenced, so `npx eslint .` still surfaces it.
      "@typescript-eslint/no-explicit-any": "warn",
      // Un nom précédé de « _ » est écarté exprès (un champ retiré d'un objet avant l'envoi).
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
    },
  },
  {
    // Les scènes 3D sont du JavaScript vérifié à l'œil et par leurs mesures : leur typage est une autre passe.
    files: ["src/components/aegis3d/**/*.js", "src/components/galaxie3d/**/*.js", "src/components/matiere3d/**/*.js", "src/components/nuee3d/**/*.js", "src/components/forge3d/**/*.js"],
    rules: { "@typescript-eslint/ban-ts-comment": "off", "@typescript-eslint/no-unused-vars": "off", "@typescript-eslint/no-unused-expressions": "off" },
  },
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
  ]),
]);

export default eslintConfig;
