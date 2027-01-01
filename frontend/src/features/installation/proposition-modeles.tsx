"use client";

import { useMemo, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { usePreferences } from "@/hooks/use-preferences";
import { messageErreur } from "@/features/garde/garde-ui";
import { installationClient, type VueInstallation } from "@/services/client";

/** Ce que Hermes OS conseille pour cette machine, ce pays et cet usage. Rien ne se télécharge sans être coché ici ;
 *  les raisons viennent du backend (`backend/installation/proposition.py`). */

const CLE = ["installation"];
const CODES = ("AD AE AF AG AI AL AM AO AR AT AU AZ BA BB BD BE BF BG BH BI BJ BN BO BR BS BT BW BY BZ CA CD CF CG CH CI CL CM CN CO CR CU CV CY CZ "
  + "DE DJ DK DM DO DZ EC EE EG ER ES ET FI FJ FM FR GA GB GD GE GH GM GN GQ GR GT GW GY HK HN HR HT HU ID IE IL IN IQ IR IS IT JM JO JP KE KG KH KI KM "
  + "KN KP KR KW KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MG MH MK ML MM MN MO MR MT MU MV MW MX MY MZ NA NE NG NI NL NO NP NR NZ OM PA PE PG PH "
  + "PK PL PS PT PW PY QA RO RS RU RW SA SB SC SD SE SG SI SK SL SM SN SO SR SS ST SV SY SZ TD TG TH TJ TL TM TN TO TR TT TV TW TZ UA UG US UY UZ VA VC "
  + "VE VN VU WS XK YE ZA ZM ZW").split(" ");

const giga = (octets: number) => `${(octets / 1e9).toLocaleString("fr-FR", { maximumFractionDigits: octets < 1e10 ? 1 : 0 })} Go`;

export function PropositionModeles({ v }: { v: VueInstallation }) {
  const qc = useQueryClient();
  const p = v.proposition;
  /** Les gestes de l'utilisateur seulement : le reste suit le conseil, qui change avec le pays. */
  const [gestes, setGestes] = useState<Record<string, boolean>>({});
  /** L'élément dont l'avertissement de licence est ouvert. */
  const [averti, setAverti] = useState("");
  const poser = (d: VueInstallation) => qc.setQueryData(CLE, d);
  const client = useMutation({ mutationFn: (c: { pays: string; usage: string }) => installationClient.client(c.pays, c.usage), onSuccess: poser });
  const installer = useMutation({ mutationFn: (ids: string[]) => installationClient.installer(ids), onSuccess: (d) => { setGestes({}); poser(d); } });
  const confirmer = useMutation({ mutationFn: (id: string) => installationClient.installer([id], [id]), onSuccess: (d) => { setAverti(""); poser(d); } });
  const langue = usePreferences((x) => x.langue);
  const pays = useMemo(() => {
    const noms = new Intl.DisplayNames([langue], { type: "region" });
    return CODES.map((c) => [c, noms.of(c) ?? c] as const).sort((a, b) => a[1].localeCompare(b[1], langue));
  }, [langue]);
  if (!p) return <p className="mt-3 text-corps text-hermes-muted">Le conseil n&apos;a pas pu se calculer. Chaque modèle reste installable un par un.</p>;

  const par = new Map(v.elements.map((e) => [e.id, e]));
  const lignes = p.lignes.flatMap((l) => { const e = par.get(l.id); return e ? [{ ...l, e }] : []; });
  // Whisper, installé et en attente de la voix pour son essai, restait proposé à l'installation (Windows neuf, 2027-01-01).
  const aPrendre = lignes.filter((l) => l.verdict !== "ecarte" && (["absent", "echec"].includes(l.e.etat) || (l.e.etat === "attente" && !l.e.present)));
  const ecartes = lignes.filter((l) => l.verdict === "ecarte" && l.e.etat !== "pret");
  // Une condition se confirme à part, sur sa propre ligne : jamais dans un lot coché.
  const coche = (l: (typeof lignes)[number]) => !l.e.condition && (gestes[l.id] ?? l.verdict === "conseille");
  const choisis = aPrendre.filter(coche);
  const total = choisis.reduce((s, l) => s + l.e.octets, 0);
  const champ = "rounded-lg border border-[var(--line)] bg-transparent px-2 py-1 text-corps text-hermes-text";
  return (
    <div className="mt-3" data-testid="proposition-modeles">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-corps text-hermes-muted">Pays
          <select className={champ} value={p.pays} disabled={client.isPending} onChange={(ev) => client.mutate({ pays: ev.target.value, usage: p.usage })}>
            <option value="">À choisir</option>
            {pays.map(([c, nom]) => <option key={c} value={c}>{nom}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-corps text-hermes-muted">Usage
          <select className={champ} value={p.usage} disabled={client.isPending} onChange={(ev) => client.mutate({ pays: p.pays, usage: ev.target.value })}>
            <option value="personnel">Personnel</option>
            <option value="professionnel">Professionnel</option>
          </select>
        </label>
        {p.pays_devine && <span className="text-corps text-hermes-muted">Pays lu sur ce PC, corrige-le si besoin.</span>}
      </div>
      {aPrendre.length === 0 ? <p className="mt-3 text-corps text-hermes-text">{v.courant ? "Tout ce qui convient à ce PC est installé ou en route." : "Tout ce qui convient à ce PC est déjà installé."}</p> : (
        <>
          <ul className="mt-3 divide-y divide-[var(--line)]">
            {aPrendre.map((l) => l.e.condition ? (
              <li key={l.id} className="py-2">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="min-w-0 flex-1">
                    <span className="text-lu text-hermes-text-bright">{l.e.nom}</span>
                    <span className="text-corps text-hermes-muted"> · {giga(l.e.octets)}</span>
                    <span className="block text-corps text-hermes-muted">Sert à {l.e.sert_a}. {`${l.raison[0].toUpperCase()}${l.raison.slice(1)}.`}</span>
                    <span className="block text-corps text-hermes-muted">Licence : {l.e.lien ? <a className="underline" href={l.e.lien} target="_blank" rel="noreferrer">{l.e.licence}</a> : l.e.licence}</span>
                  </span>
                  {averti !== l.id && <Bouton petit variante="f" aria-label={`Lire l'avertissement de ${l.e.nom}`} onClick={() => setAverti(l.id)}>Lire l&apos;avertissement</Bouton>}
                </div>
                {averti === l.id && (
                  <div role="dialog" aria-label={`Installer ${l.e.nom}`} className="mt-2 rounded-xl border border-[color-mix(in_srgb,var(--hot)_55%,transparent)] p-3 text-corps text-hermes-text">
                    <p className="text-[var(--hot)]">{l.e.condition}</p>
                    <div className="mt-2 flex gap-2">
                      <Bouton petit variante="p" disabled={confirmer.isPending} onClick={() => confirmer.mutate(l.id)}>J&apos;ai compris, installer</Bouton>
                      <Bouton petit variante="f" onClick={() => setAverti("")}>Annuler</Bouton>
                    </div>
                  </div>
                )}
              </li>
            ) : (
              <li key={l.id} className="py-2">
                <label className="flex items-start gap-3">
                  <input type="checkbox" className="mt-1" checked={coche(l)}
                    onChange={(ev) => setGestes((g) => ({ ...g, [l.id]: ev.target.checked }))} />
                  <span className="min-w-0 flex-1">
                    <span className="text-lu text-hermes-text-bright">{l.e.nom}</span>
                    <span className="text-corps text-hermes-muted"> · {giga(l.e.octets)}{l.verdict === "conseille" ? " · conseillé" : ""}</span>
                    <span className="block text-corps text-hermes-muted">Sert à {l.e.sert_a}. {`${l.raison[0].toUpperCase()}${l.raison.slice(1)}.`}</span>
                    <span className="block text-corps text-hermes-muted">Licence : {l.e.lien ? <a className="underline" href={l.e.lien} target="_blank" rel="noreferrer">{l.e.licence}</a> : l.e.licence}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Bouton petit variante="p" disabled={!choisis.length || installer.isPending} onClick={() => installer.mutate(choisis.map((l) => l.id))}>
              {choisis.length ? `Installer la sélection (${giga(total)})` : "Rien de coché"}
            </Bouton>
            <span className="text-corps text-hermes-muted">Installer, c&apos;est accepter les licences affichées.</span>
          </div>
        </>
      )}
      {ecartes.length > 0 && (
        <details className="mt-3 text-corps text-hermes-muted">
          <summary className="cursor-pointer">{ecartes.length} non proposé{ecartes.length > 1 ? "s" : ""}, et pourquoi</summary>
          <ul className="mt-1">{ecartes.map((l) => <li key={l.id}>{l.e.nom} : {l.raison}.</li>)}</ul>
        </details>
      )}
      {(client.isError || installer.isError || confirmer.isError) && <p role="alert" className="mt-2 text-corps text-[var(--alarm)]">{messageErreur(client.error ?? installer.error ?? confirmer.error)}</p>}
    </div>
  );
}
