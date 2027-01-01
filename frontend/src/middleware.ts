import { NextResponse, type NextRequest } from "next/server";

/**
 * Deux rôles, sur deux chemins proxifiés par `next.config.mjs`.
 *
 * # `/api/v1/*` — le jeton d'API (§9.3 Lot C, item 11)
 *
 * Le backend exige un jeton (`backend/security/jeton_api.py`). Le
 * navigateur ne le détient jamais : c'est ici, côté serveur, qu'il est
 * ajouté — lu dans l'environnement que pose `packaging/omarchy/
 * hermes-os-frontend`.
 *
 * Ajouter un jeton à tout ce qui passe ferait de ce proxy la porte que le
 * jeton devait fermer : une page tierce postant sur `localhost:3000/api/v1`
 * serait authentifiée à sa place. On refuse donc d'abord ce que le
 * navigateur désigne comme venu d'ailleurs :
 *
 * - `Sec-Fetch-Site` `cross-site` ou `same-site` — posé par le navigateur,
 *   non falsifiable par une page ;
 * - un `Origin` dont l'hôte n'est pas celui de la requête ;
 * - un `Host` hors liste. Une page servie par `evil.example` qui fait
 *   pointer son nom sur 127.0.0.1 (rebinding DNS) est « même origine » aux
 *   yeux du navigateur ; seul le `Host` la trahit. `HERMES_ALLOWED_HOSTS`
 *   (virgules) ajoute un nom — celui d'un tunnel partagé, par exemple.
 *
 * Une requête sans aucun de ces en-têtes (un `curl` local) passe : elle ne
 * vient pas d'un navigateur, donc d'aucune page.
 *
 * Les WebSocket (`/ws`) ne traversent pas ce middleware : le backend les
 * juge sur leur `Origin`, que le navigateur envoie toujours.
 *
 * # `/comfy/*` — retirer l'`Origin` (HOS-194)
 *
 * ComfyUI installe `origin_only_middleware` (`server.py:159`) qui compare
 * `Host` et `Origin` et renvoie **403** quand ils diffèrent. La réécriture
 * envoie `Host: 127.0.0.1:8188` mais retransmet l'`Origin` du navigateur :
 * 403 sélectif — les feuilles de style passaient (pas d'`Origin`), les
 * scripts `type="module"` non ; la page restait sur son écran de démarrage.
 * On retire l'`Origin` plutôt que `--enable-cors-header`, qui **remplace**
 * le garde au lieu de le restreindre (vérifié : toute origine obtenait 200).
 * `Sec-Fetch-Site` part aussi : le même garde renvoie 403 sur `cross-site`.
 */

const HOTES_LOCAUX = ["localhost", "127.0.0.1", "[::1]"];

function hotesAutorises(): Set<string> {
  const extra = (process.env.HERMES_ALLOWED_HOSTS ?? "")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
  return new Set([...HOTES_LOCAUX, ...extra]);
}

function nomHote(hote: string): string {
  // `[::1]:3000` → `[::1]`, `localhost:3000` → `localhost`.
  const h = hote.toLowerCase();
  return h.startsWith("[") ? h.slice(0, h.indexOf("]") + 1) : h.split(":")[0];
}

/**
 * L'aperçu d'un travail est une page écrite par un modèle, servie sans origine propre (`backend/factory/apercu.py`,
 * `ISOLEMENT`). Ses fichiers et les appels à son app arrivent donc ici comme venus d'ailleurs, et ce chemin-là seul les
 * accepte : il ne mène qu'au dossier du travail et à son conteneur sans réseau.
 */
const APERCU_ISOLE = /^\/api\/v1\/factory\/travaux\/[\w-]+\/apercu\/(site|app)\/(?!.*(\.\.|%2f|%5c))/i;

export function raisonDeRefus(entetes: Headers, chemin = ""): string | null {
  const hote = entetes.get("host") ?? "";
  if (!hotesAutorises().has(nomHote(hote))) return `hôte non autorisé : ${hote}`;
  if (APERCU_ISOLE.test(chemin)) return null;
  const site = entetes.get("sec-fetch-site");
  if (site === "cross-site" || site === "same-site") return `requête ${site}`;
  const origine = entetes.get("origin");
  if (origine) {
    let hoteOrigine: string;
    try {
      hoteOrigine = new URL(origine).host.toLowerCase();
    } catch {
      return `origine illisible : ${origine}`;
    }
    if (hoteOrigine !== hote.toLowerCase()) return `origine étrangère : ${origine}`;
  }
  return null;
}

export function middleware(requete: NextRequest) {
  const entetes = new Headers(requete.headers);

  // Le refus passe *avant* le retrait des en-têtes de `/comfy` : retirer
  // l'`Origin` désarme le garde de ComfyUI, qui laisse passer une requête
  // sans rien à comparer. Jugé après, `/comfy` relayait une page tierce
  // (mesuré le 2026-09-30 : `Origin: http://evil.example` traversait le
  // proxy, là où `/api/v1` répondait 403).
  const refus = raisonDeRefus(entetes, requete.nextUrl.pathname);
  if (refus) {
    return NextResponse.json({ detail: `refusé par l'interface de Hermes OS : ${refus}` }, { status: 403 });
  }

  if (/^\/(comfy|vnccs)(\/|$)/.test(requete.nextUrl.pathname)) {
    entetes.delete("origin");
    entetes.delete("sec-fetch-site");
    return NextResponse.next({ request: { headers: entetes } });
  }
  // Le mode Jarvis du PC est l'application mobile : son jeton d'appareil vaut sa matrice, le
  // remplacer par le jeton d'API lui donnerait tout et ferait refuser ses commandes (403).
  if (entetes.get("authorization")?.startsWith("Bearer hmd_")) {
    return NextResponse.next({ request: { headers: entetes } });
  }
  const jeton = process.env.HERMES_API_TOKEN;
  if (!jeton) {
    // Sans jeton, le backend refuserait tout en 401 ; le dire ici nomme la
    // vraie cause (lanceur contourné) au lieu d'un refus opaque.
    return NextResponse.json(
      { detail: "HERMES_API_TOKEN absent de l'environnement du serveur Next (packaging/omarchy/hermes-os-frontend)" },
      { status: 503 },
    );
  }
  entetes.delete("authorization");
  entetes.set("x-hermes-token", jeton);
  return NextResponse.next({ request: { headers: entetes } });
}

export const config = {
  // Uniquement les chemins proxifiés : les pages du Cockpit lui-même n'ont
  // rien à recevoir.
  matcher: ["/comfy/:chemin*", "/vnccs/:chemin*", "/api/v1/:path*"],
};
