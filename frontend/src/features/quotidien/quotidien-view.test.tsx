import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ArticleDTO, JourDTO, Moment, QuotidienDTO } from "@/services/client";

const f = vi.hoisted(() => Object.fromEntries(["lire", "evenement", "rappel", "retirer", "articles", "article", "auPlacardDepuis", "produits", "ranger", "placard", "plusAuPlacard", "lireTicket", "retenirTicket", "repas",
  "changerRepas", "recette", "remplir", "restes", "minuteur", "dire", "regler", "rendezVous", "courriels", "papiers", "maison", "reunions", "agendas", "dossiers", "reglesDesMails", "retirerRegleDesMails", "trierMails", "nettoyerMails", "rangerMails",
  "jeterMails", "preparerReponses", "brouillonCourriel", "deposerReponse", "ouvrirCourriel"].map((n) => [n, vi.fn()]))) as Record<string, ReturnType<typeof vi.fn>>;
const h = vi.hoisted(() => ({ historique: vi.fn(), annuler: vi.fn() }));
vi.mock("@/services/client", () => ({ quotidienClient: { ...f, photo: (x: string) => x, fichierPapier: (x: string) => x }, voiceClient: { speak: vi.fn() } }));
vi.mock("@/services/api/confiance", () => ({ confianceClient: h }));
const ecran = vi.hoisted(() => ({ telephone: false }));
vi.mock("@/hooks/use-telephone", () => ({ useTelephone: () => ecran.telephone }));

import { QuotidienView } from "./quotidien-view";
import { jourLocal } from "./semaine-logique";

const NOMS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"];
/** La semaine d'après : toutes ses cases sont à venir, quel que soit le jour où le test tourne. */
const LUNDI = (() => { const d = new Date(); d.setDate(d.getDate() + 7 - ((d.getDay() + 6) % 7)); return d; })();
const J = NOMS.map((_, i) => { const d = new Date(LUNDI); d.setDate(d.getDate() + i); return jourLocal(d); });
const vide = () => ({ matin: null, midi: null, gouter: null, diner: null }) as JourDTO["moments"];
const article = (o: Partial<ArticleDTO>): ArticleDTO => ({ id: "a", texte: "Lait", quantite: "2 L", rayon: "Frais", fait: false, photo: "", produit: null, pour: [], prix: { Carrefour: { prix: 2.1, source: "Open Prices", le: "2026-12-20", releves: 3 }, Leclerc: { prix: 1.9, source: "estimé", le: "", releves: 0 } }, ...o });
const base = (o: Partial<QuotidienDTO> = {}): QuotidienDTO => ({
  semaine: "s", precedente: "s-1", suivante: "s+1", jours: NOMS.map((nom, i) => ({ date: J[i], nom, evenements: [], anniversaires: [], repas: null, moments: vide() })),
  courses: { rayons: [{ nom: "Frais", articles: [article({})] }], enseignes: [{ nom: "Carrefour", total: 2.1, releves: 1, estimes: 0, sans_prix: 0 }, { nom: "Leclerc", total: 1.9, releves: 0, estimes: 1, sans_prix: 0 }], habituels: ["Café"], prix_en_cours: false },
  placard: [], favoris: [], rappels: [], travail: { etat: "repos" },
  reglages: { personnes: 2, budget_min: 50, budget_max: 90, minutes_semaine: 30, minutes_weekend: 60, gouts: "", a_eviter: "", magasin: "", habitude_matin: "", habitude_gouter: "", prix_en_ligne: true }, ...o,
});
const avec = (i: number, m: Moment, plat: string, o = {}) => base({ jours: base().jours.map((j, n) => (n === i ? { ...j, moments: { ...j.moments, [m]: { id: "r", plat, ...o } } } : j)) });
const monter = (d = base(), onglet = "Repas et courses") => {
  f.lire.mockResolvedValue(d);
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><QuotidienView /></QueryClientProvider>);
  return screen.findByRole("tab", { name: onglet }).then((t) => fireEvent.click(t));
};

beforeEach(() => {
  for (const x of [...Object.values(f), h.historique, h.annuler]) x.mockReset().mockResolvedValue({});
  f.courriels.mockResolvedValue({ reliee: false, messages: [], erreur: "" }); f.papiers.mockResolvedValue({ papiers: [] }); f.maison.mockResolvedValue({ reliee: false, appareils: [] });
  f.reunions.mockResolvedValue({ reunions: [] }); f.rendezVous.mockResolvedValue({ rendez_vous: [] }); h.historique.mockResolvedValue({ lignes: [] });
  ecran.telephone = false; sessionStorage.clear();
  const garde = new Map<string, string>();
  vi.stubGlobal("localStorage", { getItem: (c: string) => garde.get(c) ?? null, setItem: (c: string, v: string) => void garde.set(c, v), removeItem: (c: string) => void garde.delete(c) });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Quotidien", () => {
  it("écrit le repas de la case choisie, une seule fois, et pas celui d'une autre", async () => {
    await monter();
    fireEvent.click(screen.getByRole("button", { name: "Mardi, midi : à choisir" }));
    const champ = screen.getByLabelText("Midi de mardi");
    fireEvent.change(champ, { target: { value: "Gratin" } });
    fireEvent.blur(champ);
    await waitFor(() => expect(f.repas).toHaveBeenCalledWith(J[1], "midi", "Gratin"));
    fireEvent.click(screen.getByRole("button", { name: "Jeudi, dîner : à choisir" }));
    expect(screen.getByLabelText("Dîner de jeudi")).toHaveValue("");
    fireEvent.blur(screen.getByLabelText("Dîner de jeudi"));
    expect(f.repas).toHaveBeenCalledTimes(1);
  });

  it("un repas verrouillé ne se réécrit pas et ne se remplace pas", async () => {
    await monter(avec(0, "diner", "Poulet", { verrou: true }));
    fireEvent.click(screen.getByRole("button", { name: "Lundi, dîner : Poulet" }));
    expect(screen.getByLabelText("Dîner de lundi")).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Une autre idée" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Déverrouiller" }));
    await waitFor(() => expect(f.changerRepas).toHaveBeenCalledWith(J[0], "diner", { verrou: false }));
  });

  it("remplit les cases vides avec une envie", async () => {
    await monter();
    fireEvent.click(screen.getByRole("button", { name: "Remplir les cases vides" }));
    fireEvent.change(screen.getByLabelText("Une envie pour ces repas"), { target: { value: "soupes" } });
    fireEvent.click(screen.getByRole("button", { name: /Choisir 28 repas/ }));
    await waitFor(() => expect(f.remplir).toHaveBeenCalledWith("s", "soupes"));
  });

  it("dit d'où vient chaque prix, et change d'enseigne", async () => {
    await monter();
    const liste = screen.getByRole("region", { name: "Courses" });
    expect(within(liste).getAllByText("Open Prices").length).toBeGreaterThan(0);
    fireEvent.click(within(liste).getByRole("button", { name: /Leclerc/ }));
    expect(within(liste).getByText("estimé")).toBeInTheDocument();
  });

  it("ajoute, change la quantité et note un prix vu en magasin", async () => {
    await monter();
    fireEvent.change(screen.getByLabelText("Articles à ajouter"), { target: { value: "œufs, pain ,, 2 citrons et du sel" } });
    fireEvent.submit(screen.getByLabelText("Articles à ajouter").closest("form")!);
    await waitFor(() => expect(f.articles).toHaveBeenCalledWith(["œufs", "pain", "2 citrons", "du sel"]));
    fireEvent.click(screen.getByRole("button", { name: /^Lait/ }));
    fireEvent.click(screen.getByRole("button", { name: "Plus de Lait" }));
    await waitFor(() => expect(f.article).toHaveBeenCalledWith("a", { cran: 1 }));
    fireEvent.click(screen.getByRole("button", { name: "Corriger le prix" }));
    fireEvent.change(screen.getByDisplayValue("2,10"), { target: { value: "1,80" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(f.article).toHaveBeenCalledWith("a", { prix: "1,80", enseigne: "Carrefour" }));
  });

  it("une phrase change la semaine, et « Annuler » défait tout ce qu'elle a fait, le plus récent d'abord", async () => {
    await monter();
    await waitFor(() => expect(h.historique).toHaveBeenCalled());
    const ligne = (id: string, source = "carnet") => ({ id, le: 1, quoi: "x", source, annulable: true, annulee: false, raison: "" });
    f.dire.mockResolvedValue({ dit: "Beurre et citrons ajoutés à la liste.", genres: ["article"] });
    h.historique.mockResolvedValue({ lignes: [ligne("2"), ligne("1"), ligne("autre", "chat")] });
    fireEvent.change(screen.getByLabelText("Demander un changement"), { target: { value: "ajoute du beurre et des citrons" } });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    expect(await screen.findByText("Beurre et citrons ajoutés à la liste.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    await waitFor(() => expect(h.annuler.mock.calls).toEqual([["2"], ["1"]]));
  });

  it("une phrase refusée se dit en clair et reste dans le champ", async () => {
    await monter();
    f.dire.mockRejectedValue(new Error('422 Unprocessable Entity: {"detail":"je n\'ai rien trouvé à changer dans cette phrase"}'));
    fireEvent.change(screen.getByLabelText("Demander un changement"), { target: { value: "bla" } });
    fireEvent.click(screen.getByRole("button", { name: "Demander" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Je n'ai rien trouvé à changer dans cette phrase");
    expect(screen.getByLabelText("Demander un changement")).toHaveValue("bla");
  });

  it("au magasin, une case cochée sans réseau reste cochée et part au retour", async () => {
    await monter();
    fireEvent.click(screen.getByRole("button", { name: "Je suis au magasin" }));
    const d = screen.getByRole("dialog", { name: "Au magasin" });
    f.article.mockRejectedValue(new TypeError("Failed to fetch"));
    fireEvent.click(within(d).getByRole("checkbox", { name: "Lait" }));
    expect(await within(d).findByText(/Pas de réseau : 1 article coché/)).toBeInTheDocument();
    expect(within(d).getByRole("checkbox", { name: "Lait" })).toBeChecked();
    expect(within(d).getByRole("button", { name: "Courses finies" })).toBeDisabled();
    f.article.mockResolvedValue({});
    fireEvent(window, new Event("online"));
    await waitFor(() => expect(within(d).getByRole("button", { name: "Courses finies" })).toBeEnabled());
    expect(localStorage.getItem("hermes.quotidien.magasin")).toBeNull();
  });

  it("un travail raté se dit, et le bouton reste utilisable", async () => {
    await monter(base({ travail: { etat: "echec", genre: "menu", erreur: "carte tenue par le Studio" } }));
    expect(screen.getByRole("alert")).toHaveTextContent("carte tenue par le Studio");
    expect(screen.getByRole("button", { name: "Remplir les cases vides" })).toBeEnabled();
  });

  it("garde l'onglet choisi, et ouvre les réglages depuis une boîte non reliée", async () => {
    await monter(base(), "Papiers et messages");
    fireEvent.click(await screen.findByRole("button", { name: "Relier ma boîte mail" }));
    expect(screen.getByRole("tab", { name: "Réglages" })).toHaveAttribute("aria-selected", "true");
    expect(sessionStorage.getItem("hermes.quotidien.onglet")).toBe("reglages");
  });
});

describe("Papiers et messages", () => {
  const papier = (o: object) => ({ id: "p", nom: "Électricité", montant: 84.2, echeance: "2099-01-05", regle: false, rappel: "", erreur: "", origine: "", le: 1, ...o });
  it("range ce qui attend en piles : mails, factures par date, papiers sans montant", async () => {
    f.papiers.mockResolvedValue({ papiers: [papier({ id: "g", nom: "Garage", echeance: "2099-02-01" }), papier({}), papier({ id: "x", nom: "Payée", regle: true }), papier({ id: "a", nom: "Assurance", montant: null })] });
    await monter(base(), "Papiers et messages");
    fireEvent.click(await screen.findByRole("button", { name: "2 factures à payer" }));
    const pile = screen.getByRole("region", { name: "Pile choisie" });
    expect(within(pile).getAllByRole("link").map((l) => l.textContent)).toEqual(["Électricité", "Garage"]);
    expect(screen.getByRole("button", { name: "1 papier à renouveler" })).toBeInTheDocument();
  });

  it("montre les règles posées au chat, et en retire une", async () => {
    f.courriels.mockResolvedValue({ reliee: true, adresse: "", erreur: "", le: 1, messages: [] });
    f.reglesDesMails.mockResolvedValue({ regles: [{ id: "ab12", expediteur: "promo@boutique.test", geste: "jeter", le: 1, deja: 4 }], desabonnements: [{ expediteur: "lettre@site.test", le: 1 }] });
    await monter(base(), "Papiers et messages");
    fireEvent.click(await screen.findByRole("button", { name: "Boîte à trier" }));
    expect(await screen.findByText("À la corbeille, 4 mails")).toBeInTheDocument();
    expect(screen.getByText("lettre@site.test")).toBeInTheDocument();
    f.reglesDesMails.mockResolvedValue({ regles: [], desabonnements: [] });
    fireEvent.click(screen.getByRole("button", { name: "Retirer la règle : promo@boutique.test" }));
    await waitFor(() => expect(f.retirerRegleDesMails).toHaveBeenCalledWith("ab12"));
    expect(await screen.findByText(/Aucune règle/)).toBeInTheDocument();
  });

  it("ne jette un lot de mails qu'après confirmation, et le remet", async () => {
    f.courriels.mockResolvedValue({ reliee: true, adresse: "", erreur: "", le: 1, messages: [] });
    const lot = (nombre: number) => ({ nombre, expediteurs: ["Darty (3)"] });
    f.trierMails.mockResolvedValue({ jours: 30, total: 10, utiles: { nombre: 7, non_lus: 1, a_voir: [] }, pubs: lot(3), reseaux: lot(0), inutiles: lot(0), jamais_ouverts: [] });
    f.nettoyerMails.mockResolvedValue({ fait: 3, ou: "" }); f.reglesDesMails.mockResolvedValue({ regles: [], desabonnements: [] }); f.rangerMails.mockResolvedValue({ fait: 3 });
    await monter(base(), "Papiers et messages");
    fireEvent.click(await screen.findByRole("button", { name: "Boîte à trier" }));
    expect(f.trierMails).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Trier ma boîte" }));
    fireEvent.click(await screen.findByRole("button", { name: "Mettre à la corbeille : Publicités" }));
    expect(f.nettoyerMails).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Oui, tout jeter" }));
    await waitFor(() => expect(f.nettoyerMails).toHaveBeenCalledWith({ lot: "pubs", jours: 30 }));
    fireEvent.click(await screen.findByRole("button", { name: "Annuler" }));
    await waitFor(() => expect(f.rangerMails).toHaveBeenCalledWith([], "remettre"));
  });
});
