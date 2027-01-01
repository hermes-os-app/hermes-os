/** Un refus du serveur, lisible tel quel.
 *
 *  Chaque client écrivait `400 Bad Request: {"detail":"…"}` dans le message, et chaque écran devait le nettoyer.
 *  L'Atelier ne le faisait pas : sur un PC neuf sans modèle principal, le refus s'affichait en brut (2027-01-01).
 *  Le message porte donc la phrase seule ; le code HTTP se lit dans `statut`, plus jamais dans le texte. */
export class ErreurApi extends Error {
  constructor(readonly statut: number, message: string) {
    super(message);
  }
}

/** Sans phrase du serveur (page d'un proxy, corps composé, « Not Found » de série), le code reste : il dit ce qu'on sait. */
export function erreurApi(statut: number, statusText: string, corps: string): ErreurApi {
  try {
    const d = JSON.parse(corps) as { detail?: unknown; raison?: unknown } | null;
    for (const phrase of [d?.detail, d?.raison]) if (typeof phrase === "string" && phrase.trim()) return new ErreurApi(statut, phrase === statusText ? `${statut} ${statusText}` : phrase);
  } catch { /* pas du JSON */ }
  return new ErreurApi(statut, `${statut} ${statusText}${corps ? `: ${corps}` : ""}`);
}

/** Lève le refus d'une réponse en échec. */
export async function refusDe(res: Response): Promise<ErreurApi> {
  return erreurApi(res.status, res.statusText, await res.text().catch(() => ""));
}

/** Le code HTTP d'une erreur, `null` quand elle ne vient pas d'une réponse (réseau coupé). */
export function statutDe(e: unknown): number | null {
  if (e instanceof ErreurApi) return e.statut;
  const m = /^(?:Error: )?([45]\d\d)\b/.exec(e instanceof Error ? e.message : String(e ?? ""));
  return m ? Number(m[1]) : null;
}
