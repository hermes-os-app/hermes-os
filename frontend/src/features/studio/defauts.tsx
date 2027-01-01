"use client";

import { useQuery } from "@tanstack/react-query";
import { studioClient, type DefautDTO } from "@/services/api/studio";
import { Erreur } from "./champs";

const s1 = (x: number) => `${x.toFixed(1).replace(".", ",")} s`;
/** 75,4 s se lit « 1:15 » dans un film, « 3,2 s » dans un plan. */
const instant = (x: number) => (x < 60 ? s1(x) : `${Math.floor(x / 60)}:${String(Math.floor(x % 60)).padStart(2, "0")}`);

export interface Voisins { avant?: { chemin: string; nom: string }; apres?: { chemin: string; nom: string } }

function Instant({ d, onAller }: { d: DefautDTO; onAller: (t: number) => void }) {
  const corps = <>
    {d.vignette ? <img src={studioClient.fichierUrl(d.vignette)} alt="" loading="lazy" /> : <i aria-hidden>{d.debut_s === null ? "♪" : "·"}</i>}
    <span><b>{d.debut_s === null ? "" : `${instant(d.debut_s)} · `}{d.titre}</b><small>{d.texte}</small></span>
  </>;
  return <li>{d.debut_s === null ? <div>{corps}</div> : <button type="button" aria-label={`${d.titre}, à ${instant(d.debut_s)} : aller à cet instant`} onClick={() => onAller(d.debut_s!)}>{corps}</button>}</li>;
}

/**
 * Le contrôle automatique d'un rendu : la planche des instants à regarder (audit D3, 2026-12-23).
 *
 * Il est déjà fait quand un rendu se termine ; un ancien rendu demande une seconde ou deux. Ce sont des avertissements :
 * le verdict reste à l'opérateur, et la liste de ce qui n'est pas mesuré le lui rappelle.
 */
export function Defauts({ chemin, voisins, onAller }: { chemin: string; voisins?: Voisins; onAller: (t: number) => void }) {
  const { data, error, isLoading } = useQuery({
    queryKey: ["studio", "defauts", chemin, voisins?.avant?.chemin ?? "", voisins?.apres?.chemin ?? ""], staleTime: Infinity, retry: false,
    queryFn: () => studioClient.defauts(chemin, voisins),
  });
  if (isLoading) return <p role="status" className="st-note">Contrôle de toute la vidéo…</p>;
  if (error || !data?.success) return <Erreur texte={(error as Error | null)?.message ?? data?.error} />;
  const liste = data.defauts ?? [];
  return (
    <section className="st-defauts" aria-label="Contrôle automatique">
      <h3>{liste.length ? `${liste.length} point${liste.length > 1 ? "s" : ""} à regarder` : "Rien à signaler"}</h3>
      {liste.length > 0 && <ul>{liste.map((d, i) => <Instant key={`${d.id}-${i}`} d={d} onAller={onAller} />)}</ul>}
      {Boolean(data.de_plus) && <p className="st-note">Et {data.de_plus} autre{data.de_plus! > 1 ? "s" : ""} du même genre, moins marqué{data.de_plus! > 1 ? "s" : ""}.</p>}
      <details>
        <summary>Ce qui a été regardé</summary>
        <p>Les {data.images} images et le son : sauts de lumière et de couleur, images figées ou en double, scintillement, netteté, bandes noires, niveau et durée du son{voisins?.avant || voisins?.apres ? ", raccord avec les plans voisins" : ""}.
          {data.mesures?.son ? ` Son : ${data.mesures.son}.` : ""}{data.coupes_s?.length ? ` Changements de plan : ${data.coupes_s.slice(0, 12).map(instant).join(", ")}${data.coupes_s.length > 12 ? "…" : ""}.` : ""}</p>
        <p>Pas mesuré, à regarder toi-même : {data.non_mesure?.join(" ; ")}.</p>
      </details>
      <p className="st-note">Des avertissements : le verdict est le tien.</p>
    </section>
  );
}
