"use client";

import { useEffect, useRef, useState } from "react";
import {
  useExperiences, useKnowledgeAction, useKnowledgeConflits, useKnowledgeSante, useMemoireAgent,
  useMemoryCycle, useMemoryGroupes, useMemoryList, useMemoryPermanent, useMemoryPromote, useMemoryStatistics,
} from "@/hooks/use-api";
import { knowledgeClient, memoryClient } from "@/services/client";
import { Bouton, Etiquette, Pt } from "@/components/braise";
import type { EpisodicMemoryRecord, Experience } from "@/types/hermes";
import { LIBELLES_MAGASIN, chiffreMagasin, nb } from "./outils";
import { ActionsMemoire } from "./actions-memoire";
import { LeconsDeLaNuit } from "@/features/conversation/propositions-correction";
import { TriGroupes } from "./tri-groupes";

/* Santé et gouvernance — le sas. Ce que l'agent retient attend en
   quarantaine ; seule la décision de l'opérateur le fait passer dans la
   mémoire permanente (promotion avec l'acteur nommé, HOS-250). La mémoire
   permanente se gouverne par les quatre gestes de la politique mémoire
   (Lot F) : modifier, confirmer, rendre obsolète, oublier. Les conflits
   d'un vault sont tranchés ici, jamais écrasés en silence. */


const LIBELLES_CONTROLE: Record<string, string> = {
  vault_hermes: "Coffre", conflits: "Conflits", erreurs: "Erreurs", dernier_job: "Dernier passage", index: "Index", contexte_agent: "Contexte de l'agent",
};

/** `partie` : la page Mémoire en couches range les décisions (quarantaine, permanente, conflits) dans « À toi de
 *  voir » et le reste dans « Sources et santé ». Sans partie, la vue entière. */
export function SanteMemoireView({ partie }: { partie?: "decisions" | "machines" } = {}) {
  const machines = partie !== "decisions";
  const decisions = partie !== "machines";
  const sante = useKnowledgeSante();
  const stats = useMemoryStatistics();
  const experiences = useExperiences();
  const liste = useMemoryList();
  const permanent = useMemoryPermanent();
  const promouvoir = useMemoryPromote();
  const groupes = useMemoryGroupes().data?.groupes ?? [];
  // Demandé une fois par navigateur : le redemander à chaque souvenir, puis à chaque visite, faisait retaper le même nom.
  const acteur = useRef("");
  useEffect(() => { acteur.current = lireActeur(); }, []);
  const [erreursPromotion, setErreursPromotion] = useState<Record<string, string>>({});
  const quarantaine = (liste.data ?? []).filter((e) => e.en_quarantaine);
  // « Permanent » est le niveau sans projet ; la quarantaine est une autre propriété (provenance). Une entrée écrite par
  // un agent et non validée est donc dans les deux listes du serveur : sans ce filtre, les 45 souvenirs en quarantaine
  // s'affichaient aussi comme mémoire permanente, avec les gestes réservés à ce qu'on a validé (constaté le 2026-10-29).
  const enQuarantaine = new Set(quarantaine.map((e) => e.id));
  // La pile ne montre que ce qui mérite d'être lu ; le reste se tranche par groupe au-dessus.
  const enLot = new Set(groupes.filter((g) => g.ecarter).flatMap((g) => g.souvenirs.map((s) => s.id)));
  const aLire = quarantaine.filter((e) => !enLot.has(e.id));
  const perm = (permanent.data ?? []).filter((e) => !enQuarantaine.has(e.id));

  // /api/v1/memory/statistics renvoie un objet imbriqué par magasin ;
  // rendre une valeur telle quelle a déjà blanchi tout le Cockpit (R-004).
  const magasins = Object.entries(stats.data ?? {})
    .filter(([k]) => k in LIBELLES_MAGASIN)
    .map(([k, v]) => ({ libelle: LIBELLES_MAGASIN[k], n: chiffreMagasin(v) }));
  const compteurs = [...magasins, { libelle: "expériences", n: experiences.data?.length ?? null }];
  const vides = compteurs.filter((m) => m.n === 0);

  const promotion = (id: string) => {
    if (!acteur.current) acteur.current = (window.prompt("Ton nom, pour signer les souvenirs que tu gardes ? Demandé une seule fois.", "") ?? "").trim();
    if (!acteur.current) return;
    retenirActeur(acteur.current);
    setErreursPromotion((p) => { const suite = { ...p }; delete suite[id]; return suite; });
    promouvoir.mutate({ id, promuPar: acteur.current }, {
      onError: (e) => setErreursPromotion((p) => ({ ...p, [id]: e instanceof Error ? e.message : "Le souvenir n'a pas pu être gardé." })),
    });
  };

  return (
    <div className="min-w-0">
      {machines && <>
      <h3 className="memoire-titre mb-3">État</h3>
      {sante.isLoading ? (
        <p className="mt-3 text-corps text-hermes-muted">Mesure de la santé…</p>
      ) : sante.isError ? (
        <p role="alert" className="mt-3 text-corps text-[var(--alarm)]">Santé illisible : {String(sante.error?.message ?? sante.error)}</p>
      ) : (
        <ul className="machine-voyants" aria-label="Contrôles de santé">
          {sante.data?.controles.map((c) => (
            <li key={c.id} title={c.detail}>
              <i className={`machine-voyant ${c.ok ? "" : "a"}`} aria-hidden />
              <span className="b-mono text-hermes-dim">{LIBELLES_CONTROLE[c.id] ?? c.id}</span>
              <span className={`b-mono ${c.ok ? "text-hermes-text-bright" : "text-[var(--hot)]"}`}>{c.ok ? "" : "à voir · "}{c.detail}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="machine-pied">
        {magasins.length === 0 && !stats.isError && <div><b className="num">—</b><span>magasins non lus</span></div>}
        {stats.isError && <div><b className="num">—</b><span>statistiques illisibles</span></div>}
        {compteurs.filter((m) => m.n !== 0).map((m) => <div key={m.libelle}><b className="num">{nb(m.n)}</b><span>{m.libelle}</span></div>)}
      </div>
      {/* Un magasin vide reste nommé (le cacher ferait croire qu'il n'existe pas), sur une ligne et non en grand zéro. */}
      {vides.length > 0 && <p className="mt-3 text-corps text-hermes-muted">Encore vides : {vides.map((m) => m.libelle.toLowerCase()).join(", ")}.</p>}
      </>}

      {decisions && <>
      <LeconsDeLaNuit />
      <TriGroupes groupes={groupes} />
      <Tri quarantaine={aLire} reste={quarantaine.length - aLire.length} perm={perm} chargementQ={liste.isLoading} chargementP={permanent.isLoading}
        erreurQ={liste.isError ? String(liste.error?.message ?? liste.error) : null}
        erreurP={permanent.isError ? String(permanent.error?.message ?? permanent.error) : null}
        erreurs={erreursPromotion} enCours={promouvoir.isPending} onPromouvoir={promotion} />
      <Conflits />
      </>}
      {machines && (
        <details className="savoir-plus">
          <summary>Les leçons des missions et ce que Hermes Agent retient de son côté</summary>
          <Experiences liste={experiences.data} chargement={experiences.isLoading} />
          <MemoireAgent />
        </details>
      )}
    </div>
  );
}

/* ── Briques ──────────────────────────────────────────────────────────── */

type Souvenir = EpisodicMemoryRecord;

const CLE_ACTEUR = "hermes-signature-memoire";
const lireActeur = () => { try { return localStorage.getItem(CLE_ACTEUR) ?? ""; } catch { return ""; } };
const retenirActeur = (nom: string) => { try { localStorage.setItem(CLE_ACTEUR, nom); } catch { /* navigation privée : redemandé */ } };

/** Le tri (refonte v2, 2026-11-14) : une décision à la fois. La carte du dessus se lit en grand ; Garder la sort de
 *  quarantaine, Plus tard passe à la suivante sans rien écrire, Écarter la périme et s'annule. La file en dessous montre
 *  tout le reste d'un coup d'œil ; le coffre, à droite, ce qui est déjà validé. */
function Tri({ quarantaine, reste, perm, chargementQ, chargementP, erreurQ, erreurP, erreurs, enCours, onPromouvoir }: {
  quarantaine: Souvenir[]; reste: number; perm: Souvenir[]; chargementQ: boolean; chargementP: boolean;
  erreurQ: string | null; erreurP: string | null; erreurs: Record<string, string>; enCours: boolean; onPromouvoir: (id: string) => void;
}) {
  const [i, setI] = useState(0);
  const [toutP, setToutP] = useState(false);
  const cycle = useMemoryCycle();
  const n = quarantaine.length;
  const k = n ? Math.min(i, n - 1) : 0;
  const e = quarantaine[k];
  const suivante = () => setI((x) => (n ? (Math.min(x, n - 1) + 1) % n : 0));
  // Écarter quittait l'écran sans retour visible : la touche X d'à côté suffisait à perdre un souvenir de vue.
  const [ecarte, setEcarte] = useState<Souvenir | null>(null);
  const ecarter = (s: Souvenir) => cycle.mutate(() => memoryClient.etat(s.id, "obsolete"), { onSuccess: () => setEcarte(s) });
  const annuler = (s: Souvenir) => cycle.mutate(() => memoryClient.etat(s.id, "actif"), { onSuccess: () => setEcarte(null) });
  const clavier = (ev: React.KeyboardEvent) => {
    if (!e || (ev.target as HTMLElement).tagName === "INPUT") return;
    const t = ev.key.toLowerCase();
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (t === "g") onPromouvoir(e.id); else if (t === "p" || ev.key === "ArrowRight") suivante();
    else if (ev.key === "ArrowLeft") setI(() => (k - 1 + n) % n); else if (t === "e") ecarter(e); else return;
    ev.preventDefault();
  };
  const longueurMax = Math.max(1, ...quarantaine.map((q) => q.content.length));
  return (
    <div id="tri" className="surface-tri">
      <section aria-label="Quarantaine" tabIndex={0} onKeyDown={clavier} className="surface-pile">
        {chargementQ ? <p className="text-corps text-hermes-muted">Lecture…</p>
          : erreurQ ? <p role="alert" className="text-corps text-[var(--alarm)]">{erreurQ}</p>
          : !e ? (
            <div className="surface-carte vide">
              <span className="tech-label">Rien à relire</span>
              <p className="mt-3 text-lu text-hermes-text">{reste > 0
                ? `Plus rien à lire un par un. ${reste} souvenir${reste > 1 ? "s" : ""} à trancher par groupe au-dessus.`
                : "Rien n'attend ton avis : aucun souvenir écrit par un agent, le web ou un dépôt."}</p>
            </div>
          ) : (
            <>
              {n > 2 && <div className="surface-carte ombre deux" aria-hidden />}
              {n > 1 && <div className="surface-carte ombre un" aria-hidden />}
              <article key={e.id} className="surface-carte">
                <span className="tech-label surface-sas">
                  Souvenir {k + 1} sur {n} · {ECRIT_PAR[e.origine ?? ""] ?? e.origine ?? "origine inconnue"} · {new Date(e.created_at).toLocaleDateString("fr-FR", { day: "numeric", month: "short" })}
                </span>
                <blockquote translate="no" className="surface-citation">{e.content}</blockquote>
                <p className="b-mono mt-3 text-mini text-hermes-dim">{[NATURE[e.type] ?? e.type, e.project_id && `projet ${e.project_id}`, !e.utilise_le && "jamais utilisé"].filter(Boolean).join(" · ")}</p>
                {erreurs[e.id] && <p role="alert" className="mt-2 text-petit text-[var(--alarm)]">{erreurs[e.id]}</p>}
                <div className="surface-actions">
                  <Bouton variante="p" disabled={enCours} aria-label="Garder" aria-keyshortcuts="g" title="Il devient permanent (touche G)" onClick={() => onPromouvoir(e.id)}><Touche mot="Garder" /></Bouton>
                  <Bouton onClick={suivante} disabled={n < 2} aria-label="Plus tard" aria-keyshortcuts="p" title="Passer au suivant sans rien décider (touche P)"><Touche mot="Plus tard" /></Bouton>
                  <Bouton variante="f" disabled={cycle.isPending} aria-label="Écarter" aria-keyshortcuts="e" title="Il ne servira plus ; le geste s'annule (touche E)" onClick={() => ecarter(e)}><Touche mot="Écarter" /></Bouton>
                </div>
              </article>
            </>
          )}
      </section>

      {ecarte && (
        <p role="status" className="flex flex-wrap items-baseline gap-x-3 text-corps text-hermes-muted" style={{ gridColumn: "1 / -1", order: 9 }}>
          Écarté : « {ecarte.content.length > 80 ? `${ecarte.content.slice(0, 79)}…` : ecarte.content} »
          <button type="button" className="b-lien" disabled={cycle.isPending} onClick={() => annuler(ecarte)}>Annuler</button>
        </p>
      )}
      <div className="surface-fleche" aria-hidden><span /><b className="tech-label">ta décision</b><span /></div>

      <section aria-label="Mémoire permanente" className="surface-coffre">
        <h3 className="memoire-titre">Mémoire permanente</h3>
        <b className="surface-nombre num">{chargementP ? "…" : perm.length}</b>
        {erreurP && <p role="alert" className="text-petit text-[var(--alarm)]">{erreurP}</p>}
        {!chargementP && !erreurP && perm.length === 0 && <p className="text-petit text-hermes-dim">Rien encore. Ce que tu gardes arrive ici.</p>}
        <div className="mt-2">
          {(toutP ? perm : perm.slice(0, 4)).map((m) => (
            <div key={m.id} className={`border-t border-[var(--line)] py-2.5 ${m.etat && m.etat !== "actif" ? "opacity-60" : ""}`}>
              <p className="text-corps text-hermes-text-bright">{m.content.length > 160 ? m.content.slice(0, 159) + "…" : m.content}</p>
              <p className="b-mono mt-1 text-mini text-hermes-dim">
                {m.type}{m.etat && m.etat !== "actif" ? ` · ${m.etat}` : ""} · {m.verifie_le ? `confirmé ${new Date(m.verifie_le).toLocaleDateString("fr-FR")}` : new Date(m.created_at).toLocaleDateString("fr-FR")}{m.origine ? ` · ${m.origine}` : ""}{m.promu_par ? ` · promu par ${m.promu_par}` : ""}
              </p>
              <div className="mt-1.5"><ActionsMemoire entree={m} /></div>
            </div>
          ))}
          {perm.length > 4 && <button type="button" className="surface-lien mt-2" onClick={() => setToutP((v) => !v)}>{toutP ? "replier" : `${perm.length - 4} autres`}</button>}
        </div>
      </section>

      {n > 1 && (
        <div className="surface-file" aria-label="La file de quarantaine">
          {quarantaine.map((q, j) => (
            <button key={q.id} type="button" title={q.content} aria-label={`Aller au souvenir ${j + 1}`} onClick={() => setI(j)}
              className={j === k ? "cur" : ""} style={{ height: `${10 + (q.content.length / longueurMax) * 34}px` }} />
          ))}
        </div>
      )}
    </div>
  );
}

const ECRIT_PAR: Record<string, string> = {
  humain: "écrit par toi", systeme: "observé par Hermes", agent: "retenu par l'agent", web: "lu sur le web", depot: "lu dans un dépôt",
  outil: "rendu par un outil", document: "lu dans un document", inconnue: "origine inconnue",
};
const NATURE: Record<string, string> = { fait: "fait", preference: "préférence", decision: "décision", consigne: "consigne", lecon: "leçon", projet: "projet" };

/** La première lettre du geste est sa touche : elle est soulignée, plus de « P · L · X » à déchiffrer. */
function Touche({ mot }: { mot: string }) { return <span><u className="underline-offset-4">{mot[0]}</u>{mot.slice(1)}</span>; }

/** Un conflit est une note du vault Hermes OS modifiée à la main : Hermes OS
 *  ne l'a pas écrasée et a déposé son rendu à côté (`.hos-nouveau.md`).
 *  C'est l'opérateur qui tranche. */
function Conflits() {
  const conflits = useKnowledgeConflits();
  const action = useKnowledgeAction();
  const [erreur, setErreur] = useState<string | null>(null);
  const notes = conflits.data?.notes ?? [];
  const resoudre = (hosId: string, choix: "garder" | "prendre" | "reactiver") => {
    setErreur(null);
    action.mutate(() => knowledgeClient.resoudre(hosId, choix), {
      onError: (e) => setErreur(e instanceof Error ? e.message : "Résolution refusée"),
    });
  };
  return (
    <section className="mt-10 border-t border-[var(--line)] pt-4" aria-label="Conflits et notes écartées">
      {conflits.isError ? (
        <p role="alert" className="text-corps text-[var(--alarm)]">Conflits illisibles : {String(conflits.error?.message ?? conflits.error)}</p>
      ) : notes.length === 0 ? (
        <p className="text-corps text-hermes-dim">
          Conflits et notes écartées : <b className="font-medium text-hermes-text-bright">{conflits.isLoading ? "lecture…" : "aucune"}</b>. Une note modifiée à la main n&apos;est jamais écrasée en silence :
          « Garder ma version » ou « Réactiver » apparaissent ici.
        </p>
      ) : (
        <>
          <Etiquette>Conflits et notes écartées · {notes.length} — jamais écrasées en silence</Etiquette>
          <div className="mt-2">
            {notes.map((n) => (
              <div key={n.hos_id} data-testid="conflit-knowledge" className="border-t border-[var(--line)] py-3 text-corps">
                <div className="flex items-center gap-3">
                  <Pt etat={n.statut === "erreur" ? "a" : n.statut === "conflit" ? "v" : undefined} />
                  <span className="b-mono text-petit text-hermes-muted">{n.statut}</span>
                  <span translate="no" className="min-w-0 flex-1 truncate text-hermes-text-bright">{n.titre}</span>
                  {n.statut === "conflit" && (
                    <>
                      <Bouton petit disabled={action.isPending} onClick={() => resoudre(n.hos_id, "garder")}>Garder ma version</Bouton>
                      <Bouton petit variante="a" disabled={action.isPending}
                        onClick={() => { if (window.confirm("Remplacer la note par le rendu de Hermes OS ? Tes modifications seront perdues.")) resoudre(n.hos_id, "prendre"); }}>
                        Prendre le rendu Hermes OS</Bouton>
                    </>
                  )}
                  {n.statut === "ignoree" && (
                    <Bouton petit disabled={action.isPending} onClick={() => resoudre(n.hos_id, "reactiver")}>Réactiver</Bouton>
                  )}
                </div>
                <div className="b-mono mt-1 pl-5 text-petit text-hermes-dim">{n.chemin}{n.erreur ? ` — ${n.erreur}` : ""}</div>
              </div>
            ))}
          </div>
        </>
      )}
      {erreur && <p role="alert" className="b-mono mt-2 text-petit text-[var(--alarm)]">{erreur}</p>}
    </section>
  );
}

/** Les leçons des missions : repliées, parce que la maquette les résume en
 *  une phrase tant qu'il n'y en a pas. */
function Experiences({ liste, chargement }: { liste: Experience[] | undefined; chargement: boolean }) {
  if (chargement || !liste || liste.length === 0) return null;
  return (
    <details className="mt-6 border-t border-[var(--line)] pt-3">
      <summary className="b-etiquette cursor-pointer">Expériences · {liste.length} leçon(s) retenue(s)</summary>
      <div className="mt-2 max-h-[340px] overflow-y-auto">
        {liste.slice(0, 20).map((x) => (
          <div key={x.id} className="border-t border-[var(--line)] py-2">
            <div className="flex items-center gap-3 text-petit">
              <span className={`b-mono ${x.success ? "text-[var(--ok)]" : "text-[var(--alarm)]"}`}>{x.success ? "SUCCÈS" : "ÉCHEC"}</span>
              <span className="b-mono min-w-0 flex-1 truncate text-hermes-dim">{x.pattern}</span>
              <span className="b-mono text-hermes-muted">{(x.confidence * 100).toFixed(0)} %</span>
            </div>
            <ul className="mt-1 list-inside list-disc text-petit text-hermes-muted">
              {x.learnings?.slice(0, 3).map((l, i) => <li key={i} className="truncate">{l}</li>)}
            </ul>
          </div>
        ))}
      </div>
    </details>
  );
}

/** Lot F, item 39 — ce que Hermes Agent retient de son côté. En lecture
 *  seule : c'est son magasin, qu'il réécrit lui-même. */
function MemoireAgent() {
  const agent = useMemoireAgent();
  const cibles = Object.entries(agent.data?.cibles ?? {});
  const total = cibles.reduce((n, [, c]) => n + c.entrees.length, 0);
  return (
    <details className="mt-4 border-t border-[var(--line)] pt-3">
      <summary className="b-etiquette cursor-pointer">
        Ce que Hermes Agent retient · {agent.isLoading ? "lecture…" : agent.isError ? "illisible" : `${total} entrée(s)`} · lecture seule
      </summary>
      <div className="mt-2">
        {agent.isError ? (
          <p role="alert" className="text-petit text-[var(--alarm)]">{String(agent.error?.message ?? agent.error)}</p>
        ) : total === 0 ? (
          <p className="text-petit text-hermes-muted">Hermes Agent n&apos;a encore rien retenu de son côté (MEMORY.md et USER.md vides ou absents).</p>
        ) : (
          <div className="flex max-h-[320px] flex-col gap-3 overflow-y-auto">
            {cibles.map(([cible, c]) => c.entrees.length > 0 && (
              <div key={cible}>
                <Etiquette>{cible === "utilisateur" ? "Sur toi" : "Notes de l'agent"} · {c.fichier}</Etiquette>
                {c.entrees.map((e) => (
                  <p key={e.index} translate="no" className="mt-1.5 whitespace-pre-wrap border-t border-[var(--line)] pt-1.5 text-petit text-hermes-text">{e.texte}</p>
                ))}
              </div>
            ))}
          </div>
        )}
        <p className="b-mono mt-2 text-petit text-hermes-dim">{agent.data?.dossier ?? "~/.hermes/memories"}</p>
      </div>
    </details>
  );
}
