"use client";

/** Petites pièces communes à la page de la Garde et à ses six tiroirs (refonte Braise,
 *  2026-10-23). Elles complètent les primitives de `components/braise`
 *  sans les redéfinir : états vide / chargement / erreur, ligne clé-valeur,
 *  pastille de verdict, section repliée. Aucune couleur codée en dur. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** `409 Conflict: {"detail":"…"}` → « … » ; sinon le message tel quel. */
export function messageErreur(e: unknown): string {
  const brut = e instanceof Error ? e.message : String(e ?? "erreur inconnue");
  const i = brut.indexOf("{");
  if (i >= 0) {
    try {
      const d = JSON.parse(brut.slice(i));
      if (typeof d?.detail === "string") return d.detail;
      if (typeof d?.raison === "string") return d.raison;
    } catch { /* pas du JSON */ }
  }
  return brut;
}

export function Chargement({ quoi }: { quoi: string }) {
  return <p className="py-2 text-corps text-hermes-muted">{quoi}…</p>;
}

/** Une panne n'est pas un vide : elle se lit en alarme, avec sa cause. */
export function Erreur({ quoi, erreur }: { quoi: string; erreur: unknown }) {
  return (
    <p role="alert" className="py-2 text-corps text-[var(--alarm)]">
      {quoi} : <span className="b-mono text-petit">{messageErreur(erreur)}</span>
    </p>
  );
}

export function Vide({ children }: { children: ReactNode }) {
  return <p className="py-2 text-corps leading-relaxed text-hermes-muted">{children}</p>;
}

/** Ligne clé → valeur, séparée d'un filet. */
export function KV({ k, v, terne, titre }: { k: ReactNode; v: ReactNode; terne?: boolean; titre?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-[var(--line)] py-2 text-corps text-hermes-muted">
      <span className="shrink-0">{k}</span>
      <b title={titre} className={`min-w-0 truncate text-right font-medium tabular-nums ${terne ? "text-hermes-muted" : "text-hermes-text-bright"}`}>{v}</b>
    </div>
  );
}

/** Verdict encadré (accordé, refusé, actif…) : ok = vert du thème, a = alarme, v = braise. */
export function Puce({ ton, children }: { ton?: "ok" | "a" | "v"; children: ReactNode }) {
  const couleur =
    ton === "ok" ? "border-[var(--ok)] text-[var(--ok)]"
    : ton === "a" ? "border-[var(--alarm)] text-[var(--alarm)]"
    : ton === "v" ? "border-[var(--ember)] text-[var(--ember)]"
    : "border-[var(--line-2)] text-hermes-muted";
  return (
    <span className={`inline-block whitespace-nowrap border px-[7px] py-[3px] text-mini font-semibold libelle ${couleur}`}
      style={{ fontFamily: "var(--f-titre)" }}>
      {children}
    </span>
  );
}

/** De vraies colonnes : l'en-tête et la ligne se lisent aussi à l'oreille. Au téléphone chaque ligne devient une fiche.
 *  `n` aligne une colonne de nombres à droite. */
export function Tableau({ legende, colonnes, children, testid }: {
  legende: string; colonnes: readonly (string | { t: string; n?: boolean })[]; children: ReactNode; testid?: string;
}) {
  return (
    <table className="garde-table fiches" data-testid={testid}>
      <caption className="sr-only">{legende}</caption>
      <thead><tr>{colonnes.map((c) => { const { t, n } = typeof c === "string" ? { t: c, n: false } : c; return <th key={t} scope="col" className={n ? "n" : undefined}>{t}</th>; })}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  );
}

/** Une section secondaire, repliée par défaut : ce qui sert rarement reste accessible sans occuper l'écran.
 *  `auTelephone` : dépliée à l'écran large, repliée sous 900 px. */
export function Replie({
  titre, resume, children, ouvertParDefaut = false, auTelephone = false, id,
}: { titre: string; resume?: ReactNode; children: ReactNode; ouvertParDefaut?: boolean; auTelephone?: boolean; id?: string }) {
  const etroit = useEtroit();
  const [choix, setChoix] = useState<boolean | null>(null);
  const ouvert = choix ?? (ouvertParDefaut || (auTelephone && !etroit));
  return (
    <section id={id} className="border-t border-[var(--line)]">
      <h3>
        <button type="button" onClick={() => setChoix(!ouvert)} aria-expanded={ouvert} className="garde-pli">
          <i aria-hidden>{ouvert ? "−" : "+"}</i>
          <span>{titre}</span>
          {resume ? <small>{resume}</small> : null}
        </button>
      </h3>
      {ouvert ? <div className="pb-5">{children}</div> : null}
    </section>
  );
}

/** Vrai sous 900 px. Faux au premier rendu (serveur, jsdom) : l'écran large est la forme de référence. */
export function useEtroit(): boolean {
  const [etroit, setEtroit] = useState(false);
  useEffect(() => {
    const m = window.matchMedia?.("(max-width: 899px)");
    if (!m) return;
    const maj = () => setEtroit(m.matches);
    maj();
    m.addEventListener("change", maj);
    return () => m.removeEventListener("change", maj);
  }, []);
  return etroit;
}

/** Une carte de la Garde. Au téléphone, seule `ouverte` arrive dépliée : le titre et son résumé suffisent à savoir s'il
 *  faut l'ouvrir. Sept cartes dépliées faisaient chercher la seule qui attendait une décision. */
export function Carte({ titre, resume, alerte, ouverte = false, zone, testid, children }: {
  titre: string; resume?: ReactNode; alerte?: boolean; ouverte?: boolean; zone: string; testid: string; children: ReactNode;
}) {
  const etroit = useEtroit();
  const [choix, setChoix] = useState<boolean | null>(null);
  const depliee = !etroit || (choix ?? ouverte);
  const mot = resume ? <span className={`garde-resume ${alerte ? "text-[var(--hot)]" : ""}`}>{resume}</span> : null;
  return (
    <section data-testid={testid} className="garde-carte" style={{ gridArea: zone }}>
      {etroit
        ? <h2><button type="button" className="garde-plier" aria-expanded={depliee} onClick={() => setChoix(!depliee)}>
            <span>{titre}</span>{mot}<i aria-hidden>{depliee ? "−" : "+"}</i></button></h2>
        : <header><h2>{titre}</h2>{mot}</header>}
      {depliee ? <div className="garde-corps">{children}</div> : null}
    </section>
  );
}

/** Le panneau qui s'ouvre par-dessus la page. Le focus y entre et revient d'où il venait : au clavier, il restait
 *  derrière le voile, sur une page qu'on ne voyait plus. */
export function Tiroir({ titre, onFermer, testid, children }: { titre: string; onFermer: () => void; testid: string; children: ReactNode }) {
  const bouton = useRef<HTMLButtonElement>(null);
  /* Rendu dans `main`, hors de la vue : son animation d'entrée laisse un `transform`, et un panneau « fixe » s'y calait
     (rogné de 14 px à gauche et arrêté au milieu de l'écran au téléphone, 2026-12-23). */
  const [cadre, setCadre] = useState<Element | null>(null);
  useEffect(() => setCadre(document.querySelector("main") ?? document.body), []);
  const fermer = useRef(onFermer);
  fermer.current = onFermer;
  useEffect(() => {
    if (!cadre) return;
    const avant = document.activeElement as HTMLElement | null;
    bouton.current?.focus({ preventScroll: true });
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") fermer.current(); };
    window.addEventListener("keydown", k);
    return () => { window.removeEventListener("keydown", k); avant?.focus?.({ preventScroll: true }); };
  }, [cadre]);
  return cadre && createPortal(
    <>
      <div className="garde-voile" onClick={onFermer} aria-hidden />
      <div role="dialog" aria-modal="true" aria-label={titre} data-testid={testid} className="garde garde-tiroir">
        <div className="garde-tiroir-tete">
          <span>{titre}</span>
          <button ref={bouton} type="button" className="b-bouton" onClick={onFermer}>Fermer</button>
        </div>
        {children}
      </div>
    </>, cadre,
  );
}

/** Date courte française ; un horodatage absent s'écrit « jamais », pas un tiret muet. */
export function quand(valeur: string | number | null | undefined, vide = "jamais"): string {
  if (valeur === null || valeur === undefined || valeur === "") return vide;
  const d = typeof valeur === "number" ? new Date(valeur < 1e12 ? valeur * 1000 : valeur) : new Date(valeur);
  if (Number.isNaN(d.getTime())) return String(valeur);
  return d.toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function gio(octets: number | null | undefined): string {
  if (octets === null || octets === undefined) return "non mesuré";
  if (octets >= 1024 ** 3) return `${(octets / 1024 ** 3).toFixed(2).replace(".", ",")} Gio`;
  return `${Math.round(octets / 1024 ** 2)} Mio`;
}

/** Champ texte Braise (input). */
export const CLASSE_CHAMP =
  "h-9 min-w-0 border border-[var(--line-2)] bg-hermes-bg-deep px-2.5 text-corps text-hermes-text placeholder:text-hermes-muted focus:border-[var(--ember)]";
