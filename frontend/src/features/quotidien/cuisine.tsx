"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Bouton } from "@/components/braise";
import { quotidienClient as client, voiceClient, type Moment, type QuotidienDTO, type RepasDTO } from "@/services/client";
import { pluriel } from "@/lib/noms";
import { lisible, type Faire } from "./gestes";
import st from "./onglets.module.css";

/** Cuisiner pas à pas : une étape à la fois, en grand, lue à voix haute, et le minuteur de la cuisson à portée. */
export function Cuisiner({ d, r, jour, moment, faire, fermer }: { d: QuotidienDTO; r: RepasDTO; jour: string; moment: Moment; faire: Faire; fermer: () => void }) {
  const [n, setN] = useState(0);
  const [voix, setVoix] = useState(false);
  const [probleme, setProbleme] = useState("");
  const [pose, setPose] = useState<Record<number, number>>({});
  const son = useRef<HTMLAudioElement | null>(null);
  const demandee = useRef(false);
  const etapes = r.etapes ?? [], e = etapes[n], t = d.travail;
  const attend = !etapes.length && t.etat === "en_cours" && t.genre === "recette";
  const demander = useCallback(() => { void faire(() => client.recette(jour, moment), true); }, [faire, jour, moment]);
  useEffect(() => { if (!etapes.length && !demandee.current && t.etat !== "en_cours") { demandee.current = true; demander(); } }, [etapes.length, t.etat, demander]);
  const taire = useCallback(() => { son.current?.pause(); son.current = null; }, []);
  const texte = e?.texte;
  useEffect(() => {
    if (!voix || !texte) return;
    const arret = new AbortController();
    let url = "";
    void voiceClient.speak(texte, undefined, arret.signal).then((b) => {
      if (arret.signal.aborted) return;
      url = URL.createObjectURL(b);
      const a = son.current = new Audio(url);
      return a.play();
    }).catch((x) => { if (!arret.signal.aborted) { setProbleme(`La voix ne répond pas : ${lisible(x)}`); setVoix(false); } });
    return () => { arret.abort(); taire(); if (url) URL.revokeObjectURL(url); };
  }, [voix, texte, taire]);
  useEffect(() => {
    const touche = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") fermer();
      if (ev.key === "ArrowRight") setN((x) => Math.min(x + 1, Math.max(0, etapes.length - 1)));
      if (ev.key === "ArrowLeft") setN((x) => Math.max(0, x - 1));
    };
    window.addEventListener("keydown", touche);
    return () => window.removeEventListener("keydown", touche);
  }, [fermer, etapes.length]);
  const lancer = () => void client.minuteur(`${r.plat} : ${e.texte.slice(0, 60)}`, e.minutes).then((m) => setPose((x) => ({ ...x, [n]: m.echeance }))).catch((x) => setProbleme(lisible(x)));
  return createPortal(
    <div className={st.magasin} role="dialog" aria-modal="true" aria-label={`Cuisiner : ${r.plat}`}><div>
      <div className={st.gestes}><h2 className="mr-auto" translate="no">{r.plat}</h2><Bouton onClick={fermer}>Fermer</Bouton></div>
      {probleme ? <p role="alert" className="text-[var(--alarm)]">{probleme}</p> : null}
      {e ? (
        <>
          <p className={st.note}>Étape {n + 1} sur {etapes.length}</p>
          <p className={st.etape} aria-live="polite" translate="no">{e.texte}</p>
          <div className={st.gestes}>
            <Bouton disabled={!n} onClick={() => setN(n - 1)}>Avant</Bouton>
            {n < etapes.length - 1 ? <Bouton variante="p" onClick={() => setN(n + 1)}>Étape suivante</Bouton> : <Bouton variante="p" onClick={fermer}>C&apos;est prêt</Bouton>}
            {e.minutes ? pose[n] ? <span className={st.note}>Sonne à {new Date(pose[n] * 1000).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</span>
              : <Bouton onClick={lancer}>Minuteur {e.minutes} min</Bouton> : null}
            <Bouton aria-pressed={voix} onClick={() => { setProbleme(""); setVoix((v) => !v); }}>{voix ? "Ne plus lire" : "Lire à voix haute"}</Bouton>
          </div>
        </>
      ) : attend || t.etat === "en_cours" ? <p role="status" className={st.etape}>Le modèle écrit la recette…</p>
        : t.etat === "echec" && t.genre === "recette" ? <><p role="alert" className={st.etape}>La recette n&apos;a pas abouti : {t.erreur}</p><Bouton onClick={demander}>Réessayer</Bouton></> : null}
      {r.ingredients?.length ? (
        <section><h3>{pluriel(r.ingredients.length, "ingrédient")} pour {r.personnes ?? d.reglages.personnes}</h3>
          <ul translate="no">{r.ingredients.map((i) => <li key={i.nom} className={st.stock}><div>{i.nom}</div><span className={st.note}>{i.quantite}</span></li>)}</ul>
        </section>
      ) : null}
    </div></div>, document.body);
}
