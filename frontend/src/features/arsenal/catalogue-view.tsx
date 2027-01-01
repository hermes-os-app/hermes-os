"use client";

import { useDeferredValue, useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, Pt } from "@/components/braise";
import { candidatsClient, type ModeleDuCatalogueDTO } from "@/services/api/candidats";
import { etatEnClair, Sujet, useCandidats } from "./candidats";
import { NoteEnGrains } from "./nuee-modeles";
import nuees from "./nuee-modeles.module.css";
import s from "./catalogue.module.css";

const TRIS = [["tendance", "Du moment"], ["telecharges", "Les plus téléchargés"], ["recents", "Les plus récents"], ["aimes", "Les plus aimés"]] as const;
const GENRES = [["tous", "Tous"], ["images", "Qui lisent les images"], ["code", "Pour le code"]] as const;
export const PLACES = { carte: ["o", "Tient sur ta carte"], partage: ["v", "Partagé avec la mémoire du PC, plus lent"], trop: ["a", "Trop gros pour ce PC"] } as const;
const court = (n: number) => new Intl.NumberFormat("fr-FR", { notation: "compact", maximumFractionDigits: 1 }).format(n);
const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

function Ligne({ m, carte, actif, attente, onOuvrir }: { m: ModeleDuCatalogueDTO; carte: number; actif: boolean; attente: boolean; onOuvrir: () => void }) {
  const [auteur, nom] = m.depot.split("/");
  const place = m.place ? PLACES[m.place] : null;
  const sait = [m.outils && "outils", m.images && "images", m.reflexion && "réflexion"].filter(Boolean).join(", ");
  return (
    <li className={s.modele} data-actif={actif || undefined}>
      <div className="min-w-0">
        <b translate="no">{nom.replace(/[-_]?GGUF$/i, "")}</b>
        <small><span translate="no">{auteur}</span>{m.parametres ? `, ${court(m.parametres)} de paramètres` : ""}{m.fenetre ? `, contexte ${court(m.fenetre)}` : ""}{sait ? `, ${sait}` : ""}</small>
        <small>{court(m.telechargements)} téléchargements, licence <span translate="no">{m.licence.nom}</span>{m.ferme ? ", compte Hugging Face demandé" : ""}</small>
      </div>
      <div className={s.place}>
        {m.gio !== null && carte ? <NoteEnGrains note={Math.min(10, (10 * m.gio) / carte)} /> : null}
        <span>{m.gio !== null ? m.au_moins ? `À partir de ${m.gio.toLocaleString("fr-FR")} Go` : `Environ ${m.gio.toLocaleString("fr-FR")} Go` : "Taille dans la fiche"}</span>
        {m.connue === false ? <small><Pt etat="a" />Ton moteur ne le connaît pas encore</small> : place ? <small><Pt etat={place[0]} />{place[1]}</small> : null}
      </div>
      <Bouton petit disabled={attente} aria-label={`Voir ${nom}`} onClick={onOuvrir}>{m.garde ? "Reprendre" : "Voir"}</Bouton>
    </li>
  );
}

/** Arsenal › Catalogue : trouver un modèle, l'essayer sur ce PC, l'employer (demandé le 2026-12-31). */
export function CatalogueView() {
  const g = useCandidats();
  const [texte, setTexte] = useState(""), [tri, setTri] = useState("tendance"), [genre, setGenre] = useState("tous");
  const [possibles, setPossibles] = useState(true), [nombre, setNombre] = useState(24), [adresse, setAdresse] = useState("");
  const [choix, setChoix] = useState<string | null>(null);
  const q = useDeferredValue(texte.trim());
  const [pose, setPose] = useState(q);
  // Une demande par mot, pas par lettre.
  useEffect(() => { const t = window.setTimeout(() => setPose(q), 350); return () => window.clearTimeout(t); }, [q]);
  const catalogue = useQuery({ queryKey: ["arsenal", "catalogue", pose, tri, genre, nombre], queryFn: () => candidatsClient.catalogue({ q: pose, tri, genre, nombre }),
    staleTime: 600_000, retry: false, placeholderData: (avant) => avant });
  const disque = useQuery({ queryKey: ["arsenal", "disque"], queryFn: candidatsClient.disque, staleTime: 60_000, retry: false });
  const panneau = useRef<HTMLDivElement>(null);
  const sujets = g.q.data?.candidats ?? [];
  const sujet = sujets.find((c) => c.id === choix) ?? sujets[0] ?? null;
  const montrer = (id: string | null | undefined) => {
    if (!id) return;
    setChoix(id);
    window.setTimeout(() => panneau.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" }), 60);
  };
  const ouvrir = (corps: { adresse?: string; chemin?: string }) => g.ouvrir.mutate(corps, { onSuccess: (d) => { montrer(d.ouvert); setAdresse(""); } });
  const tous = catalogue.data?.modeles ?? [];
  const lignes = possibles ? tous.filter((m) => m.place !== "trop" && m.connue !== false) : tous;
  const caches = tous.length - lignes.length;
  return (
    <div className={nuees.duo}>
      <div className="min-w-0 space-y-4">
        <div className={s.filtres}>
          <label className={s.recherche}>Chercher un modèle
            <input className="b-champ" type="search" value={texte} placeholder="Qwen, Mistral, Gemma…" onChange={(e) => { setTexte(e.target.value); setNombre(24); }} /></label>
          <label>Trier<select className="b-champ" value={tri} onChange={(e) => setTri(e.target.value)}>{TRIS.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
          <label>Genre<select className="b-champ" value={genre} onChange={(e) => setGenre(e.target.value)}>{GENRES.map(([v, n]) => <option key={v} value={v}>{n}</option>)}</select></label>
        </div>
        <label className="flex min-h-11 items-center gap-2 text-corps text-hermes-text">
          <input type="checkbox" checked={possibles} onChange={(e) => setPossibles(e.target.checked)} />Seulement ce que ce PC peut faire tourner{possibles && caches ? ` (${caches} cachés)` : ""}</label>
        {catalogue.isError ? <p role="alert" className="text-corps text-hermes-alarm">{message(catalogue.error)}</p>
          : catalogue.isLoading ? <p className="text-corps text-hermes-muted">Lecture de Hugging Face…</p>
          : lignes.length === 0 ? <p className="text-corps text-hermes-muted">{caches ? "Rien qui tienne sur ce PC pour cette recherche." : "Aucun modèle à ce nom."}</p> : null}
        <ul className={s.liste} aria-label="Modèles" aria-busy={catalogue.isFetching}>
          {lignes.map((m) => <Ligne key={m.depot} m={m} carte={catalogue.data?.carte_gio ?? 0} actif={sujet?.fiche?.depot === m.depot} attente={g.ouvrir.isPending} onOuvrir={() => ouvrir({ adresse: m.depot })} />)}
        </ul>
        {tous.length >= nombre && nombre < 96 ? <Bouton petit disabled={catalogue.isFetching} onClick={() => setNombre((n) => n + 24)}>En voir plus</Bouton> : null}

        <section className={nuees.carte} aria-label="Un lien ou un fichier à toi">
          <h2 className="text-titre font-semibold text-hermes-text-bright">Un lien ou un fichier à toi</h2>
          <form className="mt-3 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (adresse.trim()) ouvrir({ adresse }); }}>
            <label className="flex min-w-0 flex-[1_1_260px] flex-col gap-1.5 text-corps text-hermes-text">Page Hugging Face, dépôt GitHub ou lien vers un fichier .gguf
              <input className="b-champ" value={adresse} onChange={(e) => setAdresse(e.target.value)} /></label>
            <Bouton type="submit" disabled={!adresse.trim() || g.ouvrir.isPending}>Ouvrir</Bouton>
          </form>
          {disque.data?.fichiers.length ? (
            <div className="mt-4">
              <h3 className="text-corps text-hermes-muted">Déjà sur ton disque, sans rien télécharger</h3>
              <ul className={s.disque}>{disque.data.fichiers.map((f) => (
                <li key={f.chemin}><span translate="no" title={f.chemin}>{f.nom.replace(/\.gguf$/i, "")}</span><small>{f.gio.toLocaleString("fr-FR")} Go</small>
                  <Bouton petit aria-label={`Voir ${f.nom}`} disabled={g.ouvrir.isPending} onClick={() => ouvrir({ chemin: f.chemin })}>Voir</Bouton></li>))}</ul>
            </div>) : null}
        </section>
      </div>

      <div ref={panneau} className={`${s.panneau} space-y-4`}>
        {g.erreur ? <p role="alert" className="text-corps text-hermes-alarm">{message(g.erreur)}</p> : null}
        {g.ouvrir.isPending ? <p role="status" className="text-corps text-hermes-muted">Lecture de la fiche…</p> : null}
        {sujet ? (
          <section className={nuees.carte} data-testid="sujet" aria-label={sujet.sujet}>
            <h2 className="break-words text-titre font-semibold text-hermes-text-bright" translate="no">{sujet.sujet}</h2>
            <p className="mb-3 mt-1 text-corps text-hermes-muted">{etatEnClair(sujet)}</p>
            <Sujet key={sujet.id} c={sujet} g={g} />
          </section>
        ) : (
          <section className={nuees.carte}>
            <h2 className="text-titre font-semibold text-hermes-text-bright">Comment ça marche</h2>
            <ol className={s.etapes}><li>Choisis un modèle : sa fiche dit sa licence et s&apos;il tient sur ce PC.</li><li>Essaie-le : Hermes le télécharge, mesure sa vitesse et lui pose cinq questions.</li>
              <li>Emploie-le : il apparaît dans les modèles, les rôles et les bancs.</li></ol>
          </section>
        )}
        {sujets.length > 1 ? (
          <section className={nuees.carte} aria-label="Mes essais">
            <h2 className="text-titre font-semibold text-hermes-text-bright">Mes essais</h2>
            <ul className={s.disque}>{sujets.map((c) => (
              <li key={c.id}><span><span translate="no">{c.sujet}</span><small className="block">{etatEnClair(c)}</small></span>
                <Bouton petit aria-pressed={c.id === sujet?.id} aria-label={`Montrer ${c.sujet}`} onClick={() => montrer(c.id)}>Montrer</Bouton></li>))}</ul>
          </section>) : null}
      </div>
    </div>
  );
}
