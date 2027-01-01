// Socle posé par Hermes OS : `node --test` trouve ce fichier. Remplace-le par les tests de la demande.
import { test } from "node:test";
import assert from "node:assert/strict";
import { version } from "../src/index.js";

test("le module se charge en ESM", () => {
  assert.equal(version(), "0.1.0");
});
