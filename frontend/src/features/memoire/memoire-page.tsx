"use client";

import "@/app/memoire.css";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useMemoryList } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { memoryClient } from "@/services/client";
import { Bouton } from "@/components/braise";
import { ATrancher } from "./a-trancher";
import { ConstellationVolet, FIGURES, type NomFigure } from "./constellation-volet";
import { ExplorerView } from "./explorer-view";
import { JournalView } from "./journal-view";
import { NeuralView } from "./neural-view";
import { SanteMemoireView } from "./sante-view";
import { SourcesView } from "./sources-view";
import { CaRevient } from "./toi-rappel";

/** Mémoire en une page (refonte du 2026-12-24) : une phrase, la galaxie, quatre volets. La « coupe géologique » du
 *  2026-11-14 empilait cinq couches sur des milliers de pixels, dans un vocabulaire à elle (humus, sédiments, socle) ;
 *  les autres onglets sont passés aux tuiles et aux constellations. Un seul volet s'ouvre à la fois, chaque fonction
 *  n'y figure qu'une fois, et un ancien identifiant de vue ouvre le sien (`ALIAS_VUES`). */
const VOLETS = [
  { id: "a-toi", figure: "balance", titre: "À décider", chapo: "Ce que l'agent a retenu et qui attend ton avis." },
  { id: "savoir", figure: "ourse", titre: "Ce qu'il sait", chapo: "Souvenirs, notes, documents et entités, avec leur source." },
  { id: "journal", figure: "orion", titre: "Ce qui s'est passé", chapo: "Missions, décisions, bancs et conversations, du plus récent au plus ancien." },
  { id: "machines", figure: "eridan", titre: "Sources et santé", chapo: "D'où vient la mémoire, et si tout est à jour." },
] as const satisfies readonly { id: string; figure: NomFigure; titre: string; chapo: string }[];
type VoletId = (typeof VOLETS)[number]["id"];

export function MemoirePage() {
  const param = useCockpitStore((s) => s.activeViewParam);
  const arrivee = VOLETS.find((v) => v.id === param)?.id ?? null;
  const [volet, setVolet] = useState<VoletId>(arrivee ?? "a-toi");
  // Un volet ouvert reste monté : revenir à une recherche ne la recommence pas. Un volet jamais ouvert ne charge rien.
  const [ouverts, setOuverts] = useState<VoletId[]>([arrivee ?? "a-toi"]);
  const [cible, setCible] = useState<{ id: string; n: number } | null>(null);
  const attente = useAttente();
  const onglets = useRef<Partial<Record<VoletId, HTMLButtonElement | null>>>({});

  const montrer = useCallback((id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" }), []);
  const ouvrir = useCallback((id: VoletId) => {
    setVolet(id);
    setOuverts((l) => (l.includes(id) ? l : [...l, id]));
  }, []);

  // Un lien vers une ancienne vue (`?vue=journal`, devenu `neural` + `journal`) ouvre son volet et y descend.
  useEffect(() => {
    if (!arrivee) return;
    ouvrir(arrivee);
    const t = window.setTimeout(() => montrer(`couche-${arrivee}`), 60);
    return () => window.clearTimeout(t);
  }, [arrivee, ouvrir, montrer]);

  const versAstre = useCallback((id: string) => { setCible({ id, n: Date.now() }); montrer("couche-ciel"); }, [montrer]);
  const aller = (id: VoletId) => { ouvrir(id); window.setTimeout(() => montrer("memoire-volets"), 0); };
  const clavier = (e: React.KeyboardEvent) => {
    const pas = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!pas) return;
    const i = VOLETS.findIndex((v) => v.id === volet);
    const suivant = VOLETS[(i + pas + VOLETS.length) % VOLETS.length].id;
    ouvrir(suivant);
    onglets.current[suivant]?.focus();
    e.preventDefault();
  };

  return (
    <div className="memoire-page">
      <header className="memoire-tete">
        <h1>{attente.phrase.avant}{attente.phrase.fort && <em>{attente.phrase.fort}</em>}{attente.phrase.apres}</h1>
        <div className="memoire-gestes">
          <Bouton onClick={() => aller("savoir")}>Chercher dans la mémoire</Bouton>
          {attente.total ? <Bouton variante="p" onClick={() => aller("a-toi")}>Décider</Bouton> : null}
        </div>
      </header>

      <section id="couche-ciel" data-couche="ciel" aria-label="La galaxie" className="memoire-ciel">
        <NeuralView decisions={false} cible={cible} />
      </section>

      <div id="memoire-volets" className="memoire-volets" role="tablist" aria-label="Volets de la mémoire" onKeyDown={clavier}>
        {VOLETS.map((v) => {
          const compte = v.id === "a-toi" ? attente.total : null;
          return (
            <button key={v.id} type="button" role="tab" id={`onglet-${v.id}`} aria-selected={volet === v.id} aria-controls={`couche-${v.id}`}
              tabIndex={volet === v.id ? 0 : -1} ref={(el) => { onglets.current[v.id] = el; }} onClick={() => ouvrir(v.id)} title={FIGURES[v.figure].nom}>
              <ConstellationVolet figure={v.figure} />
              <span className="min-w-0">
                <b>{v.titre}{compte ? <i className="num">{compte}</i> : null}</b>
                <small>{v.chapo}</small>
              </span>
            </button>
          );
        })}
      </div>

      {VOLETS.map((v) => (
        <Volet key={v.id} id={v.id} ouvert={volet === v.id}>
          {!ouverts.includes(v.id) ? null
            : v.id === "a-toi" ? <><Compteurs onRappel={versAstre} attente={attente} /><SanteMemoireView partie="decisions" /></>
            : v.id === "savoir" ? <ExplorerView />
            : v.id === "journal" ? <JournalView />
            : <><SanteMemoireView partie="machines" /><SourcesView /></>}
        </Volet>
      ))}
    </div>
  );
}

function Volet({ id, ouvert, children }: { id: VoletId; ouvert: boolean; children: ReactNode }) {
  return (
    <section id={`couche-${id}`} data-couche={id} role="tabpanel" aria-labelledby={`onglet-${id}`} hidden={!ouvert} className="memoire-volet">
      {children}
    </section>
  );
}

interface Attente { contradictions: number | null; rappels: number | null; quarantaine: number | null; total: number | null; phrase: { avant: string; fort?: string; apres?: string } }

/** Ce qui attend une décision, chiffré par les mêmes requêtes que les blocs (cache partagé). Un compte non lu reste
 *  inconnu : la phrase de tête ne dit « rien n'attend » que si les deux listes ont répondu. */
function useAttente(): Attente {
  const contra = useQuery({ queryKey: ["memory", "contradictions"], queryFn: memoryClient.contradictions });
  const rappel = useQuery({ queryKey: ["memory", "rappel"], queryFn: memoryClient.rappel });
  const liste = useMemoryList();
  const quarantaine = liste.data ? liste.data.filter((e) => e.en_quarantaine).length : null;
  const contradictions = contra.data?.length ?? null;
  const total = quarantaine === null || contradictions === null ? null : quarantaine + contradictions;
  const phrase = total === null
    ? { avant: contra.isError || liste.isError ? "Une partie de la mémoire ne répond pas." : "Lecture de la mémoire…" }
    : total === 0 ? { avant: "La mémoire est à jour. Rien n'attend ton avis." }
    : { avant: "La mémoire tourne. ", fort: `${total} souvenir${total > 1 ? "s attendent" : " attend"} ton avis`, apres: "." };
  return { contradictions, rappels: rappel.data?.length ?? null, quarantaine, total, phrase };
}

/** Trois compteurs. Seul celui qui demande une action s'allume ; un zéro s'éteint au lieu de crier. */
function Compteurs({ onRappel, attente }: { onRappel: (id: string) => void; attente: Attente }) {
  const { contradictions: nC, rappels: nR, quarantaine: q } = attente;
  const n = (v: number | null) => (v === null ? "…" : String(v));
  return (
    <div className="surface-compteurs" aria-label="Ce qui attend">
      <button type="button" className={`surface-compteur text-left ${q ? "chaud" : q === 0 ? "zero" : ""}`}
        onClick={() => document.getElementById("tri")?.scrollIntoView({ behavior: "smooth", block: "center" })}>
        <b className="num">{n(q)}</b>
        <div className="min-w-0">
          <span className="surface-nom">À valider</span>
          <small>{q ? "Écrits par l'agent, jamais relus." : "Rien n'attend de validation."}</small>
        </div>
      </button>
      <div className={`surface-compteur ${nC ? "chaud" : nC === 0 ? "zero" : ""}`}>
        <b className="num">{n(nC)}</b>
        <div className="min-w-0">
          <span className="surface-nom">Contradictions</span>
          <small>{nC ? "Deux souvenirs s'opposent : garde le bon." : "Aucun souvenir n'en contredit un autre."}</small>
          <div className="mt-2"><ATrancher tuile /></div>
        </div>
      </div>
      <div className={`surface-compteur ${nR ? "chaud" : nR === 0 ? "zero" : ""}`}>
        <b className="num">{n(nR)}</b>
        <div className="min-w-0">
          <span className="surface-nom">Rappels</span>
          <small>{nR ? "Un clic allume l'astre dans la galaxie." : "Rien ne revient aujourd'hui."}</small>
          <div className="mt-1"><CaRevient onChoisir={onRappel} /></div>
        </div>
      </div>
    </div>
  );
}
