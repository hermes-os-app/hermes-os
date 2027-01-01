// @ts-check
/**
 * Le noyau de Hermes Mobile : identifiants, appels, flux. Aucune vue ici —
 * ce qui se teste sans navigateur (`frontend/src/mobile/noyau.test.ts`).
 *
 * Hermes OS reste la source de vérité : ce module ne garde que les
 * identifiants de l'appareil et la dernière session de conversation.
 * Tout le reste se relit au serveur, à chaque reconnexion.
 */

/** @typedef {{ device_id: string, access_token: string, refresh_token: string,
 *              scopes: string[], access_expires_at: number }} Identifiants */

/** La base de l'API, comme `API_BASE` du Cockpit. */
export const V1 = "/api/v1";
/** La base des sockets : la même, sauf derrière le proxy du Cockpit (`next.config.mjs`). */
export const V1_WS = new URLSearchParams(globalThis.location?.search ?? "").has("pc") ? "/jarvis-ws" : V1;

const CLE_IDENTIFIANTS = "hermes.mobile.identifiants";
const CLE_SESSION = "hermes.mobile.session";

/** Rafraîchir un peu avant l'échéance : une horloge de téléphone dérive. */
const MARGE_RAFRAICHISSEMENT_S = 120;

export class ErreurHermes extends Error {
  /** @param {number} statut @param {string} message */
  constructor(statut, message) {
    super(message);
    this.statut = statut;
  }
}

/**
 * @param {{ getItem(k: string): string | null, setItem(k: string, v: string): void,
 *           removeItem(k: string): void }} stockage
 */
export function magasin(stockage) {
  return {
    /** @returns {Identifiants | null} */
    identifiants() {
      try {
        const brut = stockage.getItem(CLE_IDENTIFIANTS);
        return brut ? JSON.parse(brut) : null;
      } catch {
        return null;
      }
    },
    /** @param {Identifiants | null} ident */
    poser(ident) {
      if (ident) stockage.setItem(CLE_IDENTIFIANTS, JSON.stringify(ident));
      else stockage.removeItem(CLE_IDENTIFIANTS);
    },
    session() { return stockage.getItem(CLE_SESSION) || ""; },
    /** @param {string} id */
    poserSession(id) {
      if (id) stockage.setItem(CLE_SESSION, id);
      else stockage.removeItem(CLE_SESSION);
    },
  };
}

/**
 * Le client HTTP. Un seul rafraîchissement à la fois : deux requêtes qui
 * expirent ensemble présenteraient deux fois le même jeton de
 * rafraîchissement — et le serveur, qui y voit une copie, révoquerait
 * l'appareil (`backend/mobile/appareils.py`).
 *
 * @param {{ base?: string, fetch?: typeof fetch, magasin: ReturnType<typeof magasin>,
 *           maintenant?: () => number, surRevocation?: () => void }} options
 */
export function client(options) {
  const base = options.base ?? "";
  const f = options.fetch ?? globalThis.fetch.bind(globalThis);
  const m = options.magasin;
  const maintenant = options.maintenant ?? (() => Date.now() / 1000);
  /** @type {Promise<Identifiants> | null} */
  let enCours = null;

  async function rafraichir() {
    if (enCours) return enCours;
    enCours = (async () => {
      const ident = m.identifiants();
      if (!ident) throw new ErreurHermes(401, "appareil non apparié");
      const r = await f(`${base}${V1}/mobile/auth`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: ident.refresh_token }),
      });
      if (r.status === 401) {
        // Révoqué, expiré ou rejoué : seul un nouvel appariement répare.
        m.poser(null);
        options.surRevocation?.();
        throw new ErreurHermes(401, await detail(r));
      }
      if (!r.ok) throw new ErreurHermes(r.status, await detail(r));
      const neuf = await r.json();
      m.poser(neuf);
      return neuf;
    })();
    try {
      return await enCours;
    } finally {
      enCours = null;
    }
  }

  async function jeton() {
    const ident = m.identifiants();
    if (!ident) throw new ErreurHermes(401, "appareil non apparié");
    if (ident.access_expires_at - MARGE_RAFRAICHISSEMENT_S <= maintenant()) {
      return (await rafraichir()).access_token;
    }
    return ident.access_token;
  }

  /**
   * @param {string} chemin
   * @param {RequestInit & { json?: unknown }} [init]
   * @returns {Promise<Response>}
   */
  async function brut(chemin, init = {}) {
    const { json, ...reste } = init;
    const envoyer = async (/** @type {string} */ j) => {
      const entetes = new Headers(reste.headers);
      entetes.set("Authorization", `Bearer ${j}`);
      if (json !== undefined) entetes.set("Content-Type", "application/json");
      return f(`${base}${chemin}`, {
        ...reste, headers: entetes,
        body: json !== undefined ? JSON.stringify(json) : reste.body,
      });
    };
    let r = await envoyer(await jeton());
    if (r.status === 401) {
      // Le jeton a pu expirer en vol, ou le serveur a redémarré l'horloge :
      // un rafraîchissement, une seule nouvelle tentative.
      r = await envoyer((await rafraichir()).access_token);
    }
    return r;
  }

  /**
   * @param {string} chemin
   * @param {RequestInit & { json?: unknown }} [init]
   */
  async function json(chemin, init) {
    const r = await brut(chemin, init);
    if (!r.ok) throw new ErreurHermes(r.status, await detail(r));
    return r.json();
  }

  /** @param {string} code @param {string} nom */
  async function apparier(code, nom) {
    // Relié sans compte, le PC n'écoutera plus que la clé de ce téléphone (`backend/mobile/liaison.py`).
    const liaison = /** @type {any} */ (globalThis).HermesAndroid?.identiteLiaison?.() || undefined;
    const r = await f(`${base}${V1}/mobile/pair`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, name: nom, liaison }),
    });
    if (!r.ok) throw new ErreurHermes(r.status, await detail(r));
    const ident = await r.json();
    m.poser(ident);
    return ident;
  }

  return { brut, json, jeton, rafraichir, apparier };
}

/** @param {Response} r */
async function detail(r) {
  try {
    const corps = await r.json();
    return typeof corps.detail === "string" ? corps.detail : JSON.stringify(corps);
  } catch {
    return r.statusText || `HTTP ${r.status}`;
  }
}

/**
 * Découpe un flux NDJSON en objets, ligne à ligne, même quand un morceau
 * réseau coupe une ligne en deux — le cas normal sur 4G.
 */
export function lecteurNdjson() {
  let reste = "";
  return {
    /** @param {string} morceau @returns {any[]} */
    pousser(morceau) {
      reste += morceau;
      const lignes = reste.split("\n");
      reste = lignes.pop() ?? "";
      return lignes.flatMap((l) => {
        if (!l.trim()) return [];
        try { return [JSON.parse(l)]; } catch { return []; }
      });
    },
    /** @returns {any[]} */
    finir() {
      const l = reste.trim();
      reste = "";
      if (!l) return [];
      try { return [JSON.parse(l)]; } catch { return []; }
    },
  };
}

/**
 * Délai avant la n-ième reconnexion : exponentiel, plafonné, avec un peu
 * de hasard pour que deux onglets ne frappent pas ensemble.
 * @param {number} essai @param {() => number} [hasard]
 */
export function delaiReconnexion(essai, hasard = Math.random) {
  const base = Math.min(30_000, 500 * 2 ** Math.min(essai, 6));
  return Math.round(base * (0.75 + 0.5 * hasard()));
}

/**
 * Le flux d'événements de Hermes OS, qui se reconnecte seul. À chaque
 * (re)connexion, `surConnexion` est appelé : c'est là que les vues relisent
 * l'état réel au serveur. Le hub ne rejoue rien — et c'est voulu : relire
 * l'état plutôt que rejouer des événements ne peut pas les dupliquer.
 *
 * @param {{ url: string, jeton: () => Promise<string>,
 *           surEvenement: (e: any) => void, surConnexion?: () => void,
 *           surEtat?: (etat: "connecte" | "reconnexion" | "hors-ligne") => void,
 *           WebSocket?: typeof WebSocket, minuteur?: typeof setTimeout }} o
 */
export function fluxEvenements(o) {
  const WS = o.WebSocket ?? globalThis.WebSocket;
  const minuteur = o.minuteur ?? setTimeout;
  /** @type {WebSocket | null} */
  let ws = null;
  let essai = 0;
  let ferme = false;
  /** @type {ReturnType<typeof setTimeout> | null} */
  let attente = null;

  async function ouvrir() {
    if (ferme) return;
    let j;
    try {
      j = await o.jeton();
    } catch {
      o.surEtat?.("hors-ligne");
      return planifier();
    }
    // Le jeton voyage en sous-protocole, pas dans l'URL : une URL finit
    // dans les journaux (backend/mobile/garde.py).
    const s = new WS(o.url, ["hermes", `bearer.${j}`]);
    ws = s;
    s.onopen = () => {
      essai = 0;
      o.surEtat?.("connecte");
      o.surConnexion?.();
    };
    s.onmessage = (m) => {
      try { o.surEvenement(JSON.parse(String(m.data))); } catch { /* trame illisible */ }
    };
    s.onclose = () => {
      if (ws === s) ws = null;
      if (!ferme) {
        o.surEtat?.("reconnexion");
        planifier();
      }
    };
  }

  function planifier() {
    if (ferme || attente) return;
    attente = minuteur(() => { attente = null; void ouvrir(); }, delaiReconnexion(essai++));
  }

  void ouvrir();
  return {
    /** Le réseau est revenu (événement `online`, retour au premier plan) :
     *  inutile d'attendre la fin du délai. */
    relancer() {
      if (ws && ws.readyState <= 1) return;
      if (attente) { clearTimeout(attente); attente = null; }
      essai = 0;
      void ouvrir();
    },
    fermer() {
      ferme = true;
      if (attente) clearTimeout(attente);
      ws?.close();
    },
  };
}

/** Le code d'appariement porté par le lien du QR (`#pair=XXXX`). */
export function codeDuFragment(/** @type {string} */ hash) {
  const m = /(?:^#|&)pair=([A-Za-z0-9-]{4,16})/.exec(hash || "");
  return m ? m[1].toUpperCase() : "";
}

/** L'écran qu'annonçait la notification touchée : `sw.js` ouvre l'application fermée sur `#vue=…`, et personne ne le lisait. */
export function vueDuFragment(/** @type {string} */ hash) {
  return new URLSearchParams(hash.replace(/^#/, "")).get("vue") ?? "";
}
