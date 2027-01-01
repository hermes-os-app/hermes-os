"use client";

/** Les pièces internes de Hermes OS, rangées par couche. Case pleine = mesurée saine ; case creuse = rien ne la mesure, ce qui
 *  n'est pas une panne (« unknown » plutôt que « sain » supposé, P-001). Ce qui est en panne se lit d'abord.
 *  Données : /system/health. La reprise automatique est la phrase du dessous ; un incident en échec s'y relance. */
import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useSubsystemHealth } from "@/hooks/use-api";
import { recoveryClient } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { couchesDuBornier } from "./garde-logique";
import { nomResultat, nomSousSysteme } from "./garde-noms";
import { Chargement, Erreur, Puce, Vide, messageErreur } from "./garde-ui";

export function Bornier() {
  const sante = useSubsystemHealth();
  const lignes = useMemo(
    () => Object.entries(sante.data?.detail ?? {}).map(([nom, i]) => ({ nom, statut: i.status ?? "unknown", detail: i.detail ?? "" })),
    [sante.data],
  );
  const pannes = lignes.filter((l) => l.statut !== "healthy" && l.statut !== "unknown");
  const muettes = (sante.data?.silent ?? []).length;

  if (sante.isLoading) return <Chargement quoi="Lecture des pièces internes" />;
  if (sante.isError) return <Erreur quoi="Santé illisible" erreur={sante.error} />;
  return (
    <div className="min-w-0">
      <p className="text-corps text-hermes-text" data-testid="phrase-sante">
        <b className={`font-semibold ${pannes.length ? "text-[var(--alarm)]" : "text-hermes-text-bright"}`}>{pannes.length ? `${pannes.length} en panne` : "Aucune en panne"}</b>
        {`, ${pluriel(sante.data?.by_status?.healthy ?? 0, "vérifiée")}, ${muettes} que rien ne mesure. `}
        <ReprisePhrase />
      </p>
      {pannes.map((l) => <p key={l.nom} className="mt-2 text-corps text-[var(--alarm)]" title={l.nom}>{nomSousSysteme(l.nom)} : {l.detail || nomResultat(l.statut)}</p>)}
      <dl className="mt-3" data-testid="bornier">
        {couchesDuBornier(lignes).map((c) => (
          <div key={c.couche} className="border-t border-[var(--line)] py-2.5">
            <dt className="text-petit text-hermes-muted">{c.couche}</dt>
            <dd className="mt-1 flex flex-wrap gap-x-5 gap-y-1.5">
              {c.bornes.map((b) => {
                const muet = b.statut === "unknown", mal = !muet && b.statut !== "healthy";
                return (
                  <span key={b.nom} data-statut={b.statut}
                    title={`${b.nom}${muet ? " : rien ne la mesure, ce n'est pas une panne" : b.detail ? ` : ${b.detail}` : ""}`}
                    className={`inline-flex items-center gap-2 text-corps ${mal ? "text-[var(--alarm)]" : muet ? "text-hermes-muted" : "text-hermes-text"}`}>
                    <i aria-hidden className={`inline-block h-2 w-2 ${mal ? "bg-[var(--alarm)]" : muet ? "border border-[var(--hermes-muted)]" : "bg-[var(--ok)]"}`} />
                    {nomSousSysteme(b.nom)}
                  </span>
                );
              })}
            </dd>
          </div>
        ))}
        {lignes.length === 0 ? <Vide>Hermes OS ne rapporte aucune pièce interne.</Vide> : null}
      </dl>
    </div>
  );
}

/** Reprise automatique : « aucun incident depuis le démarrage »,
 *  et le relancement d'un incident en échec. */
function ReprisePhrase() {
  const qc = useQueryClient();
  const etat = useQuery({ queryKey: ["recovery", "status"], queryFn: recoveryClient.status, refetchInterval: 30_000 });
  const histo = useQuery({ queryKey: ["recovery", "history"], queryFn: recoveryClient.history, refetchInterval: 30_000 });
  const relancer = useMutation({ mutationFn: recoveryClient.retry, onSuccess: () => void qc.invalidateQueries({ queryKey: ["recovery"] }) });
  const e = etat.data;
  const tentatives = histo.data?.attempts ?? [];
  const echecs = tentatives.filter((t) => t.status === "failed");
  return (
    <>
      {etat.isError ? <span className="text-[var(--alarm)]">Reprise automatique illisible : {messageErreur(etat.error)}. </span>
        : e?.error ? <span className="text-[var(--alarm)]">Reprise automatique : {e.error}. </span>
        : e ? <>Reprise automatique : {(e.total_incidents ?? 0) === 0 ? "aucun incident depuis le démarrage" : `${pluriel(e.total_incidents ?? 0, "incident")}, ${pluriel(e.total_attempts ?? 0, "essai")}`}.</>
        : <>Reprise automatique : lecture…</>}
      {echecs.map((t) => (
        <span key={t.attempt_id} className="ml-3 inline-flex items-center gap-2">
          <Puce ton="a">{nomResultat(t.status)}</Puce>
          <span title={t.incident_id}>incident {t.incident_id.slice(0, 8)}</span>
          <Bouton petit disabled={relancer.isPending} onClick={() => relancer.mutate(t.incident_id)}>Relancer</Bouton>
        </span>
      ))}
      {relancer.data && !relancer.data.success ? <span className="ml-2 text-[var(--hot)]">{relancer.data.reason}</span> : null}
    </>
  );
}
