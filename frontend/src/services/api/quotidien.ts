import { API_BASE, fetchJSON } from "./base";

/** L'espace Quotidien (`backend/quotidien/`) : agenda, menus, courses, restes. Tout reste sur l'ordinateur. */
export type Moment = "matin" | "midi" | "gouter" | "diner";
export interface IngredientDTO { nom: string; quantite: string; rayon?: string; prix?: number | null }
export interface RepasDTO {
  id: string; plat: string; minutes?: number | null; conseil?: string; ingredients?: IngredientDTO[]; etapes?: { texte: string; minutes: number }[];
  personnes?: number; verrou?: boolean; dehors?: boolean; habitude?: boolean; au_placard?: string[];
}
export interface JourDTO {
  date: string; nom: string;
  /** `partage` : ce que voit aussi le téléphone d'un proche. */
  evenements: { id: string; titre: string; debut: number; agenda?: string; entier?: boolean }[];
  anniversaires: string[]; repas: RepasDTO | null; moments: Record<Moment, RepasDTO | null>;
}
/** `source` : ticket, corrigé, Open Prices, autre enseigne, moyenne ou estimé. */
export interface PrixDTO { prix: number; source: string; le: string; releves: number }
export interface ArticleDTO {
  id: string; texte: string; quantite: string; rayon: string; fait: boolean; photo: string; prix: Record<string, PrixDTO | null>;
  produit: { code: string; nom: string; marque: string; taille: string } | null; pour: { id: string; plat: string; jour: string; moment: Moment }[];
}
export interface EnseigneDTO { nom: string; total: number; releves: number; estimes: number; sans_prix: number }
export interface ProduitDTO { code: string; nom: string; marque: string; taille: string; photo: string; prix: Record<string, number> }
export interface PlacardDTO { id: string; texte: string; quantite: string; limite: string; vite: boolean }
export interface TicketDTO { enseigne: string; le: string; lignes: { libelle: string; nom: string; prix: number; nombre: number; au_kilo?: number; article: string }[] }
export interface RecetteRestesDTO { nom: string; minutes: number | null; utilise: string[]; a_acheter: string[]; etapes: string[] }
export interface ReglagesFoyerDTO {
  personnes: number; budget_min: number; budget_max: number; minutes_semaine: number; minutes_weekend: number;
  gouts: string; a_eviter: string; magasin: string; habitude_matin: string; habitude_gouter: string; prix_en_ligne: boolean;
}
export interface QuotidienDTO {
  semaine: string; precedente: string; suivante: string; jours: JourDTO[];
  courses: { rayons: { nom: string; articles: ArticleDTO[] }[]; enseignes: EnseigneDTO[]; habituels: string[]; prix_en_cours: boolean };
  placard: PlacardDTO[]; favoris: RepasDTO[];
  rappels?: { id: string; texte: string; echeance: number; repete: string }[];
  reglages: ReglagesFoyerDTO;
  travail: {
    etat: "repos" | "en_cours" | "pret" | "echec"; genre?: "menu" | "restes" | "recette"; depuis?: number; erreur?: string;
    poses?: string[]; manquants?: number; id?: string; restes?: string; recettes?: RecetteRestesDTO[]; prudence?: string;
  };
}

export interface AgendasDTO { agendas: { id: string; nom: string; genre: "ics" | "caldav"; ecrire: boolean; foyer: boolean; le: number | null; erreur: string; rendez_vous: number }[] }
export interface PapierDTO { id: string; nom: string; montant: number | null; echeance: string; regle: boolean; rappel: string; erreur: string; origine: string; le: number }
export interface AppareilDTO {
  id: string; nom: string; domaine: string; genre: string; etat: string; valeur: number | null; mesure: number | null; unite: string; gestes: string[];
}
export interface MaisonDTO { reliee: boolean; appareils: AppareilDTO[]; erreur: string }
export interface CourrielDTO { id: string; de: string; adresse: string; objet: string; le: number; lu: boolean; classe: "repondre" | "lire" | "info"; extrait: string }
export interface CourrielsDTO { reliee: boolean; adresse: string; le: number; erreur: string; messages: CourrielDTO[] }

export type LotDeMails = "pubs" | "reseaux" | "inutiles" | "tout" | "jamais_ouverts";
interface LotDTO { nombre: number; expediteurs: string[] }
/** Le tri ne bouge rien : `expediteurs` s'écrit « Nom (12) ». */
export interface TriDTO {
  jours: number; total: number; note?: string; utiles: { nombre: number; non_lus: number; a_voir: { id: string; de: string; objet: string }[] };
  pubs: LotDTO; reseaux: LotDTO; inutiles: LotDTO; jamais_ouverts: string[];
}
export interface ReglesDesMailsDTO {
  regles: { id: string; expediteur: string; geste: "jeter" | "archiver" | "lu" | "papiers"; le: number; deja: number }[];
  desabonnements: { expediteur: string; le: number }[];
}
export interface JeteDTO { fait: number; ou: string; laisses?: number; reste?: number }
export interface DossiersDTO {
  dossiers: { id: string; chemin: string; factures: boolean; present: boolean; lus: number; rates: { nom: string; raison: string }[] }[];
}
export interface ReunionDTO {
  id: string; titre: string; le: number; etat: "transcription" | "resume" | "pret" | "arrete"; part: number; erreur: string; duree: number | null;
  compte_rendu: { titre: string; resume: string; points: string[]; decisions: string[];
    actions: { quoi: string; qui: string; quand: string; echeance: number | null }[] } | null;
}

const envoyer = <T,>(url: string, method: string, corps?: unknown) =>
  fetchJSON<T>(url, { method, ...(corps === undefined ? {} : { body: JSON.stringify(corps) }) });

export const quotidienClient = {
  lire: (semaine: string) => fetchJSON<QuotidienDTO>(`/quotidien${semaine ? `?semaine=${semaine}` : ""}`),
  evenement: (titre: string, debut: string) => envoyer("/quotidien/evenements", "POST", { titre, debut }),
  proposerRappel: (texte: string) => fetchJSON<{ proposition: { texte: string; echeance: number; quand: string } | null }>("/quotidien/rappels/proposer",
    { method: "POST", body: JSON.stringify({ texte }) }),
  rappel: (r: { texte: string; echeance: number }) => envoyer("/quotidien/rappels", "POST", r),
  retirer: (id: string) => envoyer(`/quotidien/entrees/${encodeURIComponent(id)}`, "DELETE"),
  articles: (textes: string[]) => envoyer<{ ajoutes: ArticleDTO[] }>("/quotidien/articles", "POST", { textes }),
  article: (id: string, v: { fait?: boolean; quantite?: string; cran?: 1 | -1; texte?: string; rayon?: string; prix?: string; enseigne?: string; produit?: ProduitDTO | null }) =>
    envoyer<ArticleDTO>(`/quotidien/articles/${encodeURIComponent(id)}`, "PUT", v),
  auPlacardDepuis: (id: string) => envoyer(`/quotidien/articles/${encodeURIComponent(id)}/placard`, "POST"),
  produits: (id: string) => fetchJSON<{ produits: ProduitDTO[] }>(`/quotidien/articles/${encodeURIComponent(id)}/produits`),
  photo: (chemin: string) => `${API_BASE}${chemin}`,
  ranger: () => envoyer<{ retires: number }>("/quotidien/articles/ranger", "POST"),
  placard: (texte: string, limite = "", reste = false) => envoyer("/quotidien/placard", "POST", { texte, limite, reste }),
  plusAuPlacard: (id: string, racheter = false) => envoyer("/quotidien/placard/retirer", "POST", { article: id, racheter }),
  lireTicket: (nom: string, contenu: string) => envoyer<TicketDTO>("/quotidien/tickets", "POST", { nom, contenu }),
  retenirTicket: (t: TicketDTO) => envoyer<{ prix: number; coches: number }>("/quotidien/tickets/retenir", "POST", t),
  repas: (jour: string, moment: Moment, plat: string, avec: { ingredients?: { nom: string }[]; etapes?: string[] } = {}) =>
    envoyer<RepasDTO>(`/quotidien/repas/${jour}`, "PUT", { plat, moment, ...avec }),
  changerRepas: (jour: string, moment: Moment, v: { verrou?: boolean; personnes?: number; favori?: boolean; repeter?: boolean }) =>
    envoyer<RepasDTO>(`/quotidien/repas/${jour}/${moment}`, "PUT", v),
  recette: (jour: string, moment: Moment) => envoyer(`/quotidien/repas/${jour}/${moment}/recette`, "POST"),
  remplir: (semaine: string, envies = "", cases?: string[]) => envoyer("/quotidien/menu", "POST", { semaine, envies, cases }),
  restes: (restes: string) => envoyer("/quotidien/restes", "POST", { restes }),
  minuteur: (texte: string, minutes: number) => envoyer<{ id: string; echeance: number }>("/quotidien/minuteur", "POST", { texte, minutes }),
  dire: (phrase: string) => envoyer<{ dit: string; genres: string[] }>("/quotidien/dire", "POST", { phrase }),
  rendezVous: (du: string, au: string) => fetchJSON<{ rendez_vous: { id: string; titre: string; debut: string; journee?: boolean; agenda?: string }[] }>(`/quotidien/rendez-vous?du=${du}&au=${au}`),
  regler: (valeurs: Partial<ReglagesFoyerDTO>) => envoyer("/quotidien/reglages", "PUT", valeurs),
  agendas: () => fetchJSON<AgendasDTO>("/quotidien/agendas"),
  relierAgenda: (a: { nom: string; genre: string; url: string; identifiant: string; secret: string; ecrire: boolean; foyer: boolean }) =>
    envoyer<AgendasDTO>("/quotidien/agendas", "POST", a),
  relireAgendas: () => envoyer<AgendasDTO>("/quotidien/agendas/relire", "POST"),
  ecrireDansAgenda: (id: string, ecrire: boolean) => envoyer<AgendasDTO>(`/quotidien/agendas/${encodeURIComponent(id)}/ecriture`, "PUT", { ecrire }),
  delierAgenda: (id: string) => envoyer<AgendasDTO>(`/quotidien/agendas/${encodeURIComponent(id)}`, "DELETE"),
  papiers: (cherche: string) => fetchJSON<{ papiers: PapierDTO[] }>(`/quotidien/papiers?cherche=${encodeURIComponent(cherche)}`),
  deposerPapier: (nom: string, donnees: string) => envoyer<PapierDTO>("/quotidien/papiers", "POST", { nom, donnees }),
  corrigerPapier: (id: string, v: Partial<PapierDTO>) => envoyer<PapierDTO>(`/quotidien/papiers/${encodeURIComponent(id)}`, "PUT", v),
  rappelerPapier: (id: string) => envoyer<PapierDTO>(`/quotidien/papiers/${encodeURIComponent(id)}/rappel`, "POST"),
  retirerPapier: (id: string) => envoyer(`/quotidien/papiers/${encodeURIComponent(id)}`, "DELETE"),
  fichierPapier: (id: string) => `${API_BASE}/quotidien/papiers/${encodeURIComponent(id)}/fichier`,
  dossiers: () => fetchJSON<DossiersDTO>("/quotidien/dossiers"),
  surveiller: (d: { chemin: string; factures: boolean; deja_la: boolean }) => envoyer<DossiersDTO>("/quotidien/dossiers", "POST", d),
  cesserDeSurveiller: (id: string) => envoyer<DossiersDTO>(`/quotidien/dossiers/${encodeURIComponent(id)}`, "DELETE"),
  reunions: () => fetchJSON<{ reunions: ReunionDTO[] }>("/quotidien/reunions"),
  ouvrirReunion: (id: string) => fetchJSON<ReunionDTO & { texte: string }>(`/quotidien/reunions/${encodeURIComponent(id)}`),
  /** `multipart` : le navigateur pose lui-même la frontière, et rien n'est monté en mémoire comme le ferait un base64. */
  deposerReunion: async (audio: Blob, nom: string, titre: string): Promise<ReunionDTO> => {
    const corps = new FormData();
    corps.append("fichier", audio, nom);
    corps.append("titre", titre);
    const r = await fetch(`${API_BASE}/quotidien/reunions`, { method: "POST", body: corps });
    if (!r.ok) throw new Error(((await r.json().catch(() => null)) as { detail?: string } | null)?.detail ?? `Envoi refusé (${r.status})`);
    return r.json();
  },
  relancerReunion: (id: string) => envoyer<ReunionDTO>(`/quotidien/reunions/${encodeURIComponent(id)}/relancer`, "POST"),
  retirerReunion: (id: string) => envoyer(`/quotidien/reunions/${encodeURIComponent(id)}`, "DELETE"),
  maison: () => fetchJSON<MaisonDTO>("/quotidien/maison"),
  relierMaison: (url: string, secret: string) => envoyer<MaisonDTO>("/quotidien/maison", "POST", { url, secret }),
  delierMaison: () => envoyer<MaisonDTO>("/quotidien/maison", "DELETE"),
  agirMaison: (appareil: string, geste: string, valeur?: number) => envoyer("/quotidien/maison/agir", "POST", { appareil, geste, valeur }),
  courriels: (neuf = false) => fetchJSON<CourrielsDTO>(`/quotidien/courriels${neuf ? "?neuf=true" : ""}`),
  relierCourriels: (c: { identifiant: string; secret: string; serveur: string }) => envoyer<CourrielsDTO>("/quotidien/courriels", "POST", c),
  delierCourriels: () => envoyer<CourrielsDTO>("/quotidien/courriels", "DELETE"),
  ouvrirCourriel: (id: string) => fetchJSON<CourrielDTO & { corps: string }>(`/quotidien/courriels/${encodeURIComponent(id)}`),
  brouillonCourriel: (id: string, intention: string) =>
    envoyer<{ a: string; objet: string; texte: string }>(`/quotidien/courriels/${encodeURIComponent(id)}/brouillon`, "POST", { intention }),
  trierMails: (jours: number) => fetchJSON<TriDTO>(`/quotidien/mails/tri?jours=${jours}`),
  jeterMails: (mails: string[]) => envoyer<JeteDTO>("/quotidien/mails/supprimer", "POST", { mails }),
  nettoyerMails: (v: { lot?: LotDeMails; expediteur?: string; jours: number }) => envoyer<JeteDTO>("/quotidien/mails/nettoyer", "POST", v),
  rangerMails: (mails: string[], geste: "archiver" | "lu" | "non_lu" | "suivre" | "remettre") => envoyer<{ fait: number }>("/quotidien/mails/ranger", "POST", { mails, geste }),
  reglesDesMails: () => fetchJSON<ReglesDesMailsDTO>("/quotidien/mails/regles"),
  retirerRegleDesMails: (regle: string) => envoyer<{ fait: boolean }>("/quotidien/mails/regles/retirer", "POST", { regle }),
  preparerReponses: () => envoyer<{ fait: number; brouillons: { mail: string; a: string; objet: string; texte: string }[]; reste: number; rates?: number }>("/quotidien/mails/preparer", "POST"),
  deposerReponse: (mail: string, texte: string) => envoyer<{ a: string; objet: string; texte: string }>("/quotidien/mails/repondre", "POST", { mail, texte }),
  demanderAuxMails: (question: string) => envoyer<{ reponse: string; messages: { id: string; de: string; objet: string }[] }>("/quotidien/mails/demander", "POST", { question }),
};
