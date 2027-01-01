"use client";

/** « Vérifier Hermes OS » (audit A16) : le diagnostic complet lisait déjà tout, mais dans un terminal. Il ne modifie rien.
 *  Ce qui échoue d'abord, avec le geste à faire ; ce qui va bien reste replié. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { Erreur, Replie, Vide, quand } from "./garde-ui";
import { RouteAbsente, verificationHermes, type ConstatHermes, type VerificationHermes } from "./verification-client";

const CLE = ["garde", "verification-hermes"];

export function useVerificationHermes() {
  const qc = useQueryClient();
  const dernier = useQuery({ queryKey: CLE, queryFn: verificationHermes.dernier, retry: false, staleTime: 60_000 });
  const lancer = useMutation({ mutationFn: verificationHermes.lancer, onSuccess: (v) => qc.setQueryData(CLE, v) });
  const reparer = useMutation({ mutationFn: verificationHermes.reparer, onSuccess: (v) => qc.setQueryData(CLE, v) });
  return { dernier, lancer, reparer };
}

export function bilanVerification(v: VerificationHermes | null | undefined): string {
  if (!v) return "pas encore vérifié";
  const { echec, alerte } = v.bilan;
  if (!echec && !alerte) return "tout est en place";
  return [echec ? pluriel(echec, "point à réparer", "points à réparer") : "", alerte ? pluriel(alerte, "point à surveiller", "points à surveiller") : ""].filter(Boolean).join(", ");
}

export function VerificationHermes({ lancer, dernier, reparer }: ReturnType<typeof useVerificationHermes>) {
  const v = dernier.data;
  const erreur = reparer.error ?? lancer.error ?? dernier.error;
  const par = (s: ConstatHermes["statut"]) => (v?.constats ?? []).filter((c) => c.statut === s);
  return (
    <div data-testid="verification-hermes">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-lu text-hermes-text-bright">
          {lancer.isPending ? "Vérification en cours, environ 5 secondes…" : v ? `${bilanVerification(v)[0].toUpperCase()}${bilanVerification(v).slice(1)}.` : "Fichiers, services, modèles et réglages : rien n'est modifié."}
          {v && !lancer.isPending ? <span className="block text-petit text-hermes-muted">Vérifié le {quand(v.verifie_a)}</span> : null}
        </p>
        <Bouton variante="p" disabled={lancer.isPending} onClick={() => lancer.mutate()}>{v ? "Vérifier à nouveau" : "Vérifier maintenant"}</Bouton>
      </div>
      {erreur && !lancer.isPending ? (erreur instanceof RouteAbsente ? <Vide>{erreur.message}</Vide> : <Erreur quoi="Vérification impossible" erreur={erreur} />) : null}
      {v ? (
        <div className="mt-5">
          <Constats liste={par("echec")} titre="À réparer" ton="a" reparer={reparer} />
          <Constats liste={par("alerte")} titre="À surveiller" ton="v" />
          <Replie titre="Ce qui va bien" resume={pluriel(par("ok").length, "contrôle")}>
            <Constats liste={par("ok")} ton="o" />
          </Replie>
        </div>
      ) : null}
    </div>
  );
}

function Constats({ liste, titre, ton, reparer }: {
  liste: ConstatHermes[]; titre?: string; ton: "a" | "v" | "o"; reparer?: ReturnType<typeof useVerificationHermes>["reparer"];
}) {
  if (!liste.length) return null;
  return (
    <section className="mb-6">
      {titre ? <h3 className="mb-1 text-lu font-semibold text-hermes-text-bright">{titre}</h3> : null}
      <ul>
        {liste.map((c) => (
          <li key={`${c.domaine}|${c.sujet}|${c.titre}`} className="flex flex-nowrap gap-3 border-t border-[var(--line)] py-3 first:border-t-0">
            <span className="mt-1.5"><Pt etat={ton} /></span>
            <div className="min-w-0">
              <p className="text-corps font-medium text-hermes-text-bright">{c.titre}</p>
              {c.raison ? <p className="mt-0.5 break-words text-corps text-hermes-muted">{c.raison}</p> : null}
              {c.reparable && reparer ? (
                <div className="mt-2"><Bouton disabled={reparer.isPending} onClick={() => reparer.mutate(c.sujet)}>
                  {reparer.isPending && reparer.variables === c.sujet ? "Réparation…" : "Réparer"}
                </Bouton></div>
              ) : c.action ? <p className="mt-1 break-words text-corps text-hermes-text"><b className="font-semibold text-[var(--hot)]">À faire : </b>{c.action}</p> : null}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
