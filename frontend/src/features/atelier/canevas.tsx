"use client";

import {
  createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode,
} from "react";
import { Segment } from "@/components/braise";
import {
  accroche, cadrerTableau, cadrerTout, estVisible, hauteurMax, placer, SEUIL_LOIN, TETE, type Cadre, type Disposition, type VueCanevas,
} from "./canevas-geometrie";
import s from "./canevas.module.css";

/** Un tableau du canevas : sa place d'origine (repère du plan, en px) et ce qu'il contient. */
export interface NoeudCanevas {
  id: string;
  titre: string;
  /** Une phrase courte : à quoi sert ce tableau. */
  sous?: string;
  /** Ce qu'on veut savoir de loin, sans ouvrir : « 3 à décider ». */
  chiffre?: { v: ReactNode; l: string; ton?: "a" | "v" };
  couleur: string;
  x: number;
  y: number;
  w: number;
  /** Hauteur souhaitée ; la fenêtre la borne et le contenu défile. */
  h?: number;
  contenu: ReactNode;
}

/** `[de, vers, genre, libellé]` : genre 1 = flux principal, 0 = secondaire, 2 = retour (leçons → usine). */
export type LienCanevas = readonly [string, string, 0 | 1 | 2, string];

type Mode = "plan" | "liste";
const W_MINI = 180;
const H_MINI = 108;
export const CLE_DISPOSITION = "atelier-canevas-v1";
const COLONNES = [["decision", "entree", "file"], ["usine", "livraisons"], ["vitrine", "labo", "projets"]];

export const AllerAuTableau = createContext<((id: string) => void) | null>(null);
/** Amener l'opérateur à un autre tableau de la même page. `setActiveView` recharge toute la page : un texte en cours de
 *  frappe dans « Nouveau travail » y disparaissait. `null` hors d'un canevas. */
export const useAllerAuTableau = () => useContext(AllerAuTableau);

function lire<T>(cle: string): T | null {
  try { return JSON.parse(window.localStorage.getItem(cle) ?? "null") as T | null; } catch { return null; }
}
function garder(cle: string, v: unknown) {
  try { window.localStorage.setItem(cle, JSON.stringify(v)); } catch { /* stockage plein ou interdit */ }
}

/** Le canevas de l'Atelier et de l'Arsenal : des tableaux qu'on déplace par leur tête, qu'on élargit par leur coin, reliés par
 *  des flux (façon ComfyUI, validé par l'opérateur le 2026-11-14). La même page se lit aussi en liste, un tableau à la fois,
 *  tout au clavier ; c'est la seule vue sous 900 px, où l'on ne glisse pas au doigt sur un plan de 3000 px.
 *
 *  Un tableau déjà ouvert reste monté mais masqué : le démonter effacerait ce que l'opérateur y a écrit. */
export function Canevas({ noeuds, liens, focus, cible, cle = CLE_DISPOSITION, colonnes = COLONNES }: {
  noeuds: NoeudCanevas[]; liens: readonly LienCanevas[]; focus?: string | null;
  cle?: string; colonnes?: string[][];
  /** Amener l'opérateur à un tableau quand un geste l'y envoie ; `n` change à chaque demande, même pour le même tableau. */
  cible?: { id: string; n: number } | null;
}) {
  const premier = (focus && noeuds.some((n) => n.id === focus) ? focus : null)
    ?? (noeuds.some((n) => n.id === "usine") ? "usine" : noeuds[0]?.id ?? "");
  const [gardee, setGardee] = useState<Disposition | null>(() => (typeof window === "undefined" ? null : lire<Disposition>(cle)));
  const [choixMode, setChoixMode] = useState<Mode>(() => (typeof window !== "undefined" && lire<Mode>(`${cle}-vue`) === "liste" ? "liste" : "plan"));
  const [etroit, setEtroit] = useState(false);
  const [cadre, setCadre] = useState<Cadre>({ w: 1400, h: 800 });
  const [courant, setCourant] = useState(premier);
  const [montes, setMontes] = useState<ReadonlySet<string>>(() => new Set());
  const [ordre, setOrdre] = useState<string[]>(() => noeuds.map((n) => n.id));
  const [glisse, setGlisse] = useState<string | null>(null);
  const [tire, setTire] = useState(false);
  const [direct, setDirect] = useState(true);
  const monde = useRef<HTMLDivElement>(null);
  const sections = useRef<Record<string, HTMLElement | null>>({});
  const mode: Mode = etroit ? "liste" : choixMode;
  const plan = mode === "plan";

  // La page reconstruit ses nœuds à chaque donnée reçue : seules leurs mesures comptent ici, sans quoi la vue se recadrerait
  // sous les mains de l'opérateur toutes les cinq secondes.
  const mesures = noeuds.map((n) => `${n.id}:${n.h ?? 0}`).join("|");
  const hMax = hauteurMax(cadre);
  const hauteur = useCallback((id: string) => {
    const voulue = Number(mesures.split("|").find((m) => m.startsWith(`${id}:`))?.split(":")[1] ?? 0);
    return voulue ? Math.min(hMax, voulue) : hMax;
  }, [hMax, mesures]);
  // Tant que l'opérateur n'a rien déplacé, la disposition se recalcule et rien n'est sauvegardé ; son premier geste la fige.
  const dispo = useMemo<Disposition>(() => {
    const origine: Disposition = Object.fromEntries(noeuds.map((n) => [n.id, { x: n.x, y: n.y, w: n.w, replie: false }]));
    if (!gardee) return placer(origine, hauteur, colonnes);
    return { ...origine, ...Object.fromEntries(Object.entries(gardee).filter(([id]) => id in origine)) };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `noeuds` change à chaque rendu, `hauteur` seulement avec eux.
  }, [gardee, hauteur, colonnes]);
  const [vue, setVue] = useState<VueCanevas>(() => cadrerTableau(dispo[premier] ?? { x: 0, y: 0, w: 600, replie: false }, hauteur(premier), cadre));
  /** Le tableau que la vue suit : une fenêtre redimensionnée le recadre. Un geste sur le plan le libère. */
  const suivi = useRef<string | null>(premier);

  const derniere = useRef(dispo);
  derniere.current = dispo;
  const poser = useCallback((maj: (d: Disposition) => Disposition) => {
    derniere.current = maj(derniere.current);
    garder(cle, derniere.current);
    setGardee(derniere.current);
  }, [cle]);

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 900px)");
    const maj = () => setEtroit(mq.matches);
    maj();
    mq.addEventListener("change", maj);
    return () => mq.removeEventListener("change", maj);
  }, []);

  useLayoutEffect(() => {
    const el = monde.current;
    if (!el || !plan) return;
    const mesurer = () => {
      const { width, height } = el.getBoundingClientRect();
      if (width && height) setCadre((c) => (Math.abs(c.w - width) < 1 && Math.abs(c.h - height) < 1 ? c : { w: width, h: height }));
    };
    mesurer();
    const ro = new ResizeObserver(mesurer);
    ro.observe(el);
    return () => ro.disconnect();
  }, [plan]);

  useLayoutEffect(() => {
    const id = suivi.current;
    if (!plan || !id || !dispo[id]) return;
    setDirect(true);
    setVue(cadrerTableau(dispo[id], hauteur(id), cadre));
  }, [plan, cadre, dispo, hauteur]);

  const devant = useCallback((id: string) => {
    setCourant(id);
    setOrdre((o) => (o[o.length - 1] === id ? o : [...o.filter((x) => x !== id), id]));
  }, []);

  const aller = useCallback((id: string) => {
    if (!dispo[id]) return;
    devant(id);
    suivi.current = id;
    if (!plan) {
      // Sur téléphone la liste des tableaux occupe le haut de la page : on descend jusqu'au tableau choisi.
      if (etroit) requestAnimationFrame(() => sections.current[id]?.scrollIntoView?.({ block: "start", behavior: "smooth" }));
      return;
    }
    if (dispo[id].replie) poser((d) => ({ ...d, [id]: { ...d[id], replie: false } }));
    setDirect(false);
    setVue(cadrerTableau(dispo[id], hauteur(id), cadre));
  }, [plan, etroit, dispo, hauteur, cadre, devant, poser]);

  const tout = useCallback(() => {
    suivi.current = null;
    setDirect(false);
    setVue(cadrerTout(noeuds.map((n) => ({ place: dispo[n.id], h: dispo[n.id].replie ? TETE : hauteur(n.id) })), cadre));
  }, [noeuds, dispo, hauteur, cadre]);

  const servie = useRef(cible?.n);
  useEffect(() => {
    if (!cible || servie.current === cible.n) return;
    servie.current = cible.n;
    aller(cible.id);
  }, [cible, aller]);

  useEffect(() => {
    if (!plan) return;
    const touche = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement | null)?.closest("input,textarea,select,[contenteditable=true]")) return;
      if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey) tout();
    };
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  }, [tout, plan]);

  // Molette : zoom autour du pointeur (écouteur non passif, sinon la page défile en même temps).
  useEffect(() => {
    const el = monde.current;
    if (!el || !plan) return;
    const roue = (e: WheelEvent) => {
      if ((e.target as HTMLElement).closest(`.${s.corps}`) && !e.ctrlKey) return; // le contenu d'un tableau défile
      e.preventDefault();
      const r = el.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      suivi.current = null;
      setDirect(true);
      setVue((v) => {
        const sc = Math.min(1.6, Math.max(0.15, v.s * Math.exp(-e.deltaY * 0.0015))), k = sc / v.s;
        return { s: sc, x: mx - (mx - v.x) * k, y: my - (my - v.y) * k };
      });
    };
    // Tab vers un champ hors de vue : le navigateur fait défiler le cadre malgré `overflow: hidden`, et sans barre de
    // défilement on ne revenait plus (Studio, 2026-12-11). On rend ce défilement à la vue : le champ arrive, rien ne se fige.
    const defile = () => {
      const { scrollLeft: dx, scrollTop: dy } = el;
      if (!dx && !dy) return;
      el.scrollLeft = 0; el.scrollTop = 0;
      suivi.current = null;
      setDirect(true);
      setVue((v) => ({ ...v, x: v.x - dx, y: v.y - dy }));
    };
    el.addEventListener("wheel", roue, { passive: false });
    el.addEventListener("scroll", defile);
    return () => { el.removeEventListener("wheel", roue); el.removeEventListener("scroll", defile); };
  }, [plan]);

  const zoomer = (vers: (sc: number) => number) => {
    const cx = cadre.w / 2, cy = cadre.h / 2;
    suivi.current = null;
    setDirect(false);
    setVue((v) => {
      const sc = Math.min(1.6, Math.max(0.15, vers(v.s))), k = sc / v.s;
      return { s: sc, x: cx - (cx - v.x) * k, y: cy - (cy - v.y) * k };
    });
  };

  /** Suit le pointeur jusqu'au relâchement, y compris hors de l'élément saisi. */
  const suivre = (e: React.PointerEvent, bouge: (dx: number, dy: number) => void, fin?: () => void) => {
    e.preventDefault();
    const x0 = e.clientX, y0 = e.clientY;
    const mv = (ev: PointerEvent) => bouge(ev.clientX - x0, ev.clientY - y0);
    const stop = () => {
      window.removeEventListener("pointermove", mv);
      window.removeEventListener("pointerup", stop);
      window.removeEventListener("pointercancel", stop);
      fin?.();
    };
    window.addEventListener("pointermove", mv);
    window.addEventListener("pointerup", stop);
    window.addEventListener("pointercancel", stop);
  };
  /** Vu de loin, la fiche entière se saisit : un clic l'ouvre, un glissement de plus de 4 px la déplace. */
  const aGlisse = useRef(false);
  const deplacer = (id: string, e: React.PointerEvent) => {
    if (!plan || (e.target as HTMLElement).closest(`.${s.plier}`)) return;
    const p = dispo[id];
    aGlisse.current = false;
    devant(id);
    suivre(e, (dx, dy) => {
      if (!aGlisse.current && Math.abs(dx) + Math.abs(dy) < 5) return;
      aGlisse.current = true;
      setGlisse(id);
      suivi.current = null;
      poser((d) => ({ ...d, [id]: { ...d[id], x: accroche(p.x + dx / vue.s), y: accroche(p.y + dy / vue.s) } }));
    }, () => setGlisse(null));
  };
  const elargir = (id: string, e: React.PointerEvent) => {
    e.stopPropagation();
    const w = dispo[id].w;
    suivre(e, (dx) => { suivi.current = null; poser((d) => ({ ...d, [id]: { ...d[id], w: Math.max(360, accroche(w + dx / vue.s)) } })); });
  };
  const fond = (e: React.PointerEvent) => {
    if (!plan || (e.target as HTMLElement).closest(`.${s.noeud},.${s.minicarte}`)) return;
    const v0 = vue;
    setTire(true);
    suivre(e, (dx, dy) => { suivi.current = null; setDirect(true); setVue((v) => ({ ...v, x: v0.x + dx, y: v0.y + dy })); }, () => setTire(false));
  };

  const changerMode = (m: Mode) => { setChoixMode(m); garder(`${cle}-vue`, m); suivi.current = courant; };
  const remettre = () => {
    try { window.localStorage.removeItem(cle); } catch { /* rien à effacer */ }
    suivi.current = courant;
    setGardee(null);
  };

  const loin = plan && vue.s < SEUIL_LOIN;
  const ouvert = (id: string) => (plan
    ? !loin && !dispo[id].replie && estVisible(dispo[id], hauteur(id), vue, cadre)
    : id === courant);
  const nouveaux = noeuds.filter((n) => ouvert(n.id) && !montes.has(n.id));
  if (nouveaux.length) setMontes(new Set([...montes, ...nouveaux.map((n) => n.id)]));

  const chemins = useMemo(() => liens.map(([a, b, k, txt]) => {
    const A = dispo[a], Z = dispo[b];
    if (!A || !Z) return null;
    const ax = A.x + A.w, ay = A.y + TETE / 2, zx = Z.x, zy = Z.y + TETE / 2;
    if (zx < ax + 40) {
      const ly = Math.max(ay + hauteur(a), zy + hauteur(b)) + 30;
      return { k, txt, d: `M${ax} ${ay} C${ax + 160} ${ay},${ax + 160} ${ly},${(ax + zx) / 2} ${ly} S${zx - 160} ${zy},${zx} ${zy}`, mx: (ax + zx) / 2, my: ly - 8 };
    }
    const dx = Math.max(90, Math.abs(zx - ax) * 0.5);
    return { k, txt, d: `M${ax} ${ay} C${ax + dx} ${ay},${zx - dx} ${zy},${zx} ${zy}`, mx: (ax + zx) / 2, my: (ay + zy) / 2 - 8 };
  }).filter((c) => c !== null), [liens, dispo, hauteur]);

  const largeurPlan = Math.max(3200, ...noeuds.map((n) => dispo[n.id].x + dispo[n.id].w + 400));
  const hauteurPlan = Math.max(1800, ...noeuds.map((n) => dispo[n.id].y + hauteur(n.id) + 200));
  const kx = W_MINI / largeurPlan, ky = H_MINI / hauteurPlan;

  const rendreNoeud = (n: NoeudCanevas) => {
    const p = dispo[n.id], vu = ouvert(n.id), h = hauteur(n.id);
    return (
      <section
        key={n.id}
        ref={(el) => { sections.current[n.id] = el; }}
        data-noeud={n.id}
        aria-label={n.titre}
        hidden={!plan && !vu}
        className={`${s.noeud} ${plan && courant === n.id ? s.sel : ""} ${glisse === n.id ? s.glisse : ""} ${p.replie ? s.replie : ""} ${loin ? s.loin : ""}`}
        style={{
          ["--c" as string]: n.couleur, ["--h" as string]: `${h}px`, ["--inv" as string]: 1 / vue.s,
          ...(plan ? { left: p.x, top: p.y, width: p.w, zIndex: ordre.indexOf(n.id) + 1, height: loin && !p.replie ? h : undefined } : {}),
        } as CSSProperties}
        onPointerDown={() => { if (plan) devant(n.id); }}
      >
        <header className={s.tete} onPointerDown={(e) => deplacer(n.id, e)}
          onDoubleClick={(e) => { if (plan && !(e.target as HTMLElement).closest("button")) aller(n.id); }}
          title={plan ? "Glisse pour déplacer, double-clic pour centrer" : undefined}>
          <i className={s.pastille} aria-hidden="true" />
          <h2 className={s.titre}>{n.titre}</h2>
          {n.sous ? <p className={s.sous}>{n.sous}</p> : null}
          {plan ? (
            <button type="button" className={s.plier} aria-expanded={!p.replie} aria-label={p.replie ? `Déplier ${n.titre}` : `Replier ${n.titre}`}
              onClick={() => { suivi.current = null; poser((d) => ({ ...d, [n.id]: { ...d[n.id], replie: !d[n.id].replie } })); }}>{p.replie ? "+" : "–"}</button>
          ) : null}
        </header>
        {plan ? <><i className={`${s.prise} ${s.e}`} aria-hidden="true" /><i className={`${s.prise} ${s.s}`} aria-hidden="true" /></> : null}
        {loin && !p.replie ? (
          <button type="button" className={s.fiche} aria-label={`Ouvrir ${n.titre}`}
            onPointerDown={(e) => deplacer(n.id, e)} onClick={() => { if (aGlisse.current) aGlisse.current = false; else aller(n.id); }}>
            <span>{n.titre}</span>
            {n.chiffre ? <><b className={n.chiffre.ton ? s[`ton_${n.chiffre.ton}`] : ""}>{n.chiffre.v}</b><small>{n.chiffre.l}</small></> : null}
          </button>
        ) : null}
        <div className={s.corps} hidden={!vu} tabIndex={plan && vu ? 0 : undefined} role={plan && vu ? "group" : undefined}
          aria-label={plan && vu ? `Contenu de ${n.titre}` : undefined}>
          {vu || montes.has(n.id) ? n.contenu : null}
        </div>
        {plan ? <i className={s.poignee} aria-hidden="true" onPointerDown={(e) => elargir(n.id, e)} /> : null}
      </section>
    );
  };

  return (
    <AllerAuTableau.Provider value={aller}>
      <div className={`${s.page} ${plan ? s.enPlan : s.enListe}`}>
        <div className={s.barre}>
          {etroit ? null : (
            <Segment<Mode> label="Présentation" valeur={mode} onChange={changerMode}
              options={[{ id: "plan", label: "Plan" }, { id: "liste", label: "Liste" }]} />
          )}
          <nav className={s.aller} aria-label="Aller à">
            {noeuds.map((n) => (
              <button key={n.id} type="button" aria-current={courant === n.id ? "true" : undefined} style={{ ["--c" as string]: n.couleur } as CSSProperties}
                onClick={() => aller(n.id)}>
                <i aria-hidden="true" /><span>{n.titre}</span>
                {n.chiffre ? <small title={n.chiffre.l} className={n.chiffre.ton ? s[`ton_${n.chiffre.ton}`] : ""}>{n.chiffre.v}<em> {n.chiffre.l}</em></small> : null}
              </button>
            ))}
          </nav>
          {plan ? (
            <div className={s.outils}>
              {gardee ? <button type="button" onClick={remettre} title="Replace les tableaux à leur position d'origine">Ranger</button> : null}
              <button type="button" onClick={loin ? () => aller(courant) : tout} title={loin ? "Revient au tableau en cours" : "Touche F"}>{loin ? "Revenir" : "Tout voir"}</button>
              <span className={s.zoom}>
                <button type="button" onClick={() => zoomer((z) => z / 1.15)} aria-label="Dézoomer">−</button>
                <button type="button" onClick={() => zoomer(() => 1)} aria-label={`Échelle ${Math.round(vue.s * 100)} %, revenir à 100 %`}>{Math.round(vue.s * 100)} %</button>
                <button type="button" onClick={() => zoomer((z) => z * 1.15)} aria-label="Zoomer">+</button>
              </span>
            </div>
          ) : null}
        </div>
        <div ref={monde} className={`${s.monde} ${tire ? s.tire : ""}`} onPointerDown={fond} data-testid="atelier-canevas" data-mode={mode}>
          <div className={`${s.plan} ${direct ? s.direct : ""}`}
            style={plan ? { width: largeurPlan, height: hauteurPlan, transform: `translate(${vue.x}px,${vue.y}px) scale(${vue.s})` } : undefined}>
            {plan ? (
              <>
                <div key="grille" className={s.grille} />
                <svg key="liens" className={s.liens} width={largeurPlan} height={hauteurPlan} aria-hidden="true">
                  {chemins.map((c, i) => (
                    <g key={i}>
                      <path className={s.fond} d={c.d} />
                      <path className={`${s.flot} ${s[`k${c.k}`]}`} d={c.d} />
                      {loin ? null : <text className={s.etiquetteLien} x={c.mx} y={c.my} textAnchor="middle">{c.txt}</text>}
                    </g>
                  ))}
                </svg>
              </>
            ) : null}
            {noeuds.map(rendreNoeud)}
          </div>
          {plan ? (
            // La barre « Aller à » offre les mêmes gestes au clavier : la minicarte reste un repère à la souris.
            <div className={s.minicarte} aria-label="Minicarte" role="group" aria-hidden="true">
              {noeuds.map((n) => {
                const p = dispo[n.id];
                return (
                  <button key={n.id} type="button" tabIndex={-1} title={n.titre} onClick={() => aller(n.id)}
                    style={{ ["--c" as string]: n.couleur, left: p.x * kx, top: p.y * ky, width: Math.max(6, p.w * kx), height: Math.max(4, (p.replie ? TETE : hauteur(n.id)) * ky) } as CSSProperties} />
                );
              })}
              <span className={s.cadre} style={{ left: (-vue.x / vue.s) * kx, top: (-vue.y / vue.s) * ky, width: (cadre.w / vue.s) * kx, height: (cadre.h / vue.s) * ky }} />
            </div>
          ) : null}
        </div>
      </div>
    </AllerAuTableau.Provider>
  );
}
