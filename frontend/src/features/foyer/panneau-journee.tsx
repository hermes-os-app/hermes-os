"use client";

import { useState } from "react";
import type { AttenteDTO } from "@/services/api/attente";
import type { BriefingDTO } from "@/services/client";
import { bridgeClient } from "@/services/client";
import { useCockpitStore } from "@/hooks/use-store";
import { GarderUnModele } from "@/features/arsenal/candidats";
import s from "@/components/braise/scene.module.css";
import { Gestes, depuis } from "./a-toi";
import { extraitBriefing } from "./pouls";
import type { Moment } from "./journee";

type Lien = { libelle: string; vue: string; param?: string | null };
/** Ce que fait Hermes à l'instant, en une carte. */
export interface EnCeMoment { quand: string; titre: string; detail?: string; ton?: "mal"; part?: number | null; lien?: Lien }

function Aller({ l, premier }: { l: Lien; premier?: boolean }) {
  const aller = useCockpitStore((x) => x.setActiveView);
  return <button className={premier ? "b-bouton p" : s.lien} onClick={() => aller(l.vue, l.param ?? null)}>{l.libelle}</button>;
}

function Briefing({ b }: { b: NonNullable<BriefingDTO["briefing"]> }) {
  const [tout, setTout] = useState(false);
  if (b.erreur) return <p className={s.mal}>{b.erreur}</p>;
  const lignes = extraitBriefing(b.texte, tout ? 400 : 2);
  return (
    <>
      {b.wav ? <audio controls preload="none" src={`${bridgeClient.audioBriefing}?a=${b.a}`} aria-label="Écouter le briefing" className="h-9 w-full" /> : null}
      <div className="max-h-[46vh] space-y-2 overflow-y-auto" tabIndex={tout ? 0 : undefined}>{lignes.map((l, i) => <p key={i} translate="no">{l}</p>)}</div>
      <GarderUnModele briefing={b.texte} />
      <div className={s.rang}>
        <button className={s.lien} aria-expanded={tout} onClick={() => setTout((x) => !x)}>{tout ? "Replier" : "Lire tout"}</button>
        <Aller l={{ libelle: "Régler les routines", vue: "cerveau" }} />
      </div>
    </>
  );
}

/** Le détail d'un moment de la journée. */
export function FicheMoment({ m, briefing }: { m: Moment; briefing: BriefingDTO["briefing"] | undefined }) {
  return (
    <>
      <div><p className={s.note}>{m.quand}</p><h3 translate={m.ecrit ? "no" : undefined} className={m.ton === "mal" ? s.mal : undefined}>{m.titre}</h3></div>
      {m.genre === "briefing" && briefing ? <Briefing b={briefing} /> : <>
        {m.detail ? <p style={{ overflowWrap: "anywhere" }}>{m.detail}</p> : null}
        {m.lien ? <div className={s.rang}><Aller l={m.lien} /></div> : null}
      </>}
    </>
  );
}

/** Maintenant : ce qui demande une réponse d'abord, sinon ce qui tourne ; puis ce qui vient. */
export function FicheMaintenant({ etat, attente, suite, journee, onChoisir }: {
  etat: EnCeMoment; attente: AttenteDTO | undefined; suite: Moment[]; journee: string[]; onChoisir: (cle: string) => void;
}) {
  const demande = etat.ton === "mal" ? undefined : attente?.lignes.find((l) => l.urgence === "maintenant");
  return (
    <>
      {demande ? (
        <>
          <div><p className={s.note}>{demande.depuis ? `Il attend ${depuis(demande.depuis)}` : "Il attend ta réponse"}</p><h3 translate="no">{demande.titre}</h3></div>
          {demande.detail ? <p>{demande.detail}</p> : null}
          <Gestes l={demande} />
        </>
      ) : (
        <>
          <div><p className={s.note}>{etat.quand}</p><h3 className={etat.ton === "mal" ? s.mal : undefined}>{etat.titre}</h3></div>
          {etat.detail ? <p style={{ overflowWrap: "anywhere" }}>{etat.detail}</p> : null}
          {etat.lien ? <div className={s.rang}><Aller l={etat.lien} premier /></div> : null}
        </>
      )}
      {journee.length ? <p>Toute la journée : {journee.join(", ")}.</p> : null}
      {suite.length ? (
        <div className={s.suite}>
          <p className={s.note}>Ensuite</p>
          {suite.map((m) => <button key={m.cle} type="button" onClick={() => onChoisir(m.cle)}><span>{m.heure}</span><b className="font-normal" translate={m.ecrit ? "no" : undefined}>{m.nom}</b></button>)}
        </div>
      ) : null}
    </>
  );
}
