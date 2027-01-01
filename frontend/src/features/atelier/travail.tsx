"use client";

import { useState, type ReactNode } from "react";
import { Bouton, Etiquette, Pt } from "@/components/braise";
import { useEnFaireUneCompetence } from "@/features/arsenal/capacites-brouillons";
import { ouvrirNouvelle } from "@/components/palette-elements";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele, pluriel } from "@/lib/noms";
import {
  useAnnulerTravail, useDebloquerTravail, useDemarrerTravail, usePauserTravail, useRapportFactory,
  useReprendreTravail, useRelireApprobation, useSupprimerTravail, useTravailFactory,
} from "@/hooks/use-factory";
import type { DetailTravailFactory, InterventionFactory, TravailFactory } from "@/services/client";
import {
  actionsPermises, duree, estTerminal, jaugeFenetre, libellePanne, LIBELLE_CONDITION, LIBELLE_ETAT,
  LIBELLE_ORIGINE, resumeActivite,
} from "@/features/factory/modele";
import { attendLePlan, raisonDeBlocage } from "./blocage";
import { nomRole, phraseClaire } from "./noms";
import { Repli, Tableau, styles } from "./pieces";
import { BilanCourt, Captures, ContinuerTravail, ParlerAuTravail, PlanAValider } from "./pilotage";
import { compteChangements } from "./verdict";

export function erreurTexte(e: unknown): string {
  return e instanceof Error ? e.message : String(e ?? "");
}

/** La cause d'un arrêt, dite en clair : une attente n'est pas un échec. Le texte brut reste dans « Détails ». */
export function causeDe(t: TravailFactory): string | null {
  if (t.statut === "BLOCKED") return raisonDeBlocage(t);
  if (t.statut === "WAITING_APPROVAL") return "Il attend ton accord : la demande est dans la Garde.";
  if (attendLePlan(t)) return raisonDeBlocage(t);
  if (t.statut === "PAUSED") return "Tu l'as suspendu. Il reprendra à l'étape où il s'est arrêté.";
  return null;
}

const VERDICTS: Record<string, string> = { PASS: "favorable", CHANGES: "à corriger", FAIL: "défavorable", INVALIDE: "avis illisible" };
const STATUTS_ROLE: Record<string, string> = {
  en_cours: "en cours", termine: "terminée", terminee: "terminée", ok: "terminée", erreur: "en erreur", reporte: "avis repris", non_applicable: "sans objet",
  interrompu: "interrompue",
};
const issueClaire = (i: string) => (LIBELLE_ETAT[i as keyof typeof LIBELLE_ETAT] ?? VERDICTS[i] ?? i).toLowerCase();

/** La preuve disque d'un travail : ce que le workspace montre, avant ce que le modèle a rapporté. */
export function PreuveDisque({ t }: { t: TravailFactory }) {
  const c = compteChangements(t);
  const ch = t.changements;
  if (!ch || !c) {
    return <p className="text-corps text-hermes-muted">Aucun changement relevé sur le disque pour l&apos;instant.</p>;
  }
  const n = c.crees + c.modifies + c.supprimes;
  const mauvaise = ch.qualite === "contredite" || !!ch.echec || (ch.qualite !== "verifiee" && n === 0);
  return (
    <div className={`border-l-2 px-3 py-2 b-mono text-petit leading-relaxed ${mauvaise ? "border-hermes-alarm bg-hermes-alarm/5" : "border-[var(--ember)] bg-[color-mix(in_srgb,var(--ember)_6%,transparent)]"}`}>
      <p className={mauvaise ? "text-hermes-alarm" : "text-hermes-text"}>
        {n === 0 ? "Aucun fichier modifié sur le disque" : `Sur le disque : ${[
          c.crees && pluriel(c.crees, "fichier créé", "fichiers créés"), c.modifies && `${c.modifies} modifié${c.modifies > 1 ? "s" : ""}`,
          c.supprimes && `${c.supprimes} supprimé${c.supprimes > 1 ? "s" : ""}`].filter(Boolean).join(", ")}`}
        {ch.echec ? ` · ${ch.echec}` : ""}
      </p>
      {t.decision?.conditions && (
        <p className="text-hermes-muted">Contrôle qualité : {issueClaire(t.decision.issue)}</p>
      )}
    </div>
  );
}

/** Les gestes que l'état du travail permet. Mêmes mutations et mêmes invalidations que l'ancienne Factory ; le serveur
 *  revérifie chaque transition. */
export function ActionsTravail({ t, onDetail, apresSuppression }: {
  t: TravailFactory;
  onDetail?: () => void;
  apresSuppression?: () => void;
}) {
  const demarrer = useDemarrerTravail();
  const annuler = useAnnulerTravail();
  const supprimer = useSupprimerTravail();
  const debloquer = useDebloquerTravail();
  const pauser = usePauserTravail();
  const reprendre = useReprendreTravail();
  const relire = useRelireApprobation();
  const competence = useEnFaireUneCompetence();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  const [note, setNote] = useState("");
  const [sansChat, setSansChat] = useState(false);
  const a = actionsPermises(t);
  const erreur = [demarrer, annuler, supprimer, debloquer, relire, pauser, reprendre, competence].find((m) => m.isError)?.error;
  return (
    <div className="space-y-2">
      {a.includes("debloquer") && (
        <label className="b-champ">
          <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Une consigne pour la reprise (facultatif)" aria-label="Note pour la reprise" />
        </label>
      )}
      <div className="flex flex-wrap gap-2">
        {a.includes("debloquer") && <Bouton variante="p" petit onClick={() => debloquer.mutate({ id: t.id, note })}>Débloquer</Bouton>}
        {a.includes("demarrer") && <Bouton variante="p" petit onClick={() => demarrer.mutate(t.id)}>Reprendre le déroulement</Bouton>}
        {a.includes("reprendre") && attendLePlan(t) && onDetail && <Bouton variante="p" petit onClick={onDetail}>Voir son plan</Bouton>}
        {a.includes("reprendre") && !attendLePlan(t) && <Bouton variante="p" petit onClick={() => reprendre.mutate(t.id)}>Reprendre</Bouton>}
        {a.includes("pauser") && <Bouton petit onClick={() => pauser.mutate(t.id)}>Suspendre</Bouton>}
        {a.includes("approbation") && <Bouton petit onClick={() => relire.mutate(t.id)}>Vérifier la décision d&apos;Aegis</Bouton>}
        {t.statut === "COMPLETED" && t.changements?.qualite === "verifiee" && (competence.isSuccess
          ? <Bouton petit variante="p" onClick={() => ouvrir("skills")}>Relire la compétence</Bouton>
          : <Bouton petit disabled={competence.isPending} onClick={() => competence.mutate({ genre: "travail", source: t.id })}>{competence.isPending ? "Écriture…" : "En faire une compétence"}</Bouton>)}
        {t.statut === "COMPLETED" && t.projet_id && <Bouton petit onClick={() => void ouvrirNouvelle({ projet: t.projet_id, texte: "/securite" }).catch(() => setSansChat(true))}>Contrôler la sécurité</Bouton>}
        {onDetail && <Bouton petit variante="f" onClick={onDetail}>Détails</Bouton>}
        {a.includes("annuler") && (
          <Bouton petit variante="f" onClick={() => annuler.mutate(t.id)}>Annuler</Bouton>
        )}
        {a.includes("supprimer") && (
          <Bouton petit variante="a" onClick={() => {
            if (window.confirm(`Supprimer « ${t.titre} » de la liste ?\nSon dossier n'est pas touché.`)) {
              supprimer.mutate(t.id, { onSuccess: apresSuppression });
            }
          }}>Supprimer de la liste</Bouton>
        )}
      </div>
      {sansChat && <p role="alert" className="text-petit text-hermes-alarm">Le chat n&apos;a pas pu s&apos;ouvrir. Réessaie dans un instant.</p>}
      {erreur != null && <p role="alert" className="text-petit text-hermes-alarm">{erreurTexte(erreur)}</p>}
    </div>
  );
}

function Section({ titre, children }: { titre: string; children: ReactNode }) {
  return (
    <section className="space-y-1.5">
      <Etiquette>{titre}</Etiquette>
      {children}
    </section>
  );
}

/** Tout ce que la Factory sait d'un travail : décision, plan, changements, interventions des rôles, coût, historique. */
export function DetailTravail({ id, direct, avecActions = true }: { id: string; direct: boolean; avecActions?: boolean }) {
  const q = useTravailFactory(id, direct);
  const t = q.data;
  return (
    <div className="space-y-5 text-petit" aria-label="Détail du travail">
      {q.isLoading && <p className="text-hermes-muted">Chargement du travail…</p>}
      {q.isError && <p role="alert" className="text-hermes-alarm">Lecture du travail impossible : {erreurTexte(q.error)}</p>}
      {t && (
        <>
          <div className="flex flex-wrap items-center gap-2 b-mono text-petit text-hermes-muted">
            <Pt etat={t.en_cours ? "v" : t.statut === "BLOCKED" ? "a" : t.statut === "COMPLETED" ? "o" : undefined} />
            <span className="text-hermes-text-bright">{LIBELLE_ETAT[t.statut]}</span>
            {t.cycle > 1 && <span>{pluriel(t.cycle, "passage")}</span>}
            {t.reprises > 0 && <span>{pluriel(t.reprises, "réparation")} sur {t.max_reprises}</span>}
          </div>
          {causeDe(t) && <p className={t.statut === "BLOCKED" ? "text-hermes-alarm" : "text-hermes-gold"}>{causeDe(t)}</p>}
          {avecActions && <ActionsTravail t={t} />}
          <PlanAValider key={`${t.id}:${t.version}`} t={t} />
          <ParlerAuTravail t={t} />
          <BilanCourt t={t} />
          <Captures t={t} />
          <ContinuerTravail t={t} />
          <Decision t={t} />
          <Section titre="Demande"><p className="whitespace-pre-wrap text-hermes-text">{t.demande}</p></Section>
          {!!t.criteres?.length && (
            <Section titre="Critères d'acceptation"><ul className="list-disc pl-4">{t.criteres.map((c) => <li key={c}>{c}</li>)}</ul></Section>
          )}
          {!!t.plan?.length && !attendLePlan(t) && (
            <Section titre="Plan">
              <ol className="list-decimal pl-4">
                {t.plan.map((p) => <li key={p.id}>{p.titre}{p.depend_de.length ? ` (après ${p.depend_de.join(", ")})` : ""}</li>)}
              </ol>
            </Section>
          )}
          <Changements t={t} />
          <Interventions liste={t.interventions} />
          <Bilan id={t.id} direct={direct} />
          <Historique t={t} />
          <Repli titre="Détails techniques">
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-petit">
              <dt className="text-hermes-muted">Identifiant</dt><dd className="b-mono break-all">{t.id}</dd>
              <dt className="text-hermes-muted">Dossier</dt><dd className="b-mono break-all">{t.workspace}</dd>
              {t.checkpoint && <><dt className="text-hermes-muted">Point de retour</dt><dd className="b-mono">{t.checkpoint.slice(0, 8)}</dd></>}
              {t.approbation_id && <><dt className="text-hermes-muted">Demande d&apos;accord</dt><dd className="b-mono break-all">{t.approbation_id}</dd></>}
              {t.raison_blocage && <><dt className="text-hermes-muted">Raison brute</dt><dd className="b-mono whitespace-pre-wrap break-words">{t.raison_blocage}{t.detail_blocage ? ` · ${t.detail_blocage}` : ""}</dd></>}
            </dl>
          </Repli>
        </>
      )}
    </div>
  );
}

function Decision({ t }: { t: TravailFactory }) {
  const d = t.decision;
  // L'API sérialise l'absence de décision en `{}` (colonne JSON), pas en null : un travail sans Quality Gate rendu
  // plantait tout l'écran (constaté dans le vrai Cockpit le 2026-10-21).
  if (!d || !d.conditions) return null;
  return (
    <Section titre={`Contrôle qualité : ${issueClaire(d.issue)}`}>
      <p className="text-hermes-muted">{phraseClaire(d.raison)} (décidé par : {LIBELLE_ORIGINE[d.origine] ?? d.origine})</p>
      <ul className="space-y-0.5">
        {d.conditions.map((c) => (
          <li key={c.nom} className={c.ok ? "text-hermes-arc" : "text-hermes-alarm"}>
            {c.ok ? "✓" : "✗"} {LIBELLE_CONDITION[c.nom] ?? c.nom} : <span className="text-hermes-muted">{c.detail}</span>
          </li>
        ))}
      </ul>
      {!!d.escalade.length && <ul className="text-hermes-gold list-disc pl-4">{d.escalade.map((e) => <li key={e}>{e}</li>)}</ul>}
    </Section>
  );
}

function Changements({ t }: { t: TravailFactory }) {
  const v = t.changements?.verification;
  if (!t.changements) return null;
  const c = compteChangements(t);
  const n = c ? c.crees + c.modifies + c.supprimes : 0;
  return (
    <Section titre="Changements mesurés sur le disque">
      <p className="text-hermes-muted">
        {pluriel(n, "fichier")} · vérification {(t.changements.qualite ?? "non mesurée").replace("non_mesuree", "non mesurée")}
        {t.changements.echec && <span className="text-hermes-alarm"> · {t.changements.echec}</span>}
      </p>
      {v && (
        <ul className="b-mono text-petit">
          {(v.created ?? []).map((x) => <li key={`c${x}`} className="text-hermes-arc">+ {x}</li>)}
          {(v.modified ?? []).map((x) => <li key={`m${x}`}>~ {x}</li>)}
          {(v.deleted ?? []).map((x) => <li key={`d${x}`} className="text-hermes-alarm">− {x}</li>)}
        </ul>
      )}
    </Section>
  );
}

function Interventions({ liste }: { liste: InterventionFactory[] }) {
  const [ouvert, setOuvert] = useState<string | null>(null);
  if (!liste.length) return null;
  return (
    <Section titre="Étapes jouées">
      <ul className="space-y-2">
        {liste.map((e) => (
          <li key={e.id} className="border-l border-hermes-border pl-3">
            <button type="button" className="w-full text-left" onClick={() => setOuvert(ouvert === e.id ? null : e.id)} aria-expanded={ouvert === e.id}>
              <span className="text-corps text-hermes-text-bright" title={e.role}>{nomRole(e.role)}</span>
              <span className="text-hermes-muted"> · {e.cycle > 1 ? `passage ${e.cycle} · ` : ""}{STATUTS_ROLE[e.statut] ?? e.statut.replace(/_/g, " ")}</span>
              {e.verdict && <span className={e.verdict === "PASS" ? "text-hermes-arc" : "text-hermes-alarm"}> · {VERDICTS[e.verdict] ?? e.verdict}</span>}
              {e.fin != null && e.statut !== "non_applicable" && e.statut !== "reporte" && <span className="b-mono text-hermes-muted"> · {duree(e.debut, e.fin)}</span>}
            </button>
            <Jauge contexte={e.contexte} />
            {(e.raison || e.erreur) && <div className="text-petit text-hermes-muted">{e.raison || libellePanne(e.erreur)}</div>}
            {ouvert === e.id && (
              <div className="mt-1 space-y-1 text-petit">
                {e.modele && <div>Modèle servi : <span title={e.modele}>{nomModele(e.modele)}</span></div>}
                {e.mission_id && <div>Mission : <span className="b-mono">{e.mission_id}</span></div>}
                {e.contexte?.modele_engage && (
                  <div className="text-hermes-gold">
                    Fenêtre doublée : <span title={e.contexte.modele_engage}>{nomModele(e.contexte.modele_engage)}</span> a remplacé le modèle prévu, la consigne ne tenait pas.
                  </div>
                )}
                {e.contexte?.fenetre != null && e.contexte.socle_jetons != null && (
                  <div className="b-mono">
                    Fenêtre chargée {e.contexte.fenetre.toLocaleString("fr-FR")} jetons · socle de l&apos;agent ~{e.contexte.socle_jetons.toLocaleString("fr-FR")}
                    {e.contexte.socle_mesure ? "" : " (dernière valeur connue)"}
                  </div>
                )}
                {resumeActivite(e.contexte?.activite) && (
                  <div>
                    {resumeActivite(e.contexte?.activite)}
                    {!!e.contexte?.activite?.outils && (
                      <span className="text-hermes-muted">, avec {Object.entries(e.contexte.activite.outils).slice(0, 5).map(([k, v]) => `${v}× ${k}`).join(", ")}</span>
                    )}
                  </div>
                )}
                {e.contexte?.inclus && (
                  <div>
                    Contexte ({e.contexte.profil}) : ~{e.contexte.utilise_estime} / {e.contexte.budget_estime} jetons estimés · inclus {e.contexte.inclus.join(", ")}
                    {!!e.contexte.omis?.length && <span className="text-hermes-gold"> · omis {e.contexte.omis.join(", ")}</span>}
                  </div>
                )}
                {!!e.findings.length && <ol className="list-decimal pl-4 text-hermes-alarm">{e.findings.map((f) => <li key={f.n}>{f.texte}</li>)}</ol>}
                {e.sortie && <pre className="max-h-64 overflow-auto whitespace-pre-wrap border border-hermes-border bg-hermes-bg-deep p-2 b-mono">{e.sortie}</pre>}
              </div>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

/** La part de la fenêtre occupée avant la réponse : mesurée (socle de l'agent + prompt), jamais déclarée. */
function Jauge({ contexte }: { contexte: InterventionFactory["contexte"] }) {
  const j = jaugeFenetre(contexte?.part_de_fenetre);
  if (!j) return null;
  const couleur = j.ton === "bad" ? "bg-hermes-alarm" : j.ton === "warn" ? "bg-hermes-gold" : "bg-hermes-arc";
  return (
    <div className="mt-0.5 flex items-center gap-2 text-petit text-hermes-muted"
      title="Part de la fenêtre chargée occupée avant la première réponse (socle de l'agent + consigne du rôle)">
      <span className="h-1 w-24 overflow-hidden bg-hermes-border" role="img" aria-label={`Fenêtre occupée à ${j.pourcent} %`}>
        <span className={`block h-full ${couleur}`} style={{ width: `${Math.min(100, j.pourcent)}%` }} />
      </span>
      <span className="b-mono">{j.pourcent} % de la fenêtre</span>
    </div>
  );
}

/** Remarques non bloquantes des revues et coût mesuré du travail, relus de la base (`/rapport`). */
function Bilan({ id, direct }: { id: string; direct: boolean }) {
  const q = useRapportFactory(id, direct);
  const r = q.data;
  if (!r) return null;
  const roles = Object.entries(r.cout?.par_role ?? {});
  if (!r.suggestions?.length && !roles.length) return null;
  return (
    <>
      {!!r.suggestions?.length && (
        <Section titre="Remarques des revues (non bloquantes)">
          <ul className="list-disc pl-4 text-hermes-muted">{r.suggestions.map((x) => <li key={x}>{phraseClaire(x)}</li>)}</ul>
        </Section>
      )}
      {!!roles.length && (
        <Section titre="Coût mesuré">
          <p className="text-hermes-muted">{pluriel(r.cout.appels, "appel")} d&apos;outils · {pluriel(r.cout.echecs, "échec")} · {pluriel(r.cout.pannes, "panne")} d&apos;inférence</p>
          <Tableau nom="Coût mesuré par rôle">
            <thead><tr><th scope="col">Rôle</th><th scope="col" className={styles.n}>Durée</th><th scope="col" className={styles.n}>Appels</th><th scope="col" className={styles.n}>Fenêtre occupée</th></tr></thead>
            <tbody>
              {roles.map(([role, c]) => (
                <tr key={role}>
                  <th scope="row" title={role}>{nomRole(role)}{c.bascule && <span className="text-hermes-gold"> · fenêtre doublée</span>}</th>
                  <td className={styles.n}>{duree(0, c.duree_s)}</td>
                  <td className={styles.n}>{c.appels}{c.echecs ? <span className="text-hermes-alarm"> dont {pluriel(c.echecs, "échec")}</span> : ""}</td>
                  <td className={styles.n}>{c.part_de_fenetre_max ? `${Math.round(c.part_de_fenetre_max * 100)} %` : "non mesuré"}</td>
                </tr>
              ))}
            </tbody>
          </Tableau>
        </Section>
      )}
    </>
  );
}

function Historique({ t }: { t: DetailTravailFactory }) {
  return (
    <Repli titre="Historique des étapes" note={pluriel(t.historique.length, "changement")}>
      <ol className="space-y-1 text-corps">
        {t.historique.map((h) => (
          <li key={h.cle}>
            <span className="text-hermes-muted b-mono">{new Date(h.le * 1000).toLocaleTimeString("fr-FR")}</span>{" "}
            <span className="text-hermes-text" title={h.de ? `${h.de} → ${h.vers}` : h.vers}>{LIBELLE_ETAT[h.vers as keyof typeof LIBELLE_ETAT] ?? h.vers}</span>
            {h.raison && <span className="text-hermes-muted"> · {phraseClaire(h.raison.replace(/_/g, " "))}</span>}
            {h.detail && <span className="text-hermes-muted"> : {phraseClaire(h.detail)}</span>}
          </li>
        ))}
      </ol>
      {estTerminal(t.statut) && t.fini_le && <p className="text-hermes-muted">Durée totale : {duree(t.cree_le, t.fini_le)}</p>}
    </Repli>
  );
}
