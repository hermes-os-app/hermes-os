"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { Bouton, Segment } from "@/components/braise";
import { go } from "@/features/installation/etat-installation";
import { Repli } from "@/features/atelier/pieces";
import { voiceClient, type VoixCatalogue } from "@/services/client";
import { useTache } from "./use-profils";

const CLE = ["voice", "catalogue"] as const;
const LANGUES: Record<string, string> = { fr: "Français", en: "Anglais" };
const ORIGINES: Record<string, string> = { fr: "Origine française", en: "Origine anglaise", it: "Origine italienne", es: "Origine espagnole" };
const LICENCES: Record<string, string> = { CC0: "libre de droits", "CC BY 4.0": "auteur à citer (CC BY 4.0)", "CC BY-NC 4.0": "usage commercial interdit" };
const rouge = "text-petit text-hermes-alarm";
const dit = (e: unknown) => (e instanceof Error ? e.message : "échec");

/** Les voix toutes faites de Kyutai. Écouter parle dans la langue choisie : c'est l'accent qu'on vient juger. */
export function CatalogueVoix({ actuelle, onChoisir, onChange }: { actuelle?: string; onChoisir: (id: string) => void; onChange: () => void }) {
  return <Repli titre="Ajouter des voix" note="catalogue de Kyutai, à écouter avant"><Liste actuelle={actuelle} onChoisir={onChoisir} onChange={onChange} /></Repli>;
}

function Liste({ actuelle, onChoisir, onChange }: { actuelle?: string; onChoisir: (id: string) => void; onChange: () => void }) {
  const qc = useQueryClient();
  const { data: c, error } = useQuery({ queryKey: CLE, queryFn: voiceClient.catalogue });
  const [choisie, setChoisie] = useState("");
  const [tacheId, setTacheId] = useState<string | null>(null);
  const son = useRef<HTMLAudioElement | null>(null);
  const tache = useTache(tacheId);
  const installer = useMutation({ mutationFn: voiceClient.installerLangue, onSuccess: (r) => setTacheId(r.tache.id) });
  const agir = useMutation({
    mutationFn: ({ v, geste }: { v: VoixCatalogue; geste: "ajouterVoix" | "retirerVoix" }) => voiceClient[geste](v.langue, v.nom),
    onSuccess: (r) => { qc.setQueryData(CLE, r); onChange(); },
  });
  const ecouter = useMutation({
    mutationFn: async (v: VoixCatalogue) => {
      son.current?.pause();
      const url = URL.createObjectURL(await voiceClient.ecouterVoix(v.langue, v.nom));
      son.current = new Audio(url);
      son.current.onended = () => URL.revokeObjectURL(url);
      await son.current.play();
    },
  });
  useEffect(() => () => son.current?.pause(), []);
  const statut = tache.data?.statut;
  useEffect(() => {
    if (statut !== "termine") return;
    void qc.invalidateQueries({ queryKey: CLE });
    onChange();
    // `onChange` change à chaque rendu de l'écran : seule la fin de la tâche compte.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statut, qc]);

  if (error) return <p className={rouge}>{dit(error)}</p>;
  if (!c) return <p className="text-petit text-hermes-dim">Lecture du catalogue…</p>;
  if (!c.pret) return <p className="text-corps text-hermes-muted">Installe d&apos;abord Pocket TTS, dans Garde, « État de l&apos;installation ».</p>;
  const langue = choisie || c.langues.find((l) => l.installee)?.code || "fr";
  const la = c.langues.find((l) => l.code === langue);
  const arrive = installer.isPending || statut === "en_cours";
  const erreur = agir.error ?? ecouter.error ?? installer.error;
  return (
    <div className="space-y-3">
      <Segment label="Langue des voix" valeur={langue} onChange={setChoisie} options={c.langues.map((l) => ({ id: l.code, label: LANGUES[l.code] ?? l.code }))} />
      {/* Au-dessus de la liste : sous 24 voix, l'erreur restait hors de l'écran (essai Windows du 2027-01-01). */}
      {(statut === "erreur" || statut === "interrompu") && <p role="alert" className={rouge}>La langue n&apos;a pas pu s&apos;installer : {tache.data?.erreur ?? "interrompu"}</p>}
      {erreur && <p role="alert" className={rouge}>{dit(erreur)}</p>}
      {la && !la.installee ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-corps text-hermes-text">Cette langue n&apos;est pas installée.</p>
          <Bouton petit disabled={arrive} onClick={() => installer.mutate(langue)}>{arrive ? "Téléchargement…" : `Installer (${go(la.octets)})`}</Bouton>
        </div>
      ) : (
        <ul className="divide-y divide-hermes-border">
          {c.voix.filter((v) => v.langue === langue).map((v) => {
            const occupe = agir.isPending && agir.variables?.v.nom === v.nom;
            return (
              <li key={v.nom} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="text-corps font-semibold text-hermes-text-bright"><span translate="no">{v.libelle}</span>
                    {v.id === actuelle && <small className="ml-2 text-petit font-normal text-hermes-sodium">voix utilisée</small>}</p>
                  <p className="text-petit text-hermes-muted"><span>{ORIGINES[v.origine]}</span>{v.origine !== langue && <span>, accent possible</span>} · <span className={v.licence.includes("NC") ? "text-hermes-gold" : undefined}>{LICENCES[v.licence] ?? v.licence}</span></p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Bouton petit className="min-w-32" disabled={ecouter.isPending} aria-label={`Écouter ${v.libelle}`} onClick={() => ecouter.mutate(v)}><Play size={12} /> {ecouter.isPending && ecouter.variables?.nom === v.nom ? "Préparation…" : "Écouter"}</Bouton>
                  {!v.ajoutee && <Bouton petit variante="p" disabled={agir.isPending} aria-label={`Ajouter ${v.libelle}`} onClick={() => agir.mutate({ v, geste: "ajouterVoix" })}>{occupe ? "Ajout…" : "Ajouter"}</Bouton>}
                  {v.ajoutee && v.id !== actuelle && <Bouton petit aria-label={`Utiliser ${v.libelle}`} onClick={() => onChoisir(v.id)}>Utiliser</Bouton>}
                  {v.retirable && v.id !== actuelle && <Bouton petit variante="f" disabled={agir.isPending} aria-label={`Retirer ${v.libelle}`} onClick={() => agir.mutate({ v, geste: "retirerVoix" })}>Retirer</Bouton>}
                </div>
              </li>);
          })}
        </ul>
      )}
    </div>
  );
}
