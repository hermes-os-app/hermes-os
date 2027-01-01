"use client";

/** Le planning de la carte graphique (audit E5) : vingt-quatre heures, une ligne par usage. Les phrases viennent du
 *  serveur et disent tout ; la frise ne fait que les placer dans la journée, elle est donc muette pour un lecteur d'écran. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { nomModele } from "@/lib/noms";
import { carteClient, type PlanningCarteDTO, type SegmentCarteDTO } from "@/services/api/carte";
import { Erreur } from "./garde-ui";

const CLE = ["garde", "carte"];
const useCarte = () => useQuery({ queryKey: CLE, queryFn: carteClient.lire, retry: false, refetchInterval: 15_000 });
const heure = (t: number) => new Date(t * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" }).replace(":", " h ");

/** Place d'un segment, en pour cent. Sans heure de fin : jusqu'à maintenant s'il a commencé, un simple repère sinon. */
export function place(s: SegmentCarteDTO, d: PlanningCarteDTO) {
  const pc = (t: number) => Math.min(100, Math.max(0, ((t - d.debut) / (d.fin - d.debut)) * 100));
  const g = pc(s.debut);
  return { left: `${g}%`, width: `${Math.max(0, pc(s.fin ?? Math.max(s.debut, d.maintenant)) - g)}%` };
}

function heuresRondes(d: PlanningCarteDTO) {
  const t = new Date(d.debut * 1000);
  t.setMinutes(0, 0, 0);
  const rondes: number[] = [];
  for (let i = 1; i <= 24; i++) {
    const h = t.getTime() / 1000 + i * 3600;
    if (new Date(h * 1000).getHours() % 4 === 0 && h < d.fin) rondes.push(h);
  }
  return rondes;
}

/** La ligne de la carte Services : la phrase, et la porte du tiroir. */
export function LigneCarte({ ouvrir }: { ouvrir: () => void }) {
  const { data } = useCarte();
  return (
    <button type="button" className="garde-lien" onClick={ouvrir}>
      {data ? `${data.phrase} ${data.attente.length ? "Quelqu'un attend. " : ""}Voir le planning` : "Voir le planning de la carte graphique"}
    </button>
  );
}

function Reserver({ d }: { d: PlanningCarteDTO }) {
  const qc = useQueryClient();
  const poser = { onSuccess: (x: PlanningCarteDTO) => qc.setQueryData(CLE, x) };
  const reserver = useMutation({ mutationFn: carteClient.reserver, ...poser });
  const liberer = useMutation({ mutationFn: carteClient.liberer, ...poser });
  const [v, setV] = useState({ debut: "20:00", fin: "23:30" });
  const erreur = reserver.error ?? liberer.error;
  return (
    <section className="mt-8">
      <h3 className="mb-2 text-lu font-semibold text-hermes-text-bright">Réserver pour le Studio</h3>
      <p className="mb-4 text-corps text-hermes-text">Pendant la réservation, l&apos;Atelier et les bancs d&apos;essai attendent. Le chat, la voix et le briefing continuent. Un travail déjà commencé finit son étape.</p>
      {d.reservation ? (
        <div className="flex flex-wrap items-center gap-4">
          <p className="text-corps text-hermes-text-bright">{d.reservation.active ? "Réservation en cours" : "Réservée"} de {heure(d.reservation.debut)} à {heure(d.reservation.fin)}.</p>
          <Bouton disabled={liberer.isPending} onClick={() => liberer.mutate()}>Annuler la réservation</Bouton>
        </div>
      ) : (
        <form className="flex flex-wrap items-end gap-4" onSubmit={(e) => { e.preventDefault(); reserver.mutate(v); }}>
          <label className="flex flex-col gap-1.5 text-corps text-hermes-text">De<input type="time" required className="b-champ" value={v.debut} onChange={(e) => setV({ ...v, debut: e.target.value })} /></label>
          <label className="flex flex-col gap-1.5 text-corps text-hermes-text">À<input type="time" required className="b-champ" value={v.fin} onChange={(e) => setV({ ...v, fin: e.target.value })} /></label>
          <Bouton type="submit" variante="p" disabled={reserver.isPending}>Réserver la carte</Bouton>
        </form>
      )}
      {erreur ? <Erreur quoi="Réservation non enregistrée" erreur={erreur} /> : null}
    </section>
  );
}

export function PlanningCarteTiroir() {
  const { data: d, isError, error } = useCarte();
  if (isError) return <Erreur quoi="Planning illisible" erreur={error} />;
  if (!d) return <p className="text-corps text-hermes-muted">Lecture…</p>;
  const x = (t: number) => ({ left: `${((t - d.debut) / (d.fin - d.debut)) * 100}%` });
  return (
    <div>
      <p className="text-lu text-hermes-text-bright">{d.phrase}</p>
      {d.attente.length ? <ul className="mt-2">{d.attente.map((a) => <li key={a} className="text-corps text-hermes-text">{a}</li>)}</ul>
        : <p className="mt-2 text-corps text-hermes-muted">Personne n&apos;attend.</p>}
      <div className="garde-frise" data-testid="frise-carte">
        <div className="garde-frise-heures" aria-hidden>{heuresRondes(d).map((h) => <span key={h} style={x(h)}>{new Date(h * 1000).getHours()} h</span>)}</div>
        <ul>
          {d.lignes.map((l) => (
            <li key={l.usage} className="garde-frise-ligne" data-usage={l.usage}>
              <p><b>{l.nom}</b><small>{l.phrase}</small>
                {l.segments.some((s) => s.modele && s.modele !== "comfyui") ? <small>Modèle : {[...new Set(l.segments.map((s) => s.modele).filter(Boolean))].map(nomModele).join(", ")}.</small> : null}</p>
              <div className="garde-frise-piste" aria-hidden>
                {l.segments.map((s, i) => <i key={i} data-genre={s.genre} data-ouvert={s.fin === null || undefined} style={place(s, d)} />)}
                <i className="garde-frise-ici" style={x(d.maintenant)} />
              </div>
            </li>
          ))}
        </ul>
      </div>
      <p className="mt-3 text-corps text-hermes-muted">Le trait vertical marque l&apos;heure actuelle. Plein : en cours. Contour : réservé. Fin repère : prévu, ou sans heure de fin connue.</p>
      <Reserver d={d} />
    </div>
  );
}
