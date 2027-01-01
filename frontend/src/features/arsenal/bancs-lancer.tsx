"use client";

import { useEffect, useMemo, useState } from "react";
import { Bouton, Segment } from "@/components/braise";
import { nomEpreuve, nomRole } from "@/features/atelier/noms";
import { Jauge, Repli, Tableau, styles } from "@/features/atelier/pieces";
import { useWebSocket } from "@/hooks/use-websocket";
import {
  useQualifActive, useQualifAnnuler, useQualifCampagnes, useQualifCatalogue,
  useQualifDemarrer, useQualifModeles, useQualifPlan,
} from "@/hooks/use-qualification";
import { nomModele, pluriel } from "@/lib/noms";
import type { QualifLancementDTO, QualifMode, QualifNiveau } from "@/services/client";
import { Plan, Statut } from "./bancs-detail";
import { fmtDuree, MODES, NIVEAUX, statut } from "./bancs-logique";

/** Mesurer un modèle : lequel, et à quel point. Le reste (façons, épreuves, rôles, durée maximale) attend sous « Tous les
 *  réglages ». Le plan se calcule à chaque changement (`POST /models/qualification/plan`, sans inférence) ; seul « Lancer »
 *  démarre une mesure (`POST /models/qualification/campagnes`). */

export function useLancement(modeleInitial?: string) {
  const modeles = useQualifModeles();
  const [modele, setModele] = useState(modeleInitial ?? "");
  const [niveau, setNiveau] = useState<QualifNiveau>("quick");
  const [roles, setRoles] = useState<string[]>([]);
  const [modes, setModes] = useState<QualifMode[]>([]);
  const [benchmarks, setBenchmarks] = useState<string[]>([]);
  const [budgetMin, setBudgetMin] = useState("");
  const [confirmeAudit, setConfirmeAudit] = useState(false);

  useEffect(() => {
    const liste = modeles.data?.modeles ?? [];
    if (!modele && liste.length > 0) setModele(liste[0].tag);
  }, [modeles.data, modele]);

  const corps: QualifLancementDTO = useMemo(() => ({
    modele, niveau,
    // Des benchmarks nommés remplacent les rôles : le backend ignore alors `roles`.
    ...(benchmarks.length > 0 ? { benchmarks } : roles.length > 0 ? { roles } : {}),
    ...(modes.length > 0 && { modes }),
    ...(budgetMin !== "" && { budget_campagne_s: Number(budgetMin) * 60 }),
  }), [modele, niveau, roles, benchmarks, modes, budgetMin]);
  const plan = useQualifPlan(modele ? corps : null);

  return {
    modeles, modele, setModele, niveau, setNiveau: (n: QualifNiveau) => { setNiveau(n); setConfirmeAudit(false); },
    roles, setRoles, benchmarks, setBenchmarks, modes, setModes, budgetMin, setBudgetMin, confirmeAudit, setConfirmeAudit, corps, plan,
  };
}
export type Lancement = ReturnType<typeof useLancement>;

const bascule = <T,>(liste: T[], x: T) => (liste.includes(x) ? liste.filter((y) => y !== x) : [...liste, x]);
const message = (e: unknown) => (e instanceof Error ? e.message : String(e ?? "erreur inconnue"));

/** Un choix multiple : des cases à cocher ordinaires, avec ce que vaut « rien coché ». */
function Choix<T extends string>({ titre, aide, options, choisis, onBascule }: {
  titre: string; aide: string; options: readonly { id: T; label: string; aide?: string }[]; choisis: readonly T[]; onBascule: (id: T) => void;
}) {
  return (
    <Repli titre={titre} note={choisis.length ? pluriel(choisis.length, "choisi") : aide}>
      <fieldset>
        <legend className="sr-only">{titre}</legend>
        {options.map((o) => (
          <label key={o.id} className="flex min-h-8 items-center gap-3 text-corps text-hermes-text" title={o.aide ?? o.id}>
            <input type="checkbox" checked={choisis.includes(o.id)} onChange={() => onBascule(o.id)} />{o.label}
          </label>
        ))}
      </fieldset>
    </Repli>
  );
}

export function LancerCampagne({ l, onOuvrir, onVoirBenchmarks }: {
  l: Lancement; onOuvrir: (cid: string) => void; onVoirBenchmarks: () => void;
}) {
  const catalogue = useQualifCatalogue();
  const demarrer = useQualifDemarrer();
  const annuler = useQualifAnnuler();
  const active = useQualifActive();
  const enCours = active.data?.active ?? null;
  const [etape, setEtape] = useState("");
  const { connected } = useWebSocket({
    onEvent: (ev) => {
      if (!ev.type.startsWith("qualification.") || ev.type === "qualification.preparation") return;
      if (ev.type === "qualification.item") setEtape(`essai ${String(ev.payload.index)} sur ${String(ev.payload.total)}`);
      if (ev.type === "qualification.execution.started") setEtape(nomEpreuve(String(ev.payload.benchmark)));
      if (ev.type === "qualification.campagne.completed") { setEtape(""); active.refetch(); }
    },
  });

  const p = l.plan.data?.plan;
  const deep = l.niveau === "deep_audit";
  const modeles = l.modeles.data?.modeles ?? [];
  const ecartees = (p?.exclusions.length ?? 0) + (p?.roles_non_applicables.length ?? 0);
  const licence = p?.exclusions.some((x) => x.raisons.some((r) => /licen/i.test(r)));
  const lancer = () => demarrer.mutate(
    { ...l.corps, ...(deep && { confirmer_audit_approfondi: l.confirmeAudit }) },
    { onSuccess: (r) => onOuvrir(r.campagne_id) },
  );

  return (
    <section aria-label="Mesurer un modèle" className="space-y-5">
      {enCours && (
        <div className="space-y-3 rounded-lg border border-hermes-sodium p-4" role="status">
          <h3 className="text-lu font-medium text-hermes-text-bright" title={enCours.modele}>Mesure en cours{enCours.modele ? ` : ${nomModele(enCours.modele)}` : ""}</h3>
          <Jauge nom="Avancement de la mesure" part={enCours.a_faire ? enCours.faites / enCours.a_faire : null} texte={`${pluriel(enCours.faites, "épreuve")} sur ${enCours.a_faire}`} couleur="var(--hermes-sodium)" />
          {etape && <p className="text-corps text-hermes-muted">{etape}</p>}
          {!connected && <p className="text-petit text-hermes-muted">Le direct est coupé : l&apos;avancement peut être en retard.</p>}
          <div className="flex flex-wrap gap-2">
            <Bouton petit onClick={() => onOuvrir(enCours.campagne_id)}>Voir le détail</Bouton>
            <Bouton petit variante="a" disabled={annuler.isPending} onClick={() => annuler.mutate(enCours.campagne_id)}>Arrêter la mesure</Bouton>
          </div>
          {annuler.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(annuler.error)}</p>}
        </div>
      )}
      <h3 className="text-titre font-medium text-hermes-text-bright">Mesurer un modèle</h3>
      <label className="block space-y-1.5 text-corps text-hermes-text">
        <span>Modèle</span>
        <select value={l.modele} onChange={(e) => l.setModele(e.target.value)} title={l.modele} className="b-champ w-full !text-corps">
          {!l.modele && <option value="">Choisis un modèle</option>}
          {modeles.map((m) => <option key={m.tag} value={m.tag}>{nomModele(m.tag)}</option>)}
        </select>
        {l.modeles.isError && <span role="alert" className="block text-hermes-alarm">La liste des modèles ne se lit pas pour le moment.</span>}
        {l.modeles.isSuccess && modeles.length === 0 && <span className="block text-hermes-muted">Aucun modèle à mesurer.</span>}
      </label>
      <div className="space-y-1.5 text-corps text-hermes-text">
        <span className="block">Mesure</span>
        <Segment label="Mesure" options={NIVEAUX.map((n) => ({ id: n.id, label: n.label }))} valeur={l.niveau} onChange={l.setNiveau} />
        <p className="text-petit text-hermes-muted">{NIVEAUX.find((n) => n.id === l.niveau)?.aide}</p>
      </div>

      <div aria-live="polite" className="text-corps text-hermes-text">
        {l.plan.isLoading && <p className="text-hermes-muted">Calcul de la durée…</p>}
        {l.plan.isError && <p role="alert" className="text-hermes-alarm">Impossible de préparer la mesure : {message(l.plan.error)}</p>}
        {p && <p>{pluriel(p.jouables, "épreuve")}, durée {fmtDuree(p.duree_estimee_s)}, arrêt au plus tard après {fmtDuree(p.budget_campagne_s)}.</p>}
      </div>
      {deep && (
        <label className="flex min-h-8 items-center gap-3 text-corps text-hermes-gold">
          <input type="checkbox" checked={l.confirmeAudit} onChange={(e) => l.setConfirmeAudit(e.target.checked)} />
          J&apos;ai compris que ce sera long
        </label>
      )}
      <div className="space-y-2">
        <Bouton variante="p" onClick={lancer} disabled={!p || p.jouables === 0 || demarrer.isPending || !!enCours || (deep && !l.confirmeAudit)}>
          {demarrer.isPending ? "Lancement…" : "Lancer la mesure"}
        </Bouton>
        {enCours && <p className="text-corps text-hermes-muted">Une seule mesure à la fois : attends la fin de celle qui tourne.</p>}
        {demarrer.isError && <p role="alert" className="text-corps text-hermes-alarm">{message(demarrer.error)}</p>}
      </div>

      <Repli titre="Tous les réglages">
        <Choix titre="Rôles à vérifier" aide="tous" choisis={l.roles} onBascule={(id) => l.setRoles(bascule(l.roles, id))}
          options={(catalogue.data?.roles ?? []).map((r) => ({ id: r.id, label: nomRole(r.id), aide: `${r.id} : ${r.description}` }))} />
        <Choix titre="Épreuves précises" aide="selon les rôles" choisis={l.benchmarks} onBascule={(id) => l.setBenchmarks(bascule(l.benchmarks, id))}
          options={(catalogue.data?.benchmarks ?? []).map((b) => ({ id: b.id, label: nomEpreuve(b.id), aide: `${b.id} : ${b.nom}` }))} />
        {l.benchmarks.length > 0 && <p className="pb-2 text-petit text-hermes-muted">Seules ces épreuves seront passées : les rôles choisis sont ignorés.</p>}
        <Choix titre="Façon de mesurer" aide="selon l'épreuve" choisis={l.modes} onBascule={(id) => l.setModes(bascule(l.modes, id))} options={MODES} />
        <label className="flex flex-wrap items-center gap-3 py-2 text-corps text-hermes-text">
          Durée maximale, en minutes
          <input type="number" min={1} value={l.budgetMin} onChange={(e) => l.setBudgetMin(e.target.value)} placeholder={p ? String(Math.round(p.budget_campagne_s / 60)) : ""} className="b-champ w-28" />
        </label>
        {p && <Repli titre="Ce qui sera joué" note={pluriel(p.jouables, "épreuve")}><Plan executions={p.executions} /></Repli>}
        {p && ecartees > 0 && (
          <Repli titre="Ce qui est écarté" note={pluriel(ecartees, "cas", "cas")}>
            <ul className="space-y-2 text-corps text-hermes-muted">
              {p.roles_non_applicables.map((r) => <li key={`r-${r.role}`} title={r.role}><span className="text-hermes-text">{nomRole(r.role)}</span> : sans objet, {r.raison}</li>)}
              {p.exclusions.map((x, i) => (
                <li key={i} title={x.benchmark ?? x.role}><span className="text-hermes-text">{x.benchmark ? nomEpreuve(x.benchmark) : nomRole(x.role)}</span> : {statut(x.statut).libelle}, {x.raisons.join(" ; ")}</li>
              ))}
            </ul>
            {licence && <Bouton petit className="mt-3" onClick={onVoirBenchmarks}>Voir les licences à accepter</Bouton>}
          </Repli>
        )}
      </Repli>
    </section>
  );
}

/* ── Mesures passées ───────────────────────────────────────────────── */

const jour = (t: number) => new Date(t * 1000).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const PAR_PAGE = 15;

export function CampagnesPassees({ modele, nom, onOuvrir }: { modele: string; nom: string; onOuvrir: (id: string) => void }) {
  const [seul, setSeul] = useState(false);
  const [n, setN] = useState(PAR_PAGE);
  const q = useQualifCampagnes(seul ? modele : "");
  const liste = q.data?.campagnes ?? [];
  return (
    <div className="space-y-3">
      {modele && (
        <label className="flex min-h-8 items-center gap-3 text-corps text-hermes-text">
          <input type="checkbox" checked={seul} onChange={(e) => setSeul(e.target.checked)} />Seulement {nom}
        </label>
      )}
      {q.isLoading && <p className="text-corps text-hermes-muted">Lecture des mesures…</p>}
      {q.isError && <p role="alert" className="text-corps text-hermes-alarm">Les mesures passées ne se lisent pas pour le moment.</p>}
      {q.isSuccess && liste.length === 0 && <p className="text-corps text-hermes-muted">Aucune mesure enregistrée.</p>}
      {liste.length > 0 && (
        <Tableau nom="Mesures passées">
          <thead><tr><th scope="col">Modèle</th><th scope="col">Date</th><th scope="col">Résultat</th></tr></thead>
          <tbody>
            {liste.slice(0, n).map((c) => (
              <tr key={c.id}>
                <th scope="row"><button type="button" title={`${c.modele} · ${c.id}`} className={styles.ligneBouton} onClick={() => onOuvrir(c.id)}>{nomModele(c.modele)}</button></th>
                <td className="whitespace-nowrap">{jour(c.cree_le)}</td>
                <td><Statut cle={c.statut} /></td>
              </tr>
            ))}
          </tbody>
        </Tableau>
      )}
      {liste.length > n && <Bouton petit variante="f" onClick={() => setN(n + PAR_PAGE)}>Voir de plus ({liste.length - n})</Bouton>}
    </div>
  );
}
