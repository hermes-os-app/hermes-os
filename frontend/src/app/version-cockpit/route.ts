import { readFileSync } from "node:fs";
import { join } from "node:path";

export const dynamic = "force-dynamic";

/** Lu une fois, au démarrage du serveur : après un build, le fichier change avant que le serveur ne redémarre, et une page
 *  rechargée à ce moment-là demanderait des morceaux que l'ancien serveur n'a plus. */
let version = "";
try {
  version = readFileSync(join(process.cwd(), ".next", "BUILD_ID"), "utf-8").trim();
} catch {
  version = ""; // `next dev` n'écrit pas toujours ce fichier : sans version, la page ne se recharge jamais seule.
}

export function GET() {
  return Response.json({ version }, { headers: { "Cache-Control": "no-store" } });
}
