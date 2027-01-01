"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useKnowledgeEtat, useKnowledgeGraph, useProvenanceNoeud } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { useQuery } from "@tanstack/react-query";
import { FicheEdition } from "./fiche-edition";
import { ATrancher } from "./a-trancher";
import { CaRevient, Toi } from "./toi-rappel";
import { agesAu, diffAu, lentilleDe, noteDeCoffre, premiereCreation, retiensQue } from "./temps-lentille";
import { knowledgeClient, memoryClient } from "@/services/client";
import type { KnowledgeNode } from "@/types/hermes";
import { type Astre, type Cadre } from "./galaxie/scene";
import { GalaxieMemoire } from "./galaxie/scene-3d";
import { Spectrographe } from "./galaxie/spectrographe";
import { ageDe, formatAge } from "./galaxie/moteur";
import { useGrapheVivant } from "./graphe-vivant";
import {
  FAMILLES, LIBELLE_TYPE, VUE_DU_TYPE, chaleur, familleDe, instantMetadonnees, lienObsidian } from "./outils";

/* Neural Core — une projection du KnowledgeGraph unique, jamais une seconde
   mémoire. Depuis le 2026-11-14, une galaxie-horloge (spec
   `.scratch/neural-core/spec.md`) : le rayon est l'âge de la dernière
   activité, chaque famille un bras, les liens n'apparaissent que pour l'astre
   choisi. Le spectrographe remplace les tableaux. Filtres, recherche,
   sélection et inspecteur sont partagés. */

/** L'interrupteur des effets est retenu d'une visite à l'autre. */
/** Panneaux flottants repliables sur la scène plein cadre (xl) ; empilés en dessous sur petit écran. */
const CLE_EFFETS = "hermes.neural-core.effets";

/** Teintes des familles, dans l'ordre de `FAMILLES` : les mêmes que l'anneau de la scène (`couleursFamilles`). */
const TEINTES = ["var(--hermes-sodium)", "var(--hermes-gold)", "var(--hermes-text-bright)",
  "color-mix(in srgb, var(--hermes-gold) 45%, var(--hermes-text-bright))", "color-mix(in srgb, var(--hermes-sodium) 50%, var(--hermes-gold))"];
const VERRE = "border border-[var(--line-2)] bg-[color-mix(in_srgb,var(--hermes-bg-deep)_74%,transparent)] backdrop-blur-md";

/** Instants d'activité par entité : horodatages portés par les métadonnées,
 *  puis événements du bus reçus (les 200 derniers). */
function useActivite(noeuds: KnowledgeNode[]): Map<string, number> {
  const events = useCockpitStore((s) => s.liveEvents);
  return useMemo(() => {
    const m = new Map<string, number>();
    for (const n of noeuds) {
      // La date du graphe d'abord (2026-11-13), celle des métadonnées en repli.
      const iso = n.maj_le ?? n.cree_le;
      const t = (iso ? Date.parse(iso) : NaN) || instantMetadonnees(n.metadata);
      if (t) m.set(n.id, t);
    }
    for (const e of events) {
      if (!(e.type === "graph.updated" || e.type.startsWith("agent.routine.") || e.type.startsWith("agent.briefing."))) continue;
      const t = Date.parse(e.timestamp);
      if (Number.isNaN(t)) continue;
      for (const k of ["node", "source", "target"]) {
        const v = (e.payload as Record<string, unknown>)?.[k];
        if (typeof v === "string" && t > (m.get(v) ?? 0)) m.set(v, t);
      }
    }
    return m;
  }, [noeuds, events]);
}

const il_y_a = (ms: number) =>
  ms < 60_000 ? "maintenant" : ms < 3_600_000 ? `il y a ${Math.round(ms / 60_000)} min`
    : ms < 86_400_000 ? `il y a ${Math.round(ms / 3_600_000)} h` : `il y a ${Math.round(ms / 86_400_000)} j`;

/** `decisions` : seule, la vue porte « À trancher » et « Ça revient » dans son inspecteur ; dans la page Mémoire
 *  en couches, ils vivent dans la couche « À toi de voir » et ne doivent pas y être deux fois.
 *  `cible` : un astre choisi depuis une autre couche (un rappel cliqué plus bas). */
export function NeuralView({ decisions = true, cible = null }: { decisions?: boolean; cible?: { id: string; n: number } | null } = {}) {
  const graphe = useKnowledgeGraph();
  useGrapheVivant(graphe.refetch);
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  const noeuds = useMemo(() => graphe.data?.nodes ?? [], [graphe.data]);
  const aretes = useMemo(() => graphe.data?.edges ?? [], [graphe.data]);
  const activite = useActivite(noeuds);
  const [effets, setEffets] = useState(true);
  // Le stockage peut manquer (navigation privée, tests) : l'interrupteur marche quand même.
  useEffect(() => { try { setEffets(window.localStorage?.getItem(CLE_EFFETS) !== "0"); } catch { /* défaut : oui */ } }, []);
  const basculerEffets = () => setEffets((v) => {
    try { window.localStorage?.setItem(CLE_EFFETS, v ? "0" : "1"); } catch { /* non retenu */ }
    return !v;
  });
  const [fenetre, setFenetre] = useState<[number, number] | null>(null);
  const [survol, setSurvol] = useState<string | null>(null);
  const [recherche, setRecherche] = useState("");
  const [masques, setMasques] = useState<Set<string>>(new Set());
  const [choisi, setChoisi] = useState<string | null>(null);
  const [isole, setIsole] = useState<Set<string> | null>(null);
  useEffect(() => { if (cible) setChoisi(cible.id); }, [cible]);
  // Lentille de rappel : la vraie recherche (elle réveille l'embedding, quelques secondes).
  const [phrase, setPhrase] = useState("");
  const [lentille, setLentille] = useState<Map<string, number> | null>(null);
  const [lentilleEtat, setLentilleEtat] = useState<"" | "attente" | "erreur" | "retenu">("");
  // Remonter le temps : `null` = maintenant.
  const [instant, setInstant] = useState<number | null>(null);
  // Comparer deux dates : une seconde date, la première étant `instant` (ou maintenant).
  const [compare, setCompare] = useState<number | null>(null);
  // Chemin entre deux souvenirs : départ marqué, puis arrivée.
  const [depart, setDepart] = useState<string | null>(null);
  const [chemin, setChemin] = useState<{ ids: string[]; trouve: boolean } | null>(null);

  const maintenant = useMemo(() => Date.now(), [activite]); // eslint-disable-line react-hooks/exhaustive-deps
  const chaud = useMemo(() => {
    const m = new Map<string, number>();
    for (const [id, t] of activite) { const h = chaleur(t, maintenant); if (h) m.set(id, h); }
    return m;
  }, [activite, maintenant]);
  const nChauds = [...chaud.values()].filter((h) => h >= 1).length;

  const visibles = useMemo(
    () => noeuds.filter((n) => !masques.has(n.type) && (!isole || isole.has(n.id))), [noeuds, masques, isole]);
  const idsVisibles = useMemo(() => new Set(visibles.map((n) => n.id)), [visibles]);
  const liensVisibles = useMemo(() => aretes.filter((e) => idsVisibles.has(e.source) && idsVisibles.has(e.target)), [aretes, idsVisibles]);

  const debut = useMemo(() => premiereCreation(noeuds), [noeuds]);
  const agesPasses = useMemo(() => (instant === null ? null : agesAu(noeuds, activite, instant)), [instant, noeuds, activite]);
  // Tous les souvenirs, filtres compris : la galaxie 3D garde chacun à sa place et cache seulement ceux qu'on masque.
  const tous = useMemo<Astre[]>(() => noeuds.map((n) => ({
    id: n.id, label: n.label, bras: Math.max(0, FAMILLES.findIndex((f) => f.id === familleDe(n.type))),
    ageH: agesPasses ? (agesPasses.get(n.id) ?? null) : ageDe(activite.get(n.id), maintenant),
    fantome: ((n.metadata as Record<string, unknown> | undefined)?.etat ?? "actif") !== "actif",
  })), [noeuds, activite, maintenant, agesPasses]);
  const astres = useMemo(() => tous.filter((a) => idsVisibles.has(a.id) && (!agesPasses || agesPasses.has(a.id))), [tous, idsVisibles, agesPasses]);
  const diff = useMemo(() => (compare === null ? null : diffAu(noeuds, activite, instant ?? maintenant, compare)), [compare, instant, noeuds, activite, maintenant]);
  // Faisceaux « pourquoi » : le souvenir choisi allume ceux que l'agent a servis avec lui.
  const idChoisi = choisi?.startsWith("memory:long:") ? choisi.slice("memory:long:".length) : null;
  const pourquoi = useQuery({ queryKey: ["memory", "pourquoi", idChoisi], queryFn: () => memoryClient.pourquoi(idChoisi!), enabled: !!idChoisi });
  const faisceaux = useMemo(() => {
    if (!idChoisi || !pourquoi.data || pourquoi.data.avec.length === 0) return null;
    const m = new Map<string, number>([[`memory:long:${idChoisi}`, 1]]);
    const max = Math.max(...pourquoi.data.avec.map((v) => v.fois));
    for (const v of pourquoi.data.avec) m.set(`memory:long:${v.id}`, 0.3 + 0.6 * (v.fois / max));
    return m;
  }, [idChoisi, pourquoi.data]);
  const surbrillance = useMemo(() => {
    if (chemin?.trouve) return new Map(chemin.ids.map((i) => [i, 1]));
    if (diff) return new Map<string, number>([...diff.apparus.map((i) => [i, 1] as [string, number]), ...diff.eteints.map((i) => [i, 0.45] as [string, number])]);
    return lentille ?? faisceaux;
  }, [chemin, diff, lentille, faisceaux]);
  const tracerChemin = async (vers: string) => {
    if (!depart) return;
    try { const r = await knowledgeClient.chemin(depart, vers); setChemin({ ids: r.noeuds.map((x) => x.id), trouve: r.trouve }); }
    catch { setChemin({ ids: [], trouve: false }); }
  };
  const lancerLentille = async () => {
    const q = phrase.trim();
    if (!q) { setLentille(null); setLentilleEtat(""); return; }
    const aRetenir = retiensQue(q);
    if (aRetenir) {
      try { await memoryClient.retenir(aRetenir); setPhrase(""); setLentilleEtat("retenu"); void graphe.refetch(); }
      catch { setLentilleEtat("erreur"); }
      return;
    }
    setLentilleEtat("attente");
    try { setLentille(lentilleDe(await memoryClient.search(q, { quarantaine: false }), new Set(noeuds.map((n) => n.id)))); setLentilleEtat(""); }
    catch { setLentille(null); setLentilleEtat("erreur"); }
  };
  const nSansDate = astres.filter((a) => a.ageH === null).length;

  const familles = useMemo(() => FAMILLES.map((f) => {
    const types = new Map<string, number>();
    for (const n of noeuds) if (familleDe(n.type) === f.id) types.set(n.type, (types.get(n.type) ?? 0) + 1);
    const total = [...types.values()].reduce((a, b) => a + b, 0);
    return { ...f, types: [...types.entries()].sort((a, b) => b[1] - a[1]), total };
  }).filter((f) => f.total > 0), [noeuds]);

  const basculerFamille = (types: string[]) => setMasques((s) => {
    const x = new Set(s);
    const toutMasque = types.every((t) => x.has(t));
    types.forEach((t) => (toutMasque ? x.delete(t) : x.add(t)));
    return x;
  });
  const selection = noeuds.find((n) => n.id === choisi) ?? null;
  const q = recherche.trim().toLowerCase();
  const trouves = q ? noeuds.filter((n) => `${n.label} ${n.id}`.toLowerCase().includes(q)).slice(0, 8) : [];

  const anneau = useMemo(() => FAMILLES.map((f) => {
    const fam = familles.find((x) => x.id === f.id);
    return { n: fam?.total ?? 0, eteint: !fam || fam.types.every(([t]) => masques.has(t)) };
  }), [familles, masques]);

  // Libellés de l'anneau et bulle : posés à chaque image par la scène, par référence (pas de rendu React par image).
  const scene = useRef<HTMLDivElement>(null);
  const libelles = useRef<(HTMLDivElement | null)[]>([]);
  const bulle = useRef<HTMLDivElement>(null);
  const fil = useRef<SVGPathElement>(null);
  const surCadre = useCallback((c: Cadre) => {
    c.etiquettes.forEach((e, i) => {
      const el = libelles.current[i];
      if (!el) return;
      el.style.transform = `translate(${e.X}px, ${e.Y}px) translate(${e.cote === 1 ? "0" : e.cote === -1 ? "-100%" : "-50%"}, -50%)`;
      const o = e.a ?? (e.devant ? 1 : 0.55);
      el.style.opacity = String(o);
      el.style.visibility = o < 0.05 ? "hidden" : "";
      el.dataset.cote = String(e.cote);
    });
    const b = bulle.current, f = fil.current;
    if (!b || !f) return;
    if (!c.choisi) { f.setAttribute("d", ""); return; }
    const bw = b.offsetWidth, bh = b.offsetHeight, droite = c.choisi.X < c.largeur * 0.55;
    const x = droite ? Math.min(c.choisi.X + 90, c.largeur - bw - 16) : Math.max(16, c.choisi.X - 90 - bw);
    const y = Math.max(64, Math.min(c.choisi.Y - 70, c.hauteur - bh - 120));
    b.style.left = `${x}px`; b.style.top = `${y}px`; b.style.right = "auto";
    const bx = droite ? x : x + bw, by = y + 34, coude = droite ? bx - 28 : bx + 28;
    f.setAttribute("d", `M${c.choisi.X} ${c.choisi.Y} L${coude} ${by} L${bx} ${by}`);
  }, []);

  return (
    <div ref={scene} className="neural-ciel relative h-[calc(100vh-var(--bar-h)-var(--foot-h)-40px)] min-h-[620px] overflow-hidden">
      {/* ── Scène plein cadre ── */}
      <div className="absolute inset-0">
        {graphe.isLoading ? <Message>Lecture du graphe…</Message>
          : graphe.isError ? <Message alarme>Graphe illisible : {String((graphe.error as Error)?.message)}</Message>
          : noeuds.length === 0 ? <Message>Le graphe est vide : il se reconstruit au démarrage depuis les sources, puis au fil des missions et de l&apos;indexation des vaults.</Message>
          : (
            <GalaxieMemoire tous={tous} tousLiens={aretes} astres={astres} bras={FAMILLES} liens={liensVisibles} choisi={choisi} survol={survol}
              fenetre={fenetre} effets={effets} lentille={surbrillance} toi={!isole} onChoisir={setChoisi}
              anneau={anneau} cadre={surCadre} />
          )}
      </div>
      <svg className="pointer-events-none absolute inset-0 z-10 h-full w-full" aria-hidden>
        <path ref={fil} d="" fill="none" stroke="var(--ember)" strokeWidth="1" opacity="0.75" />
      </svg>

      {/* ── Anneau des familles : les libellés, posés au bout de chaque bras ── */}
      <div aria-label="Familles" role="group" className="pointer-events-none absolute inset-0 z-20">
        {FAMILLES.map((f, i) => {
          const fam = familles.find((x) => x.id === f.id);
          if (!fam) return <div key={f.id} ref={(el) => { libelles.current[i] = el; }} className="hidden" />;
          const types = fam.types.map(([t]) => t);
          const eteint = types.every((t) => masques.has(t));
          return (
            <div key={f.id} ref={(el) => { libelles.current[i] = el; }}
              className="neural-famille group pointer-events-auto absolute left-0 top-0 transition-opacity" style={{ ["--teinte" as string]: TEINTES[i] }}>
              <button type="button" aria-pressed={!eteint} onClick={() => basculerFamille(types)}
                title={eteint ? "Afficher cette famille" : "Masquer cette famille"}
                className={`neural-famille-nom ${eteint ? "eteint" : ""}`}>
                <i aria-hidden />{f.libelle} <b className="num">{fam.total.toLocaleString("fr-FR")}</b>
              </button>
              <div className="neural-famille-types">
                {fam.types.map(([t, n]) => (
                  <button key={t} type="button" onClick={() => basculerFamille([t])} aria-pressed={!masques.has(t)}
                    className={masques.has(t) ? "line-through opacity-50" : ""}>
                    {LIBELLE_TYPE[t] ?? t.toLowerCase()} <b className="num">{n}</b>
                  </button>
                ))}
              </div>
            </div>
          );
        })}
      </div>

      {/* ── Coin haut gauche : l'état, lu ── */}
      <div className="pointer-events-none absolute left-5 top-4 z-20 max-w-[34%] max-[820px]:left-3 max-[820px]:top-[112px] max-[820px]:max-w-[70%]">
        <p className="tech-label !text-mini leading-relaxed">
          <span className="text-hermes-text-bright">{visibles.length} nœuds · {liensVisibles.length} liens</span>{graphe.data?.truncated ? " · graphe incomplet" : ""}
          <br /><span title={nSansDate > 0 ? `${nSansDate} sans date : activité non mesurée` : undefined}><span className="neural-pouls" aria-hidden /> {nChauds} actif{nChauds > 1 ? "s" : ""} depuis 1 h</span>
        </p>
        {survol && <p className="b-mono mt-1 truncate text-petit text-hermes-text">{noeuds.find((n) => n.id === survol)?.label} · {formatAge(astres.find((a) => a.id === survol)?.ageH ?? null)}</p>}
      </div>

      {/* ── Haut, au centre : chercher un astre, ou demander ce que l'agent se rappellerait ── */}
      <div className={`absolute left-1/2 top-3 z-30 flex w-[min(640px,52%)] max-[820px]:top-2 max-[820px]:w-[calc(100%-16px)] max-[820px]:flex-wrap -translate-x-1/2 items-center gap-0 ${VERRE}`}>
        <input value={recherche} onChange={(e) => setRecherche(e.target.value)} aria-label="Chercher un astre" placeholder="Chercher un astre…"
          className="w-[38%] border-r border-[var(--line-2)] max-[820px]:w-full max-[820px]:border-b max-[820px]:border-r-0 bg-transparent px-3.5 py-2 text-corps text-hermes-text-bright outline-none placeholder:text-hermes-dim" />
        <span className="pl-3 text-[var(--hermes-gold)]" aria-hidden>✦</span>
        <input value={phrase} onChange={(e) => setPhrase(e.target.value)} aria-label="Lentille de rappel"
          onKeyDown={(e) => { if (e.key === "Enter") void lancerLentille(); }}
          placeholder="Que se rappellerait l'agent… · retiens que… ↵"
          className="min-w-0 flex-1 bg-transparent px-2.5 py-2 text-corps text-hermes-text-bright outline-none placeholder:text-hermes-dim" />
        <span className="b-mono shrink-0 pr-3 text-mini">
          {lentilleEtat === "attente" && <span className="text-hermes-dim">recherche…</span>}
          {lentilleEtat === "retenu" && <span role="status" className="text-[var(--ember)]">retenu</span>}
          {lentilleEtat === "erreur" && <span role="alert" className="text-[var(--alarm)]">action indisponible</span>}
          {lentille && <span className="text-[var(--hermes-gold)]">{lentille.size} nœud(s) allumé(s)</span>}
        </span>
        {trouves.length > 0 && (
          <div className={`absolute left-0 top-full mt-1 w-[38%] max-[820px]:w-full ${VERRE}`}>
            {trouves.map((n) => (
              <button translate="no" key={n.id} type="button" onClick={() => { setChoisi(n.id); setRecherche(""); }}
                className="block w-full truncate px-3 py-1.5 text-left text-petit text-hermes-text hover:text-[var(--ember)]">{n.label}</button>
            ))}
          </div>
        )}
      </div>

      {/* ── Coin haut droit : légende de la chaleur, effets ── */}
      <div className="absolute right-5 top-4 z-20 max-[820px]:right-3 max-[820px]:top-[104px] flex flex-col items-end gap-1.5">
        <div className="flex items-center gap-2 max-[820px]:hidden" title="Lue dans les horodatages des entités et les événements du bus ; une entité sans date reste cendre, son activité est non mesurée.">
          <span className="tech-label !text-mini">dormant</span>
          <span className="block h-[3px] w-20" style={{ background: "linear-gradient(90deg, var(--cendre-2), var(--ember), var(--hermes-text-bright))" }} />
          <span className="tech-label !text-mini">1 h</span>
        </div>
        <div className="flex gap-1.5">
          {isole && <button type="button" className="neural-puce" onClick={() => setIsole(null)}>Tout afficher</button>}
          <button type="button" className="neural-puce" onClick={basculerEffets}>{effets ? "Effets · oui" : "Effets · non"}</button>
        </div>
      </div>

      {/* ── La bulle : l'astre choisi, reliée à lui par un fil ── */}
      {(selection || choisi === "toi") && (
        <div ref={bulle} role="dialog" aria-label="Inspecteur"
          className={`neural-bulle absolute right-5 top-16 z-30 w-[352px] max-h-[calc(100%-200px)] overflow-y-auto ${VERRE}`}>
          <button type="button" aria-label="Fermer l'inspecteur" onClick={() => setChoisi(null)}
            className="absolute right-2.5 top-2 text-[15px] leading-none text-hermes-dim hover:text-hermes-text-bright">×</button>
          {selection ? (
            <Inspecteur n={selection} noeuds={noeuds} aretes={aretes} activite={activite} maintenant={maintenant}
              onChoisir={(id) => setChoisi(id)}
              depart={depart} onDepart={() => { setDepart(selection.id); setChemin(null); }} onChemin={() => void tracerChemin(selection.id)}
              isole={!!isole}
              onIsoler={() => {
                const v = new Set([selection.id]);
                aretes.forEach((e) => { if (e.source === selection.id) v.add(e.target); if (e.target === selection.id) v.add(e.source); });
                setIsole(v);
              }}
              onOuvrir={VUE_DU_TYPE[selection.type] ? () => setActiveView(VUE_DU_TYPE[selection.type]) : undefined} />
          ) : (
            <div className="p-4"><Toi onChoisir={setChoisi} /></div>
          )}
        </div>
      )}
      {!selection && choisi !== "toi" && noeuds.length > 0 && (
        <p className="pointer-events-none absolute bottom-[132px] left-1/2 z-20 -translate-x-1/2 text-center text-petit text-hermes-dim max-[820px]:hidden">
          Clique un astre pour le lire · l&apos;étoile « Toi » au cœur pour ton profil · un nom de famille la masque · une constellation raconte la sienne
        </p>
      )}

      {/* ── Vue seule : les décisions restent à portée (dans la page en couches, elles vivent dans « À toi de voir ») ── */}
      {decisions && (
        <div className={`absolute bottom-[132px] left-5 z-20 w-[300px] max-h-[40%] overflow-y-auto p-4 ${VERRE}`}>
          <ATrancher />
          <CaRevient onChoisir={setChoisi} />
        </div>
      )}

      {/* ── Bas : le temps (remonter, comparer, chemin) et le spectrographe ── */}
      <div className={`absolute inset-x-5 bottom-3 z-20 px-4 pb-2 pt-2.5 ${VERRE}`}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-petit text-hermes-dim">
          {debut !== null && <>
            <span className="tech-label !text-mini">Temps</span>
            <input type="range" aria-label="Remonter le temps" className="neural-curseur min-w-[160px] flex-1" min={debut} max={maintenant} step={3_600_000}
              value={instant ?? maintenant} onChange={(e) => { const v = Number(e.target.value); setInstant(v >= maintenant ? null : v); }} />
            <span className="b-mono w-[86px] text-hermes-text">{instant === null ? "maintenant" : new Date(instant).toLocaleDateString("fr-FR")}</span>
            <button type="button" className="neural-puce" onClick={() => setCompare((c) => (c === null ? maintenant - 7 * 86_400_000 : null))}>{compare === null ? "Comparer deux dates" : "Fermer la comparaison"}</button>
            {compare !== null && (
              <>
                <input type="range" aria-label="Seconde date" className="neural-curseur min-w-[120px] flex-1" min={debut} max={maintenant} step={3_600_000}
                  value={compare} onChange={(e) => setCompare(Number(e.target.value))} />
                <span className="b-mono text-hermes-text">{new Date(compare).toLocaleDateString("fr-FR")}</span>
                {diff && <span className="b-mono text-[var(--hermes-gold)]">{diff.apparus.length} apparu(s) · {diff.eteints.length} éteint(s)</span>}
              </>
            )}
          </>}
          {chemin && <span className="b-mono text-hermes-text">{chemin.trouve ? `chemin de ${chemin.ids.length} nœuds` : "aucun chemin"} <button type="button" className="neural-puce ml-1" onClick={() => { setChemin(null); setDepart(null); }}>effacer</button></span>}
        </div>
        {noeuds.length > 0 && (
          <div className="pt-1.5">
            <Spectrographe astres={astres} bras={FAMILLES} choisi={choisi} survol={survol} fenetre={fenetre}
              onFenetre={setFenetre} onSurvol={setSurvol} onChoisir={setChoisi} />
          </div>
        )}
      </div>
    </div>
  );
}

function Message({ children, alarme }: { children: React.ReactNode; alarme?: boolean }) {
  return <div role={alarme ? "alert" : undefined} className={`flex h-full items-center justify-center px-8 text-center text-corps ${alarme ? "text-[var(--alarm)]" : "text-hermes-muted"}`}>{children}</div>;
}

function Inspecteur({ n, noeuds, aretes, activite, maintenant, onChoisir, onIsoler, isole, onOuvrir, depart, onDepart, onChemin }: {
  depart: string | null; onDepart: () => void; onChemin: () => void;
  n: KnowledgeNode; noeuds: KnowledgeNode[]; aretes: { source: string; target: string; relation: string }[];
  activite: Map<string, number>; maintenant: number; onChoisir: (id: string) => void;
  onIsoler: () => void; isole: boolean; onOuvrir?: () => void;
}) {
  const provenance = useProvenanceNoeud(n.id);
  const etatCoffres = useKnowledgeEtat();
  const coffre = noteDeCoffre(n.id);
  const racine = coffre ? etatCoffres.data?.vaults.find((v) => v.id === coffre.coffre)?.chemin : null;
  const lienNote = coffre ? lienObsidian(coffre.chemin, racine) : null;
  const parId = useMemo(() => new Map(noeuds.map((x) => [x.id, x])), [noeuds]);
  const voisins = aretes
    .filter((e) => e.source === n.id || e.target === n.id)
    .map((e) => ({ rel: e.relation, autre: parId.get(e.source === n.id ? e.target : e.source) }))
    .filter((v): v is { rel: string; autre: KnowledgeNode } => !!v.autre);
  const t = activite.get(n.id);
  const h = chaleur(t, maintenant);
  const fam = FAMILLES.find((f) => f.id === familleDe(n.type))?.libelle;
  // La galaxie n'emporte que ce qu'elle dessine : les propriétés d'un astre se lisent quand on le choisit.
  const entier = useQuery({ queryKey: ["memory", "graph", "fiche", n.id], staleTime: 60_000,
    queryFn: () => memoryClient.graph(n.id, 1).then((g) => g.nodes.find((x) => x.id === n.id) ?? null) });
  const meta = Object.entries(entier.data?.metadata ?? n.metadata ?? {});
  const cites = provenance.data?.cite_par.length ?? 0;
  const [tous, setTous] = useState(false);
  const montres = tous ? voisins : voisins.slice(0, 6);
  return (
    <div className="neural-inspecteur">
      <div className="px-4 pb-3 pt-3.5">
        <p className="tech-label !text-mini pr-5">
          {LIBELLE_TYPE[n.type] ?? n.type.toLowerCase()} · {fam} ·{" "}
          {t ? <span className={h ? "text-[var(--ember)]" : "text-hermes-text"}>actif {il_y_a(maintenant - t)}</span> : "activité non mesurée"}
        </p>
        <h3 translate="no" className="mt-1.5 break-words text-[16px] font-semibold leading-snug text-hermes-text-bright" style={{ fontFamily: "var(--f-titre)" }}>{n.label}</h3>
        <p className="b-mono mt-1 truncate text-mini text-hermes-dim" title={n.id}>{n.id}</p>
      </div>
      <div className="neural-jauges">
        <div><b className="num">{voisins.length}</b><span>liens</span></div>
        <div><b className="num">{provenance.isLoading ? "…" : cites}</b><span>citée par</span></div>
        <div><b className="num">{t ? il_y_a(maintenant - t).replace("il y a ", "") : "—"}</b><span>activité</span></div>
      </div>
      <div className="px-4 pt-3">
        {voisins.length === 0 ? <p className="text-petit text-hermes-dim">Aucun lien.</p> : (
          <div className="flex flex-wrap gap-1.5">
            {montres.map((v, i) => {
              const chaudV = chaleur(activite.get(v.autre.id), maintenant);
              return (
                <button key={i} type="button" onClick={() => onChoisir(v.autre.id)} className="neural-voisin">
                  <i style={{ background: chaudV ? "var(--ember)" : "var(--cendre-2)" }} aria-hidden />
                  <span translate="no" className="truncate">{v.autre.label}</span>
                  <small>{LIBELLE_TYPE[v.autre.type] ?? v.autre.type.toLowerCase()} · {v.rel.replace(/_/g, " ")}</small>
                </button>
              );
            })}
            {voisins.length > 6 && <button type="button" className="neural-puce" onClick={() => setTous((x) => !x)}>{tous ? "moins" : `+${voisins.length - 6}`}</button>}
          </div>
        )}
      </div>
      <div className="neural-gestes mt-3">
        {onOuvrir && <button type="button" className="p" onClick={onOuvrir}>Ouvrir dans Hermes</button>}
        {lienNote && <a href={lienNote}>Ouvrir dans Obsidian</a>}
        <button type="button" onClick={onIsoler} disabled={isole}>Isoler</button>
        {depart && depart !== n.id
          ? <button type="button" onClick={onChemin}>Chemin jusqu&apos;ici</button>
          : <button type="button" onClick={onDepart}>{depart === n.id ? "Départ marqué" : "Marquer le départ"}</button>}
      </div>
      <details className="neural-details">
        <summary>Fiche, provenance{meta.length > 0 ? ` · ${meta.length} propriétés` : ""}</summary>
        <div className="px-4 pb-4">
          {meta.length > 0 && (
            <dl className="space-y-1 text-petit">
              {meta.map(([k, v]) => (
                <div key={k} className="flex justify-between gap-3">
                  <dt className="text-hermes-dim">{k}</dt>
                  <dd className="b-mono min-w-0 truncate text-right text-hermes-text" title={String(v)}>{Array.isArray(v) ? v.join(", ") : String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
          <div className="mt-3 text-petit">
            {provenance.isLoading ? <p className="text-hermes-muted">Lecture…</p>
              : provenance.isError ? <p role="alert" className="text-[var(--alarm)]">Provenance illisible : {String(provenance.error?.message ?? provenance.error)}</p>
              : provenance.data && (
                <>
                  {provenance.data.note
                    ? <p className="text-hermes-muted">Note du coffre : <span className="b-mono">{provenance.data.note.chemin}</span> ({provenance.data.note.statut})</p>
                    : <p className="text-hermes-dim">Aucune note du coffre Hermes OS ne correspond.</p>}
                  {cites > 0 && (
                    <div className="mt-2"><span className="tech-label !text-mini">citée par</span>
                      {provenance.data.cite_par.map((c) => (
                        <button key={c.id} translate="no" type="button" onClick={() => onChoisir(c.id)} className="block text-left text-hermes-muted hover:text-[var(--ember)]">{c.label}</button>
                      ))}
                    </div>
                  )}
                </>
              )}
          </div>
          <FicheEdition idNoeud={n.id} onChoisir={onChoisir} projet={typeof n.metadata?.projet === "string" ? n.metadata.projet : null} />
        </div>
      </details>
    </div>
  );
}
