"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { automatismesClient, type AutomatismesDTO, type NouvelleRegle, type RegleDTO } from "@/services/api/automatismes";
import { Carte, Erreur, Replie, Vide, messageErreur, quand } from "./garde-ui";
import { ReglesAvant } from "./regles-avant";

const CLE = ["garde", "automatismes"];
const JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"];
const JOURS_LONGS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"];

function useAutomatismes() {
  const qc = useQueryClient();
  const poser = { onSuccess: (d: AutomatismesDTO) => qc.setQueryData(CLE, d) };
  return {
    q: useQuery({ queryKey: CLE, queryFn: automatismesClient.lire, retry: false }),
    basculer: useMutation({ mutationFn: ({ id, active }: { id: string; active: boolean }) => automatismesClient.basculer(id, active), ...poser }),
    retirer: useMutation({ mutationFn: automatismesClient.retirer, ...poser }),
    creer: useMutation({ mutationFn: automatismesClient.creer, ...poser }),
  };
}

function Ligne({ r, a, detail }: { r: RegleDTO; a: ReturnType<typeof useAutomatismes>; detail?: boolean }) {
  const d = r.dernier;
  return (
    <li className="garde-ligne">
      <button type="button" role="switch" aria-checked={r.active} aria-label={r.phrase} disabled={a.basculer.isPending} className="garde-bascule"
        onClick={() => a.basculer.mutate({ id: r.id, active: !r.active })}><i aria-hidden /></button>
      <span className="min-w-0 flex-1">
        <span className={r.active ? "text-hermes-text-bright" : "text-hermes-muted"}>{r.phrase}</span>
        {detail || (d && !d.fait) ? <span className={`block text-petit ${d && !d.fait ? "text-[var(--alarm)]" : "text-hermes-muted"}`}>
          {d ? `${d.fait ? "Dernier passage" : "Dernier passage en échec"} ${quand(d.le)} : ${d.detail}` : "Pas encore déclenchée"}</span> : null}
      </span>
      {detail ? <Bouton petit variante="f" aria-label={`Retirer : ${r.phrase}`} disabled={a.retirer.isPending} onClick={() => a.retirer.mutate(r.id)}>Retirer</Bouton> : null}
    </li>
  );
}

const VIDE: NouvelleRegle = { quand: "file_terminee", alors: "planche", texte: "", contient: "", heure: "18:30", jours: [], routine: "" };

/** À activer d'un geste. Un exemple écrit en gris n'en avait fait naître aucune (2026-12-24, 292 rendus dans la semaine).
 *  Une seule : échecs de rendu, bancs et travaux arrivent déjà sur le téléphone sans règle (`mobile/notifications.py`). */
const PRETE = "Quand la file du Studio est terminée, envoyer la planche sur Telegram";

/** La carte de la Garde : les règles en phrases, l'interrupteur à côté. Tout le reste est dans le tiroir. */
export function CarteAutomatismes({ ouvrir }: { ouvrir: () => void }) {
  const a = useAutomatismes();
  const regles = a.q.data?.regles ?? [];
  const actives = regles.filter((r) => r.active).length;
  const echecs = regles.filter((r) => r.active && r.dernier && !r.dernier.fait).length;
  return (
    <Carte titre="Automatismes" zone="regles" testid="automatismes" alerte={echecs > 0}
      resume={!a.q.data ? null : echecs ? `${echecs} en échec` : actives ? `${actives} actif${actives > 1 ? "s" : ""}` : "aucun"}>
      {a.q.isError ? <Vide>Les automatismes demandent un serveur à jour.</Vide>
        : !regles.length ? (a.q.data ? (
          <>
            <p className="text-corps text-hermes-muted">Hermes peut agir seul après un événement. Prête à servir :</p>
            <p className="garde-ligne">
              <span className="min-w-0 flex-1 text-corps text-hermes-text">{PRETE}</span>
              <Bouton petit aria-label={`Activer : ${PRETE}`} disabled={a.creer.isPending} onClick={() => a.creer.mutate(VIDE)}>Activer</Bouton>
            </p>
          </>) : <p className="text-corps text-hermes-muted">Lecture…</p>)
        : <ul>{regles.slice(0, 3).map((r) => <Ligne key={r.id} r={r} a={a} />)}</ul>}
      {a.basculer.isError ? <Erreur quoi="Réglage non enregistré" erreur={a.basculer.error} /> : null}
      {a.creer.isError ? <Erreur quoi="Règle non ajoutée" erreur={a.creer.error} /> : null}
      <button type="button" className="garde-lien" onClick={ouvrir}>{regles.length ? "Ajouter ou modifier" : "Créer un automatisme"}</button>
    </Carte>
  );
}

function Formulaire({ d, a }: { d: AutomatismesDTO; a: ReturnType<typeof useAutomatismes> }) {
  const [v, setV] = useState<NouvelleRegle>(VIDE);
  const essai = useMutation({ mutationFn: automatismesClient.essayer });
  const poser = (x: Partial<NouvelleRegle>) => { setV((c) => ({ ...c, ...x })); essai.reset(); a.creer.reset(); };
  const reglage = d.alors.find((x) => x.id === v.alors)?.reglage;
  const heure = v.quand === "horaire";
  const erreur = a.creer.error ?? essai.error;
  return (
    <form className="mt-2 flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); a.creer.mutate(v, { onSuccess: () => setV(VIDE) }); }}>
      <div className="flex flex-wrap gap-4 [&>*]:min-w-0 [&>*]:flex-[1_1_240px]">
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Quand
          <select className="b-champ" value={v.quand} onChange={(e) => poser({ quand: e.target.value })}>{d.quand.map((x) => <option key={x.id} value={x.id}>{x.phrase}</option>)}</select></label>
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Alors
          <select className="b-champ" value={v.alors} onChange={(e) => poser({ alors: e.target.value })}>{d.alors.map((x) => <option key={x.id} value={x.id}>{x.phrase}</option>)}</select></label>
      </div>
      {heure ? (
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Heure<input type="time" required className="b-champ" value={v.heure} onChange={(e) => poser({ heure: e.target.value })} /></label>
          <fieldset><legend className="mb-1.5 text-corps text-hermes-text">Jours (aucun choisi : tous les jours)</legend>
            <div className="flex flex-wrap gap-1.5">{JOURS.map((j, i) => {
              const pris = v.jours?.includes(i) ?? false;
              return <Bouton key={j} petit aria-pressed={pris} aria-label={JOURS_LONGS[i]} variante={pris ? "a" : undefined} onClick={() => poser({ jours: pris ? v.jours?.filter((x) => x !== i) : [...(v.jours ?? []), i] })}>{j}</Bouton>;
            })}</div></fieldset>
        </div>
      ) : (
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Seulement si le nom contient <span className="text-petit text-hermes-muted">Facultatif : un projet, un titre</span>
          <input className="b-champ" value={v.contient} onChange={(e) => poser({ contient: e.target.value })} /></label>
      )}
      {v.quand === "signal" ? <p className="text-petit text-hermes-muted">Le service envoie son nom et son message en POST à <code>/api/v1/automatismes/signal</code>, avec le jeton de Hermes OS.</p> : null}
      {reglage === "texte" ? <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Message<span className="text-petit text-hermes-muted">{heure ? "Ce que tu recevras" : "Facultatif : le nom de ce qui s'est passé est ajouté"}</span>
        <input className="b-champ" value={v.texte} required={heure} onChange={(e) => poser({ texte: e.target.value })} /></label> : null}
      {reglage === "routine" ? (d.routines.length
        ? <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Routine
          <select className="b-champ" required value={v.routine} onChange={(e) => poser({ routine: e.target.value })}><option value="">Choisis une routine</option>{d.routines.map((x) => <option key={x.id} value={x.id}>{x.nom}</option>)}</select></label>
        : <Vide>Aucune routine approuvée. Demande-la d&apos;abord dans le Dialogue.</Vide>) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Bouton type="submit" variante="p" disabled={a.creer.isPending || (reglage === "routine" && !v.routine)}>Ajouter la règle</Bouton>
        <Bouton disabled={essai.isPending} onClick={() => essai.mutate(v)}>Essayer à blanc</Bouton>
      </div>
      {essai.data ? <p role="status" className="text-corps text-hermes-text">{essai.data.detail} Rien n&apos;est parti.</p> : null}
      {erreur ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(erreur)}</p> : null}
    </form>
  );
}

export function AutomatismesTiroir() {
  const a = useAutomatismes();
  const d = a.q.data;
  if (a.q.isError) return <Erreur quoi="Automatismes illisibles" erreur={a.q.error} />;
  if (!d) return <Vide>Lecture…</Vide>;
  const phrases = new Map(d.regles.map((r) => [r.id, r.phrase]));
  return (
    <>
      <Formulaire d={d} a={a} />
      <h3 className="mb-2 mt-10 text-lu font-semibold text-hermes-text-bright">Tes règles</h3>
      {d.regles.length ? <ul>{d.regles.map((r) => <Ligne key={r.id} r={r} a={a} detail />)}</ul> : <Vide>Aucune règle pour l&apos;instant.</Vide>}
      {a.retirer.isError ? <Erreur quoi="Règle non retirée" erreur={a.retirer.error} /> : null}
      {d.passages.length ? (
        <Replie titre="Derniers passages" resume={`${d.passages.length}`}>
          <ul>{d.passages.map((p, i) => (
            <li key={i} className="flex gap-3 border-t border-[var(--line)] py-2 text-corps first:border-t-0">
              <span className="mt-1.5"><Pt etat={p.fait ? "o" : "a"} /></span>
              <span className="min-w-0 break-words text-hermes-text">{phrases.get(p.regle) ?? "Règle retirée"}
                <span className="block text-petit text-hermes-muted">{quand(p.le)} : {p.detail}{p.sujet ? ` (${p.sujet})` : ""}</span></span>
            </li>))}</ul>
        </Replie>
      ) : null}
      <ReglesAvant />
    </>
  );
}
