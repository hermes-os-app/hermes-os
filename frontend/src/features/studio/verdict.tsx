"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type VerdictControle } from "@/services/api/studio";
import { champ, Erreur } from "./champs";
import { FideliteDuPlan } from "./fidelite";

const LIBELLE: Record<string, string> = { ok: "Gardé", reserve: "Gardé avec réserve", refaire: "À refaire", absent: "Pas encore jugé" };

/**
 * Le verdict d'un rendu, sous la main (audit D5, 2026-12-23) : caché derrière la planche de contrôle, il n'avait servi
 * qu'une fois sur 535 rendus. Le serveur garde avec lui les réglages du rendu ; la méthode les propose aux plans suivants.
 * La planche et ses questions restent à un clic (porte 3 de montage-video, 2026-12-13).
 */
export function Verdict({ chemin, video }: { chemin: string; video: boolean }) {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["studio", "verdict", chemin], queryFn: () => studioClient.verdict(chemin), retry: false });
  const [choix, setChoix] = useState<VerdictControle | "">("");
  const [note, setNote] = useState("");
  const [intention, setIntention] = useState("");
  const [planche, setPlanche] = useState(false);
  const p = useQuery({ queryKey: ["studio", "controle", chemin], queryFn: () => studioClient.controle(chemin), enabled: planche });
  const ecrire = useMutation({
    mutationFn: async (v: VerdictControle) => {
      const r = await studioClient.ecrireVerdict(chemin, v, note, intention || data?.intention || "");
      if (!r.success) throw new Error(r.error || "le verdict n'a pas pu s'écrire");
      return r;
    },
    onSuccess: (r) => {
      qc.setQueryData(["studio", "verdict", chemin], r); setChoix(""); setNote("");
      void qc.invalidateQueries({ queryKey: ["studio", "methode"] });
    },
  });
  const actuel = data?.verdict ?? "absent";
  return (
    <section className="st-verdict" aria-label="Verdict">
      <p><b>{LIBELLE[actuel]}</b>{data?.note ? ` : ${data.note}` : ""}</p>
      <Segment label="Verdict" valeur={choix || (actuel === "absent" ? "" as VerdictControle : actuel)} onChange={(v) => setChoix(v)}
        options={[{ id: "ok", label: "Garder" }, { id: "reserve", label: "Réserve" }, { id: "refaire", label: "À refaire" }]} />
      {choix && (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (choix === "ok" || note.trim()) ecrire.mutate(choix); }}>
          <label className="st-label">{choix === "ok" ? "Ce qui est réussi (facultatif)" : "Ce qui ne va pas"}
            <input aria-label="Raison du verdict" value={note} onChange={(e) => setNote(e.target.value)} placeholder={choix === "ok" ? "lumière juste, geste lisible" : "main de trop, image n°…"} className={`${champ} w-full`} /></label>
          <div className="flex flex-wrap gap-2"><Bouton type="submit" petit variante="p" disabled={ecrire.isPending || (choix !== "ok" && !note.trim())}>Écrire le verdict</Bouton>
            <Bouton petit onClick={() => setChoix("")}>Annuler</Bouton></div>
          {choix !== "ok" && !note.trim() && <p className="st-note">Une phrase suffit : elle évite de refaire la même erreur.</p>}
        </form>
      )}
      <Erreur texte={ecrire.error?.message} />
      <FideliteDuPlan chemin={chemin} />
      {video && !planche && <Bouton petit onClick={() => setPlanche(true)}>Planche de contrôle</Bouton>}
      {planche && (
        <div className="space-y-2 border border-hermes-border p-2">
          <div className="flex items-center gap-2"><p className="flex-1">Planche de contrôle</p><Bouton petit onClick={() => setPlanche(false)}>Fermer</Bouton></div>
          {p.isLoading && <p className="st-note">Planche en cours…</p>}
          <Erreur texte={(p.error as Error | null)?.message ?? (p.data && !p.data.success ? p.data.error : null)} />
          {p.data?.planche && <a href={studioClient.fichierUrl(p.data.planche)} target="_blank" rel="noreferrer"><img src={studioClient.fichierUrl(p.data.planche)} alt="Planche de contrôle : douze images du plan" className="w-full bg-black" /></a>}
          {p.data?.success && <p className="st-note">{p.data.images} images, une sur {p.data.pas} ; le numéro est celui de l&apos;image.</p>}
          <ol className="list-decimal space-y-0.5 pl-5 text-corps text-hermes-muted">{p.data?.questions?.map((q) => <li key={q}>{q}</li>)}</ol>
          <label className="st-label">Intention du plan
            <input aria-label="Intention du plan" placeholder={data?.intention || "ce que le spectateur doit comprendre à la fin du plan"} value={intention} onChange={(e) => setIntention(e.target.value)} className={`${champ} w-full`} /></label>
        </div>
      )}
    </section>
  );
}
