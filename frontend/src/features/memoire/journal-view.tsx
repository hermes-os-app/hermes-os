"use client";

import { useMemo, useState } from "react";
import { useKnowledgeActivite, useKnowledgeEtat } from "@/hooks/use-api";
import { knowledgeClient } from "@/services/client";
import { Bouton, Champ } from "@/components/braise";
import type { NoteKnowledge } from "@/types/hermes";
import { LIBELLES_FAMILLE, instantNote, lienObsidian } from "./outils";

/* Journal d'activité, refonte v2 (2026-11-14) : un récit plutôt qu'un tableau.

   Les sédiments : une colonne par tranche de 2 h sur 48 h, empilée par
   famille ; un clic sur une colonne en fait la fenêtre, un clic sur une
   famille la filtre. Le récit : les notes regroupées en épisodes — les
   étapes d'une même mission (« [CODE_REVIEW] API de notes… ») forment un
   épisode, les alertes répétitives de l'évolution (« Agent avg duration
   high: 596475ms ») sont repliées en une ligne comptée. Rien n'est perdu :
   chaque note reste lisible depuis le disque. Les 150 dernières notes
   seulement : si elles ne couvrent pas 48 h, le journal le dit. */

const FAMILLES = ["missions", "decisions", "projets", "conversations", "benchmarks", "objectifs", "evolution", "journal"];
const TEINTE: Record<string, string> = {
  missions: "var(--ember)", decisions: "var(--hermes-gold)", projets: "var(--hermes-text-bright)",
  conversations: "color-mix(in srgb, var(--hermes-gold) 45%, var(--hermes-text-bright))",
  benchmarks: "color-mix(in srgb, var(--ember) 50%, var(--hermes-gold))", objectifs: "color-mix(in srgb, var(--hermes-gold) 60%, var(--line-2))",
  evolution: "var(--cendre-2)", journal: "var(--hermes-dim)",
};
const H48 = 48 * 3_600_000;
const TRANCHE = 2 * 3_600_000;
const STATUT: Record<NoteKnowledge["statut"], string> = { a_jour: "à jour", conflit: "conflit", erreur: "erreur", ignoree: "écartée" };
/** Les étapes qui disent qu'une mission a coincé. */
const ACCROCS = new Set(["FAILURE_DIAGNOSIS", "TARGETED_REPAIR", "EVIDENCE_AUDIT"]);

type Datee = NoteKnowledge & { t: number | null };
type Episode =
  | { genre: "mission"; cle: string; titre: string; notes: Datee[]; debut: number | null; fin: number | null }
  | { genre: "note"; cle: string; note: Datee; /** Notes voisines de même titre, celle-ci comprise. */ semblables: Datee[] };

/** Regroupe les notes (de la plus récente à la plus ancienne) en épisodes et en bruit replié. */
export function raconter(notes: NoteKnowledge[]): { episodes: Episode[]; bruit: { motif: string; notes: Datee[] }[] } {
  const missions = new Map<string, Episode & { genre: "mission" }>();
  const bruit = new Map<string, Datee[]>();
  const episodes: Episode[] = [];
  for (const n of notes) {
    const i = instantNote(n.maj_source);
    const d: Datee = { ...n, t: i ? i.t : null };
    const etape = /^\[([A-Z_]+)\]\s*(.+)$/.exec(n.titre);
    const alerte = n.famille === "evolution" ? /^(Agent [a-z ]+?(?:high|low))\s*:/i.exec(n.titre) : null;
    if (etape && n.famille === "missions") {
      const cle = `mission:${etape[2]}`;
      let e = missions.get(cle);
      if (!e) { e = { genre: "mission", cle, titre: etape[2], notes: [], debut: d.t, fin: d.t }; missions.set(cle, e); episodes.push(e); }
      e.notes.push(d);
      if (d.t !== null) { e.debut = Math.min(e.debut ?? d.t, d.t); e.fin = Math.max(e.fin ?? d.t, d.t); }
    } else if (alerte) {
      const l = bruit.get(alerte[1]) ?? [];
      l.push(d); bruit.set(alerte[1], l);
    } else {
      // Une même question relancée vingt fois de suite (un banc, un contrôle) tient en une ligne, comptée.
      const der = episodes[episodes.length - 1];
      if (der?.genre === "note" && der.note.titre === d.titre && der.note.famille === d.famille) der.semblables.push(d);
      else episodes.push({ genre: "note", cle: n.hos_id, note: d, semblables: [d] });
    }
  }
  return { episodes, bruit: [...bruit.entries()].map(([motif, l]) => ({ motif, notes: l })).sort((a, b) => b.notes.length - a.notes.length) };
}

/** Étapes consécutives identiques fusionnées : « build ×6 ». */
function etapes(notes: Datee[]): { role: string; notes: Datee[] }[] {
  const chrono = [...notes].sort((a, b) => (a.t ?? 0) - (b.t ?? 0));
  const out: { role: string; notes: Datee[] }[] = [];
  for (const n of chrono) {
    const role = /^\[([A-Z_]+)\]/.exec(n.titre)?.[1] ?? "?";
    const der = out[out.length - 1];
    if (der && der.role === role) der.notes.push(n); else out.push({ role, notes: [n] });
  }
  return out;
}

const heure = (t: number | null) => (t === null ? "—" : new Date(t).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }));

export function JournalView() {
  const [famille, setFamille] = useState<string | null>(null);
  const [filtre, setFiltre] = useState("");
  const [fenetre, setFenetre] = useState<[number, number] | null>(null);
  const [bruitOuvert, setBruitOuvert] = useState<string | null>(null);
  const activite = useKnowledgeActivite(famille ?? undefined);
  const toutes = useKnowledgeActivite(undefined);
  const totaux = useKnowledgeEtat().data?.notes.par_famille ?? {};
  const racine = activite.data?.vault.chemin;
  const maintenant = useMemo(() => Date.now(), [toutes.dataUpdatedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const notes = (activite.data?.notes ?? []).filter((n) => {
    if (filtre && !`${n.titre} ${n.hos_id} ${n.projet}`.toLowerCase().includes(filtre.toLowerCase())) return false;
    if (fenetre) {
      const i = instantNote(n.maj_source);
      if (!i) return false;
      const fin = i.avecHeure ? i.t : i.t + 86_400_000;
      if (fin < fenetre[0] || i.t > fenetre[1]) return false;
    }
    return true;
  });
  const recit = useMemo(() => raconter(notes), [notes]);

  // L'aperçu lit le disque, pas le journal : une note retouchée à la main
  // s'y montre telle quelle, et une note supprimée se dit absente.
  const [apercu, setApercu] = useState<{ hos_id: string; titre: string; texte: string; lien: string | null } | null>(null);
  const lire = (n: NoteKnowledge) => {
    const lien = lienObsidian(n.chemin, racine);
    knowledgeClient.note(n.hos_id)
      .then((r) => setApercu({ hos_id: n.hos_id, titre: n.titre, texte: r.present ? r.contenu : "(note absente du coffre)", lien }))
      .catch((e) => setApercu({ hos_id: n.hos_id, titre: n.titre, texte: e instanceof Error ? e.message : "lecture refusée", lien }));
  };

  return (
    <div className="journal min-w-0">
      <Sediments notes={toutes.data?.notes ?? []} maintenant={maintenant} famille={famille} onFamille={setFamille}
        totaux={totaux} fenetre={fenetre} onFenetre={setFenetre} chargement={toutes.isLoading} erreur={toutes.isError} />

      <div className="mt-8 flex flex-wrap items-center gap-4">
        <Champ className="w-[340px]">
          <span className="text-hermes-dim">›</span>
          <input value={filtre} onChange={(e) => setFiltre(e.target.value)} aria-label="Filtrer les notes"
            placeholder="Filtrer par titre, identifiant, projet…" />
        </Champ>
        {(fenetre || famille) && <button type="button" className="surface-lien" onClick={() => { setFenetre(null); setFamille(null); }}>tout le récit</button>}
        <span className="b-mono ml-auto text-petit text-hermes-dim">
          {notes.length} notes, {recit.episodes.length} épisodes · coffre {activite.data?.vault.nom ?? "Hermes OS"}
        </span>
      </div>

      <div className={`mt-6 grid gap-10 ${apercu ? "xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]" : ""}`}>
        <div className="min-w-0">
          {activite.isLoading ? (
            <p className="text-corps text-hermes-muted">Lecture du journal…</p>
          ) : activite.isError ? (
            <p role="alert" className="text-corps text-[var(--alarm)]">Journal illisible : {String(activite.error?.message ?? activite.error)}</p>
          ) : notes.length === 0 ? (
            <p className="text-corps text-hermes-muted">
              {(activite.data?.notes.length ?? 0) === 0
                ? "Aucune note exportée. Lance un export depuis « Sources et santé »."
                : "Aucune note ne correspond à ce filtre ou à cette fenêtre."}
            </p>
          ) : (
            <ol className="journal-recit" aria-label="Notes du journal">
              {recit.episodes.map((e) => e.genre === "mission" ? (
                <li key={e.cle} style={{ ["--teinte" as string]: TEINTE.missions }}>
                  <span className="b-mono text-mini text-hermes-dim">{heure(e.debut)}{e.fin !== e.debut ? ` → ${heure(e.fin).split(" ").pop()}` : ""} · mission · {e.notes.length} étape(s)</span>
                  <h4 translate="no">{e.titre}</h4>
                  <div className="journal-etapes">
                    {etapes(e.notes).slice(0, 14).map((x, k) => (
                      <button key={k} type="button" aria-label={`Lire ${x.notes[x.notes.length - 1].titre}`} onClick={() => lire(x.notes[x.notes.length - 1])}
                        className={ACCROCS.has(x.role) ? "accroc" : ""}>
                        {x.role.toLowerCase().replace(/_/g, " ")}{x.notes.length > 1 ? ` ×${x.notes.length}` : ""}
                      </button>
                    ))}
                    {etapes(e.notes).length > 14 && <span className="b-mono self-center text-mini text-hermes-dim">+{etapes(e.notes).length - 14} étapes</span>}
                  </div>
                </li>
              ) : (
                <li key={e.cle} style={{ ["--teinte" as string]: TEINTE[e.note.famille] ?? "var(--hermes-dim)" }}>
                  <span className="b-mono text-mini text-hermes-dim">{heure(e.note.t)} · {(LIBELLES_FAMILLE[e.note.famille] ?? e.note.famille).toLowerCase()} · {e.note.nature}{e.note.statut !== "a_jour" ? ` · ${STATUT[e.note.statut]}` : ""}</span>
                  <h4>
                    <button type="button" aria-label={`Lire ${e.note.titre}`} onClick={() => lire(e.note)} className="text-left hover:text-[var(--ember)]">{e.note.titre}</button>
                    {e.semblables.length > 1 && <span className="ml-2 text-petit font-normal text-hermes-muted">{e.semblables.length} fois de suite, depuis {heure(e.semblables[e.semblables.length - 1].t)}</span>}
                  </h4>
                </li>
              ))}
              {recit.bruit.map((b) => (
                <li key={b.motif} className="journal-bruit" style={{ ["--teinte" as string]: TEINTE.evolution }}>
                  <button type="button" onClick={() => setBruitOuvert((x) => (x === b.motif ? null : b.motif))} className="text-left">
                    <b className="num text-hermes-text">{b.notes.length}</b> alertes « {b.motif} » repliées
                    <span className="ml-2 text-[var(--ember)]">{bruitOuvert === b.motif ? "replier" : "déplier"}</span>
                  </button>
                  {bruitOuvert === b.motif && (
                    <div className="journal-etapes mt-2">
                      {b.notes.map((n) => (
                        <button key={n.hos_id} type="button" aria-label={`Lire ${n.titre}`} onClick={() => lire(n)}>{heure(n.t).split(" ").pop()} · {n.titre.split(":").pop()?.trim()}</button>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>

        {apercu && (
          <section className="journal-apercu">
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <h3 translate="no" className="text-[16px] font-medium text-hermes-text-bright">{apercu.titre}</h3>
                <span className="b-mono text-petit text-hermes-dim">{apercu.hos_id}</span>
              </div>
              <div className="flex shrink-0 gap-2">
                {apercu.lien && <a href={apercu.lien} className="neural-puce">Obsidian</a>}
                <Bouton petit variante="f" onClick={() => setApercu(null)}>Fermer</Bouton>
              </div>
            </div>
            <pre translate="no" data-testid="apercu-note" className="b-mono mt-3 max-h-[560px] overflow-auto whitespace-pre-wrap text-petit leading-relaxed text-hermes-muted">
              {apercu.texte}
            </pre>
          </section>
        )}
      </div>
    </div>
  );
}

/* ── Sédiments : 24 colonnes de 2 h, empilées par famille ─────────────── */

function Sediments({ notes, maintenant, famille, onFamille, totaux, fenetre, onFenetre, chargement, erreur }: {
  notes: NoteKnowledge[]; maintenant: number; famille: string | null; onFamille: (f: string | null) => void;
  totaux: Record<string, number>; fenetre: [number, number] | null; onFenetre: (f: [number, number] | null) => void;
  chargement: boolean; erreur: boolean;
}) {
  const debut = maintenant - H48;
  const colonnes = useMemo(() => {
    const c = Array.from({ length: H48 / TRANCHE }, (_, k) => ({ t0: debut + k * TRANCHE, par: {} as Record<string, number>, n: 0 }));
    for (const n of notes) {
      const i = instantNote(n.maj_source);
      if (!i || i.t < debut || i.t > maintenant) continue;
      const k = Math.min(c.length - 1, Math.floor((i.t - debut) / TRANCHE));
      c[k].par[n.famille] = (c[k].par[n.famille] ?? 0) + 1; c[k].n++;
    }
    return c;
  }, [notes, debut, maintenant]);
  const max = Math.max(1, ...colonnes.map((c) => c.n));
  const plusAncienne = notes.map((n) => instantNote(n.maj_source)?.t).filter((t): t is number => typeof t === "number").reduce((m, t) => Math.min(m, t), Infinity);
  const tronquee = notes.length > 0 && Number.isFinite(plusAncienne) && plusAncienne > debut;
  if (chargement) return <p className="text-corps text-hermes-muted">Lecture de la frise…</p>;
  if (erreur) return <p role="alert" className="text-corps text-[var(--alarm)]">Frise illisible : le journal n&apos;a pas répondu.</p>;
  return (
    <div data-testid="frise">
      <div className="journal-sediments" aria-label="Fenêtre de la frise">
        {colonnes.map((c) => {
          const on = fenetre && fenetre[0] === c.t0;
          return (
            <button key={c.t0} type="button" title={`${heure(c.t0)} · ${c.n} note(s)`} aria-pressed={!!on}
              onClick={() => onFenetre(on ? null : [c.t0, c.t0 + TRANCHE])} className={on ? "on" : ""}>
              {FAMILLES.map((f) => c.par[f] ? (
                <i key={f} style={{ height: `${(c.par[f] / max) * 100}%`, background: TEINTE[f], opacity: famille && famille !== f ? 0.2 : 1 }} />
              ) : null)}
            </button>
          );
        })}
      </div>
      <div className="journal-axe b-mono">
        {[0, 12, 24, 36, 48].map((h) => <span key={h}>{h === 48 ? "maintenant" : heure(debut + h * 3_600_000).split(" ").slice(0, 2).join(" ") + " " + new Date(debut + h * 3_600_000).getHours() + " h"}</span>)}
      </div>
      <div className="journal-legende">
        {FAMILLES.map((f) => (
          <button key={f} type="button" aria-pressed={famille === f} onClick={() => onFamille(famille === f ? null : f)}
            className={famille && famille !== f ? "off" : ""}>
            <i style={{ background: TEINTE[f] }} />{(LIBELLES_FAMILLE[f] ?? f).toLowerCase()} <span className="num">{totaux[f] ?? 0}</span>
          </button>
        ))}
      </div>
      {tronquee && <p className="b-mono mt-2 text-mini text-hermes-dim">Les 150 dernières notes lues remontent au {heure(plusAncienne)} : avant, la frise est incomplète.</p>}
    </div>
  );
}
