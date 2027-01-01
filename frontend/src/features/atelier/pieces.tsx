"use client";

import { useEffect, useId, useState, type CSSProperties, type ReactNode } from "react";
import s from "./pieces.module.css";

/** Les pièces communes à l'Atelier et à l'Arsenal. L'opérateur a un TDAH : l'essentiel se voit, le reste se déplie, et
 *  chaque tableau ou jauge se lit aussi au clavier et au lecteur d'écran (audit du 2026-12-23, B10). */

export const styles = s;

/** Le contenu principal et, à côté quand la place existe, son détail. */
export function Deux({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`${s.deux} ${className}`}>{children}</div>;
}

/** Un vrai `<table>`, dans un cadre qui défile seul : la page ne déborde jamais. */
export function Tableau({ nom, children, className = "" }: { nom: string; children: ReactNode; className?: string }) {
  return (
    <div className={s.defilant} role="region" aria-label={nom} tabIndex={0}>
      <table className={`${s.table} ${className}`} aria-label={nom}>{children}</table>
    </div>
  );
}

/** Ce qui n'est pas l'essentiel. Le contenu n'est monté qu'une fois déplié, puis il reste : une saisie ne se perd pas. */
export function Repli({ titre, note, ouvert = false, ouvrir = 0, children, testid }: {
  titre: ReactNode; note?: ReactNode; ouvert?: boolean; children: ReactNode; testid?: string;
  /** Un numéro qui change à chaque demande d'un bouton d'ailleurs : replié entre deux, il se rouvre. */
  ouvrir?: number;
}) {
  const id = useId();
  const [ouverture, setOuverture] = useState(ouvert);
  const [vu, setVu] = useState(ouvert);
  useEffect(() => { if (ouvrir) { setOuverture(true); setVu(true); } }, [ouvrir]);
  return (
    <div className={s.repli} data-testid={testid}>
      <button type="button" aria-expanded={ouverture} aria-controls={id} onClick={() => { setOuverture((o) => !o); setVu(true); }}>
        <span>{titre}</span>{note ? <small>{note}</small> : null}
      </button>
      <div id={id} hidden={!ouverture}>{vu ? children : null}</div>
    </div>
  );
}

/** Une jauge dit toujours sa valeur en toutes lettres ; la barre ne fait que l'illustrer. `null` = non mesuré, jamais zéro. */
export function Jauge({ nom, part, texte, couleur, repere, className = "" }: {
  nom: string; part: number | null; texte: string; couleur?: string; repere?: number; className?: string;
}) {
  const pct = part == null ? null : Math.max(0, Math.min(100, part * 100));
  return (
    <div className={`${s.jauge} ${className}`} role="meter" aria-label={nom} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={pct == null ? 0 : Math.round(pct)} aria-valuetext={texte}>
      <i aria-hidden="true">
        {pct == null ? null : <b style={{ width: `${pct}%`, ["--jauge" as string]: couleur } as CSSProperties} />}
        {repere == null ? null : <em style={{ left: `${repere * 100}%` }} />}
      </i>
      <span>{texte}</span>
    </div>
  );
}
