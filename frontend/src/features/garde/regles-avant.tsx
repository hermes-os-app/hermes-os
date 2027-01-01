"use client";

/** « Avant une action » : ce que Hermes doit demander, refuser ou se rappeler avant d'agir. Les automatismes au-dessus réagissent
 *  à ce qui vient d'arriver ; ces règles-ci passent avant. Elles retiennent, elles n'autorisent jamais. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { reglesAvantClient, type NouvelleRegleAvant, type ReglesAvantDTO } from "@/services/api/regles-avant";
import { Erreur, Vide, messageErreur, quand } from "./garde-ui";

const CLE = ["garde", "regles-avant"];
const VIDE: NouvelleRegleAvant = { avant: "commande", alors: "demander", contient: "", texte: "" };

export function ReglesAvant() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: CLE, queryFn: reglesAvantClient.lire, retry: false });
  const poser = { onSuccess: (d: ReglesAvantDTO) => qc.setQueryData(CLE, d) };
  const ajouter = useMutation({ mutationFn: reglesAvantClient.ajouter, ...poser });
  const basculer = useMutation({ mutationFn: (x: { id: string; active: boolean }) => reglesAvantClient.basculer(x.id, x.active), ...poser });
  const retirer = useMutation({ mutationFn: reglesAvantClient.retirer, ...poser });
  const [v, setV] = useState<NouvelleRegleAvant>(VIDE);
  const changer = (x: Partial<NouvelleRegleAvant>) => { setV((c) => ({ ...c, ...x })); ajouter.reset(); };
  if (q.isError) return <Erreur quoi="Règles illisibles" erreur={q.error} />;
  if (!q.data) return <Vide>Lecture…</Vide>;
  const erreur = ajouter.error ?? basculer.error ?? retirer.error;
  return (
    <section>
      <h3 className="mb-1 mt-10 text-lu font-semibold text-hermes-text-bright">Avant une action</h3>
      <p className="mb-3 text-corps text-hermes-muted">Ce que Hermes doit te demander, refuser ou se rappeler avant d&apos;agir. Ces règles retiennent, elles n&apos;autorisent rien de plus.</p>
      {q.data.regles.length ? (
        <ul className="mb-4">{q.data.regles.map((r) => (
          <li key={r.id} className="garde-ligne">
            <button type="button" role="switch" aria-checked={r.active} aria-label={r.phrase} disabled={basculer.isPending} className="garde-bascule" onClick={() => basculer.mutate({ id: r.id, active: !r.active })}><i aria-hidden /></button>
            <span className="min-w-0 flex-1 break-words text-corps text-hermes-text">{r.phrase}
              {r.texte ? <span className="block text-hermes-muted">« {r.texte} »</span> : null}
              {r.dernier ? <span className="block text-petit text-hermes-muted">{r.passages}{" × "}{quand(r.dernier)}</span> : null}</span>
            <Bouton petit variante="f" aria-label={`Retirer : ${r.phrase}`} disabled={retirer.isPending} onClick={() => retirer.mutate(r.id)}>Retirer</Bouton>
          </li>))}</ul>
      ) : <Vide>Aucune règle pour l&apos;instant.</Vide>}
      <form className="mt-2 flex flex-col gap-4" onSubmit={(e) => { e.preventDefault(); ajouter.mutate(v, { onSuccess: () => setV(VIDE) }); }}>
        <div className="flex flex-wrap gap-4 [&>*]:min-w-0 [&>*]:flex-[1_1_240px]">
          <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Avant de
            <select className="b-champ" value={v.avant} onChange={(e) => changer({ avant: e.target.value })}>{q.data.avant.map((x) => <option key={x.id} value={x.id}>{x.phrase}</option>)}</select></label>
          <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Hermes doit
            <select className="b-champ" value={v.alors} onChange={(e) => changer({ alors: e.target.value })}>{q.data.alors.map((x) => <option key={x.id} value={x.id}>{x.phrase}</option>)}</select></label>
        </div>
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">Seulement si elle contient <span className="text-petit text-hermes-muted">Un dossier, un mot de la commande, le nom d&apos;une action</span>
          <input className="b-champ" value={v.contient} required={v.avant === "tout"} onChange={(e) => changer({ contient: e.target.value })} /></label>
        <label className="flex flex-col gap-1.5 text-corps text-hermes-text">{v.alors === "rappeler" ? "Consigne à se rappeler" : "Pourquoi"}
          {v.alors === "rappeler" ? null : <span className="text-petit text-hermes-muted">Facultatif : montré avec la demande</span>}
          <input className="b-champ" value={v.texte} required={v.alors === "rappeler"} onChange={(e) => changer({ texte: e.target.value })} /></label>
        <div><Bouton type="submit" variante="p" disabled={ajouter.isPending}>Ajouter</Bouton></div>
        {erreur ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(erreur)}</p> : null}
      </form>
    </section>
  );
}
