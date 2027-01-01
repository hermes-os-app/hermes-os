"use client";

import { Children, cloneElement, isValidElement, useState, type MouseEvent, type ReactElement, type ReactNode } from "react";

type Elt = ReactElement<{ children?: ReactNode }>;
const elements = (n: ReactNode) => Children.toArray(n).filter(isValidElement) as Elt[];

function texteDe(n: ReactNode): string {
  if (typeof n === "string" || typeof n === "number") return String(n);
  if (Array.isArray(n)) return n.map(texteDe).join("");
  return isValidElement(n) ? texteDe((n as Elt).props.children) : "";
}

/** « 1 284,50 € », « 12 % », « 3.5 Go » : un nombre avec son unité. Une date ou un nom n'en est pas un. */
export function nombreDe(t: string): number | null {
  const m = /^[^\d-]{0,3}(-?\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?)\s*[^\d\s]{0,6}$/.exec(t.trim());
  return m ? Number(m[1]!.replace(/[\s\u00a0\u202f]/g, "").replace(",", ".")) : null;
}

function comparer(a: string, b: string, sens: number): number {
  if (!a || !b) return a ? -1 : b ? 1 : 0; // une case vide va au bout, dans les deux sens
  const x = nombreDe(a), y = nombreDe(b);
  return sens * (x !== null && y !== null ? x - y : a.localeCompare(b, "fr", { numeric: true, sensitivity: "base" }));
}

/** Un tableau d'une réponse, trié par un clic sur son en-tête : croissant, décroissant, puis l'ordre d'origine. */
export function TableTriable({ children }: { children: ReactNode }) {
  const [tri, setTri] = useState<{ col: number; sens: 1 | -1 } | null>(null);
  const cliquer = (e: MouseEvent) => {
    const th = (e.target as HTMLElement).closest("th");
    if (!th || !(e.target as HTMLElement).closest("button")) return;
    const col = th.cellIndex;
    setTri((t) => (t?.col !== col ? { col, sens: 1 } : t.sens === 1 ? { col, sens: -1 } : null));
  };
  const parts = elements(children).map((part, i) => {
    if (!tri || i === 0) return part;
    const cle = (l: Elt) => texteDe(elements(l.props.children)[tri.col]?.props.children).trim();
    return cloneElement(part, {}, [...elements(part.props.children)].sort((a, b) => comparer(cle(a), cle(b), tri.sens)));
  });
  return (
    <>
      <table className="w-full border-collapse text-corps [overflow-wrap:break-word]" onClick={cliquer}>{parts}</table>
      <p className="sr-only" aria-live="polite">{tri ? `Trié par la colonne ${tri.col + 1}, ordre ${tri.sens === 1 ? "croissant" : "décroissant"}` : ""}</p>
    </>
  );
}
