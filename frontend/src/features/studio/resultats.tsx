"use client";

import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { studioClient, type ResultatDTO } from "@/services/api/studio";
import { Erreur } from "./champs";
import { Dialogue } from "./dialogue";

const nombre = (n: number) => n.toLocaleString("fr-FR");
const pct = (n: number | null) => (n === null ? "—" : `${n.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %`);

async function enBase64(f: File): Promise<string> {
  const octets = new Uint8Array(await f.arrayBuffer());
  let s = "";
  for (let i = 0; i < octets.length; i += 32768) s += String.fromCharCode(...octets.subarray(i, i + 32768));
  return btoa(s);
}

/** Au-dessus ou au-dessous de la médiane de la chaîne : dit en mots, jamais par la seule couleur. */
export function place(v: ResultatDTO, repere?: { vues: number }): string {
  if (!repere?.vues) return "";
  const r = v.vues / repere.vues;
  return r >= 1.5 ? `${r.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} fois ta médiane` : r <= 0.67 ? "sous ta médiane" : "dans ta médiane";
}

/** Ce que chaque Short a donné (proposition 44). Les chiffres viennent d'un fichier exporté : aucun compte à relier. */
export function Resultats({ onFermer }: { onFermer: () => void }) {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["studio", "resultats"], queryFn: studioClient.resultats });
  const [source, setSource] = useState("youtube");
  const champ = useRef<HTMLInputElement>(null);
  const importer = useMutation({
    mutationFn: async (f: File) => {
      const r = await studioClient.importerResultats(source, await enBase64(f));
      if (!r.success) throw new Error(r.error || "fichier illisible");
      return r;
    },
    onSuccess: (r) => qc.setQueryData(["studio", "resultats"], r),
  });
  const videos = data?.videos ?? [];
  return (
    <Dialogue titre="Résultats de la chaîne" large onFermer={onFermer}>
      <div className="flex flex-wrap items-center gap-3">
        <Segment label="Plateforme" options={[{ id: "youtube", label: "YouTube" }, { id: "tiktok", label: "TikTok" }]} valeur={source} onChange={setSource} />
        <Bouton variante={videos.length ? undefined : "p"} disabled={importer.isPending} onClick={() => champ.current?.click()}>{importer.isPending ? "Lecture…" : "Importer un export"}</Bouton>
        <input ref={champ} type="file" accept=".csv,.zip,.tsv" hidden aria-label="Fichier exporté"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) importer.mutate(f); e.target.value = ""; }} />
        {data?.le ? <span className="st-note">Dernier import le {new Date(data.le * 1000).toLocaleDateString("fr-FR")}</span> : null}
      </div>
      <p className="st-note">Dans YouTube Studio : Données analytiques, Mode avancé, puis la flèche de téléchargement. Dépose le fichier tel quel, zip compris. Rien ne sort de ta machine.</p>
      {importer.data ? <p role="status">{nombre(importer.data.lues ?? 0)} vidéos lues.</p> : null}
      <Erreur texte={importer.error?.message} />
      {videos.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <caption className="sr-only">Résultats, de la vidéo la plus vue à la moins vue</caption>
            <thead><tr>{["Vidéo", "Vues", "Part regardée", "Regardé plutôt que passé"].map((c, i) => <th key={c} scope="col" className={`st-note py-1 pr-4 font-normal ${i ? "text-right" : ""}`}>{c}</th>)}</tr></thead>
            <tbody>
              {videos.map((v) => (
                <tr key={v.cle} className="border-t border-hermes-border align-top">
                  <th scope="row" className="py-2 pr-4 font-normal">{v.titre}
                    <span className="st-note block">{[v.projet && v.projet.replace(/-/g, " "), place(v, data?.reperes[v.source])].filter(Boolean).join(" · ")}</span>
                    {v.accroche ? <span className="st-note block">Accroche : « {v.accroche} »</span> : null}</th>
                  <td className="py-2 pr-4 text-right tabular-nums">{nombre(v.vues)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{pct(v.retention)}</td>
                  <td className="py-2 pr-4 text-right tabular-nums">{pct(v.vus_pas_passes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p>Aucun résultat pour l&apos;instant.</p>}
      {videos.length > 0 && videos.length < (data?.mini ?? 4) ? <p className="st-note">À partir de {data?.mini} vidéos, chacune se compare à ta médiane.</p> : null}
    </Dialogue>
  );
}
