"use client";

/** « Changer de PC » (proposition 55, 2026-12-26) : tout dans un fichier, repris ailleurs, sans rien effacer là-bas. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Segment } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { sauvegardesClient, type ValiseDTO } from "@/services/api/sauvegardes";
import { Erreur, Replie, gio, quand } from "./garde-ui";

const CLE = ["garde", "valise"];
const PHRASE_MINI = 10;

export function resumeValise(d: ValiseDTO | undefined): string {
  if (d?.travail?.etat === "en_cours") return d.travail.quoi === "ouvrir" ? "vérification…" : "préparation…";
  if (d?.attente) return "reprise au prochain démarrage";
  if (d?.derniere && !d.derniere.fait) return "dernière reprise annulée";
  return "tout dans un fichier";
}

export function ChangerDePc() {
  const q = useQuery({ queryKey: CLE, queryFn: sauvegardesClient.valise, retry: false,
    refetchInterval: (x) => (x.state.data?.travail?.etat === "en_cours" ? 1500 : false) });
  return <Replie titre="Changer de PC" resume={resumeValise(q.data)}>{q.isError ? <Erreur quoi="Lecture impossible" erreur={q.error} /> : q.data?.travail ? <Detail d={q.data} /> : null}</Replie>;
}

function Detail({ d }: { d: ValiseDTO }) {
  const qc = useQueryClient();
  const [sens, setSens] = useState<"partir" | "arriver">("partir");
  const [phrase, setPhrase] = useState("");
  const [encore, setEncore] = useState("");
  const [fichier, setFichier] = useState("");
  const garder = (x: ValiseDTO) => { qc.setQueryData(CLE, x); setPhrase(""); setEncore(""); };
  const lancer = useMutation({ mutationFn: sauvegardesClient.faireLaValise, onSuccess: garder });
  const annuler = useMutation({ mutationFn: sauvegardesClient.annulerLaReprise, onSuccess: garder });
  const enCours = d.travail.etat === "en_cours" || lancer.isPending;
  const choisi = fichier || d.trouvees[0]?.chemin || "";

  if (d.attente) return (
    <div className="space-y-3 text-corps text-hermes-text">
      <p>La valise « {d.attente.source} » est vérifiée : {pluriel(d.attente.conversations, "conversation")}. Redémarre Hermes OS, ou ce PC : elle se mettra en place à ce moment-là.</p>
      {d.attente.ici ? <p>Ce PC a déjà {pluriel(d.attente.ici, "conversation")}. Elles seront mises de côté dans la quarantaine, pas effacées.</p> : null}
      <Bouton petit disabled={annuler.isPending} onClick={() => annuler.mutate()}>Annuler la reprise</Bouton>
    </div>
  );
  return (
    <div className="space-y-4 text-corps text-hermes-text">
      <Segment label="Sens" options={[{ id: "partir", label: "Quitter ce PC" }, { id: "arriver", label: "Arriver sur ce PC" }] as const} valeur={sens} onChange={setSens} />
      {sens === "partir"
        ? <p className="max-w-prose">Un seul fichier avec tes conversations, tes souvenirs, ton quotidien et tes réglages. Les modèles se retéléchargent là-bas. Tes mots de passe, tes clés et tes téléphones reliés n&apos;y sont pas : tu les remettras.</p>
        : <p className="max-w-prose">Pose le fichier dans tes téléchargements, sur le bureau ou sur une clé USB branchée. Il est vérifié d&apos;abord ; rien ne change avant le prochain démarrage.</p>}
      <form className="flex max-w-md flex-col gap-3" onSubmit={(e) => { e.preventDefault(); lancer.mutate({ phrase, ...(sens === "arriver" ? { fichier: choisi } : {}) }); }}>
        {sens === "arriver" ? (d.trouvees.length ? (
          <label className="flex flex-col gap-1.5">Fichier trouvé
            <select className="b-champ" value={choisi} onChange={(e) => setFichier(e.target.value)}>
              {d.trouvees.map((f) => <option key={f.chemin} value={f.chemin}>{f.nom} ({gio(f.octets)})</option>)}
            </select></label>
        ) : <p className="text-hermes-muted">Aucun fichier trouvé.{" "}<button type="button" className="min-h-8 text-hermes-sodium underline-offset-4 hover:underline" onClick={() => void qc.invalidateQueries({ queryKey: CLE })}>Chercher de nouveau</button></p>) : null}
        <label className="flex flex-col gap-1.5">Phrase de passe
          <input type="password" className="b-champ" autoComplete={sens === "partir" ? "new-password" : "off"} value={phrase} onChange={(e) => setPhrase(e.target.value)} /></label>
        {sens === "partir" ? <>
          <label className="flex flex-col gap-1.5">La même, encore une fois
            <input type="password" className="b-champ" autoComplete="new-password" value={encore} onChange={(e) => setEncore(e.target.value)} /></label>
          <p className="text-petit text-hermes-muted">Trois mots suffisent. Note-la : sans elle, personne ne pourra ouvrir le fichier, toi compris.</p>
          {encore && encore !== phrase ? <p role="alert" className="text-petit text-hermes-alarm">Les deux ne sont pas pareilles.</p> : null}
        </> : null}
        <Bouton type="submit" variante="p" className="self-start" disabled={enCours || phrase.trim().length < PHRASE_MINI || (sens === "partir" ? encore !== phrase : !choisi)}>
          {enCours ? (d.travail.quoi === "ouvrir" ? "Vérification…" : "Préparation…") : sens === "partir" ? "Faire le fichier" : "Vérifier le fichier"}</Bouton>
      </form>
      {d.travail.etat === "fait" && d.travail.quoi === "faire" ? <p role="status">C&apos;est fait : <span className="b-mono break-all text-petit">{d.travail.fichier}</span>, {gio(d.travail.octets ?? 0)}. Copie-le sur l&apos;autre PC.</p> : null}
      {d.travail.etat === "echec" ? <p role="alert" className="text-hermes-alarm">{d.travail.erreur}</p> : null}
      {d.derniere ? <p className={d.derniere.fait ? "text-hermes-muted" : "text-hermes-alarm"}>{d.derniere.fait
        ? `Reprise faite le ${quand(d.derniere.le)}.${d.derniere.ecart ? ` Ce qui était là est gardé dans ${d.derniere.ecart}.` : ""}` : d.derniere.detail}</p> : null}
      {lancer.isError ? <Erreur quoi="Refusé" erreur={lancer.error} /> : null}
    </div>
  );
}
