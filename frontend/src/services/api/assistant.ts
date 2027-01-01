import { API_BASE, fetchJSON } from "./base";

/** Ce que le chat fait à côté du fil (`backend/conversation/routes_travaux.py`). */
export type GenreSuite = "fond" | "objectif" | "repete" | "surveille" | "relecture";
export type StatutSuite = "en_attente" | "en_cours" | "planifie" | "fini" | "echec" | "arrete";

export interface TravailDuChat {
  id: string;
  genre: GenreSuite;
  session_id: string;
  fille?: string;
  texte: string;
  statut: StatutSuite;
  raison?: string;
  resultat?: string;
  essais?: number;
  essais_max?: number;
  minutes?: number;
  heure?: string;
  quoi?: string;
  cible?: string;
  puis?: string;
  prochain?: number;
  cree: number;
  modifie: number;
}

export interface NouveauTravail {
  genre: GenreSuite;
  session_id: string;
  texte?: string;
  minutes?: number;
  heure?: string;
  quoi?: string;
  cible?: string;
  contient?: string;
  puis?: string;
}

export interface LigneAbsence {
  genre: GenreSuite | "reponse" | "atelier";
  titre: string;
  statut: "fini" | "echec" | "attend";
  detail?: string;
  session_id?: string;
  travail_id?: string;
  a: number;
}

export interface EchangeAparte { role: "user" | "assistant"; content: string }
export interface Correction { id: string; texte: string; projet_id: string; cree: number }
export interface PropositionCorrection { id: string; texte: string; citation: string; session_id: string; titre: string; cree: number }
export interface DocumentVivantDTO { session_id: string; contenu: string; version: string }
export interface CapturePreuve { nom: string; vue: string; page: string; a: number }

export interface TourEnCours {
  tour_id: string; session_id: string; titre: string; debut: string; modele: string;
  question?: { id: string; question: string; choix: string[]; recommande?: string; multiple?: boolean };
  accord?: { approval_id: string; action: string; raison?: string };
}

const enc = encodeURIComponent;
const poster = (corps: unknown, methode = "POST"): RequestInit => ({
  method: methode, headers: { "Content-Type": "application/json" }, body: JSON.stringify(corps),
});

export const assistantClient = {
  travaux: (sessionId = "") =>
    fetchJSON<{ travaux: TravailDuChat[]; attend_la_carte: boolean }>(`/assistant/travaux?session_id=${enc(sessionId)}`),
  ouvrir: (t: NouveauTravail) => fetchJSON<TravailDuChat>("/assistant/travaux", poster(t)),
  arreter: (id: string) => fetchJSON<TravailDuChat>(`/assistant/travaux/${enc(id)}/arreter`, poster({})),
  absence: (depuis: number) => fetchJSON<{ lignes: LigneAbsence[]; total: number }>(`/assistant/absence?depuis=${depuis}`),
  /** La réponse arrive par morceaux ; l'écran remet les échanges, le serveur n'en garde aucun. */
  aparte: async (sessionId: string, question: string, echanges: EchangeAparte[], onTexte: (t: string) => void, signal?: AbortSignal) => {
    const r = await fetch(`${API_BASE}/assistant/aparte`, { method: "POST", ...poster({ session_id: sessionId, question, echanges }), signal });
    if (!r.ok || !r.body) throw new Error(await r.text());
    const lecteur = r.body.getReader(), decodeur = new TextDecoder();
    let reste = "", fini = false;
    const lire = (ligne: string) => {
      if (!ligne.trim()) return;
      const e = JSON.parse(ligne) as { texte?: string; fini?: boolean; erreur?: string };
      if (e.erreur) throw new Error(e.erreur);
      if (e.texte) onTexte(e.texte);
      fini ||= !!e.fini;
    };
    for (;;) {
      const { done, value } = await lecteur.read();
      if (done) break;
      reste += decodeur.decode(value, { stream: true });
      const lignes = reste.split("\n");
      reste = lignes.pop() ?? "";
      lignes.forEach(lire);
    }
    lire(reste);
    if (!fini) throw new Error("la réponse s'est coupée avant la fin");
  },
  detacher: (sessionId: string, jusqua: number) =>
    fetchJSON<{ session_id: string }>("/assistant/detacher", poster({ session_id: sessionId, jusqua })),
  corrections: (sessionId: string) => fetchJSON<{ corrections: Correction[]; propositions?: PropositionCorrection[] }>(`/assistant/corrections?session_id=${enc(sessionId)}`),
  repondreProposition: (id: string, accepter: boolean) =>
    fetchJSON<{ ok: boolean }>(`/assistant/corrections/propositions/${enc(id)}`, { method: "POST", body: JSON.stringify({ accepter }) }),
  retenir: (texte: string, portee: "partout" | "projet", sessionId: string) =>
    fetchJSON<Correction>("/assistant/corrections", poster({ texte, portee, session_id: sessionId })),
  enCours: () => fetchJSON<{ tours: TourEnCours[]; travaux: TravailDuChat[] }>("/assistant/en-cours"),
  ouJenEtais: (sessionId: string) => fetchJSON<{ phrase: string; reste: string[] }>(`/assistant/reprise?session_id=${enc(sessionId)}`),
  resumer: (sessionId: string, garder: number, sens: "avant" | "apres") =>
    fetchJSON<{ session_id: string }>("/assistant/resumer", poster({ session_id: sessionId, garder, sens })),
  oublier: (id: string) => fetchJSON<{ ok: boolean }>(`/assistant/corrections/${enc(id)}`, { method: "DELETE" }),
  document: (sessionId: string) => fetchJSON<DocumentVivantDTO>(`/assistant/document/${enc(sessionId)}`),
  ecrireDocument: (sessionId: string, contenu: string, version: string) =>
    fetchJSON<DocumentVivantDTO>(`/assistant/document/${enc(sessionId)}`, poster({ contenu, version }, "PUT")),
  photographier: (sessionId: string) => fetchJSON<{ captures: CapturePreuve[] }>(`/assistant/preuve/${enc(sessionId)}`, poster({})),
  urlPreuve: (sessionId: string, c: CapturePreuve) => `${API_BASE}/assistant/preuve/${enc(sessionId)}/${enc(c.nom)}?a=${c.a}`,
};

/** « 422 Unprocessable Entity: {"detail":"…"} » : seule la phrase du serveur intéresse l'opérateur. */
export function raisonDuRefus(e: unknown): string {
  const brut = e instanceof Error ? e.message : String(e);
  const m = /"detail"\s*:\s*"((?:[^"\\]|\\.)*)"/.exec(brut);
  return m ? (JSON.parse(`"${m[1]}"`) as string) : brut;
}
