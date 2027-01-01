"use client";

import type { ReactNode } from "react";
import { Pt } from "@/components/braise";
import { Tableau, styles } from "@/features/atelier/pieces";

/** Les pièces des panneaux de l'onglet Capacités. */

export const messageErreur = (e: unknown, defaut = "La demande a échoué.") => (e instanceof Error && e.message ? e.message : defaut);

/** Lecture, panne et vide se disent en une phrase, jamais par un cadre blanc : « rien » et « illisible » ne se confondent pas. */
export function Volet({ requete, vide, children }: {
  requete: { isLoading: boolean; isError: boolean; error?: unknown }; vide?: string | null; children: ReactNode;
}) {
  if (requete.isLoading) return <p className="text-corps text-hermes-muted">Lecture…</p>;
  if (requete.isError) return <p role="alert" className="text-corps text-hermes-alarm">Illisible pour le moment : {messageErreur(requete.error, "cause inconnue")}</p>;
  if (vide) return <p className="max-w-prose text-corps text-hermes-muted">{vide}</p>;
  return <>{children}</>;
}

export type Colonne<T> = { titre: string; cellule: (l: T) => ReactNode; n?: boolean; secondaire?: boolean };

/** Un tableau dont la première colonne nomme la ligne. */
export function Grille<T>({ nom, lignes, cle, colonnes }: { nom: string; lignes: T[]; cle: (l: T, i: number) => string; colonnes: Colonne<T>[] }) {
  const classe = (c: Colonne<T>) => `${c.n ? styles.n : ""} ${c.secondaire ? styles.secondaire : ""}`;
  return (
    <Tableau nom={nom}>
      <thead><tr>{colonnes.map((c) => <th key={c.titre} scope="col" className={classe(c)}>{c.titre}</th>)}</tr></thead>
      <tbody>
        {lignes.map((l, i) => (
          <tr key={cle(l, i)}>
            {colonnes.map((c, k) => (k === 0
              ? <th key={c.titre} scope="row" className={classe(c)}>{c.cellule(l)}</th>
              : <td key={c.titre} className={classe(c)}>{c.cellule(l)}</td>))}
          </tr>
        ))}
      </tbody>
    </Tableau>
  );
}

export type Ton = "ok" | "alarme" | "vif" | "neutre";
const COULEUR: Record<Ton, string> = { ok: "text-hermes-text", alarme: "text-hermes-alarm", vif: "text-hermes-gold", neutre: "text-hermes-muted" };

/** Un état : le mot porte le sens, le point de couleur l'appuie. La valeur brute est au survol. */
export function Etat({ ton, titre, children }: { ton: Ton; titre?: string; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-2 ${COULEUR[ton]}`} title={titre || undefined}>
      <Pt etat={ton === "ok" ? "o" : ton === "alarme" ? "a" : ton === "vif" ? "v" : undefined} /><span>{children}</span>
    </span>
  );
}

export const Discret = ({ children, titre }: { children: ReactNode; titre?: string }) => <span className="text-hermes-muted" title={titre}>{children}</span>;

/** « 2026-10-19T21:08:11Z » ou des secondes → « 19 oct. 2026, 23:08 ». Vide : `null`. */
export function dateClaire(v: string | number | null | undefined): string | null {
  if (!v) return null;
  const d = new Date(typeof v === "number" ? v * 1000 : v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString("fr-FR", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
