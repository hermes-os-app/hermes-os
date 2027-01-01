"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import { HelpCircle, X } from "lucide-react";
import { Bouton } from "@/components/braise";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele } from "@/lib/noms";
import { aideClient } from "@/services/api/aide";
import { aideDe } from "./textes";
import { blocDe, lireZone, type Zone } from "./zone";
import { statutDe } from "@/services/erreur-api";
import st from "./aide.module.css";

/** Explique-moi (E3, 2026-12-23). L'objectif de l'opérateur à six mois est un Hermes « entièrement compris par moi », et
 *  aucune aide n'existait dans l'application. L'aide écrite s'affiche sans attendre ; pour ce qui dépend de l'instant (« ce
 *  chiffre, là, il est bon ? »), on désigne la zone et le modèle local répond à partir de ce qu'elle affiche. */
export function ExpliqueMoi() {
  const [ouvert, setOuvert] = useState(false);
  useEffect(() => {
    const touche = (e: KeyboardEvent) => {
      const c = e.target as HTMLElement | null;
      if (e.key !== "?" || e.ctrlKey || e.metaKey || c?.closest?.("input, textarea, select, [contenteditable=true]")) return;
      e.preventDefault();
      setOuvert((o) => !o);
    };
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  }, []);
  return (
    <>
      <button className="b-aide" onClick={() => setOuvert((o) => !o)} aria-expanded={ouvert} aria-controls="explique-moi"
        aria-label="Explique-moi cet écran (touche ?)" title="Explique-moi cet écran (touche ?)"><HelpCircle size={20} aria-hidden /></button>
      {ouvert ? <Panneau fermer={() => setOuvert(false)} /> : null}
    </>
  );
}

function Panneau({ fermer }: { fermer: () => void }) {
  const vue = useCockpitStore((s) => s.activeView);
  const aide = aideDe(vue);
  const [zone, setZone] = useState<Zone | null>(null);
  const [vise, setVise] = useState(false);
  const [question, setQuestion] = useState("");
  const titre = useRef<HTMLHeadingElement>(null);
  const expliquer = useMutation({ mutationFn: aideClient.expliquer });
  const { reset } = expliquer;

  useEffect(() => { titre.current?.focus(); }, []);
  useEffect(() => { setZone(null); setQuestion(""); reset(); }, [vue, reset]);
  useEffect(() => {
    const echap = (e: KeyboardEvent) => { if (e.key === "Escape") { if (vise) setVise(false); else fermer(); } };
    window.addEventListener("keydown", echap);
    return () => window.removeEventListener("keydown", echap);
  }, [vise, fermer]);
  useViseur(vise, (z) => { setVise(false); setZone(z); demander(z, ""); });

  const demander = (z: Zone, q: string) => {
    const suite = q && expliquer.data && zone?.texte === z.texte ? expliquer.data.reponse : "";
    expliquer.mutate({ ecran: aide.titre, zone: z.titre, texte: z.texte, question: q, precedent: suite });
  };
  const toutLEcran = (): Zone => {
    const m = document.querySelector("main");
    return m ? { ...lireZone(m), titre: `l'écran ${aide.titre}` } : { titre: aide.titre, texte: aide.sert };
  };
  const envoyer = (e: FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    const z = zone ?? toutLEcran();
    setZone(z); demander(z, question.trim()); setQuestion("");
  };

  return (
    <aside id="explique-moi" className={`${st.panneau} ${vise ? st.efface : ""}`} aria-label="Explique-moi">
      <div className={st.tete}>
        <h2 ref={titre} tabIndex={-1}>{aide.titre}</h2>
        <button className={st.fermer} onClick={fermer} aria-label="Fermer l'aide"><X size={20} aria-hidden /></button>
      </div>
      <p className="text-lu text-hermes-text">{aide.sert}</p>
      <ul className={st.gestes}>{aide.gestes.map((g) => <li key={g}>{g}</li>)}</ul>
      <div className={st.demande}>
        <h3>Une question sur ce que tu vois ?</h3>
        <div className="flex flex-wrap gap-2">
          <Bouton variante="p" aria-pressed={vise} onClick={() => setVise((v) => !v)}>{vise ? "Clique une zone, ou Échap" : "Montrer une zone"}</Bouton>
          <Bouton disabled={expliquer.isPending} onClick={() => { const z = toutLEcran(); setZone(z); demander(z, ""); }}>Tout l&apos;écran</Bouton>
        </div>
        {zone ? <p className="text-petit text-hermes-muted">À propos de : {zone.titre}</p> : null}
        <div aria-live="polite">
          {expliquer.isPending ? <p className="text-corps text-hermes-text">Hermes lit ce qui est affiché. Compte quelques secondes, ou une demi-minute si son modèle doit se charger.</p> : null}
          {expliquer.isError ? <p role="alert" className="text-corps text-[var(--alarm)]">{message(expliquer.error)}</p> : null}
          {expliquer.data && !expliquer.isPending ? (
            <div className={st.reponse}>
              {expliquer.data.reponse.split(/\n{1,}/).map((l, i) => <p key={i}>{l}</p>)}
              <small>Écrit par {nomModele(expliquer.data.modele)} à partir de l&apos;écran. Il peut se tromper.</small>
            </div>
          ) : null}
        </div>
        <form className="flex gap-2" onSubmit={envoyer}>
          <input className="b-champ min-w-0 flex-1" aria-label="Ta question" placeholder="C'est bien ou pas, ce chiffre ?" value={question} onChange={(e) => setQuestion(e.target.value)} />
          <Bouton type="submit" disabled={!question.trim() || expliquer.isPending}>Demander</Bouton>
        </form>
      </div>

      {aide.mots?.length ? (
        <dl className={st.mots}>{aide.mots.map(([m, sens]) => <div key={m}><dt>{m}</dt><dd>{sens}</dd></div>)}</dl>
      ) : null}
    </aside>
  );
}

function message(e: unknown): string {
  const m = e instanceof Error ? e.message : String(e ?? "");
  return statutDe(e) === 404 ? "Cette version du serveur ne sait pas encore expliquer. Redémarre Hermes OS, puis réessaie." : m;
}

/** Le viseur : le bloc sous le pointeur s'encadre, un clic le choisit sans déclencher ce qu'il porte. */
function useViseur(actif: boolean, choisir: (z: Zone) => void) {
  const rappel = useRef(choisir);
  useEffect(() => { rappel.current = choisir; });
  useEffect(() => {
    const racine = document.querySelector("main");
    if (!actif || !racine) return;
    let bloc: Element | null = null;
    const encadrer = (e: Element | null) => { if (e === bloc) return; bloc?.removeAttribute("data-vise"); e?.setAttribute("data-vise", ""); bloc = e; };
    const survol = (e: Event) => encadrer(blocDe(e.target as Element, racine));
    const muet = (e: Event) => { if (racine.contains(e.target as Node)) { e.preventDefault(); e.stopPropagation(); } };
    const clic = (e: Event) => {
      const b = blocDe(e.target as Element, racine);
      if (!b) return;
      muet(e);
      const z = lireZone(b);
      encadrer(null);
      rappel.current(z);
    };
    document.documentElement.setAttribute("data-viseur", "");
    document.addEventListener("pointerover", survol, true);
    document.addEventListener("pointerdown", muet, true);
    document.addEventListener("click", clic, true);
    return () => {
      encadrer(null);
      document.documentElement.removeAttribute("data-viseur");
      document.removeEventListener("pointerover", survol, true);
      document.removeEventListener("pointerdown", muet, true);
      document.removeEventListener("click", clic, true);
    };
  }, [actif]);
}
