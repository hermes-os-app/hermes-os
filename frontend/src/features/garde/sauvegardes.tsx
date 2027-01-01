"use client";

/** Les sauvegardes (audit C9) : où elles vont, si la dernière a réussi, si elle se restaure. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { pluriel } from "@/lib/noms";
import { sauvegardesClient, type CopieDTO, type SauvegardesDTO } from "@/services/api/sauvegardes";
import { ChangerDePc } from "./valise";
import { Erreur, KV, Replie, gio, quand } from "./garde-ui";

const CLE = ["garde", "sauvegardes"];

/** Ce que dit la section repliée : la panne d'abord, puis l'absence, puis la date. */
export function resumeSauvegardes(d: SauvegardesDTO | undefined): string {
  if (!d) return "lecture…";
  const r = d.resultats, derniere = Math.max(r.copie?.le ?? 0, r.chiffree?.le ?? 0);
  if (r.echec_copie || r.echec_chiffree) return "dernière copie en échec";
  if (r.essai && !r.essai.fait) return "restauration en échec";
  if (!derniere) return d.reglages.disque || d.reglages.disque_chiffre ? "première copie dimanche" : "aucun disque choisi";
  return `copie du ${quand(derniere)}`;
}

export function Sauvegardes() {
  return <><CopiesDuDimanche /><ChangerDePc /><PrendreSesDonnees /></>;
}

/** Quitter Hermes OS sans rien y laisser : des fichiers que tout logiciel ouvre (2026-12-31). */
function PrendreSesDonnees() {
  return (
    <Replie titre="Prendre tes données" resume="à lire sans Hermes OS">
      <p className="text-corps text-hermes-text">Conversations, souvenirs, quotidien, projets et papiers, en texte et en fichiers ordinaires. Aucun mot de passe dedans, et le fichier n&apos;est pas chiffré : range-le en lieu sûr.</p>
      <a className="b-bouton mt-3 inline-flex" href={sauvegardesClient.urlExport} download>Télécharger mes données</a>
    </Replie>
  );
}

function CopiesDuDimanche() {
  const q = useQuery({ queryKey: CLE, queryFn: sauvegardesClient.lire, retry: false });
  return (
    <Replie titre="Sauvegardes" resume={q.isError ? "illisibles" : resumeSauvegardes(q.data)}>
      {q.isError ? <Erreur quoi="Sauvegardes illisibles" erreur={q.error} /> : q.data ? <Detail d={q.data} /> : null}
    </Replie>
  );
}

/** Une copie qui a sauté des fichiers n'est pas complète : l'écran doit le dire, sinon elle passe pour réussie. */
function Oublis({ c }: { c: CopieDTO | undefined }) {
  if (!c?.ratees?.length) return null;
  const n = c.ratees.length, reste = n - 5;
  return <p role="status" className="py-1 text-corps text-[var(--alarm)] [overflow-wrap:anywhere]">{pluriel(n, "fichier mal lu", "fichiers mal lus")} pendant la dernière copie : {c.ratees.slice(0, 5).join(", ")}{reste > 0 ? `, et ${reste} de plus` : ""}.</p>;
}

const ligne = (c: CopieDTO | undefined) => (c ? `${quand(c.le)}, ${gio(c.octets)}` : "aucune");

function Detail({ d }: { d: SauvegardesDTO }) {
  const r = d.resultats, essai = r.essai;
  const echecs = [["Copie en clair", r.echec_copie], ["Copie chiffrée", r.echec_chiffree]] as const;
  return (
    <div data-testid="sauvegardes">
      {echecs.map(([nom, e]) => (e ? <p key={nom} role="alert" className="py-1 text-corps text-[var(--alarm)]">{nom} : échec le {quand(e.le)}. {e.raison}</p> : null))}
      <KV k="Copie en clair" v={ligne(r.copie)} terne={!r.copie} titre={r.copie?.fichier} />
      <KV k="Copie chiffrée" v={ligne(r.chiffree)} terne={!r.chiffree} titre={r.chiffree?.fichier} />
      <Oublis c={r.copie ?? r.chiffree} />
      <KV k="Dernier essai de restauration" terne={!essai} v={!essai ? "jamais" : essai.fait ? `réussi le ${quand(essai.le)}` : `en échec le ${quand(essai.le)}`} />
      {essai ? <p className={`py-2 text-corps ${essai.fait ? "text-hermes-muted" : "text-[var(--alarm)]"}`}>{essai.fait
        ? `La copie a été ouverte dans un dossier temporaire : ${pluriel(essai.bases ?? 0, "base intacte", "bases intactes")}, ${(essai.lignes ?? 0).toLocaleString("fr-FR")} lignes, le même compte que le jour de la copie.`
        : essai.detail}</p> : null}
      <p className="mt-4 max-w-prose text-corps text-hermes-text">
        Chaque dimanche, {gio(d.estimation.octets)} avant compression, dont {pluriel(d.estimation.bases, "base")}. Une fois par mois, la copie est restaurée à part pour vérifier qu&apos;elle s&apos;ouvre.
      </p>
      <Replie titre="Ce qui n'est pas copié" resume={gio(d.estimation.ecartes.reduce((n, e) => n + e.octets, 0))}>
        <ul>{d.estimation.ecartes.map((e) => <li key={e.chemin} className="py-1 text-corps text-hermes-text">{e.chemin}, {gio(e.octets)} : {e.raison}.</li>)}</ul>
      </Replie>
      <Reglages d={d} />
    </div>
  );
}

function Reglages({ d }: { d: SauvegardesDTO }) {
  const qc = useQueryClient();
  const [v, setV] = useState({ ...d.reglages, dossiers: d.reglages.dossiers.join("\n") });
  const regler = useMutation({ mutationFn: sauvegardesClient.regler, onSuccess: (x) => qc.setQueryData(CLE, x) });
  const choisi = d.reglages.disque || d.reglages.disque_chiffre;
  const points = [...new Set([...d.disques.map((x) => x.point), d.reglages.disque, d.reglages.disque_chiffre].filter(Boolean))];
  const choix = (nom: string, cle: "disque" | "disque_chiffre") => (
    <label className="flex flex-col gap-1.5 text-corps text-hermes-text">{nom}
      <select className="b-champ" value={v[cle]} onChange={(e) => setV({ ...v, [cle]: e.target.value })}>
        <option value="">Aucune</option>
        {!points.length ? <option disabled>Branche une clé USB ou un disque externe</option> : null}
        {points.map((p) => { const x = d.disques.find((y) => y.point === p); return <option key={p} value={p}>{p} ({x ? `${gio(x.libre)} libres` : "débranché"})</option>; })}
      </select></label>
  );
  return (
    <form className="mt-6 flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); regler.mutate({ ...v, dossiers: v.dossiers.split("\n").map((x) => x.trim()).filter(Boolean) }); }}>
      <div className="flex flex-wrap gap-4 [&>*]:min-w-0 [&>*]:flex-[1_1_240px]">{choix("Copie en clair sur", "disque")}{choix("Copie chiffrée sur", "disque_chiffre")}</div>
      <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Autres dossiers à copier, un par ligne
        <textarea className="b-champ" rows={2} value={v.dossiers} spellCheck={false} onChange={(e) => setV({ ...v, dossiers: e.target.value })} /></label>
      <Bouton type="submit" variante="p" className="self-start" disabled={regler.isPending}>Enregistrer</Bouton>
      {regler.isError ? <Erreur quoi="Réglage refusé" erreur={regler.error} /> : null}
      {choisi && !d.programmee ? <p role="alert" className="text-corps text-[var(--alarm)]">Le minuteur n&apos;est pas installé, aucune copie ne partira. Enregistre à nouveau ; si rien ne change, relance l&apos;installation de Hermes OS.</p> : null}
      {d.cle ? <p className="max-w-prose text-corps text-hermes-text">La clé de la copie chiffrée est dans <span className="b-mono text-petit">{d.cle}</span> : recopie-la dans ton gestionnaire de mots de passe ou sur un papier rangé hors de chez toi. Sans elle, personne ne peut ouvrir la copie, toi compris, et elle disparaît avec ce PC s&apos;il est volé.</p> : null}
    </form>
  );
}
