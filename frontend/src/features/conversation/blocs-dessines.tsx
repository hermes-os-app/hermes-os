"use client";

import React, { createContext, useContext, useMemo } from "react";

/** Vrai tant que la réponse s'écrit : un bloc à moitié reçu n'est pas une erreur. */
export const EnTrainDEcrire = createContext(false);

export interface Graphique { type: "barres" | "ligne"; titre: string; unite: string; x: string[]; series: { nom: string; valeurs: (number | null)[] }[] }
export interface Schema { titre: string; noeuds: { id: string; titre: string; detail: string }[]; liens: { de: string; vers: string; texte: string }[] }

const COULEURS = ["var(--hermes-sodium)", "var(--hermes-gold)", "var(--hermes-text)", "var(--hermes-muted)"];
const texte = (v: unknown, max = 60) => String(v ?? "").slice(0, max);

function objet(brut: string): Record<string, unknown> | null {
  try {
    const o: unknown = JSON.parse(brut);
    return o && typeof o === "object" && !Array.isArray(o) ? o as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

export function lireGraphique(brut: string): Graphique | null {
  const o = objet(brut);
  if (!o || !Array.isArray(o.x) || !Array.isArray(o.series) || !o.x.length) return null;
  const x = o.x.slice(0, 60).map((v) => texte(v, 24));
  const series = (o.series as Record<string, unknown>[]).slice(0, 4).filter((s) => Array.isArray(s?.valeurs)).map((s) => ({
    nom: texte(s.nom, 40),
    // Un trou reste un trou : `null` dessiné à zéro serait une mesure inventée.
    valeurs: x.map((_, i) => { const v = (s.valeurs as unknown[])[i]; return typeof v === "number" && Number.isFinite(v) ? v : null; }),
  }));
  if (!series.some((s) => s.valeurs.some((v) => v !== null))) return null;
  return { type: o.type === "ligne" ? "ligne" : "barres", titre: texte(o.titre, 100), unite: texte(o.unite, 16), x, series };
}

export function lireSchema(brut: string): Schema | null {
  const o = objet(brut);
  if (!o || !Array.isArray(o.noeuds)) return null;
  const noeuds = (o.noeuds as Record<string, unknown>[]).slice(0, 24).filter((n) => n?.id != null)
    .map((n) => ({ id: texte(n.id), titre: texte(n.titre ?? n.id, 48), detail: texte(n.detail, 60) }));
  const connus = new Set(noeuds.map((n) => n.id));
  const liens = (Array.isArray(o.liens) ? o.liens as Record<string, unknown>[] : []).slice(0, 48)
    .map((l) => ({ de: texte(l?.de), vers: texte(l?.vers), texte: texte(l?.texte, 32) }))
    .filter((l) => connus.has(l.de) && connus.has(l.vers) && l.de !== l.vers);
  return noeuds.length > 1 ? { titre: texte(o.titre, 100), noeuds, liens } : null;
}

const nombre = (v: number) => v.toLocaleString("fr-FR", { maximumFractionDigits: 2 });

/** Le plus petit pas rond qui tient en cinq graduations. */
export function graduations(min: number, max: number): number[] {
  const etendue = max - min || Math.abs(max) || 1;
  const brut = etendue / 4;
  const p = 10 ** Math.floor(Math.log10(brut));
  const pas = [1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => k >= brut) ?? brut;
  const debut = Math.floor(min / pas) * pas;
  const sortie: number[] = [];
  for (let v = debut; sortie.length < 8; v += pas) { sortie.push(Number(v.toPrecision(12))); if (v >= max) break; }
  return sortie;
}

function Cadre({ titre, children, source }: { titre: string; children: React.ReactNode; source: string }) {
  return (
    <figure className="my-4 rounded-xl border border-hermes-border/70 bg-hermes-bg-deep/60 p-4">
      {titre && <figcaption className="mb-3 text-corps font-semibold text-hermes-text-bright">{titre}</figcaption>}
      {children}
      <details className="mt-2 text-petit text-hermes-dim">
        <summary className="cursor-pointer hover:text-hermes-text">Voir les données</summary>
        <pre className="mt-2 max-h-52 overflow-auto whitespace-pre-wrap">{source}</pre>
      </details>
    </figure>
  );
}

function Illisible({ brut }: { brut: string }) {
  if (useContext(EnTrainDEcrire)) return <p className="my-3 text-petit text-hermes-dim">Dessin en cours d&apos;écriture…</p>;
  return (
    <details className="my-3 text-petit text-hermes-muted">
      <summary className="cursor-pointer">Dessin illisible : voir ce que le modèle a écrit</summary>
      <pre className="mt-2 overflow-auto whitespace-pre-wrap">{brut}</pre>
    </details>
  );
}

export function BlocGraphique({ brut }: { brut: string }) {
  const g = useMemo(() => lireGraphique(brut), [brut]);
  if (!g) return <Illisible brut={brut} />;
  const L = 640, H = 260, gauche = 56, bas = 30, haut = 10;
  const valeurs = g.series.flatMap((s) => s.valeurs).filter((v): v is number => v !== null);
  // Des barres partent de zéro : tronquer l'axe ferait passer un petit écart pour un grand.
  const grads = graduations(g.type === "barres" ? Math.min(0, ...valeurs) : Math.min(...valeurs), g.type === "barres" ? Math.max(0, ...valeurs) : Math.max(...valeurs));
  const [min, max] = [grads[0], grads[grads.length - 1]];
  const y = (v: number) => haut + (H - haut - bas) * (1 - (v - min) / (max - min || 1));
  const pas = (L - gauche) / g.x.length;
  const milieu = (i: number) => gauche + pas * (i + 0.5);
  const unParN = Math.ceil(g.x.length / 10);
  const large = Math.min(46, (pas * 0.72) / g.series.length);
  return (
    <Cadre titre={g.titre} source={brut.trim()}>
      <svg viewBox={`0 0 ${L} ${H}`} className="w-full" role="img" aria-label={g.titre || "Graphique"}>
        {grads.map((v) => (
          <g key={v}>
            <line x1={gauche} x2={L} y1={y(v)} y2={y(v)} stroke="var(--hermes-border)" strokeWidth={v === 0 ? 1.2 : 0.6} />
            <text x={gauche - 8} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--hermes-muted)">{nombre(v)}</text>
          </g>
        ))}
        {g.x.map((nom, i) => i % unParN === 0 && (
          <text key={i} x={milieu(i)} y={H - 10} textAnchor="middle" fontSize={11} fill="var(--hermes-muted)">
            {nom.length > Math.max(6, (pas * unParN) / 6.5) ? `${nom.slice(0, Math.max(5, Math.floor((pas * unParN) / 6.5) - 1))}…` : nom}<title>{nom}</title>
          </text>
        ))}
        {g.series.map((s, k) => g.type === "barres" ? s.valeurs.map((v, i) => v !== null && (
          <g key={`${k}-${i}`}>
            <rect x={milieu(i) + (k - g.series.length / 2) * large + 1} width={large - 2} y={Math.min(y(v), y(0))} height={Math.max(1, Math.abs(y(v) - y(0)))}
              rx={2} fill={COULEURS[k]}><title>{`${g.x[i]} · ${s.nom} : ${nombre(v)} ${g.unite}`}</title></rect>
          </g>
        )) : (
          <g key={k}>
            <path fill="none" stroke={COULEURS[k]} strokeWidth={2}
              d={s.valeurs.map((v, i) => (v === null ? "" : `${i && s.valeurs[i - 1] !== null ? "L" : "M"}${milieu(i)} ${y(v)}`)).join(" ")} />
            {s.valeurs.map((v, i) => v !== null && (
              <circle key={i} cx={milieu(i)} cy={y(v)} r={3} fill={COULEURS[k]}><title>{`${g.x[i]} · ${s.nom} : ${nombre(v)} ${g.unite}`}</title></circle>
            ))}
          </g>
        ))}
      </svg>
      <div className="mt-1 flex flex-wrap gap-4 text-petit text-hermes-muted">
        {g.series.length > 1 && g.series.map((s, k) => (
          <span key={k} className="flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-2.5 rounded-sm" style={{ background: COULEURS[k] }} />{s.nom}</span>
        ))}
        {g.unite && <span className="ml-auto">en {g.unite}</span>}
      </div>
    </Cadre>
  );
}

/** Chaque nœud une colonne après ce qui mène à lui ; un retour en arrière ne repousse personne. */
export function ranger(s: Schema): Map<string, { col: number; rang: number }> {
  const col = new Map(s.noeuds.map((n) => [n.id, 0]));
  const ordre = new Map(s.noeuds.map((n, i) => [n.id, i]));
  const suivants = (id: string) => s.liens.filter((l) => l.de === id).map((l) => l.vers);
  const retours = new Set<string>();
  const etat = new Map<string, 1 | 2>();
  const visiter = (id: string) => {
    etat.set(id, 1);
    for (const v of suivants(id)) {
      if (etat.get(v) === 1) retours.add(`${id}>${v}`);
      else if (!etat.has(v)) visiter(v);
    }
    etat.set(id, 2);
  };
  s.noeuds.forEach((n) => { if (!etat.has(n.id)) visiter(n.id); });
  for (let tour = 0; tour < s.noeuds.length; tour++) {
    let bouge = false;
    for (const l of s.liens) {
      if (retours.has(`${l.de}>${l.vers}`)) continue;
      const voulu = col.get(l.de)! + 1;
      if (voulu > col.get(l.vers)!) { col.set(l.vers, voulu); bouge = true; }
    }
    if (!bouge) break;
  }
  const parCol = new Map<number, number>();
  return new Map([...s.noeuds].sort((a, b) => ordre.get(a.id)! - ordre.get(b.id)!).map((n) => {
    const c = col.get(n.id)!;
    const rang = parCol.get(c) ?? 0;
    parCol.set(c, rang + 1);
    return [n.id, { col: c, rang }];
  }));
}

export function BlocSchema({ brut }: { brut: string }) {
  const s = useMemo(() => lireSchema(brut), [brut]);
  const marque = React.useId().replace(/:/g, "");
  if (!s) return <Illisible brut={brut} />;
  const places = ranger(s);
  const LN = 164, HN = 52, EX = 84, EY = 26;
  const cols = Math.max(...[...places.values()].map((p) => p.col)) + 1;
  const parCol = Array.from({ length: cols }, (_, c) => [...places.values()].filter((p) => p.col === c).length);
  const rangs = Math.max(...parCol);
  const L = cols * LN + (cols - 1) * EX + 16, H = rangs * HN + (rangs - 1) * EY + 40;
  const pos = (id: string) => {
    const p = places.get(id)!;
    return { x: 8 + p.col * (LN + EX), y: 20 + p.rang * (HN + EY) + ((rangs - parCol[p.col]) * (HN + EY)) / 2 };
  };
  return (
    <Cadre titre={s.titre} source={brut.trim()}>
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${L} ${H}`} style={{ width: "100%", minWidth: Math.min(L, 900) * 0.7, maxWidth: L }} role="img" aria-label={s.titre || "Schéma"}>
          <defs>
            <marker id={marque} viewBox="0 0 8 8" refX={7} refY={4} markerWidth={7} markerHeight={7} orient="auto-start-reverse">
              <path d="M0 0 8 4 0 8z" fill="var(--hermes-muted)" />
            </marker>
          </defs>
          {s.liens.map((l, i) => {
            const a = pos(l.de), b = pos(l.vers);
            const avance = b.x > a.x;
            const [x1, y1, x2, y2] = avance ? [a.x + LN, a.y + HN / 2, b.x, b.y + HN / 2] : [a.x + LN / 2, a.y + HN, b.x + LN / 2, b.y + HN];
            const d = avance ? `M${x1} ${y1}C${x1 + EX / 2} ${y1} ${x2 - EX / 2} ${y2} ${x2} ${y2}` : `M${x1} ${y1}C${x1} ${y1 + 34} ${x2} ${y2 + 34} ${x2} ${y2}`;
            return (
              <g key={i}>
                <path d={d} fill="none" stroke="var(--hermes-muted)" strokeWidth={1.4} markerEnd={`url(#${marque})`} />
                {l.texte && <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 + (avance ? -6 : 24)} textAnchor="middle" fontSize={11} fill="var(--hermes-muted)"
                  stroke="var(--hermes-bg)" strokeWidth={4} paintOrder="stroke">
                  {l.texte.length > 13 ? `${l.texte.slice(0, 12)}…` : l.texte}<title>{l.texte}</title></text>}
              </g>
            );
          })}
          {s.noeuds.map((n) => {
            const p = pos(n.id);
            return (
              <g key={n.id}>
                <rect x={p.x} y={p.y} width={LN} height={HN} rx={8} fill="var(--hermes-card)" stroke="var(--hermes-sodium)" strokeOpacity={0.55} />
                <text x={p.x + LN / 2} y={p.y + (n.detail ? 22 : 31)} textAnchor="middle" fontSize={13} fontWeight={600} fill="var(--hermes-text)">
                  {n.titre.length > 21 ? `${n.titre.slice(0, 20)}…` : n.titre}<title>{n.titre}</title></text>
                {n.detail && <text x={p.x + LN / 2} y={p.y + 39} textAnchor="middle" fontSize={11} fill="var(--hermes-muted)">
                  {n.detail.length > 26 ? `${n.detail.slice(0, 25)}…` : n.detail}<title>{n.detail}</title></text>}
              </g>
            );
          })}
        </svg>
      </div>
    </Cadre>
  );
}
