"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { studioClient, type BruitagePose } from "@/services/api/studio";
import { champ, Erreur, Nombre, nomCourt } from "./champs";

const SOURCE_SON: Record<string, string> = { banque: "banque", openverse: "Openverse CC0", earshot: "fabriqué" };

/** Trouver le son d'une action et le poser à l'instant voulu (montage-video §5, 2026-12-13). */
export function Bruitage({ poses, setPoses, instant, idees = [], ouvert = false }: { poses: BruitagePose[]; setPoses: (f: (p: BruitagePose[]) => BruitagePose[]) => void; instant: number;
  /** Ce que les consignes des plans disent entendre, avec l'instant où le plan commence. */
  idees?: { nom: string; texte: string; debut: number }[];
  ouvert?: boolean;
}) {
  const [description, setDescription] = useState("");
  const [categorie, setCategorie] = useState("divers");
  const [enLigne, setEnLigne] = useState(true);
  // Le curseur de la frise dit où poser ; taper un instant l'emporte.
  const [tape, setTape] = useState<number | null>(null);
  const debut = tape ?? Math.round(instant * 100) / 100;
  const chercher = useMutation({ mutationFn: (toujours: boolean) => studioClient.trouverSon(description, categorie, enLigne || toujours, true, toujours) });
  return (
    <details open={ouvert} className="border border-hermes-border p-2 text-corps text-hermes-muted">
      <summary className="cursor-pointer text-hermes-text">Bruitage{poses.length ? ` · ${poses.length} posé(s)` : ""}</summary>
      <div className="mt-2 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Son cherché" placeholder="en anglais : wings flapping, a door slams…" value={description}
            onChange={(e) => setDescription(e.target.value)} className={`${champ} min-w-0 flex-1`} />
          <input aria-label="Catégorie du son" value={categorie} onChange={(e) => setCategorie(e.target.value)} className={`${champ} w-24`} />
          <label className="flex items-center gap-1"><input type="checkbox" checked={enLigne} onChange={(e) => setEnLigne(e.target.checked)} />Openverse</label>
          <Bouton petit variante="p" disabled={!description.trim() || chercher.isPending} onClick={() => chercher.mutate(false)}>
            {chercher.isPending ? "Écoute…" : "Chercher"}</Bouton>
          <Bouton petit disabled={!description.trim() || chercher.isPending} onClick={() => chercher.mutate(true)}>Chercher aussi en ligne</Bouton>
        </div>
        {idees.length > 0 && (
          <div className="space-y-1">Entendu dans tes consignes
            <div className="flex flex-wrap gap-1.5">{idees.map((x) => (
              <Bouton key={`${x.nom}-${x.texte}`} petit title={`« ${x.nom} »`} onClick={() => { setDescription(x.texte); setTape(Math.round(x.debut * 100) / 100); }}>{x.texte.length > 46 ? `${x.texte.slice(0, 45)}…` : x.texte}</Bouton>
            ))}</div>
          </div>
        )}
        <p className="text-corps text-hermes-dim">Banque d&apos;abord, puis Openverse (CC0 et domaine public), puis fabrication par earshot. Le classement est fait à l&apos;écoute ; écoute quand même avant de poser.</p>
        <Erreur texte={chercher.data && !chercher.data.success ? chercher.data.error : chercher.error?.message} />
        {chercher.data?.etapes && <p className="text-petit text-hermes-muted">{chercher.data.etapes.join(" → ")}</p>}
        <span className="flex items-center gap-2">Poser à (s)
          <Nombre libelle="Instant du bruitage" valeur={debut} p={{ mini: 0, maxi: 3600, genre: "decimal" }} className="w-20" onChange={(v) => setTape(v === "" ? null : v)} /></span>
        <ul className="space-y-1.5">
          {chercher.data?.candidats?.map((c) => (
            <li key={c.path} className="space-y-1 border border-hermes-border p-1.5">
              <p className="text-petit text-hermes-text">{c.verdict}{c.z ? ` · z ${c.z.toFixed(1)}` : ""} · {SOURCE_SON[c.source] ?? c.source} · {nomCourt(c.path)}</p>
              {c.sounds_most_like && <p className="text-petit text-hermes-muted">ressemble à : {c.sounds_most_like}</p>}
              <div className="flex items-center gap-2">
                <audio src={studioClient.fichierUrl(c.path)} controls preload="none" className="h-8 min-w-0 flex-1" />
                <Bouton petit onClick={() => setPoses((p) => [...p, { chemin: c.path, debut_s: debut, volume: 1 }])}>Poser à {debut} s</Bouton>
              </div>
            </li>
          ))}
        </ul>
        {poses.length > 0 && (
          <ol className="space-y-1">
            {poses.map((b, i) => (
              <li key={`${b.chemin}-${i}`} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate b-mono text-corps text-hermes-text">{b.debut_s} s · {nomCourt(b.chemin)}</span>
                <Nombre libelle={`Volume de ${nomCourt(b.chemin)}`} valeur={b.volume} p={{ mini: 0, maxi: 2, genre: "decimal" }} className="w-16"
                  onChange={(v) => v !== "" && setPoses((p) => p.map((x, j) => (j === i ? { ...x, volume: v } : x)))} />
                <Bouton petit aria-label={`Retirer le bruitage ${nomCourt(b.chemin)}`} onClick={() => setPoses((p) => p.filter((_, j) => j !== i))}>×</Bouton>
              </li>
            ))}
          </ol>
        )}
      </div>
    </details>
  );
}
