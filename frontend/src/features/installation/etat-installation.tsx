"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { useCockpitStore } from "@/hooks/use-store";
import { Identite } from "./identite";
import { PropositionModeles } from "./proposition-modeles";
import { Chargement, Erreur, messageErreur } from "@/features/garde/garde-ui";
import { installationClient, type ElementInstallation, type EtatElement, type VueInstallation } from "@/services/client";

/** « État de l'installation » : une ligne par brique, son état, et le geste qui la répare.
 *  « Prêt » veut dire essayé, pas seulement présent : le backend essaie chaque brique (`backend/installation/essais.py`). */

export const CLE_INSTALLATION = ["installation"];

export function useInstallation(actif = true) {
  return useQuery({
    queryKey: CLE_INSTALLATION,
    queryFn: installationClient.etat,
    enabled: actif,
    refetchInterval: (q) => ((q.state.data as VueInstallation | undefined)?.courant ? 2_000 : 60_000),
  });
}

export function go(octets: number): string {
  if (!octets) return "";
  const v = octets / 1e9;
  return `${v < 10 ? v.toFixed(1).replace(".", ",") : Math.round(v)} Go`;
}

export function duree(s: number | null): string {
  if (s === null) return "";
  if (s < 90) return "environ une minute";
  if (s < 5400) return `environ ${Math.round(s / 60)} min`;
  return `environ ${Math.round(s / 3600)} h`;
}

const MOTS: Record<EtatElement, { mot: string; couleur: string }> = {
  pret: { mot: "prêt", couleur: "text-[var(--ok)]" },
  a_essayer: { mot: "installé, pas encore essayé", couleur: "text-hermes-muted" },
  absent: { mot: "pas installé", couleur: "text-hermes-muted" },
  echec: { mot: "en panne", couleur: "text-[var(--alarm)]" },
  attente: { mot: "attend un geste de ta part", couleur: "text-[var(--hot)]" },
  en_file: { mot: "dans la file", couleur: "text-hermes-muted" },
  en_cours: { mot: "en cours", couleur: "text-[var(--hot)]" },
  impossible: { mot: "pas pour ce PC", couleur: "text-hermes-muted" },
};

const GROUPES = [["modele", "Modèles"], ["outil", "Outils"], ["guide", "À relier"]] as const;

/** Le geste d'une ligne, ou rien. Le même appel installe, répare et essaie : le backend saute ce qui est déjà là. */
export function geste(e: ElementInstallation): string | null {
  if (e.etat === "en_cours" || e.etat === "en_file" || e.etat === "impossible") return null;
  if (e.etat === "absent") return e.installable ? "Installer" : null;
  if (e.etat === "echec") return "Réparer";
  if (e.etat === "attente") return "Réessayer";
  return e.essayable ? "Essayer" : null;
}

export function Avancement({ v }: { v: VueInstallation }) {
  const c = v.courant;
  if (!c) return null;
  const part = c.fait && c.total ? Math.min(100, Math.round((c.fait / c.total) * 100)) : null;
  return (
    <div role="status" data-testid="installation-courante">
      <p className="text-lu text-hermes-text-bright">{c.etape === "essai" ? "Essai de" : "Installation de"} {c.nom}{v.file.length > 1 ? `, puis ${v.file.length - 1} autres` : ""}</p>
      {part !== null && (
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-[var(--line)]" role="progressbar" aria-valuenow={part} aria-valuemin={0} aria-valuemax={100} aria-label={c.nom}>
          <div className="h-full bg-[var(--hot)]" style={{ width: `${part}%` }} />
        </div>
      )}
      <p className="mt-1 text-corps text-hermes-muted">
        {part !== null ? [`${go(c.fait ?? 0) || "0 Go"} sur ${go(c.total ?? 0)}`, c.debit > 1000 ? `${(c.debit / 1e6).toFixed(0)} Mo/s` : "", duree(c.reste_s)].filter(Boolean).join(", ")
          : c.journal.at(-1) ?? "Préparation…"}
      </p>
    </div>
  );
}

export function EtatInstallation() {
  const qc = useQueryClient();
  const { data: v, isPending, isError, error } = useInstallation();
  const [confirmer, setConfirmer] = useState<{ e: ElementInstallation; retirer: boolean } | null>(null);
  const poser = (d: VueInstallation) => { setConfirmer(null); qc.setQueryData(CLE_INSTALLATION, d); };
  const lancer = useMutation({ mutationFn: (e: ElementInstallation) => installationClient.installer([e.id], e.condition ? [e.id] : []), onSuccess: poser });
  const retirer = useMutation({ mutationFn: (id: string) => installationClient.retirer(id), onSuccess: poser });
  const arreter = useMutation({ mutationFn: installationClient.arreter, onSuccess: poser });
  const redemarrer = useMutation({ mutationFn: installationClient.redemarrer });
  const ouvrir = useCockpitStore((s) => s.setActiveView);

  if (isPending) return <Chargement quoi="Lecture de ce qui est installé" />;
  if (isError || !v) return <Erreur quoi="État de l'installation illisible" erreur={error} />;
  const echec = [lancer, retirer, arreter, redemarrer].find((m) => m.isError)?.error;
  return (
    <div className="mb-6" data-testid="etat-installation">
      <div className="flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 text-corps text-hermes-text">
          {v.pret ? "Prêt : une vraie question et une vraie petite mission ont réussi." : "Pas encore prouvé de bout en bout : essaie le modèle principal, puis Hermes Agent."}
        </p>
        {v.courant && <Bouton petit variante="f" onClick={() => arreter.mutate()} disabled={arreter.isPending}>Arrêter</Bouton>}
        {v.paquet && !v.courant && <Bouton petit variante="f" onClick={() => redemarrer.mutate()} disabled={redemarrer.isPending}>{redemarrer.isPending || redemarrer.isSuccess ? "Redémarrage…" : "Redémarrer Hermes OS"}</Bouton>}
      </div>
      {v.courant && <div className="mt-3"><Avancement v={v} /></div>}
      <details className="mt-3">
        <summary className="cursor-pointer text-corps text-hermes-text">Quels modèles pour ce PC ?</summary>
        <PropositionModeles v={v} />
      </details>
      <details className="mt-3">
        <summary className="cursor-pointer text-corps text-hermes-text">Ton prénom et ta ville</summary>
        <Identite v={v} />
      </details>
      {echec ? <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(echec)}</p> : null}
      {GROUPES.map(([groupe, titre]) => (
        <section key={groupe} className="mt-5">
          <h4 className="text-lu font-medium text-hermes-text-bright">{titre}</h4>
          <ul>
            {v.elements.filter((e) => e.groupe === groupe).map((e) => {
              const action = geste(e);
              const page = e.page;
              return (
                <li key={e.id} className="border-t border-[var(--line)] py-2.5" data-testid={`installation-${e.id}`}>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    <div className="min-w-[200px] flex-1">
                      <p className="text-corps text-hermes-text-bright">{e.nom} <span className={MOTS[e.etat].couleur}>{e.groupe === "guide" && e.etat === "absent" ? "pas relié" : MOTS[e.etat].mot}</span></p>
                      <p className="text-corps text-hermes-muted">Pour {e.sert_a}{e.etat === "absent" && e.octets ? ` (${go(e.octets)})` : ""}.</p>
                      {e.detail && <p className={`text-corps ${e.etat === "echec" ? "text-[var(--alarm)]" : "text-hermes-muted"}`}>{e.detail}</p>}
                    </div>
                    {page && <Bouton petit onClick={() => ouvrir(page[0], page[1] || undefined)} aria-label={`Relier ${e.nom}`}>{e.etat === "absent" ? "Relier" : "Ouvrir"}</Bouton>}
                    {action && <Bouton petit disabled={lancer.isPending} aria-label={`${action} ${e.nom}`}
                      onClick={() => (e.etat === "absent" ? setConfirmer({ e, retirer: false }) : lancer.mutate(e))}>{action}</Bouton>}
                    {e.retirable && e.etat !== "en_cours" && <Bouton petit variante="f" onClick={() => setConfirmer({ e, retirer: true })} aria-label={`Retirer ${e.nom}`}>Retirer</Bouton>}
                  </div>
                  {confirmer?.e.id === e.id && (
                    <div role="dialog" aria-label={`${confirmer.retirer ? "Retirer" : "Installer"} ${e.nom}`} className="mt-2 rounded-xl border border-[color-mix(in_srgb,var(--hot)_55%,transparent)] p-3 text-corps text-hermes-text">
                      {confirmer.retirer ? <p>Ses fichiers ({go(e.octets)}) sont effacés de ce PC. Il faudra les télécharger à nouveau pour s&apos;en resservir.</p> : (
                        <>
                          <p>{[e.octets ? `${go(e.octets)} à télécharger` : "", e.memoire ? `en marche : ${e.memoire}` : ""].filter(Boolean).join(", ")}.</p>
                          <p>Licence : {e.lien ? <a className="underline" href={e.lien} target="_blank" rel="noreferrer">{e.licence}</a> : e.licence}. L&apos;installer, c&apos;est l&apos;accepter.</p>
                          {e.condition && <p className="mt-1 text-[var(--hot)]">{e.condition}</p>}
                        </>
                      )}
                      <div className="mt-2 flex gap-2">
                        {confirmer.retirer
                          ? <Bouton petit variante="p" onClick={() => retirer.mutate(e.id)} disabled={retirer.isPending}>Effacer</Bouton>
                          : <Bouton petit variante="p" onClick={() => lancer.mutate(e)} disabled={lancer.isPending}>{e.condition ? "J'ai compris, installer" : "Installer"}</Bouton>}
                        <Bouton petit variante="f" onClick={() => setConfirmer(null)}>Annuler</Bouton>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
