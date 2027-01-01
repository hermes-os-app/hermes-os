"use client";

import { useState } from "react";
import { Bouton } from "@/components/braise";
import { studioClient, type EntreeBibliothequeDTO, type FicheRendueDTO, type WorkflowDTO } from "@/services/api/studio";
import { nomCourt, Vignette } from "./champs";
import { ComparerEssais } from "./comparaison";
import { genreDe, type Etat } from "./tableau";

/** Les essais d'une étape, à côté de l'image : un clic en montre un avec ses réglages, sans changer celui du film. */
export function Essais({ b, vu, etat, projet, workflows, onVoir, onGarder }: {
  b: FicheRendueDTO; vu: string; etat?: Etat; projet: string; workflows: Record<string, WorkflowDTO>; onVoir: (f: string | null) => void; onGarder: (f: string) => void;
}) {
  const [compare, setCompare] = useState(false);
  const cours = etat?.etat === "cours";
  if (b.fichiers.length + (cours ? 1 : 0) < 2) return null;
  return (
    <div className="st-essais">
      <p>{b.fichiers.length} essai{b.fichiers.length > 1 ? "s" : ""}</p>
      <div role="radiogroup" aria-label="Essais">
        {b.fichiers.map((f, i) => (
          <button key={f} type="button" role="radio" aria-checked={f === vu} aria-label={`Essai ${i + 1}${f === b.choisi ? ", gardé" : ""}`} title={nomCourt(f)} onClick={() => onVoir(f)}>
            <Vignette valeur={f} genre={genreDe(f)} /><b>Essai {i + 1}</b>{f === b.choisi && <small>Gardé</small>}
          </button>
        ))}
        {cours && <button type="button" role="radio" aria-checked={vu === ""} onClick={() => onVoir(null)}><i aria-hidden /><b>En cours</b><small>{Math.round((etat?.part ?? 0) * 100)} %</small></button>}
      </div>
      {b.fichiers.length > 1 && <Bouton petit onClick={() => setCompare(true)}>Comparer</Bouton>}
      {compare && <ComparerEssais fichiers={b.fichiers} choisi={b.choisi} projet={projet} workflows={workflows} onGarder={onGarder} onFermer={() => setCompare(false)} />}
    </div>
  );
}

export type Ouvert = { genre: "bloc"; id: string } | { genre: "fiche"; id: string };

/** Les personnages, les décors et les accessoires du film. */
export function Bibliotheque({ entrees, choisi, etatDe, onOuvrir, onNouveau }: {
  entrees: EntreeBibliothequeDTO[]; choisi: string | null; etatDe: (b: FicheRendueDTO) => Etat; onOuvrir: (id: string) => void; onNouveau: (g: EntreeBibliothequeDTO["genre"]) => void;
}) {
  const groupe = (genre: EntreeBibliothequeDTO["genre"], titre: string, neuf: string) => (
    <section aria-label={titre}>
      <h2>{titre}</h2>
      <div className={`st-biblio ${genre}`}>
        {entrees.filter((e) => e.genre === genre).map((e) => {
          const etat = etatDe(e);
          return (
            <button key={e.id} type="button" aria-pressed={choisi === e.id} className={etat.etat} onClick={() => onOuvrir(e.id)} title={e.nom}>
              {e.choisi ? <img src={studioClient.vignetteUrl(e.choisi)} alt="" loading="lazy" /> : <i>{etat.libelle}</i>}<span>{e.nom}</span>
            </button>
          );
        })}
        <button type="button" className="neuf" onClick={() => onNouveau(genre)}>{neuf}</button>
      </div>
    </section>
  );
  return <nav className="st-entrees" aria-label="Bibliothèque">{groupe("personnage", "Personnages", "Nouveau")}{groupe("decor", "Décors", "Nouveau décor")}{groupe("accessoire", "Accessoires", "Nouvel accessoire")}</nav>;
}
