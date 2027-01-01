"use client";

import { useEffect, useRef, useState } from "react";
import { Essaim, type Forme } from "@/components/braise/essaim";
import { useModeAccord } from "@/hooks/use-autorisations";
import type { ModeAccord } from "@/services/api/securite";

type Choix = "plan" | ModeAccord;

const CHOIX: { id: Choix; nom: string; dit: string; forme: Forme }[] = [
  { id: "plan", nom: "Plan", dit: "Il lit et propose un plan. Rien ne s'écrit.", forme: "plan" },
  { id: "demander", nom: "Demander", dit: "Il te demande avant chaque modification et chaque commande de la machine.", forme: "demander" },
  { id: "modifier", nom: "Modifier", dit: "Il modifie les fichiers du projet. Les commandes de la machine te demandent.", forme: "modifie" },
  { id: "autonome", nom: "Autonome", dit: "Il lance aussi les commandes ordinaires du projet.", forme: "autonome" },
];

export type StyleDeReponse = "" | "court" | "explique" | "apprentissage";

const STYLES: { id: StyleDeReponse; nom: string; dit: string }[] = [
  { id: "", nom: "Normal", dit: "La longueur que la question demande." },
  { id: "court", nom: "Court", dit: "La réponse d'abord, trois phrases au plus." },
  { id: "explique", nom: "Expliqué", dit: "Le pourquoi, un exemple, les mots techniques définis." },
  { id: "apprentissage", nom: "Apprentissage", dit: "Il te laisse un morceau à faire à chaque étape, puis corrige." },
];

const cleDuStyle = (sessionId: string) => `hermes.style.${sessionId}`;

/** Un style par conversation : apprendre dans l'une ne doit pas rallonger les réponses des autres. */
export function useStyleDeReponse(sessionId: string): [StyleDeReponse, (s: StyleDeReponse) => void] {
  const [style, setStyle] = useState<StyleDeReponse>("");
  useEffect(() => {
    const lu = sessionId ? window.localStorage.getItem(cleDuStyle(sessionId)) : null;
    setStyle(STYLES.find((s) => s.id === lu)?.id ?? "");
  }, [sessionId]);
  return [style, (s) => {
    setStyle(s);
    if (s) window.localStorage.setItem(cleDuStyle(sessionId), s); else window.localStorage.removeItem(cleDuStyle(sessionId));
  }];
}

/** Ce que l'assistant peut faire sans demander, dans cette conversation (2026-12-24).
 *
 *  Le bouton Plan seul ne laissait que deux allures : tout lire, ou tout le reste sous carte. Le choix se change au milieu
 *  d'une réponse, sauf Plan : lui retire des outils à l'agent, et vaut pour le message suivant. */
export function ModeDAccord({ sessionId, modePlan, onModePlan, style = "", onStyle }: {
  sessionId: string; modePlan: boolean; onModePlan: (actif: boolean) => void; style?: StyleDeReponse; onStyle?: (s: StyleDeReponse) => void;
}) {
  const [ouvert, setOuvert] = useState(false);
  const boite = useRef<HTMLDivElement>(null);
  const { mode, choisir } = useModeAccord(sessionId);
  const actuel = CHOIX.find((c) => c.id === (modePlan ? "plan" : mode)) ?? CHOIX[2];

  useEffect(() => {
    if (!ouvert) return;
    const fermer = (e: PointerEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === "Escape" : !boite.current?.contains(e.target as Node)) setOuvert(false);
    };
    document.addEventListener("pointerdown", fermer);
    document.addEventListener("keydown", fermer);
    return () => { document.removeEventListener("pointerdown", fermer); document.removeEventListener("keydown", fermer); };
  }, [ouvert]);

  const prendre = (c: Choix) => {
    setOuvert(false);
    onModePlan(c === "plan");
    if (c !== "plan" && c !== mode) choisir.mutate(c);
  };

  return (
    <div ref={boite} className="relative">
      <button type="button" onClick={() => setOuvert((o) => !o)} aria-haspopup="menu" aria-expanded={ouvert} aria-label={`Accord : ${actuel.nom}`} disabled={!sessionId}
        className={`chat-outil ${modePlan || mode === "autonome" ? "actif" : ""}`} title={`${actuel.dit} (Maj+Tab : mode Plan)`}>
        <Essaim forme={actuel.forme} taille={19} /> <span className="chat-outil-nom">{actuel.nom}{style ? ` · ${STYLES.find((s) => s.id === style)?.nom}` : ""}</span>
      </button>
      {choisir.isError && <span role="alert" className="text-petit text-hermes-red">Mode non enregistré</span>}
      {ouvert && (
        <div role="menu" aria-label="Ce que l'assistant peut faire seul" className="chat-menu w-[min(25rem,calc(100vw-2rem))] p-1.5">
          {CHOIX.map((c) => (
            <button key={c.id} type="button" role="menuitemradio" aria-checked={c === actuel} onClick={() => prendre(c.id)}
              className={`flex w-full items-start gap-3 rounded-lg px-3 py-2 text-left hover:bg-hermes-text/5 ${c === actuel ? "bg-hermes-amber/10" : ""}`}>
              <Essaim forme={c.forme} taille={22} className={c === actuel ? "text-hermes-amber" : "text-hermes-muted"} />
              <span className="min-w-0 flex-1">
                <span className="block text-corps text-hermes-text-bright">{c.nom}</span>
                <span className="block text-petit text-hermes-muted">{c.dit}</span>
              </span>
            </button>
          ))}
          <p className="px-3 pb-1.5 pt-2 text-petit text-hermes-dim">Toujours demandés : sudo, suppression en bloc, envoi vers Git, tout ce qui sort du projet.</p>
          {onStyle && (
            <div role="group" aria-label="Ses réponses" className="mt-1 border-t border-hermes-border px-1.5 pt-2">
              <p className="px-1.5 text-petit text-hermes-muted">Ses réponses, dans cette conversation</p>
              <div className="mt-1 flex flex-wrap gap-1.5 px-1.5">
                {STYLES.map((s) => (
                  <button key={s.id || "normal"} type="button" role="menuitemradio" aria-checked={s.id === style} title={s.dit} onClick={() => onStyle(s.id)}
                    className={`min-h-10 rounded-lg border px-3 text-corps ${s.id === style ? "border-hermes-amber text-hermes-text-bright" : "border-hermes-border text-hermes-text hover:bg-hermes-text/5"}`}>{s.nom}</button>
                ))}
              </div>
              <p className="px-1.5 pb-1.5 pt-1.5 text-petit text-hermes-dim">{STYLES.find((s) => s.id === style)?.dit}</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
