"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { messageErreur } from "@/features/garde/garde-ui";
import { installationClient, type VueInstallation } from "@/services/client";

const CHAMP = "mt-1 block w-full rounded-md border border-[var(--line)] bg-transparent px-2 py-1 text-corps text-hermes-text-bright";

/** Deux questions, aucune obligatoire : le prénom que Hermes OS emploie, la ville de la météo. Rien ne quitte ce PC, sauf la ville,
 *  demandée au service météo. */
export function Identite({ v }: { v: VueInstallation }) {
  const qc = useQueryClient();
  const [prenom, setPrenom] = useState(v.identite.prenom);
  const [ville, setVille] = useState(v.identite.ville);
  const garder = useMutation({ mutationFn: () => installationClient.sePresenter(prenom, ville), onSuccess: (d) => qc.setQueryData(["installation"], d) });
  const change = prenom.trim() !== v.identite.prenom || ville.trim() !== v.identite.ville;
  return (
    <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); garder.mutate(); }}>
      <label className="text-corps text-hermes-muted">Ton prénom<input className={CHAMP} value={prenom} maxLength={40} autoComplete="given-name" onChange={(e) => setPrenom(e.target.value)} /></label>
      <label className="text-corps text-hermes-muted">Ta ville, pour la météo<input className={CHAMP} value={ville} maxLength={80} onChange={(e) => setVille(e.target.value)} /></label>
      <Bouton petit type="submit" disabled={!change || garder.isPending}>Enregistrer</Bouton>
      {garder.isSuccess && !change ? <span role="status" className="text-corps text-hermes-muted">C&apos;est noté</span> : null}
      {garder.isError ? <p role="alert" className="w-full text-corps text-[var(--alarm)]">{messageErreur(garder.error)}</p> : null}
    </form>
  );
}
