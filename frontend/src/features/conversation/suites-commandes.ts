import type { NouveauTravail } from "@/services/api/assistant";

/** Ce qu'une commande tapée ouvre à côté du fil ; `null` : ce n'en est pas une, elle part à l'agent. */
export type Suite =
  | { genre: "travail"; travail: Omit<NouveauTravail, "session_id"> }
  | { genre: "aparte"; question: string }
  | { genre: "document" }
  | { genre: "encours" }
  | { genre: "pages" }
  | { genre: "securite" }
  | { genre: "corrige"; texte: string }
  | { genre: "aide"; phrase: string };

const aide = (phrase: string): Suite => ({ genre: "aide", phrase });

export function lireSuite(message: string): Suite | null {
  const m = /^\/(fond|aparte|btw|objectif|relire|repete|surveille|document|encours|pages|securite|corrige)(?:\s+([\s\S]*))?$/i.exec(message.trim());
  if (!m) return null;
  const nom = m[1].toLowerCase();
  const reste = (m[2] ?? "").trim();
  if (nom === "document" || nom === "encours" || nom === "pages" || nom === "securite") return { genre: nom };
  if (nom === "relire") return { genre: "travail", travail: { genre: "relecture" } };
  if (nom === "corrige") return { genre: "corrige", texte: reste };
  if (nom === "surveille") return surveillance(reste);
  if (nom === "repete") return repetition(reste);
  if (nom === "btw" || nom === "aparte") return { genre: "aparte", question: reste }; // sans question, le volet s'ouvre et attend
  if (!reste) return aide({ fond: "Écris la demande : /fond résume les notes de la semaine",
    objectif: "Écris l'objectif : /objectif tous les tests passent" }[nom] ?? "");
  return { genre: "travail", travail: { genre: nom === "fond" ? "fond" : "objectif", texte: reste } };
}

function repetition(reste: string): Suite {
  const chaque = /^(\d+)\s*(min|minutes?|h|heures?)?\s+([\s\S]+)$/i.exec(reste);
  const heure = /^(\d{1,2}[:h]\d{2})\s+([\s\S]+)$/i.exec(reste);
  if (heure) return { genre: "travail", travail: { genre: "repete", heure: heure[1].replace(/h/i, ":"), texte: heure[2] } };
  if (chaque) {
    const n = Number(chaque[1]) * (/^h/i.test(chaque[2] ?? "") ? 60 : 1);
    return { genre: "travail", travail: { genre: "repete", minutes: n, texte: chaque[3] } };
  }
  return aide("Dis quand, puis quoi : /repete 30 min vérifie les messages, ou /repete 08:00 prépare ma journée");
}

function surveillance(reste: string): Suite {
  const [premier = "", ...suite] = reste.split(/\s+/);
  const contient = suite.join(" ").replace(/^["«]\s*|\s*["»]$/g, "");
  const s = (quoi: string, cible = ""): Suite => ({ genre: "travail", travail: { genre: "surveille", quoi, cible, ...(contient && quoi === "page" ? { contient } : {}) } });
  if (/^(la\s+)?carte$/i.test(reste)) return s("carte");
  if (/^https?:\/\//i.test(premier)) return s("page", premier);
  if (/^fact_/.test(premier)) return s("travail", premier);
  const chemin = reste.replace(/^["«]\s*|\s*["»]$/g, ""); // « Copier en tant que chemin d'accès » met des guillemets
  if (/^(?:[~/]|[A-Za-z]:[\\/])/.test(chemin)) return s("fichier", chemin);
  return aide("Dis quoi : /surveille carte, /surveille le chemin complet d'un fichier, /surveille https://… « texte attendu », ou /surveille fact_…");
}
