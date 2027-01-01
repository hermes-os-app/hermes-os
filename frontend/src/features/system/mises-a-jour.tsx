"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useCockpitStore } from "@/hooks/use-store";
import { pluriel } from "@/lib/noms";
import { PublierUneVersion } from "./publier-version";
import { majClient, type EtatComposantMaj, type OperationMaj, type VueMaj } from "@/services/client";

/** Mises à jour de Hermes OS et, chez l'auteur seulement, de ses composants (2026-10-16 ; réservées le 2026-12-31).
 *
 *  Le backend vérifie au démarrage puis toutes les 24 h ; « Rechercher »
 *  le fait tout de suite. « Mettre à jour » est refusé par le backend tant
 *  qu'un bail, une campagne ou une exécution occupe la machine — l'écran
 *  affiche ces raisons, il ne les recalcule pas. Chaque composant porte sa
 *  preuve et son retour arrière (backend/maj/). */

export const CLE_MAJ = ["maj"];

const ORDRE = ["hermes_os", "hermes_agent", "llamacpp", "strata", "graphify", "obsidian"] as const;

/** `409 Conflict: {"detail":"…"}` → « … ». */
export function messageErreur(e: unknown): string {
  const brut = e instanceof Error ? e.message : String(e);
  const json = brut.slice(brut.indexOf("{"));
  try {
    const d = JSON.parse(json);
    if (typeof d?.detail === "string") return d.detail;
  } catch { /* pas du JSON */ }
  return brut;
}

export function useMaj() {
  return useQuery({
    queryKey: CLE_MAJ,
    queryFn: majClient.etat,
    // Pendant une opération, le journal avance : on le suit de près.
    refetchInterval: (q) => ((q.state.data as VueMaj | undefined)?.operation?.statut === "en_cours" ? 3_000 : 10 * 60_000),
    retry: (n) => n < 40, // la mise à jour de Hermes OS redémarre le backend
    retryDelay: 3_000,
  });
}

/** Les composants qu'on peut mettre à jour maintenant. */
export function aMettreAJour(v: VueMaj | undefined): EtatComposantMaj[] {
  const c = v?.verification.composants ?? {};
  return ORDRE.map((id) => c[id]).filter((e): e is EtatComposantMaj => !!e && e.a_jour === false && !!e.disponible && !e.bloque && !e.annonce);
}

const NOMS: Record<(typeof ORDRE)[number], string> = { hermes_os: "Hermes OS", hermes_agent: "Hermes Agent", llamacpp: "llama.cpp", strata: "Strata", graphify: "Graphify", obsidian: "Obsidian" };
const CONSEQUENCES: Record<string, string> = {
  hermes_os: "Hermes OS redémarre, son état est sauvegardé avant (environ 9 Go, trois sauvegardes gardées)",
  hermes_agent: "les réglages de l'agent sont sauvegardés puis repris",
  llamacpp: "environ 25 min de compilation, puis un essai sur la carte avant de basculer",
  strata: "environ 8 min de compilation, puis un essai de chaque modèle avant de basculer ; les notes des bancs restent",
  graphify: "la nouvelle version refait d'abord une carte d'essai ; l'ancienne reste si elle perd du contenu",
};

const CONSEQUENCE_SIGNEE = "Hermes OS s'arrête le temps de l'installation ; tes données et tes modèles restent, et l'ancienne version revient si la nouvelle ne répond pas";
const CONSEQUENCE_EXE = "Hermes OS s'arrête 15 à 30 minutes ; tes données et tes modèles restent, et l'ancienne version revient si la nouvelle ne répond pas";

function ilYA(t?: number): string {
  if (!t) return "jamais";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 90) return "à l'instant";
  if (s < 5400) return `il y a ${Math.round(s / 60)} min`;
  if (s < 172800) return `il y a ${Math.round(s / 3600)} h`;
  return `il y a ${pluriel(Math.round(s / 86400), "jour")}`;
}

function etatDe(e: EtatComposantMaj): { mot: string; couleur: string } {
  if (e.erreur && e.a_jour !== true) return { mot: "vérification en échec", couleur: "text-[var(--alarm)]" };
  if (e.a_jour === true) return { mot: "à jour", couleur: "text-[var(--ok)]" };
  if (e.a_jour === false) return { mot: "mise à jour prête", couleur: "text-[var(--hot)]" };
  return { mot: e.verifie_le ? "version inconnue" : "pas encore vérifié", couleur: "text-hermes-muted" };
}

export function MisesAJour() {
  const qc = useQueryClient();
  const { data: v, isError, error, isLoading } = useMaj();
  const [confirmer, setConfirmer] = useState<string[] | null>(null);
  const majVue = (d: VueMaj) => qc.setQueryData(CLE_MAJ, d);
  const rechercher = useMutation({ mutationFn: () => majClient.verifier(), onSuccess: majVue });
  const appliquer = useMutation({
    mutationFn: (ids: string[]) => majClient.appliquer(ids),
    onSuccess: (d) => { setConfirmer(null); majVue(d); },
  });
  const revenir = useMutation({ mutationFn: (id: "llamacpp" | "strata") => id === "strata" ? majClient.revenirStrata() : majClient.revenirLlamacpp(), onSuccess: majVue });

  const canal = useMutation({ mutationFn: (c: "stable" | "essai") => majClient.canal(c), onSuccess: majVue });

  const op = v?.operation ?? null;
  const enCours = op?.statut === "en_cours";
  const disponibles = aMettreAJour(v);
  const bloquants = v?.bloquants ?? [];
  const peutLancer = !enCours && bloquants.length === 0;

  return (
    <div data-testid="mises-a-jour">
      <p className="text-corps text-hermes-text">
        {isLoading ? "Lecture…" : disponibles.length ? `${pluriel(disponibles.length, "mise à jour prête", "mises à jour prêtes")}.` : "Rien à installer."}
        <span className="text-hermes-muted"> Dernière recherche {ilYA(v?.verification.le)}, puis toute seule toutes les {Math.round((v?.intervalle_s ?? 86400) / 3600)} h.</span>
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Bouton variante={disponibles.length ? "p" : undefined} onClick={() => setConfirmer(disponibles.map((d) => d.id))} disabled={!peutLancer || disponibles.length === 0}
          title={bloquants.length ? bloquants.join(" ; ") : undefined}>
          Tout mettre à jour{disponibles.length ? ` (${disponibles.length})` : ""}
        </Bouton>
        <Bouton onClick={() => rechercher.mutate()} disabled={rechercher.isPending || enCours}>{rechercher.isPending ? "Recherche…" : "Chercher maintenant"}</Bouton>
      </div>
      {v?.canal && !v.source_signee && (
        <label className="mt-3 flex flex-wrap items-center gap-2 text-corps text-hermes-text">
          Versions proposées
          <select value={v.canal} disabled={canal.isPending || enCours} onChange={(e) => canal.mutate(e.target.value as "stable" | "essai")}
            className="rounded-lg border border-[var(--line)] bg-transparent px-2 py-1 text-corps text-hermes-text-bright">
            <option value="stable">stables, déjà validées</option>
            <option value="essai">d&apos;essai, plus récentes</option>
          </select>
        </label>
      )}
      {canal.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(canal.error)}</p>}
      {bloquants.length > 0 && <p className="mt-3 text-corps text-[var(--hot)]">Pas maintenant : {bloquants.join(" ; ")}.</p>}
      {rechercher.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(rechercher.error)}</p>}
      {isError && (
        <p role="status" className="mt-2 text-corps text-[var(--hot)]">
          {enCours || op ? "Hermes OS ne répond pas : il redémarre probablement pour sa mise à jour…" : messageErreur(error)}
        </p>
      )}
      {confirmer && (
        <Confirmation ids={confirmer} v={v} enCours={appliquer.isPending}
          onConfirmer={() => appliquer.mutate(confirmer)} onAnnuler={() => setConfirmer(null)} />
      )}
      {appliquer.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(appliquer.error)}</p>}

      {v?.peut_publier === false && (
        <p className="mt-3 text-corps text-hermes-muted">L&apos;agent, les moteurs et Graphify arrivent avec Hermes OS, dans les versions essayées ensemble.</p>
      )}
      <ul className="mt-4">
        {ORDRE.filter((id) => (!v?.canal && v?.peut_publier !== false) || id === "hermes_os").map((id) => {
          const e = v?.verification.composants[id];
          const resultat = op?.resultats?.[id];
          const etat = e ? etatDe(e) : { mot: "pas encore vérifié", couleur: "text-hermes-muted" };
          return (
            <li key={id} className="border-t border-[var(--line)] py-3" data-testid={`maj-${id}`}>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <div className="min-w-[200px] flex-1">
                  <p className="text-lu text-hermes-text-bright"><b className="font-medium">{e?.nom ?? NOMS[id]}</b>{" "}
                    <span className={`text-corps ${etat.couleur}`}>{op?.en_cours === id ? "installation en cours" : etat.mot}</span></p>
                  {e ? <p className="text-corps text-hermes-muted" title={`Vérifié ${ilYA(e.verifie_le)}`}>{e.installee && e.installee !== "inconnue" ? e.installee : "non mesurée"}{e.a_jour === false && e.disponible ? ` → ${e.disponible}` : ""}</p> : null}
                </div>
                {e?.a_jour === false && !e.bloque && !e.annonce && (
                  <Bouton petit onClick={() => setConfirmer([id])} disabled={!peutLancer} aria-label={`Mettre à jour ${e.nom}`}>Mettre à jour</Bouton>
                )}
                {((id === "llamacpp" && v?.llamacpp_precedent) || (id === "strata" && v?.strata_precedent)) && (
                  <Bouton petit variante="f" onClick={() => revenir.mutate(id)} disabled={!peutLancer || revenir.isPending} aria-label={`Revenir à la version précédente de ${e?.nom ?? NOMS[id]}`}>Version précédente</Bouton>
                )}
              </div>
              {e?.bloque && <p className="mt-1 text-corps text-[var(--hot)]">Bloqué : {e.bloque}</p>}
              {e?.erreur && <p className="mt-1 text-corps text-[var(--alarm)]">{e.erreur}</p>}
              {e?.details.map((d) => <p key={d} className="mt-0.5 text-corps text-hermes-muted">{d}</p>)}
              {resultat && <p className={`mt-1 text-corps ${resultat.ok ? "text-[var(--ok)]" : "text-[var(--alarm)]"}`}>{resultat.ok ? "Réussi" : "Échec"} : {resultat.message}</p>}
            </li>
          );
        })}
      </ul>
      {revenir.isError && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(revenir.error)}</p>}
      {revenir.data?.message && <p role="status" className="mt-2 text-corps text-[var(--ok)]">{revenir.data.message}</p>}
      {op && <Operation op={op} />}
      {v?.peut_publier && <PublierUneVersion />}
    </div>
  );
}

function Confirmation({ ids, v, enCours, onConfirmer, onAnnuler }: {
  ids: string[]; v: VueMaj | undefined; enCours: boolean; onConfirmer: () => void; onAnnuler: () => void;
}) {
  const c = v?.verification.composants ?? {};
  return (
    <div className="mt-4 rounded-xl border border-[color-mix(in_srgb,var(--hot)_55%,transparent)] p-4" role="dialog" aria-label="Confirmer la mise à jour">
      <p className="text-lu font-medium text-hermes-text-bright">{ids.length > 1 ? "Mettre à jour, dans cet ordre" : "Mettre à jour"}</p>
      <ul className="mt-2 space-y-2 text-corps text-hermes-muted">
        {ORDRE.filter((id) => ids.includes(id)).map((id) => (
          <li key={id}><b className="font-medium text-hermes-text-bright">{c[id]?.nom}</b> {c[id]?.installee} → {c[id]?.disponible} : {v?.source_signee ? CONSEQUENCE_SIGNEE : v?.canal ? CONSEQUENCE_EXE : CONSEQUENCES[id]}.</li>
        ))}
      </ul>
      <p className="mt-2 text-corps text-hermes-text">Ne lance ni mission ni conversation pendant ce temps. En cas d&apos;échec, chacun revient à sa version d&apos;avant.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Bouton variante="p" onClick={onConfirmer} disabled={enCours}>{enCours ? "Lancement…" : "Confirmer"}</Bouton>
        <Bouton variante="f" onClick={onAnnuler}>Annuler</Bouton>
      </div>
    </div>
  );
}

function Operation({ op }: { op: OperationMaj }) {
  const titre = op.statut === "en_cours" ? "Mise à jour en cours" : op.statut === "terminee" ? "Dernière mise à jour réussie" : "Dernière mise à jour en échec";
  const journal = [...op.journal].slice(-40);
  return (
    <section className="mt-4 border-t border-[var(--line)] pt-4">
      <h4 className="text-lu font-medium text-hermes-text-bright">{titre}</h4>
      <p className="text-corps text-hermes-muted">Lancée le {new Date(op.debut * 1000).toLocaleString("fr-FR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}</p>
      {op.redemarrage_requis && <p className="mt-2 text-corps text-[var(--hot)]">Redémarre Hermes OS pour utiliser le nouveau llama.cpp.</p>}
      <div className="b-mono mt-2 max-h-64 overflow-y-auto border border-[var(--line)] bg-hermes-bg-deep px-3 py-2 text-petit leading-relaxed text-hermes-muted" tabIndex={0} role="log" aria-label="Journal de la mise à jour" data-testid="journal-maj">
        {journal.length === 0 ? "…" : journal.map((l, i) => <div key={i}>{new Date(l.t * 1000).toLocaleTimeString("fr-FR")} {l.message}</div>)}
      </div>
    </section>
  );
}

const CLE_VU = "hermes-maj-signalees";

/** L'avis, une fois par version disponible, en une ligne en haut du Foyer. Il flottait au-dessus de toutes les
 *  pages : il cachait la carte du canevas et, sur téléphone, le bouton « + Ajouter » (2026-12-23). La pastille de
 *  Garde le rappelle ailleurs. */
export function AvisMisesAJour() {
  const { data: v } = useMaj();
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const [vues, setVues] = useState<string[]>([]);
  useEffect(() => {
    try { setVues(JSON.parse(localStorage.getItem(CLE_VU) || "[]")); } catch { setVues([]); }
  }, []);
  const c = v?.verification.composants ?? {};
  const nouvelles = ORDRE.map((id) => c[id])
    .filter((e): e is EtatComposantMaj => !!e && e.a_jour === false && !!e.disponible)
    .filter((e) => !vues.includes(`${e.id}@${e.disponible}`));
  if (!nouvelles.length || v?.operation?.statut === "en_cours") return null;
  const ecarter = () => {
    const tout = [...vues, ...nouvelles.map((e) => `${e.id}@${e.disponible}`)].slice(-30);
    setVues(tout);
    try { localStorage.setItem(CLE_VU, JSON.stringify(tout)); } catch { /* stockage indisponible */ }
  };
  return (
    <div role="status" data-testid="avis-maj" className="b-avis">
      <span className="b-point chaud" aria-hidden="true" />
      <p>
        <b>{nouvelles.length === 1 ? "Mise à jour disponible" : `${nouvelles.length} mises à jour disponibles`}</b>{" "}
        {nouvelles.map((e) => <span key={e.id}>{e.nom} {e.installee} → {e.disponible}</span>)}
      </p>
      <button onClick={() => { ecarter(); setActiveView("system", "maj"); }} className="b-bouton s">Voir</button>
      <button onClick={ecarter} className="b-bouton s f">Plus tard</button>
    </div>
  );
}
