import { nomModele, pluriel } from "@/lib/noms";
import type { BancFicheDTO, BancPasseDTO, BancProfilDTO } from "@/services/client";

/** La logique d'affichage du banc, sans React. */

export const nombre = (n: number, d = 1) => n.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d });

/** « il y a 3 jours », à partir de secondes Unix. */
export function depuis(le: number, maintenant = Date.now() / 1000): string {
  const j = Math.floor((maintenant - le) / 86400);
  return j < 1 ? "aujourd'hui" : j < 2 ? "hier" : `il y a ${j} jours`;
}

/** Trois états, jamais un zéro pour « pas mesuré ». */
export function etatDeFiche(f: BancFicheDTO): { texte: string; mesure: boolean } {
  if (f.note == null) {
    const n = Object.values(f.competences ?? {}).reduce((t, c) => t + c.essais, 0);
    return { texte: n ? `Mesure incomplète (${pluriel(n, "épreuve")})` : "Jamais mesuré", mesure: false };
  }
  return { texte: f.a_remesurer ? "À remesurer : son réglage a changé" : `Mesuré ${depuis(f.le ?? 0)}`, mesure: true };
}

/** « Bancs faits avec Strata 0.2.41 ; ce modèle tourne aujourd'hui avec Strata 0.2.44. » La note reste : seule la version a changé. */
export function avisVersion(f: Pick<BancFicheDTO, "versions" | "version_servie" | "autre_version">): string {
  return f.autre_version && f.versions?.length ? `Bancs faits avec ${f.versions.join(" et ")} ; ce modèle tourne aujourd'hui avec ${f.version_servie}.` : "";
}

export function details(f: BancFicheDTO): string {
  return [f.vitesse ? `${nombre(f.vitesse, 0)} jetons/s` : "", f.fenetre ? `${f.fenetre >= 1e6 ? `${nombre(f.fenetre / 1048576, 0)} M` : `${Math.round(f.fenetre / 1024)} k`} de contexte` : "",
    f.vram_gb ? `${nombre(f.vram_gb)} Go de carte` : ""].filter(Boolean).join(" · ");
}

/** La phrase d'une mesure finie. À égalité, elle dit ce qui départage : la vitesse, puis la mémoire. */
export function verdict(p: BancPasseDTO): string {
  const [a, b] = p.modeles.map(nomModele);
  if (p.statut === "en_attente") return p.message || (p.options.nuit ? "Attend cette nuit" : "Dans la file");
  if (p.statut === "echouee") return `Panne : ${p.message}`;
  if (p.genre === "tri") {
    return Object.entries(p.resultat.tri ?? {}).map(([m, t]) => `${nomModele(m)} : ${t.reussies} sur ${t.total}`).join(" ; ");
  }
  const d = p.resultat.duel;
  if (p.genre === "duel" && d) {
    const compte = `${d.reussies[0]} à ${d.reussies[1]} sur ${pluriel(d.epreuves, "épreuve")}`;
    if (d.gagnant != null) return `${d.gagnant === 0 ? a : b} est meilleur : ${compte}`;
    if (p.statut === "arretee") return `Arrêté avant un verdict : ${compte}`;
    const [x, y] = (p.resultat.fiches ?? []).map((f) => f.vitesse ?? 0);
    const rapide = x && y && Math.abs(x - y) / Math.max(x, y) > 0.1 ? ` ; ${x > y ? a : b} écrit plus vite` : "";
    return `Égalité : ${compte}${rapide}`;
  }
  if (p.statut === "arretee") return "Arrêtée ; ce qui est mesuré est gardé";
  return (p.resultat.fiches ?? []).map((f) => `${nomModele(f.modele)} : ${f.note == null ? "incomplet" : nombre(f.note)}`).join(" ; ");
}

/** Le modèle qu'une mesure finie recommande pour son rôle, ou `null` : ni une égalité ni une note seule ne recommandent. */
export function aAppliquer(p: BancPasseDTO, titulaire: string | undefined): string | null {
  const g = p.genre === "duel" ? p.resultat.duel?.gagnant : null;
  const m = g == null ? null : p.modeles[g];
  return m && m !== titulaire ? m : null;
}

/** Les qualités et les défauts d'un modèle : ses compétences nettement au-dessus ou au-dessous de la médiane des autres modèles mesurés.
 *  Un écart plus petit que l'incertitude ne dit rien, et une seule comparaison possible non plus. */
export function qualites(p: BancProfilDTO, tous: BancProfilDTO[]): { forts: string[]; faibles: string[] } {
  const forts: [string, number][] = [], faibles: [string, number][] = [];
  for (const [c, d] of Object.entries(p.competences)) {
    const autres = tous.filter((x) => x !== p).map((x) => x.competences[c]?.note).filter((n): n is number => n != null).sort((a, b) => a - b);
    if (d.note == null || autres.length < 2) continue;
    const m = autres.length / 2, mediane = autres.length % 2 ? autres[Math.floor(m)] : (autres[m - 1] + autres[m]) / 2;
    const e = d.note - mediane, marge = Math.max(0.5, d.erreur ?? 0);
    if (e >= marge) forts.push([c, e]); else if (e <= -marge) faibles.push([c, e]);
  }
  return { forts: forts.sort((a, b) => b[1] - a[1]).map(([c]) => c), faibles: faibles.sort((a, b) => a[1] - b[1]).map(([c]) => c) };
}
