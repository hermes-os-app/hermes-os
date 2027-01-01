"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { navLabel } from "@/components/nav-model";
import { ecransClient } from "@/services/api/bilan";
import { pluriel } from "@/lib/noms";
import { Erreur, Replie, Vide, quand } from "./garde-ui";

const CLE = ["garde", "audit-ecrans"];
const nom = (ecran: string) => (ecran === "reglages" ? "Réglages" : navLabel(ecran));
const TAILLE: Record<string, string> = { moyen: "ordinateur", telephone: "téléphone", large: "grand écran" };

/** Chaque écran est vraiment ouvert, une fois par semaine (audit E11). La Mémoire est restée en panne cinq semaines sans une
 *  alerte : toutes les lectures répondaient, l'écran était vide. */
export function AuditEcrans() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: CLE, queryFn: ecransClient.audit, retry: false, refetchInterval: (x) => (x.state.data?.travail.etat === "en_cours" ? 5_000 : false) });
  const lancer = useMutation({ mutationFn: ecransClient.lancer, onSuccess: (d) => qc.setQueryData(CLE, d) });
  const d = q.data?.dernier;
  const enCours = q.data?.travail.etat === "en_cours";
  const defauts = (d?.ecrans ?? []).filter((e) => e.defauts.length);
  return (
    <div data-testid="audit-ecrans">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-lu text-hermes-text-bright">
          {enCours ? "Les écrans s'ouvrent un par un, environ quatre minutes." : !d ? "Aucun passage pour l'instant. Il se fait seul, dans la nuit de samedi à dimanche."
            : d.pires.length ? `${pluriel(d.pires.length, "défaut est apparu", "défauts sont apparus")} depuis la semaine d'avant.` : "Rien n'a empiré depuis le passage d'avant."}
          {d && !enCours ? <span className="block text-petit text-hermes-muted">Passage du {quand(d.le)}</span> : null}
        </p>
        <Bouton disabled={enCours || lancer.isPending} onClick={() => lancer.mutate()}>Ouvrir tous les écrans maintenant</Bouton>
      </div>
      {q.isError ? <Vide>L&apos;audit des écrans demande un serveur à jour.</Vide> : null}
      {lancer.isError ? <Erreur quoi="Audit non lancé" erreur={lancer.error} /> : null}
      {q.data?.travail.etat === "echec" ? <p role="alert" className="mt-3 text-corps text-[var(--alarm)]">Le dernier passage a échoué : {q.data.travail.erreur}</p> : null}
      {d?.pires.length ? (
        <ul className="mt-4">
          {d.pires.map((p, i) => (
            <li key={i} className="flex gap-3 border-t border-[var(--line)] py-3 first:border-t-0">
              <span className="mt-1.5"><Pt etat="a" /></span>
              <p className="min-w-0 break-words text-corps text-hermes-text"><b className="font-semibold text-hermes-text-bright">{nom(p.ecran)}, {TAILLE[p.taille] ?? p.taille}</b> : {p.quoi}</p>
            </li>
          ))}
        </ul>
      ) : null}
      {defauts.length ? (
        <Replie titre="Défauts connus" resume={pluriel(defauts.length, "écran")}>
          <ul>{defauts.map((e) => <li key={`${e.ecran}@${e.taille}`} className="border-t border-[var(--line)] py-2 text-corps text-hermes-muted first:border-t-0">
            <b className="font-semibold text-hermes-text">{nom(e.ecran)}, {TAILLE[e.taille] ?? e.taille}</b> : {e.defauts.slice(0, 4).join(" ; ")}</li>)}</ul>
        </Replie>
      ) : null}
    </div>
  );
}
