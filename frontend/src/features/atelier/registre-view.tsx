"use client";

import { useMemo, useState } from "react";
import { Bouton, Etiquette, Pt } from "@/components/braise";
import { useExecutions, useExecutionAction, useExecutionStatistics, useProjects } from "@/hooks/use-api";
import { useListeExecutions, usePurgerExecutions, useSupprimerExecution } from "@/hooks/use-executions";
import { useFluxFactory, useNettoyerTravaux, useRapportFactory, useTravailFactory, useTravauxFactory } from "@/hooks/use-factory";
import { usePreferences } from "@/hooks/use-preferences";
import { nomModele, pluriel } from "@/lib/noms";
import { ExecutionViewer } from "@/features/execution-viewer/execution-viewer";
import { nomAgent, nomRole } from "./noms";
import { Deux, Repli, styles, Tableau } from "./pieces";
import { PointsDeReprise } from "./points-de-reprise";
import { dureeCourte, filtrer, friseParJour, lignesRegistre, type FiltreGenre, type FiltreVerdict, type LigneRegistre } from "./registre-modele";
import { ActionsTravail, DetailTravail, erreurTexte, PreuveDisque } from "./travail";
import { LIBELLE_VERDICT, type Verdict } from "./verdict";

const STYLE_CARRE: Record<Verdict, string> = {
  verifie: "bg-[var(--ember)]",
  partiel: "border border-[var(--ember)] bg-[linear-gradient(90deg,var(--ember)_50%,transparent_50%)]",
  contredit: "bg-hermes-alarm",
  non_mesure: "border border-hermes-text/50",
  echoue: "bg-hermes-border-bright",
};

const TEXTE_VERDICT: Record<Verdict, string> = {
  verifie: "text-[var(--ember)]", partiel: "text-hermes-text", contredit: "text-hermes-alarm", non_mesure: "text-hermes-muted", echoue: "text-hermes-muted",
};

const PAR_PAGE = 20;
const dateCourte = (ms: number) => new Date(ms).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

/** Atelier › Historique : tous les travaux passés (longs, petits, tâches du moteur), leur verdict de preuve disque, leurs
 *  exécutions et les points de reprise du dossier. Un verdict vient du disque (`changements.qualite`, `qualite` de
 *  l'exécution), jamais du texte du modèle. Les essais de banc sont cachés tant que l'opérateur ne les demande pas : le
 *  2026-12-23, ils étaient 58 sur 58. */
export function RegistreView() {
  const direct = useFluxFactory() === "open";
  const travaux = useTravauxFactory(direct);
  const missions = useListeExecutions();
  const taches = useExecutions();
  const projets = useProjects({ essais: true });
  const { projetsEssai, regler } = usePreferences();
  const [verdict, setVerdict] = useState<FiltreVerdict>("tous");
  const [genre, setGenre] = useState<FiltreGenre>("tous");
  const [recherche, setRecherche] = useState("");
  const [choisi, setChoisi] = useState<string | null>(null);
  const [montrees, setMontrees] = useState(PAR_PAGE);

  const passees = useMemo(
    () => lignesRegistre(travaux.data ?? [], missions.data ?? [], taches.data ?? [], projets.data ?? []).filter((l) => !l.vivant || l.genre === "tache"),
    [travaux.data, missions.data, taches.data, projets.data],
  );
  const essais = passees.filter((l) => l.essai).length;
  const toutes = useMemo(() => (projetsEssai ? passees : passees.filter((l) => !l.essai)), [passees, projetsEssai]);
  const visibles = useMemo(() => filtrer(toutes, verdict, genre, recherche), [toutes, verdict, genre, recherche]);
  const frise = useMemo(() => friseParJour(toutes), [toutes]);
  // Sans choix, le plus récent des travaux visibles s'ouvre : un panneau vide n'apprend rien.
  const ligne = toutes.find((l) => l.cle === choisi) ?? visibles[0] ?? null;
  const enChargement = travaux.isLoading || missions.isLoading;
  const erreur = travaux.error ?? missions.error ?? taches.error;

  return (
    <Deux>
      <section className="min-w-0 space-y-5" aria-label="Travaux passés">
        <div className="flex flex-wrap items-center gap-3">
          <label className="b-champ min-w-[200px] flex-1">
            <span aria-hidden className="text-hermes-muted">⌕</span>
            <input value={recherche} onChange={(e) => setRecherche(e.target.value)} placeholder="Chercher un travail ou un projet" aria-label="Rechercher un travail" />
          </label>
          <select className="b-champ" aria-label="Filtrer par verdict" value={verdict} onChange={(e) => setVerdict(e.target.value as FiltreVerdict)}>
            <option value="tous">Tous les verdicts</option>
            {(["verifie", "partiel", "contredit", "non_mesure", "echoue"] as Verdict[]).map((v) => (
              <option key={v} value={v}>{LIBELLE_VERDICT[v]} ({toutes.filter((l) => l.verdict === v).length})</option>
            ))}
          </select>
          <select className="b-champ" aria-label="Filtrer par genre" value={genre} onChange={(e) => setGenre(e.target.value as FiltreGenre)}>
            <option value="tous">Tous les genres</option><option value="long">Travaux longs</option>
            <option value="petit">Petits travaux</option><option value="tache">Tâches du moteur</option>
          </select>
        </div>
        {erreur != null && <p role="alert" className="text-corps text-hermes-alarm">Lecture de l&apos;historique impossible : {erreurTexte(erreur)}</p>}
        {enChargement && <p className="text-corps text-hermes-muted">Lecture de l&apos;historique…</p>}
        {!enChargement && !erreur && !visibles.length && (
          <p className="text-lu text-hermes-text">{toutes.length ? "Aucun travail ne correspond à ces filtres." : "Aucun travail passé. Un travail terminé arrive ici avec ses preuves."}</p>
        )}
        {visibles.length > 0 && (
          <Tableau nom="Historique des travaux">
            <thead>
              <tr>
                <th scope="col">Travail</th><th scope="col" className={styles.secondaire}>Projet</th><th scope="col">Verdict</th>
                <th scope="col" className={`${styles.n} ${styles.secondaire}`}>Durée</th><th scope="col" className={styles.n}>Terminé</th>
              </tr>
            </thead>
            <tbody>
              {visibles.slice(0, montrees).map((l) => (
                <tr key={l.cle} data-choisi={ligne?.cle === l.cle}>
                  <th scope="row">
                    <button type="button" className={styles.ligneBouton} aria-current={ligne?.cle === l.cle ? "true" : undefined} title={l.id} onClick={() => setChoisi(l.cle)}>
                      {l.titre} <span className="text-petit text-hermes-muted">{l.meta}</span>
                    </button>
                  </th>
                  <td className={`text-hermes-muted ${styles.secondaire}`}>{l.projet || "sans projet"}</td>
                  <td className={`whitespace-nowrap ${l.verdict ? TEXTE_VERDICT[l.verdict] : "text-hermes-muted"}`}>
                    <i className={`mr-2 inline-block h-2.5 w-2.5 ${l.verdict ? STYLE_CARRE[l.verdict] : "bg-hermes-border"}`} aria-hidden />
                    {l.verdict ? LIBELLE_VERDICT[l.verdict] : etatClair(l.etat)}
                  </td>
                  <td className={`text-hermes-muted ${styles.n} ${styles.secondaire}`}>{dureeCourte(l.dureeS)}</td>
                  <td className={`text-hermes-muted ${styles.n}`}>{l.quand ? dateCourte(l.quand) : "non mesuré"}</td>
                </tr>
              ))}
            </tbody>
          </Tableau>
        )}
        <div className="flex flex-wrap items-center gap-3">
          {visibles.length > montrees && (
            <Bouton petit onClick={() => setMontrees((n) => n + PAR_PAGE)}>Voir {Math.min(PAR_PAGE, visibles.length - montrees)} de plus</Bouton>
          )}
          {essais > 0 && (
            <Bouton petit variante="f" onClick={() => regler({ projetsEssai: !projetsEssai })}>
              {projetsEssai ? "Cacher les essais de banc" : `Montrer aussi ${pluriel(essais, "essai de banc", "essais de banc")}`}
            </Bouton>
          )}
        </div>
        <div>
          {frise.length > 0 && <Repli titre="Les derniers jours en un coup d'œil"><Frise jours={frise} onChoisir={setChoisi} choisi={choisi} /></Repli>}
          <Entretien travaux={travaux.data ?? []} inertes={(missions.data ?? []).filter((m) => !m.vivant).length}
            onSupprimees={(ids) => { if (choisi && ids.some((id) => choisi.endsWith(id))) setChoisi(null); }} />
        </div>
      </section>

      <aside className="min-w-0" aria-label="Détail du travail">
        {!ligne ? (
          <p className="text-corps leading-relaxed text-hermes-muted">Choisis un travail : ses preuves et ses points de retour s&apos;ouvrent ici.</p>
        ) : ligne.genre === "long" ? <PanneauLong key={ligne.id} id={ligne.id} direct={direct} onFerme={() => setChoisi(null)} />
          : ligne.genre === "petit" ? <PanneauPetit ligne={ligne} onFerme={() => setChoisi(null)} />
          : <PanneauTache ligne={ligne} />}
      </aside>
    </Deux>
  );
}

const ETATS_TACHE: Record<string, string> = { completed: "Terminée", failed: "Échouée", cancelled: "Annulée", running: "En cours", paused: "En pause", pending: "En attente", created: "Créée" };
const etatClair = (e: string) => ETATS_TACHE[e.toLowerCase()] ?? e;

/** Le ménage de l'historique : rare et définitif, donc replié, et chaque geste dit ce qu'il laisse. */
function Entretien({ travaux, inertes, onSupprimees }: {
  travaux: { statut: string }[]; inertes: number; onSupprimees: (ids: string[]) => void;
}) {
  const nettoyer = useNettoyerTravaux();
  const purger = usePurgerExecutions();
  const stats = useExecutionStatistics();
  const sched = stats.data?.executor_stats?.scheduler;
  const inutiles = travaux.filter((t) => t.statut === "CANCELLED" || t.statut === "FAILED").length;
  return (
    <Repli titre="Entretien">
      <div className="space-y-3">
        <p className="text-corps text-hermes-muted">Ces suppressions sont définitives. Les dossiers des projets et le journal de sécurité ne sont pas touchés.</p>
        <div className="flex flex-wrap gap-2">
          <Bouton petit disabled={!inutiles || nettoyer.isPending} onClick={() => {
            if (window.confirm(`Retirer ${pluriel(inutiles, "travail annulé ou échoué", "travaux annulés ou échoués")} de l'historique ?\nLes dossiers des projets ne sont pas touchés.`)) nettoyer.mutate(["CANCELLED", "FAILED"]);
          }}>Retirer {pluriel(inutiles, "travail annulé ou échoué", "travaux annulés ou échoués")}</Bouton>
          <Bouton petit disabled={!inertes || purger.isPending} data-testid="nettoyer-executions" onClick={() => {
            if (window.confirm(`Supprimer ${pluriel(inertes, "petit travail terminé", "petits travaux terminés")} de l'historique, étapes des travaux longs comprises ?\nCe qui est en cours reste. Les dossiers et le journal de sécurité ne sont pas touchés.`)) {
              purger.mutate(undefined, { onSuccess: (r) => onSupprimees(r.supprimees) });
            }
          }}>Supprimer {pluriel(inertes, "petit travail terminé", "petits travaux terminés")}</Bouton>
        </div>
        {(nettoyer.isError || purger.isError) && <p role="alert" className="text-corps text-hermes-alarm">{erreurTexte(nettoyer.error ?? purger.error)}</p>}
        <p className="text-petit text-hermes-muted">
          Moteur d&apos;exécution : {sched ? `${sched.running} en cours, ${sched.pending} en attente, ${sched.completed} terminées, ${sched.failed} échouées` : "non mesuré"}.
        </p>
      </div>
    </Repli>
  );
}

function Frise({ jours, onChoisir, choisi }: { jours: ReturnType<typeof friseParJour>; onChoisir: (cle: string) => void; choisi: string | null }) {
  if (!jours.length) return null;
  return (
    <div className="space-y-2">
    <div className="flex items-end gap-3 overflow-x-auto border-b border-hermes-border pb-1 pt-2" role="group" aria-label="Frise des travaux par jour">
      {jours.map((j) => (
        <div key={j.jour} className="flex min-w-[28px] flex-1 flex-col items-center gap-1">
          <div className="frise-carres flex flex-col-reverse gap-1">
            {j.carres.map((l) => (
              <button key={l.cle} type="button" onClick={() => onChoisir(l.cle)} title={`${l.titre} · ${l.verdict ? LIBELLE_VERDICT[l.verdict] : l.etat}`}
                aria-label={`${l.titre}, ${l.verdict ? LIBELLE_VERDICT[l.verdict].toLowerCase() : etatClair(l.etat)}`}
                className={`h-5 w-5 ${l.verdict ? STYLE_CARRE[l.verdict] : "bg-hermes-border"} ${choisi === l.cle ? "outline outline-1 outline-offset-2 outline-hermes-text-bright" : ""}`} />
            ))}
          </div>
          <span className="b-mono text-petit text-hermes-muted">{j.jour.slice(8)}/{j.jour.slice(5, 7)}</span>
        </div>
      ))}
    </div>
    <p className="flex flex-wrap items-center gap-x-5 gap-y-1 text-petit text-hermes-muted">
      {(["verifie", "partiel", "contredit", "non_mesure", "echoue"] as Verdict[]).map((v) => (
        <span key={v} className="inline-flex items-center gap-1.5"><i aria-hidden className={`inline-block h-2.5 w-2.5 ${STYLE_CARRE[v]}`} />{LIBELLE_VERDICT[v]}</span>
      ))}
    </p>
    </div>
  );
}

function PanneauLong({ id, direct, onFerme }: { id: string; direct: boolean; onFerme: () => void }) {
  const q = useTravailFactory(id, direct);
  const rapport = useRapportFactory(id, direct);
  const t = q.data;
  const [complet, setComplet] = useState(false);
  const roles = Object.entries(rapport.data?.cout?.par_role ?? {});
  const modeleDe = (role: string) => [...(t?.interventions ?? [])].reverse().find((i) => i.role === role && i.modele)?.modele ?? null;
  return (
    <div className="space-y-5">
      <div>
        {q.isLoading && <p className="mt-2 text-corps text-hermes-muted">Chargement…</p>}
        {q.isError && <p role="alert" className="mt-2 text-petit text-hermes-alarm">Lecture impossible : {erreurTexte(q.error)}</p>}
        {t && (
          <>
            <h3 className="text-titre text-hermes-text-bright" title={t.id}>{t.titre}</h3>
            <p className="mt-1 text-corps text-hermes-muted">
              Commencé le {dateCourte(t.cree_le * 1000)}{t.cycle > 1 ? ` · ${pluriel(t.cycle, "passage")}` : ""}{t.reprises ? ` · ${pluriel(t.reprises, "réparation")} sur ${t.max_reprises}` : ""}
            </p>
          </>
        )}
      </div>
      {t && <PreuveDisque t={t} />}
      {t && (
        <section className="space-y-2">
          <Etiquette>Étapes{rapport.data?.cout ? ` · ${pluriel(rapport.data.cout.appels, "appel")} d'outils` : ""}</Etiquette>
          {!roles.length ? <p className="text-corps text-hermes-muted">Aucune étape mesurée pour ce travail.</p> : (
            <Tableau nom="Étapes du travail">
              <thead><tr><th scope="col">Étape</th><th scope="col" className={styles.n}>Durée</th><th scope="col" className={styles.n}>Appels</th><th scope="col" className={`${styles.n} ${styles.secondaire}`}>Fenêtre</th></tr></thead>
              <tbody>
                {roles.map(([role, c]) => (
                  <tr key={role}>
                    <th scope="row" title={role}>{nomRole(role)}
                      <span className="block text-petit text-hermes-muted" title={modeleDe(role) ?? undefined}>{modeleDe(role) ? nomModele(modeleDe(role)) : "modèle non mesuré"}</span></th>
                    <td className={`${styles.n} text-hermes-muted`}>{dureeCourte(c.duree_s)}</td>
                    <td className={`${styles.n} text-hermes-muted`}>{c.appels}{c.echecs ? <span className="block text-petit text-hermes-alarm">{pluriel(c.echecs, "échec")}</span> : null}</td>
                    <td className={`${styles.n} ${styles.secondaire} text-hermes-muted`}>{c.part_de_fenetre_max ? `${Math.round(c.part_de_fenetre_max * 100)} %` : "non mesuré"}</td>
                  </tr>
                ))}
              </tbody>
            </Tableau>
          )}
        </section>
      )}
      {t?.workspace && <PointsDeReprise workspace={t.workspace} />}
      {t && <ActionsTravail t={t} apresSuppression={onFerme} />}
      <div>
        <Bouton variante="f" petit onClick={() => setComplet((c) => !c)} aria-expanded={complet}>{complet ? "Replier" : "Tout le détail"}</Bouton>
        {complet && <div className="mt-4"><DetailTravail id={id} direct={direct} avecActions={false} /></div>}
      </div>
    </div>
  );
}

function PanneauPetit({ ligne, onFerme }: { ligne: LigneRegistre; onFerme: () => void }) {
  const supprimer = useSupprimerExecution();
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <Etiquette><span title={ligne.id}>{ligne.meta === "petit" ? "Petit travail" : ligne.meta}</span></Etiquette>
        {!ligne.vivant && (
          <Bouton variante="a" petit disabled={supprimer.isPending} data-testid="supprimer-execution" onClick={() => {
            const court = ligne.titre.length > 80 ? `${ligne.titre.slice(0, 80).trimEnd()}…` : ligne.titre;
            if (window.confirm(`Supprimer « ${court} » de l'historique ?\nSon dossier et le journal de sécurité ne sont pas touchés.`)) supprimer.mutate(ligne.id, { onSuccess: onFerme });
          }}>Supprimer de l&apos;historique</Bouton>
        )}
      </div>
      {supprimer.isError && <p role="alert" className="text-petit text-hermes-alarm">{erreurTexte(supprimer.error)}</p>}
      <ExecutionViewer key={ligne.id} id={ligne.id} />
    </div>
  );
}

function PanneauTache({ ligne }: { ligne: LigneRegistre }) {
  const tous = useExecutions();
  const e = (tous.data ?? []).find((x) => x.execution_id === ligne.id);
  const action = useExecutionAction(ligne.id);
  const [erreur, setErreur] = useState<string | null>(null);
  const run = (verb: "pause" | "resume" | "cancel") => { setErreur(null); action[verb].mutate(undefined, { onError: (x) => setErreur(erreurTexte(x)) }); };
  if (!e) return <p className="text-corps text-hermes-muted">Exécution introuvable.</p>;
  return (
    <div className="space-y-4">
      <h3 className="text-titre text-hermes-text-bright" title={e.execution_id}>{e.user_goal || "Tâche sans objectif"}</h3>
      <p className="flex items-center gap-2 text-corps text-hermes-muted" title={e.mission_id || undefined}><Pt etat={e.is_active ? "v" : undefined} />Tâche du moteur · {etatClair(e.state).toLowerCase()}</p>
      {e.report && (
        <p className="text-corps text-hermes-muted">
          {e.report.completed_tasks} sur {pluriel(e.report.total_tasks, "tâche")}{e.report.failed_tasks ? ` · ${pluriel(e.report.failed_tasks, "échec")}` : ""} · {dureeCourte(e.report.duration_ms / 1000)}
          {e.report.agents_used.length ? ` · ${e.report.agents_used.map(nomAgent).join(", ")}` : ""}
        </p>
      )}
      {e.report?.errors?.length ? (
        <div className="border-l-2 border-hermes-alarm bg-hermes-alarm/5 px-3 py-2">
          <Etiquette>Pourquoi ça a échoué</Etiquette>
          {e.report.errors.map((x, i) => <p key={i} className="text-corps text-hermes-text">{x}</p>)}
        </div>
      ) : <p className="text-corps text-hermes-muted">{e.is_terminal ? "Aucune erreur." : "En cours…"}</p>}
      <div className="flex gap-2">
        {(["pause", "resume", "cancel"] as const).map((v) => (
          <Bouton key={v} petit variante={v === "cancel" ? "a" : undefined} disabled={action[v].isPending || e.is_terminal} onClick={() => run(v)}>
            {v === "pause" ? "Pause" : v === "resume" ? "Reprendre" : "Annuler"}
          </Bouton>
        ))}
      </div>
      {erreur && <p role="alert" className="text-petit text-hermes-alarm">{erreur}</p>}
    </div>
  );
}
