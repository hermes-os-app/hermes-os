"use client";

import { useState } from "react";
import {
  useKnowledgeEtat, useKnowledgeGraph, useMemoryList, useMemoryPermanent, useMemorySearch,
  useMemoryStatistics,
} from "@/hooks/use-api";
import { knowledgeClient } from "@/services/client";
import { Bouton, Champ, Constat, Etiquette } from "@/components/braise";
import type { CheminGraphe, GenreConnaissance, ModeRecherche, ResultatConnaissance } from "@/types/hermes";
import { IndexerChemin, QuestionDocuments } from "./question-documents";
import { MemoireProjet } from "./memoire-projet";
import {
  LIBELLES_FAMILLE, dateCourte, indexRecherche, lienObsidian, nb, nombreGraphe, segmentsSurlignes,
} from "./outils";

/* Explorer — la vue d'ensemble ET la recherche dans un seul écran.
   À gauche, les strates de ce que la mémoire contient (un clic en fait la
   portée de la recherche) ; à droite, la recherche avec provenance. Le
   contrat de recherche est celui de `knowledge/recherche.py` : chaque ligne
   dit sa source réelle, sa provenance, et un score seulement avec son genre. */

type Mode = "hybride" | "mots" | "semantique" | "question" | "chemin";
const MODES: { id: Mode; label: string; court: string; aide: string }[] = [
  { id: "hybride", label: "Hybride", court: "sens + mots + graphe", aide: "vecteurs + mots exacts + souvenirs + graphe, juxtaposés par source" },
  { id: "mots", label: "Mots exacts", court: "le terme tel quel", aide: "BM25 sur les documents, puis souvenirs" },
  { id: "semantique", label: "Sémantique", court: "le sens seul", aide: "proximité de sens (embeddings), seuil de pertinence" },
  { id: "question", label: "Question aux documents", court: "réponse sourcée", aide: "Minerva répond depuis les seuls passages retrouvés" },
  { id: "chemin", label: "Chemin entre entités", court: "relier deux astres", aide: "plus court chemin dans la mémoire" },
];
const GENRES: { id: GenreConnaissance; label: string }[] = [
  { id: "note", label: "Notes Obsidian" },
  { id: "document", label: "Documents" },
  { id: "souvenir", label: "Souvenirs" },
  { id: "noeud", label: "Entités" },
];

export function ExplorerView() {
  const [mode, setMode] = useState<Mode>("hybride");
  const [brouillon, setBrouillon] = useState("");
  const [requete, setRequete] = useState("");
  const [genres, setGenres] = useState<GenreConnaissance[]>([]);
  const [projet, setProjet] = useState("");
  const [quarantaine, setQuarantaine] = useState(true);

  const etat = useKnowledgeEtat();
  const stats = useMemoryStatistics();
  const index = indexRecherche(stats.data);
  const racines = Object.fromEntries((etat.data?.vaults ?? []).map((v) => [v.id, v.chemin]));

  const modeRecherche: ModeRecherche | null = mode === "mots" ? "mots" : mode === "semantique" ? "semantique" : mode === "hybride" ? "hybride" : null;
  // L'embedding tourne sur le CPU : la requête part au clic ou à Entrée,
  // jamais à chaque frappe.
  const recherche = useMemorySearch(modeRecherche ? requete : "", {
    mode: modeRecherche ?? "hybride", genres: genres.length ? genres : undefined,
    projet: projet.trim() || null, quarantaine,
  });
  const reponse = recherche.data;
  const basculer = (g: GenreConnaissance) =>
    setGenres((l) => (l.includes(g) ? l.filter((x) => x !== g) : [...l, g]));

  return (
    <div className="savoir min-w-0">
      {/* La question d'abord, en grand ; le mode ensuite, expliqué en trois mots. */}
      {modeRecherche && (
        <form className="savoir-question" onSubmit={(e) => { e.preventDefault(); setRequete(brouillon.trim()); }}>
          <span aria-hidden className="text-[20px] text-[var(--hermes-gold)]">✦</span>
          <input value={brouillon} onChange={(e) => setBrouillon(e.target.value)} aria-label="Requête"
            placeholder="Que sait-il de… ?" />
          <Bouton type="submit" variante="p" disabled={!brouillon.trim() || recherche.isFetching}>
            {recherche.isFetching ? "Recherche…" : "Chercher"}
          </Bouton>
        </form>
      )}
      <div className="savoir-modes" role="group" aria-label="Mode de recherche">
        {MODES.map((m) => (
          <button key={m.id} type="button" aria-label={m.label} aria-pressed={mode === m.id} onClick={() => setMode(m.id)}
            className={mode === m.id ? "on" : ""}>
            <b>{m.label}</b><small>{m.court}</small>
          </button>
        ))}
      </div>
      <p className="b-mono -mt-3 mb-6 text-mini text-hermes-dim">{MODES.find((m) => m.id === mode)?.aide}</p>

      <BarreDesSources etat={etat} stats={stats.data} genres={genres} onPortee={(g) => setGenres(g ? [g] : [])} />

      {modeRecherche && (
        <div className="savoir-filtres">
          {GENRES.map((g) => (
            <label key={g.id} className={genres.includes(g.id) ? "on" : ""}>
              <input type="checkbox" checked={genres.includes(g.id)} onChange={() => basculer(g.id)} />
              {g.label}
            </label>
          ))}
          <label className={quarantaine ? "on" : ""}>
            <input type="checkbox" checked={quarantaine} onChange={(e) => setQuarantaine(e.target.checked)} />
            voir la quarantaine
          </label>
          <Champ className="!h-[26px] w-44">
            <input aria-label="Projet" placeholder="projet (identifiant)" value={projet} onChange={(e) => setProjet(e.target.value)} />
          </Champ>
          {reponse && requete && (
            <span className="b-mono ml-auto text-petit text-hermes-dim">
              {reponse.total} résultat(s) · classement {reponse.classement}
              {reponse.portee ? ` · ${reponse.portee.regle}` : ""}
            </span>
          )}
        </div>
      )}

      <div className="mt-6 min-h-[160px]">
        {modeRecherche && (
          <Resultats requete={requete} recherche={recherche} racines={racines} documents={index?.documents ?? null} />
        )}
        {mode === "question" && <QuestionDocuments documentsIndexes={index?.documents ?? null} />}
        {mode === "chemin" && <CheminEntites />}
      </div>

      <details className="savoir-plus">
        <summary>Mémoire du projet lié, ajout d&apos;un dossier, contenu du coffre Hermes OS</summary>
        <div className="grid gap-8 pt-4 xl:grid-cols-2">
          <div className="grid gap-4"><MemoireProjet /><IndexerChemin /></div>
          <ContenuVault etat={etat} />
        </div>
      </details>
    </div>
  );
}

/* ── Les sources en une barre, largeur = volume ─────────────── */

function BarreDesSources({ etat, stats, genres, onPortee }: {
  etat: ReturnType<typeof useKnowledgeEtat>;
  stats: Record<string, unknown> | undefined;
  genres: GenreConnaissance[];
  onPortee: (g: GenreConnaissance | null) => void;
}) {
  const permanent = useMemoryPermanent();
  const liste = useMemoryList();
  const graphe = useKnowledgeGraph();
  const e = etat.data;
  const hermes = e?.vaults.find((v) => v.genre === "hermes");
  const perso = (e?.vaults ?? []).filter((v) => v.genre === "personnel");
  const quarantaine = (liste.data ?? []).filter((x) => x.en_quarantaine).length;
  const souvenirs = permanent.data && liste.data ? permanent.data.length + quarantaine : null;
  const index = indexRecherche(stats);
  const entites = nombreGraphe(stats) ?? graphe.data?.nodes.length ?? null;
  const portee = genres.length === 1 ? genres[0] : null;
  const tranches: { cle: string; titre: string; sous: string; n: number | null; g: GenreConnaissance; teinte: string; hachure?: boolean }[] = [
    { cle: "entites", titre: "Entités du graphe", sous: "les astres de la galaxie", n: entites, g: "noeud", teinte: "var(--hermes-text-bright)" },
    { cle: "hermes", titre: "Vault Hermes OS", g: "note", n: e ? e.notes.total : null, teinte: "var(--ember)",
      sous: hermes ? `écriture contrôlée · ${hermes.chemin.replace(/^\/home\/[^/]+/, "~")}` : e ? "coffre absent du registre" : "lecture…" },
    { cle: "documents", titre: "Documents indexés", g: "document", n: index?.documents ?? null, teinte: "var(--hermes-gold)",
      sous: index ? (index.morceaux != null ? `${nb(index.morceaux)} morceaux` : "morceaux non mesurés") : "index non lu" },
    ...(perso.length === 0 && e
      ? [{ cle: "perso", titre: "Vault Obsidian", sous: "aucun coffre personnel enregistré", n: null, g: "note" as const, teinte: "var(--hermes-dim)", hachure: true }]
      : perso.map((v) => ({ cle: v.id, titre: v.nom, sous: `lecture seule · jamais écrit${v.actif ? "" : " · désactivé"}`, n: null, g: "note" as const, teinte: "var(--hermes-dim)", hachure: true }))),
    { cle: "souvenirs", titre: "Souvenirs", g: "souvenir", n: souvenirs, teinte: "color-mix(in srgb, var(--ember) 50%, var(--hermes-gold))",
      sous: liste.data && permanent.data ? `${permanent.data.length} permanents · ${quarantaine} en quarantaine` : "lecture…" },
  ];
  // Largeur : racine carrée du volume, pour que 90 souvenirs restent visibles à côté de 4 686 entités.
  const largeur = (n: number | null) => (n === null ? 22 : 12 + Math.sqrt(n));
  return (
    <div>
      <p className="tech-label mb-2">Où chercher. Touche une source pour limiter la recherche à elle.</p>
      <div className="savoir-carotte">
        {tranches.map((t) => (
          <button key={t.cle} type="button" aria-pressed={portee === t.g}
            onClick={() => onPortee(portee === t.g ? null : t.g)} title={`${t.sous}${portee === t.g ? " · retirer la portée" : " · limiter la recherche à ce genre"}`}
            className={`${t.hachure ? "hachure" : ""} ${portee === t.g ? "on" : ""}`} style={{ flexGrow: largeur(t.n), ["--teinte" as string]: t.teinte }}>
            <span className="tech-label">{t.titre}</span>
            <b className="num">{nb(t.n)}</b>
            <small>{t.sous}</small>
          </button>
        ))}
      </div>
      {etat.isError && (
        <p role="alert" className="mt-3 text-petit text-[var(--alarm)]">État de Knowledge illisible : {String(etat.error?.message ?? etat.error)}</p>
      )}
      {perso.length > 0 && (
        <p className="mt-2 text-petit text-hermes-dim">Le nombre de notes d&apos;un coffre personnel n&apos;est pas mesuré : Hermes OS ne l&apos;écrit pas et ne le compte pas.</p>
      )}
    </div>
  );
}

function ContenuVault({ etat }: { etat: ReturnType<typeof useKnowledgeEtat> }) {
  const e = etat.data;
  if (!e) return null;
  const par_famille = Object.entries(e.notes.par_famille ?? {}).sort((a, b) => b[1] - a[1]);
  const max = par_famille[0]?.[1] ?? 1;
  const dernier = e.jobs[0];
  return (
    <div>
      <Etiquette>Vault Hermes OS · {e.notes.par_statut.a_jour ?? 0} à jour</Etiquette>
      {(e.notes.par_statut.conflit ?? 0) > 0 && (
        <p className="mt-2 text-petit text-[var(--hot)]">{e.notes.par_statut.conflit} note(s) en conflit — à trancher dans « À décider ».</p>
      )}
      {(e.notes.par_statut.erreur ?? 0) > 0 && (
        <p className="mt-1 text-petit text-[var(--alarm)]">{e.notes.par_statut.erreur} note(s) en erreur.</p>
      )}
      <div className="mt-2.5">
        {par_famille.length === 0 ? (
          <p className="text-petit text-hermes-muted">Aucune note exportée pour l&apos;instant.</p>
        ) : par_famille.map(([f, n]) => (
          <div key={f} className="grid grid-cols-[96px_1fr_40px] items-center gap-2.5 py-[3px] text-petit text-hermes-muted">
            <span>{LIBELLES_FAMILLE[f] ?? f}</span>
            <i className="block h-[3px] bg-[color-mix(in_srgb,var(--ember)_55%,var(--line-2))]" style={{ width: `${Math.max(2, (n / max) * 100)}%` }} />
            <span className="b-mono text-right text-petit text-hermes-text">{n}</span>
          </div>
        ))}
      </div>
      <p className="b-mono mt-3 text-petit text-hermes-dim">
        {e.job_courant ? `Job en cours : ${e.job_courant}`
          : dernier ? `Dernier passage : ${dernier.genre}${dernier.simulation ? " (simulation)" : ""}, ${dernier.statut}, ${(dernier.fin ?? dernier.debut).replace("T", " ").slice(0, 19)}`
          : "Aucun job lancé."}
      </p>
      {Object.keys(e.familles_non_capturees).length > 0 && (
        <div className="mt-4 border-t border-[var(--line)] pt-3 text-petit leading-relaxed text-hermes-dim">
          Pas encore enregistré par Hermes OS :
          <ul className="mt-1.5 space-y-1">
            {Object.entries(e.familles_non_capturees).map(([f, raison]) => (
              <li key={f}><b className="b-mono text-petit font-medium text-hermes-muted">{f}</b> — {raison}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/* ── Résultats ────────────────────────────────────────────────────────── */

function Resultats({ requete, recherche, racines, documents }: {
  requete: string; recherche: ReturnType<typeof useMemorySearch>;
  racines: Record<string, string>; documents: number | null;
}) {
  const reponse = recherche.data;
  if (!requete) {
    return (
      <Constat source={documents == null ? "index non lu" : `${nb(documents)} document(s) indexé(s) · la recherche part au clic`}>
        Une requête, quatre sources : notes, documents, souvenirs, entités.
      </Constat>
    );
  }
  if (recherche.isLoading) return <p className="text-corps text-hermes-muted">Recherche en cours…</p>;
  if (recherche.isError) {
    return <p role="alert" className="text-corps text-[var(--alarm)]">Recherche refusée : {String(recherche.error?.message ?? recherche.error)}</p>;
  }
  if (!reponse || reponse.results.length === 0) {
    return <p className="text-corps text-hermes-muted">Aucun résultat pour cette requête, dans cette portée.</p>;
  }
  return (
    <div>
      {reponse.sources_indisponibles.length > 0 && (
        <p className="b-mono mb-2 text-petit text-[var(--hot)]">
          Sources indisponibles : {reponse.sources_indisponibles.join(", ")} — les résultats sont partiels.
        </p>
      )}
      <div className="savoir-resultats">
        {reponse.results.map((r) => <Resultat key={`${r.genre}:${r.id}`} r={r} requete={requete} racines={racines} />)}
      </div>
    </div>
  );
}

function Resultat({ r, requete, racines }: { r: ResultatConnaissance; requete: string; racines: Record<string, string> }) {
  const lien = lienObsidian(r.source.chemin, r.source.vault_id ? racines[r.source.vault_id] : null);
  // Un score n'a de barre que s'il est borné à [0, 1] (cosinus, pertinence) ;
  // un score BM25 n'a pas de maximum, sa barre mentirait.
  const barre = r.score !== null && r.score >= 0 && r.score <= 1 ? r.score : null;
  const t = r.horodatage ? Date.parse(r.horodatage) : NaN;
  const marque = "border border-[var(--line-2)] px-[7px] py-[2px]";
  return (
    <article data-testid="resultat-connaissance" data-genre={r.genre}
      className="savoir-resultat grid grid-cols-[1fr_110px] gap-x-5">
      <div className="min-w-0">
        <h4 translate="no" className="text-[16px] font-medium leading-snug text-hermes-text-bright">
          <span className="b-mono mr-2 text-mini text-hermes-dim">#{r.rang}</span>{r.titre}
        </h4>
        {r.extrait && (
          <p translate="no" className="mt-1.5 line-clamp-3 max-w-[46rem] text-lu leading-[1.55] text-hermes-muted">
            {segmentsSurlignes(r.extrait, requete).map((s, i) => s.marque
              ? <mark key={i} className="px-0.5 text-hermes-text-bright" style={{ background: "color-mix(in srgb, var(--ember) 24%, transparent)" }}>{s.t}</mark>
              : <span key={i}>{s.t}</span>)}
          </p>
        )}
        <div className="b-mono mt-2.5 flex flex-wrap items-center gap-2 text-petit text-hermes-dim">
          <span className={marque}>{r.genre}</span>
          <span className={marque}>source : {r.source.magasin}</span>
          <span className={marque}>id : {r.id}</span>
          <span className={marque}>origine : {r.provenance.origine}</span>
          {r.source.vault && <span className={marque}>vault : {r.source.vault}</span>}
          {r.source.chemin && <span className={marque}>chemin : {r.source.chemin}</span>}
          {r.source.hos_id && <span className={marque}>hos_id : {r.source.hos_id}</span>}
          {r.projet && <span className={marque}>projet : {r.projet}</span>}
          {!Number.isNaN(t) && <span className={marque}>{dateCourte(t, false)}</span>}
          {r.provenance.quarantaine
            ? <span className={`${marque} text-[var(--hot)]`}>quarantaine</span>
            : !r.provenance.fiable && <span className={marque}>non fiable</span>}
          {lien && <a href={lien} className="text-hermes-muted hover:text-[var(--ember)]">ouvrir dans Obsidian →</a>}
        </div>
      </div>
      <div className="b-mono self-start text-right text-petit text-hermes-dim">
        {r.score !== null && r.score_genre ? <>{r.score_genre} {r.score.toFixed(3)}</> : "non classé"}
        {barre !== null && (
          <i className="relative mt-1.5 block h-[3px] bg-[var(--cendre)]">
            <b className="absolute inset-y-0 left-0 bg-[var(--ember)]" style={{ width: `${barre * 100}%` }} />
          </i>
        )}
      </div>
    </article>
  );
}

/* ── Chemin entre deux entités ────────────────────────────────────────── */

function CheminEntites() {
  const graphe = useKnowledgeGraph();
  const noeuds = graphe.data?.nodes ?? [];
  const [de, setDe] = useState("");
  const [a, setA] = useState("");
  const [chemin, setChemin] = useState<CheminGraphe | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  const chercher = () => {
    setErreur(null);
    setChemin(null);
    knowledgeClient.chemin(de.trim(), a.trim()).then(setChemin)
      .catch((e) => setErreur(e instanceof Error ? e.message : "chemin introuvable"));
  };
  return (
    <div>
      <p className="text-corps text-hermes-muted">Plus court chemin entre deux souvenirs, liens pris dans les deux sens.</p>
      <datalist id="noeuds-graphe">
        {noeuds.slice(0, 500).map((n) => <option key={n.id} value={n.id} label={n.label} />)}
      </datalist>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Champ className="w-72"><input aria-label="Entité de départ" list="noeuds-graphe" value={de} onChange={(e) => setDe(e.target.value)} placeholder="de (identifiant)" /></Champ>
        <Champ className="w-72"><input aria-label="Entité d'arrivée" list="noeuds-graphe" value={a} onChange={(e) => setA(e.target.value)} placeholder="vers (identifiant)" /></Champ>
        <Bouton variante="p" disabled={!de.trim() || !a.trim()} onClick={chercher}>Trouver le chemin</Bouton>
      </div>
      {graphe.isError && <p role="alert" className="mt-3 text-petit text-[var(--alarm)]">Graphe illisible : {String((graphe.error as Error)?.message)}</p>}
      {erreur && <p role="alert" className="b-mono mt-3 text-petit text-[var(--alarm)]">{erreur}</p>}
      {chemin && (chemin.trouve ? (
        <ol data-testid="chemin-graphe" className="mt-5 max-w-[46rem]">
          {chemin.noeuds.map((n, i) => (
            <li key={n.id}>
              <div className="flex items-baseline gap-3 border-t border-[var(--line)] py-2">
                <span className="b-mono w-24 shrink-0 text-mini libelle text-hermes-dim">{n.type}</span>
                <span translate="no" className="text-lu text-hermes-text-bright">{n.label}</span>
              </div>
              {i < chemin.aretes.length && (
                <div className="b-mono pl-[108px] text-petit text-[var(--ember)]">— {chemin.aretes[i].relation} →</div>
              )}
            </li>
          ))}
        </ol>
      ) : <p className="mt-5 text-corps text-hermes-muted">Aucun chemin sous six sauts.</p>)}
    </div>
  );
}
