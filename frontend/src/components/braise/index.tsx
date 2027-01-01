"use client";

/** Primitives Braise partagées par tous les écrans (maquettes validées le
 *  2026-10-23, classes dans app/braise.css). Un écran ne redéfinit pas ces
 *  éléments : il les compose. Aucune couleur ici — tout passe par les
 *  variables du thème. */
import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Etiquette({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <span className={`b-etiquette ${className}`}>{children}</span>;
}

/** Titre d'écran avec, à droite, ses actions. */
export function EnTete({ titre, droite }: { titre: ReactNode; droite?: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <h2 className="b-titre">{titre}</h2>
      {droite ? <div className="flex items-center gap-2">{droite}</div> : null}
    </div>
  );
}

/** La phrase qui dit l'état de l'écran ; `em` prend la braise (le vivant). */
export function Constat({ children, source }: { children: ReactNode; source?: ReactNode }) {
  return (
    <div className="b-constat">
      {children}
      {source ? <small>{source}</small> : null}
    </div>
  );
}

type BoutonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  /** p = principal (braise pleine) · f = discret · a = destructif */
  variante?: "p" | "f" | "a";
  petit?: boolean;
};
export function Bouton({ variante, petit, className = "", type = "button", ...rest }: BoutonProps) {
  return <button type={type} className={`b-bouton ${variante ?? ""} ${petit ? "s" : ""} ${className}`} {...rest} />;
}

/** Point d'état carré : v = vivant (braise), a = défaut, o = sain, rien = dort. */
export function Pt({ etat }: { etat?: "v" | "a" | "o" }) {
  return <span className={`b-pt ${etat ?? ""}`} aria-hidden="true" />;
}

export function Segment<T extends string>({
  options, valeur, onChange, label,
}: {
  options: readonly { id: T; label: string }[];
  valeur: T;
  onChange: (id: T) => void;
  label?: string;
}) {
  return (
    <div className="b-seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.id} type="button" className={o.id === valeur ? "on" : ""} aria-pressed={o.id === valeur} onClick={() => onChange(o.id)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Décompte à la craie : un trait par unité, barré tous les cinq. */
export function Tally({ n, alarme }: { n: number; alarme?: boolean }) {
  const groupes = Math.floor(n / 5);
  const reste = n % 5;
  const w = (groupes + (reste ? 1 : 0)) * 30 || 10;
  let d = "";
  for (let g = 0; g < groupes; g++) {
    const x = g * 30;
    d += `M${x + 3} 3V19M${x + 9} 3V19M${x + 15} 3V19M${x + 21} 3V19M${x} 16L${x + 24} 6`;
  }
  const x = groupes * 30;
  for (let i = 0; i < reste; i++) d += `M${x + 3 + i * 6} 3V19`;
  return (
    <svg className={`b-tally ${alarme ? "a" : ""}`} viewBox={`0 0 ${w} 22`} width={w} height={22} role="img" aria-label={`${n}`}>
      <path d={d} />
    </svg>
  );
}

/** Fissure décorative, posée dans un conteneur `relative` : uniquement sur ce qui est en défaut. */
export function Fissure() {
  return (
    <div className="b-fissure" aria-hidden="true">
      <svg viewBox="0 0 96 120"><path d="M96 0 L78 22 L84 34 L62 58 L70 70 L48 100 L52 120" /><path d="M78 22 L60 20 M62 58 L44 54" /></svg>
    </div>
  );
}

/** Ligne de valeurs en police de données, séparées d'un point médian. */
export function Chiffres({ items }: { items: readonly { v: ReactNode; l: string }[] }) {
  return (
    <p className="text-corps text-hermes-muted">
      {items.map((it, i) => (
        <span key={it.l}>
          {i > 0 ? " · " : null}
          <b className="b-mono text-[15px] font-semibold text-hermes-text-bright">{it.v}</b>{" "}
          {it.l}
        </span>
      ))}
    </p>
  );
}

export function Champ({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <label className={`b-champ ${className}`}>{children}</label>;
}
