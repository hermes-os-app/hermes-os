"use client";

import { useMemo, useState, type ReactNode } from "react";
import { Bouton } from "@/components/braise";
import { GrainsPart } from "@/components/braise/grains-part";
import { studioClient } from "@/services/api/studio";
import { pluriel } from "@/lib/noms";
import { ilYA } from "@/lib/temps";
import { GestionProjets, useProjets } from "./projets";

/** « Promethee-Le_vol » se lit « Promethee Le vol » : le dossier garde son nom, l'écran le montre lisible. */
export const nomDuFilm = (p: string) => p.replace(/[-_]+/g, " ").trim();

/**
 * L'accueil : les films, le dernier travaillé d'abord, chacun avec sa dernière image et ce qui est prêt (maquette du
 * 2026-12-28). Coller un texte commence un film ; rien ne se crée avant d'avoir donné un nom.
 */
export function Films({ onOuvrir, onTexte, onResultats, outils }: { /** La file et la carte, au même endroit que dans un film. */ outils?: ReactNode; onOuvrir: (p: string) => void; onTexte: (texte: string) => void; onResultats: () => void }) {
  const { data, error } = useProjets();
  const [texte, setTexte] = useState("");
  const films = useMemo(() => [...(data?.projets ?? [])].sort((a, b) => (b.modifie ?? 0) - (a.modifie ?? 0)), [data]);
  const dernier = films[0]?.modifie;
  return (
    <section aria-label="Tes films">
      <header className="st-tete">
        <div>
          <p className="st-date">{data ? films.length ? `${pluriel(films.length, "film")}${dernier ? `, le dernier travaillé ${ilYA(dernier)}` : ""}` : "Aucun film pour l'instant" : error ? "La liste des films n'a pas pu se lire" : "Lecture des films…"}</p>
          <h1>{films.length ? "Quel film on continue ?" : "Commence par un texte"}</h1>
        </div>
        <div className="st-rang"><Bouton onClick={onResultats}>Résultats de la chaîne</Bouton><GestionProjets choisi="" onChoisir={onOuvrir} />{outils}</div>
      </header>
      <form className="st-texte" onSubmit={(e) => { e.preventDefault(); if (texte.trim()) onTexte(texte); }}>
        <textarea aria-label="Commencer un film" rows={texte.includes("\n") || texte.length > 90 ? 4 : 1} value={texte} onChange={(e) => setTexte(e.target.value)} placeholder="Colle un texte : chaque phrase devient un plan" />
        <button type="submit" disabled={!texte.trim()}>Commencer</button>
      </form>
      <ul className="st-films">
        {films.map((p) => {
          const plans = p.plans ?? 0, prets = p.prets ?? 0;
          const mot = plans ? `${prets} ${prets > 1 ? "plans prêts" : "plan prêt"} sur ${plans}` : p.fichiers ? "Aucun plan, des essais seulement" : "Vide";
          return (
            <li key={p.nom}>
              <button type="button" onClick={() => onOuvrir(p.nom)} aria-label={`Ouvrir ${p.nom}`}>
                {p.apercu ? <img src={studioClient.vignetteUrl(p.apercu)} alt="" loading="lazy" decoding="async" /> : <i aria-hidden />}
                <b translate="no">{nomDuFilm(p.nom)}</b><small>{mot}</small>
              </button>
              <GrainsPart part={plans ? prets / plans : 0} nom={`Plans prêts de ${nomDuFilm(p.nom)}`} texte={mot} />
            </li>
          );
        })}
        <li><button type="button" onClick={() => onOuvrir("")} aria-label="Ouvrir les essais sans film"><i aria-hidden /><b>Essais sans film</b><small>Ce qui n&apos;est rangé dans aucun projet</small></button></li>
      </ul>
    </section>
  );
}
