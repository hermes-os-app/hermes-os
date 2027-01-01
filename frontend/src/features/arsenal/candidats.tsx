"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { candidatsClient, type CandidatDTO } from "@/services/api/candidats";
import { nomsDeModeles } from "./candidats-logique";

const CLE = ["arsenal", "candidats"];
const go = (n: number) => `${n.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Go`;
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function useCandidats() {
  const qc = useQueryClient();
  const poser = { onSuccess: (d: { candidats: CandidatDTO[] }) => qc.setQueryData(CLE, d) };
  // Un modèle employé change la liste des modèles, les rôles et les bancs.
  const change = { onSuccess: (d: { candidats: CandidatDTO[] }) => { qc.setQueryData(CLE, d); void qc.invalidateQueries({ predicate: (x) => x.queryKey[0] !== "arsenal" }); } };
  const gestes = {
    q: useQuery({ queryKey: CLE, queryFn: candidatsClient.lire, retry: false,
      refetchInterval: (x) => (x.state.data?.candidats.some((c) => c.etat === "telechargement" || c.etat === "essai") ? 4_000 : x.state.data?.candidats.some((c) => c.etat === "nuit") ? 60_000 : false) }),
    garder: useMutation({ mutationFn: candidatsClient.garder, ...poser }), fiche: useMutation({ mutationFn: candidatsClient.fiche, ...poser }),
    essayer: useMutation({ mutationFn: candidatsClient.essayer, ...poser }), annuler: useMutation({ mutationFn: candidatsClient.annuler, ...poser }),
    retirer: useMutation({ mutationFn: candidatsClient.retirer, ...poser }), ouvrir: useMutation({ mutationFn: candidatsClient.ouvrir, ...poser }),
    employer: useMutation({ mutationFn: candidatsClient.employer, ...change }), cesser: useMutation({ mutationFn: candidatsClient.cesser, ...change }),
  };
  return { ...gestes, erreur: [gestes.ouvrir, gestes.fiche, gestes.essayer, gestes.annuler, gestes.retirer, gestes.employer, gestes.cesser].find((m) => m.isError)?.error };
}
type Gestes = ReturnType<typeof useCandidats>;

export function etatEnClair(c: CandidatDTO): string {
  if (c.etat === "nuit") return "Essai prévu cette nuit, entre 0 h 30 et 4 h, si la carte est libre";
  if (c.etat === "telechargement") return c.choisi && c.recu ? `Téléchargement : ${Math.min(99, Math.round((100 * c.recu) / c.choisi.octets))} %` : "Téléchargement…";
  if (c.etat === "essai") return "Essai en cours sur la carte, environ trois minutes";
  if (c.etat === "echec") return `Essai arrêté : ${c.erreur}`;
  if (c.employe) return "Employé : il est dans tes modèles";
  return c.verdict ?? (c.fiche ? "Prêt à essayer" : "Gardé, sans fiche");
}

function Fiche({ c, g }: { c: CandidatDTO; g: Gestes }) {
  const f = c.fiche!;
  const [choix, setChoix] = useState(c.choisi?.nom ?? f.conseille ?? f.fichiers[0].nom);
  const fichier = f.fichiers.find((x) => x.nom === choix) ?? f.fichiers[0];
  const [images, setImages] = useState(false);
  const occupe = c.etat === "telechargement" || c.etat === "essai" || c.etat === "nuit" || !!c.employe;
  const poids = f.source === "disque" ? "" : ` (${go(fichier.gio + (images ? f.images?.gio ?? 0 : 0))} à télécharger)`;
  const partage = fichier.place === "partage";
  const refus = f.connue === false ? "Ton llama.cpp ne connaît pas encore cette architecture. Mets-le à jour, puis refais la fiche."
    : f.ferme ? "Ce dépôt demande un compte Hugging Face." : fichier.tient === false && !partage ? "Ce fichier ne tient ni sur ta carte ni dans la mémoire du PC." : null;
  return (
    <div className="space-y-3">
      <dl className="flex flex-wrap gap-x-8 gap-y-2 text-corps">
        {[["Licence", `${f.licence.nom}${f.licence.libre ? ", usage commercial permis" : ", à lire avant un usage commercial"}`],
          ["Contexte annoncé", f.fenetre ? f.fenetre.toLocaleString("fr-FR") : "non indiqué"], ["Architecture", `${f.architecture || "non indiquée"}${f.connue === false ? ", inconnue de ton moteur" : ""}`]].map(([l, v]) => (
          <div key={l}><dt className="text-petit text-hermes-muted">{l}</dt><dd className="text-hermes-text-bright">{v}</dd></div>))}
      </dl>
      {(c.depots?.length ?? 0) > 1 ? (
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Dépôt
          <select className="b-champ" value={f.depot} disabled={occupe || g.fiche.isPending} onChange={(e) => g.fiche.mutate({ id: c.id, depot: e.target.value })}>
            {c.depots!.map((d) => <option key={d.depot} value={d.depot}>{d.depot} ({d.telechargements.toLocaleString("fr-FR")} téléchargements)</option>)}</select></label>
      ) : null}
      <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Fichier
        <select className="b-champ" value={fichier.nom} disabled={occupe} onChange={(e) => setChoix(e.target.value)}>
          {f.fichiers.map((x) => <option key={x.nom} value={x.nom}>{x.quant || x.nom}, {go(x.gio)}{x.place === "partage" ? " (partagé avec la mémoire du PC)" : x.tient === false ? " (trop gros)" : x.nom === f.conseille ? " (conseillé)" : ""}</option>)}</select>
        <span className="text-petit text-hermes-muted">{partage ? "Une partie vivra dans la mémoire du PC : il répondra plus lentement. L'essai dit de combien." : "La place se juge sur le fichier seul ; l'essai mesure la place réelle."}</span></label>
      {f.images && !occupe ? (
        <label className="flex min-h-11 items-center gap-2 text-corps text-hermes-text"><input type="checkbox" checked={images} onChange={(e) => setImages(e.target.checked)} />Lui donner aussi la lecture des images ({go(f.images.gio)})</label>) : null}
      {refus ? <p className="text-corps text-hermes-alarm">{refus}</p> : null}
      {c.etat === "nuit" ? <Bouton petit disabled={g.annuler.isPending} onClick={() => g.annuler.mutate(c.id)}>Annuler l&apos;essai de cette nuit</Bouton>
        : occupe ? null : (
          <div className="flex flex-wrap gap-2">
            <Bouton petit variante="p" disabled={!!refus || g.essayer.isPending} onClick={() => g.essayer.mutate({ id: c.id, fichier: fichier.nom, quand: "nuit", images })}>Essayer cette nuit{poids}</Bouton>
            <Bouton petit disabled={!!refus || g.essayer.isPending} onClick={() => g.essayer.mutate({ id: c.id, fichier: fichier.nom, quand: "maintenant", images })}>Essayer maintenant</Bouton>
          </div>)}
    </div>
  );
}

function Mesure({ c }: { c: CandidatDTO }) {
  const m = c.mesure!;
  return (
    <div className="space-y-2">
      <p className="text-corps text-hermes-text">{m.ecriture_tok_s.toLocaleString("fr-FR")} jetons par seconde, prêt en {m.charge_s.toLocaleString("fr-FR")} s
        {m.carte_gio !== null ? `, ${m.carte_gio.toLocaleString("fr-FR")} Go sur la carte` : ""} avec {m.fenetre.toLocaleString("fr-FR")} de contexte.</p>
      <ul>{m.epreuves.map((e) => (
        <li key={e.nom} className="border-t border-hermes-border py-2 text-corps first:border-t-0">
          <span className="flex items-center gap-2 text-hermes-text-bright"><Pt etat={e.reussi ? "o" : "a"} />{e.nom} : {e.reussi ? "réussi" : e.coupee ? "réponse coupée" : "raté"}</span>
          <span className="mt-0.5 block break-words text-petit text-hermes-muted">{e.reponse || "Aucune réponse"}</span>
        </li>))}</ul>
    </div>
  );
}

/** Tout ce qui se fait d'un sujet : sa fiche, son essai, puis son emploi. */
export function Sujet({ c, g }: { c: CandidatDTO; g: Gestes }) {
  const [sur, setSur] = useState(false);
  const occupe = c.etat === "telechargement" || c.etat === "essai";
  return (
    <div className="space-y-4">
      {c.extrait ? <p className="max-w-prose border-l-2 border-hermes-border pl-3 text-corps text-hermes-muted">{c.extrait}</p> : null}
      {c.mesure ? <Mesure c={c} /> : null}
      {c.employe ? (
        <div className="space-y-2 text-corps text-hermes-text">
          <p>Il se choisit maintenant dans la conversation, dans Rôles et dans Bancs. Avant de lui confier l&apos;Atelier, passe-le aux bancs : l&apos;essai court ne mesure qu&apos;un appel d&apos;outil.</p>
          <Bouton petit disabled={g.cesser.isPending} onClick={() => g.cesser.mutate(c.id)}>Cesser de l&apos;employer</Bouton>
        </div>
      ) : c.etat === "fini" ? <Bouton variante="p" disabled={g.employer.isPending} onClick={() => g.employer.mutate(c.id)}>Employer ce modèle</Bouton> : null}
      {c.fiche ? <Fiche key={c.fiche.depot} c={c} g={g} /> : <Bouton petit variante="p" disabled={g.fiche.isPending} onClick={() => g.fiche.mutate({ id: c.id })}>{g.fiche.isPending ? "Recherche…" : "Chercher sa fiche"}</Bouton>}
      {occupe || c.employe ? null : sur
        ? <div className="flex flex-wrap items-center gap-2 text-corps text-hermes-text">Retirer ce sujet{c.modele || c.mesure || c.choisi ? (c.fiche?.source === "disque" ? " (ton fichier reste)" : " et ses fichiers téléchargés") : ""} ?
            <Bouton petit variante="a" disabled={g.retirer.isPending} onClick={() => g.retirer.mutate(c.id)}>Retirer</Bouton><Bouton petit onClick={() => setSur(false)}>Garder</Bouton></div>
        : <Bouton petit variante="f" onClick={() => setSur(true)}>Retirer de la liste</Bouton>}
    </div>
  );
}

function Saisie({ g, briefing, apres }: { g: Gestes; briefing?: string; apres?: () => void }) {
  const [sujet, setSujet] = useState("");
  const garder = (sujet: string, extrait?: string) => g.garder.mutate({ sujet, extrait }, { onSuccess: () => { setSujet(""); apres?.(); } });
  const noms = nomsDeModeles(briefing);
  return (
    <div className="space-y-2">
      {noms.length ? <div className="flex flex-wrap gap-2">{noms.map((n) => <Bouton key={n.nom} petit disabled={g.garder.isPending} onClick={() => garder(n.nom, n.phrase)}>Garder « {n.nom} »</Bouton>)}</div> : null}
      <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (sujet.trim()) garder(sujet); }}>
        <label className="flex min-w-0 flex-[1_1_220px] flex-col gap-1.5 text-corps text-hermes-text">Nom du modèle, ou adresse de sa page Hugging Face
          <input className="b-champ" value={sujet} onChange={(e) => setSujet(e.target.value)} /></label>
        <Bouton type="submit" disabled={!sujet.trim() || g.garder.isPending}>Garder</Bouton>
      </form>
      {g.garder.isError ? <p role="alert" className="text-corps text-hermes-alarm">{message(g.garder.error)}</p> : null}
    </div>
  );
}

/** Foyer › briefing : garder un modèle entendu ce matin, sans quitter la page. */
export function GarderUnModele({ briefing }: { briefing: string }) {
  const g = useCandidats();
  const [fait, setFait] = useState(false);
  return (
    <Repli titre="Garder un modèle entendu ce matin" testid="garder-un-modele">
      {fait ? <p role="status" className="text-corps text-hermes-text">Gardé. Sa fiche t&apos;attend dans Arsenal, Catalogue.</p> : <Saisie g={g} briefing={briefing} apres={() => setFait(true)} />}
    </Repli>
  );
}
