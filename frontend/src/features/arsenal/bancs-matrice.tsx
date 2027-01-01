"use client";

import { useMemo, useState, type CSSProperties, type ReactNode } from "react";
import { Bouton } from "@/components/braise";
import { nomRole } from "@/features/atelier/noms";
import { Repli, Tableau, styles } from "@/features/atelier/pieces";
import { useAuditLog, useAvisStatistiques } from "@/hooks/use-api";
import { useQualifSynthese } from "@/hooks/use-qualification";
import { nomModele, pluriel } from "@/lib/noms";
import type { QualifRoleResumeDTO, QualifSyntheseDTO } from "@/services/client";
import { avisParModele, fmtAvis, fmtDebit, fmtPremierJeton, latencesParModele, SEUIL_AVIS, statut } from "./bancs-logique";

/** Les résultats des bancs : une ligne par modèle mesuré, dans l'ordre du classement serveur. Le 2026-12-23, 14 des 16
 *  modèles n'avaient jamais été mesurés et occupaient 300 cases vides : ils se déplient, le croisement complet aussi.
 *
 *  Aucune valeur n'est calculée ici : score et état viennent de `/models/qualification/synthese`. Une case sans score
 *  affiche un point, jamais un zéro ; « non mesuré » est dit en toutes lettres. */

const HACHURE = "linear-gradient(135deg, var(--cendre) 50%, transparent 50%)";

/** Une case : l'état dit la forme, le score dit le chiffre. */
export function CaseScore({ role, d, onClick }: { role: string; d?: QualifRoleResumeDTO; onClick?: () => void }) {
  if (!d) return null;
  const nom = nomRole(role);
  if (d.etat === "non_applicable") return <span className="sr-only">{nom} : sans objet</span>;
  const titre = d.score == null ? `${nom} : ${statut(d.etat).libelle}, pas encore mesuré`
    : `${nom} : ${statut(d.etat).libelle}, ${d.satisfaites} épreuves réussies sur ${d.mesurees}`;
  let cls = "border border-transparent";
  let style: CSSProperties | undefined;
  let texte: ReactNode = d.score ?? "·";
  switch (d.etat) {
    case "qualifie":
    case "qualifie_avec_reserve":
      cls = "bg-[var(--cendre-2)] text-hermes-text-bright"; break;
    case "mesure":
      cls = "border border-[var(--cendre-2)] text-hermes-muted"; break;
    case "incomplet":
      cls = "border border-[var(--cendre-2)] text-hermes-muted"; style = { backgroundImage: HACHURE }; break;
    case "disqualifie":
    case "erreur":
      cls = "border border-[color-mix(in_srgb,var(--alarm)_40%,var(--hermes-bg))] text-[var(--alarm)]"; break;
    case "bloque":
      cls = "border border-dashed border-[var(--line-2)] text-hermes-muted"; break;
    default:
      texte = "·"; break;
  }
  return (
    <button type="button" title={titre} aria-label={titre} onClick={onClick} style={style}
      className={`flex h-8 w-9 items-center justify-center font-mono text-petit hover:border-[var(--ember)] ${cls}`}>{texte}</button>
  );
}

function LegendeScores() {
  const puce = (cls: string, style?: CSSProperties) => <i aria-hidden="true" className={`mr-1.5 inline-block h-[13px] w-5 align-[-2px] ${cls}`} style={style} />;
  return (
    <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-petit text-hermes-muted">
      <span>{puce("bg-[var(--cendre-2)]")}qualifié</span>
      <span>{puce("border border-[var(--cendre-2)]")}mesuré, non tranché</span>
      <span>{puce("border border-[var(--cendre-2)]", { backgroundImage: HACHURE })}incomplet</span>
      <span>{puce("border border-[color-mix(in_srgb,var(--alarm)_40%,var(--hermes-bg))]")}disqualifié</span>
      <span>· pas encore mesuré</span>
    </p>
  );
}

export function BancsMatrice({ onModele }: { onModele: (modele: string, role?: string) => void }) {
  const q = useQualifSynthese();
  const journal = useAuditLog({ limit: "300" });
  const avis = useAvisStatistiques();
  const s = q.data;
  const [tous, setTous] = useState(false);
  const latences = useMemo(() => latencesParModele(journal.data ?? []), [journal.data]);
  const avisModele = useMemo(() => avisParModele(avis.data?.groupes ?? []), [avis.data]);

  if (q.isLoading) return <p className="text-corps text-hermes-muted">Lecture des mesures…</p>;
  if (q.isError) {
    return (
      <p role="alert" className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">
        Les résultats sont injoignables{q.error instanceof Error ? ` (${q.error.message})` : ""}. Rien n&apos;est affiché plutôt qu&apos;une note supposée.
      </p>
    );
  }
  if (!s || s.classement.length === 0) return <p className="text-corps text-hermes-muted">Aucun modèle à mesurer pour le moment.</p>;

  const mesures = s.classement.filter((c) => c.mesures > 0);
  const jamais = s.classement.length - mesures.length;
  const lignes = tous ? s.classement : mesures;
  return (
    <div className="space-y-3">
      <p className="text-lu text-hermes-text">
        {mesures.length ? `${pluriel(mesures.length, "modèle mesuré", "modèles mesurés")} sur ${s.classement.length}.` : `Aucun modèle mesuré, sur ${s.classement.length}.`}
      </p>
      {lignes.length > 0 && (
        <Tableau nom="Résultats par modèle">
          <thead><tr>
            <th scope="col">Modèle</th><th scope="col" className={styles.n}>Rôles réussis</th><th scope="col" className={styles.n}>Note</th>
            <th scope="col" className={`${styles.n} ${styles.secondaire}`}>Premier mot</th><th scope="col" className={`${styles.n} ${styles.secondaire}`}>Vitesse</th>
            <th scope="col" className={`${styles.n} ${styles.secondaire}`} title={`Un taux s'affiche à partir de ${SEUIL_AVIS} avis`}>Ton avis</th>
          </tr></thead>
          <tbody>
            {lignes.map((c) => {
              const lat = latences.get(c.modele);
              return (
                <tr key={c.modele} data-testid={`ligne-${c.modele}`}>
                  <th scope="row"><button type="button" className={styles.ligneBouton} title={c.modele} onClick={() => onModele(c.modele)}>{nomModele(c.modele)}</button></th>
                  <td className={styles.n}>{c.mesures > 0 ? `${c.qualifies} sur ${c.applicables}` : "non mesuré"}</td>
                  <td className={styles.n}>{c.score_moyen == null ? "non mesuré" : `${c.score_moyen} sur 100`}</td>
                  <td className={`${styles.n} ${styles.secondaire}`} title={lat ? `Valeur médiane de ${pluriel(lat.tours, "réponse")}` : undefined}>{fmtPremierJeton(lat?.premierJetonMs)}</td>
                  <td className={`${styles.n} ${styles.secondaire}`}>{fmtDebit(lat?.debit)}</td>
                  <td className={`${styles.n} ${styles.secondaire}`}>{fmtAvis(avisModele.get(c.modele))}</td>
                </tr>
              );
            })}
          </tbody>
        </Tableau>
      )}
      {jamais > 0 && (
        <Bouton petit variante="f" aria-expanded={tous} onClick={() => setTous(!tous)}>
          {tous ? "Cacher les modèles jamais mesurés" : `Voir ${pluriel(jamais, "modèle jamais mesuré", "modèles jamais mesurés")}`}
        </Bouton>
      )}
      {(journal.isError || avis.isError) && (
        <p role="alert" className="text-corps text-hermes-alarm">
          {journal.isError ? "Les vitesses ne se lisent pas pour le moment. " : ""}{avis.isError ? "Tes avis ne se lisent pas pour le moment." : ""}
        </p>
      )}
      <Repli titre="Le grand tableau : chaque modèle, chaque métier"><GrandTableau s={s} onModele={onModele} /></Repli>
    </div>
  );
}

function GrandTableau({ s, onModele }: { s: QualifSyntheseDTO; onModele: (modele: string, role: string) => void }) {
  // Un rôle sans objet pour tout modèle (vision pour des modèles texte) n'est pas une colonne : il ne dirait rien.
  const roles = s.roles.filter((r) => s.classement.some((c) => { const e = s.modeles[c.modele]?.[r]?.etat; return e && e !== "non_applicable"; }));
  return (
    <>
      <Tableau nom="Notes par modèle et par métier">
        <thead><tr>
          <th scope="col">Modèle</th>
          {roles.map((r) => <th key={r} scope="col" title={r} className="!whitespace-nowrap [writing-mode:vertical-rl]">{nomRole(r)}</th>)}
        </tr></thead>
        <tbody>
          {s.classement.map((c) => (
            <tr key={c.modele}>
              <th scope="row" title={c.modele} className="whitespace-nowrap">{nomModele(c.modele)}</th>
              {roles.map((r) => <td key={r} className="!px-0.5"><CaseScore role={r} d={s.modeles[c.modele]?.[r]} onClick={() => onModele(c.modele, r)} /></td>)}
            </tr>
          ))}
        </tbody>
      </Tableau>
      <LegendeScores />
      <p className="mt-2 text-petit text-hermes-muted">La note est la part des épreuves réussies, parmi celles déjà passées. Un point n&apos;est pas un zéro.</p>
    </>
  );
}
