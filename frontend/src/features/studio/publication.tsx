"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { studioClient, type PublicationDTO } from "@/services/api/studio";
import { nomLisible } from "./assistant";
import { champ, Erreur, nomCourt } from "./champs";

interface Fiche { titre: string; legende: string; mots_cles: string; date: string; couverture_s?: number }
const ficheDe = (d?: PublicationDTO): Fiche => ({ titre: d?.titre ?? "", legende: d?.legende ?? "", mots_cles: (d?.mots_cles ?? []).join(", "), date: d?.date ?? "" });

function Paquet({ chemin, projet }: { chemin: string; projet: string }) {
  const qc = useQueryClient();
  const cle = ["studio", "publication", chemin];
  const { data, error } = useQuery({ queryKey: cle, queryFn: () => studioClient.publication(chemin) });
  const [f, setF] = useState<Fiche | null>(null);
  const [langue, setLangue] = useState(/_en(_|\.|$)/i.test(nomCourt(chemin)) ? "en" : "fr");
  const [copie, setCopie] = useState(false);
  const lecteur = useRef<HTMLVideoElement>(null);
  useEffect(() => { if (data?.success) setF((x) => x ?? ficheDe(data)); }, [data]);
  const enregistrer = useMutation({
    mutationFn: async (x: Fiche) => { const r = await studioClient.preparerPublication({ chemin, ...x }); if (!r.success) throw new Error(r.error || "le paquet n'a pas pu s'écrire"); return r; },
    onSuccess: (r) => { qc.setQueryData(cle, r); setF(ficheDe(r)); },
  });
  const proposer = useMutation({
    mutationFn: async () => { const r = await studioClient.proposerPublication(projet, langue); if (!r.success) throw new Error(r.error || "pas de proposition"); return r; },
  });
  const envoyer = useMutation({ mutationFn: () => studioClient.envoyerPublication(chemin) });
  if (!f) return <><p role="status" className="st-note">Lecture…</p><Erreur texte={(error as Error | null)?.message ?? (data && !data.success ? data.error : null)} /></>;
  const change = (x: Partial<Fiche>) => { setF({ ...f, ...x }); setCopie(false); };
  const modifie = JSON.stringify(f) !== JSON.stringify(ficheDe(data));
  const p = proposer.data;
  const texte = [f.titre, f.legende, f.mots_cles.split(",").map((m) => m.replace(/[^\p{L}\p{N}_]/gu, "")).filter(Boolean).map((m) => `#${m}`).join(" ")].filter(Boolean).join("\n\n");
  return (
    <div className="st-paquet">
      <div className="space-y-2">
        <video ref={lecteur} src={studioClient.apercuUrl(chemin)} controls preload="metadata" className="st-grand" aria-label="Film à publier" />
        <div className="flex flex-wrap items-center gap-2">
          <Bouton petit onClick={() => change({ couverture_s: Math.round((lecteur.current?.currentTime ?? 0) * 100) / 100 })}>Prendre cette image pour couverture</Bouton>
          <span className="st-note">{f.couverture_s !== undefined ? `Image à ${String(f.couverture_s).replace(".", ",")} s, à enregistrer` : data?.couverture ? "Couverture enregistrée" : "Pas encore de couverture"}</span>
        </div>
        {data?.couverture && f.couverture_s === undefined && <img src={`${studioClient.vignetteUrl(data.couverture)}`} alt="Couverture enregistrée" className="max-h-40" />}
        <ul className="st-points" aria-label="Ce qui est prêt">
          {data?.points?.map((x) => <li key={x.id}><Pt etat={x.ok ? "o" : x.ok === null ? undefined : "a"} /><span>{x.titre}{x.ok ? ", prêt" : ` : ${x.texte}`}</span></li>)}
        </ul>
      </div>
      <form className="st-champs" onSubmit={(e) => { e.preventDefault(); enregistrer.mutate(f); }}>
        <div className="flex flex-wrap items-center gap-2">
          <Bouton petit disabled={proposer.isPending} onClick={() => proposer.mutate()}>{proposer.isPending ? "Écriture…" : "Proposer un texte"}</Bouton>
          <select aria-label="Langue du texte" value={langue} onChange={(e) => setLangue(e.target.value)} className={champ}><option value="fr">en français</option><option value="en">en anglais</option></select>
        </div>
        <Erreur texte={proposer.error?.message} />
        {p && (
          <div className="st-proposition"><b>{p.titre}</b><p>{p.legende}</p><p>{p.mots_cles?.join(", ")}</p>
            <div className="flex gap-2"><Bouton petit variante="p" onClick={() => { change({ titre: p.titre ?? "", legende: p.legende ?? "", mots_cles: (p.mots_cles ?? []).join(", ") }); proposer.reset(); }}>Utiliser</Bouton><Bouton petit onClick={() => proposer.reset()}>Garder le mien</Bouton></div></div>
        )}
        <label>Titre<input aria-label="Titre" value={f.titre} onChange={(e) => change({ titre: e.target.value })} className={`${champ} w-full`} /><small>{f.titre.length} sur 100 caractères</small></label>
        <label>Légende<textarea aria-label="Légende" rows={5} value={f.legende} onChange={(e) => change({ legende: e.target.value })} className={`${champ} w-full`} /></label>
        <label>Mots-clés<input aria-label="Mots-clés" value={f.mots_cles} onChange={(e) => change({ mots_cles: e.target.value })} placeholder="mythologie, Prométhée, anime" className={`${champ} w-full`} /><small>Séparés par des virgules ; ils deviennent des mots-dièse.</small></label>
        <label>Date prévue<input type="datetime-local" aria-label="Date prévue" value={f.date} onChange={(e) => change({ date: e.target.value })} className={champ} /><small>Un pense-bête : rien ne part tout seul.</small></label>
        <div className="flex flex-wrap gap-2">
          <Bouton type="submit" variante="p" disabled={enregistrer.isPending || (!modifie && Boolean(data?.prete))}>{enregistrer.isPending ? "Écriture…" : "Enregistrer le paquet"}</Bouton>
          <Bouton disabled={!texte} onClick={() => { void navigator.clipboard?.writeText(texte).then(() => setCopie(true)); }}>{copie ? "Copié" : "Copier le texte"}</Bouton>
          <Bouton disabled={!data?.prete || modifie || envoyer.isPending} onClick={() => envoyer.mutate()}>{envoyer.isPending ? "Envoi…" : "Envoyer sur mon téléphone"}</Bouton>
        </div>
        {modifie && data?.prete && <p className="st-note">Enregistre avant d&apos;envoyer.</p>}
        {enregistrer.data && !modifie && <p role="status">Paquet écrit à côté du film.</p>}
        {envoyer.data && <p role="status">{envoyer.data.envois?.filter((x) => x.envoye).map((x) => x.quoi).join(", ") || "Rien"} sur ton téléphone{envoyer.data.error ? ` ; pas parti : ${envoyer.data.error}` : ""}.</p>}
        <Erreur texte={enregistrer.error?.message ?? envoyer.error?.message} />
      </form>
    </div>
  );
}

/** Tout ce qu'il faut pour mettre un film en ligne, sauf le mettre en ligne : ce geste est le tien (audit D7, 2026-12-23). */
export function Publier({ projet, onDecliner, onMontage, onResultats }: { projet: string; onDecliner: () => void; onMontage: () => void; onResultats: () => void }) {
  const { data, error } = useQuery({ queryKey: ["studio", "exports", projet], queryFn: () => studioClient.exportsDuProjet(projet) });
  const [choisi, setChoisi] = useState("");
  const films = data?.exports ?? [];
  const chemin = choisi || films[0] || "";
  return (
    <section aria-label="Publier">
      <div className="st-rang st-publier">
        {films.length > 1 && <label>Film <select aria-label="Film" value={chemin} onChange={(e) => setChoisi(e.target.value)} className={champ}>{films.map((f) => <option key={f} value={f}>{nomLisible(f)}{f.includes("/montage/") ? " (montage d'essai)" : ""}</option>)}</select></label>}
        <Bouton onClick={onDecliner}>Décliner le film</Bouton><button type="button" className="st-lien" onClick={onResultats}>Résultats de la chaîne</button>
        <p className="st-note">Rien n&apos;est publié tout seul : le Studio prépare, tu publies.</p>
      </div>
      <Erreur texte={(error as Error | null)?.message} />
      {data && !films.length && <div className="st-vide"><h2>Aucun film exporté pour l&apos;instant</h2><p>Le montage assemble les plans et en fait un fichier à publier.</p><div><Bouton variante="p" onClick={onMontage}>Ouvrir le montage</Bouton></div></div>}
      {chemin && <Paquet key={chemin} chemin={chemin} projet={projet} />}
    </section>
  );
}
