"use client";

/** La fiche d'un modèle : à quoi il sert, ce qu'il coûte, puis ses réglages. Qualités, défauts et conseils viennent des notes du banc ;
 *  sans mesure, elle le dit au lieu de conclure. */
import { useState } from "react";
import { Bouton } from "@/components/braise";
import { useAllerAuTableau } from "@/features/atelier/canevas";
import { nomRole } from "@/features/atelier/noms";
import { Repli } from "@/features/atelier/pieces";
import { useUnloadModel } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { nomModele } from "@/lib/noms";
import type { BancVueDTO } from "@/services/client";
import { ConfierUnRole } from "./choisir-role";
import { fenetre, gioFr, type LigneModele } from "./modeles-logique";
import { AXES, NOM_AXE, type EssaimModele } from "./nuee-logique";
import { Empreinte } from "./nuee-modeles";
import nuees from "./nuee-modeles.module.css";
import { ReglagesModele } from "./reglages-modele";

export const nomDe = (l: Pick<LigneModele, "alias" | "tag">) => l.alias ?? nomModele(l.tag);

const FORT = 7, FAIBLE = 4.6, VIF = 100, LENT = 40;

/** Pour quoi l'utiliser, tiré des mesures. */
function Usages({ tag, essaim, banc, images, aPart }: { tag: string; essaim: EssaimModele | null; banc: BancVueDTO | undefined; images: boolean; aPart: boolean }) {
  if (!essaim || !banc) return null;
  const noms = (l: readonly (typeof AXES)[number][]) => l.map((a) => NOM_AXE[a].toLowerCase()).join(", ");
  const forts = AXES.filter((a) => (essaim.notes[a] ?? 0) >= FORT), faibles = AXES.filter((a) => (essaim.notes[a] ?? 9) < FAIBLE);
  const roles = banc.roles.filter((r) => r.conseil?.etat === "mieux" && r.conseil.modele === tag).map((r) => nomRole(r.role).toLowerCase());
  const mesurable = banc.modeles.includes(tag);
  const lignes: [string, boolean][] = [
    ...(forts.length ? [[`Fort : ${noms(forts)}`, false] as [string, boolean]] : []),
    ...(roles.length ? [[`Conseillé pour : ${roles.join(", ")}`, false] as [string, boolean]] : []),
    ...((essaim.ecriture ?? 0) >= VIF ? [["Répond très vite", false] as [string, boolean]] : []),
    ...(images ? [["Lit les images", false] as [string, boolean]] : []),
    ...(faibles.length ? [[`Faible : ${noms(faibles)}`, true] as [string, boolean]] : []),
    ...(essaim.ecriture && essaim.ecriture < LENT ? [["Écrit lentement", true] as [string, boolean]] : []),
  ];
  return (
    <div className="space-y-2" data-testid="usages">
      <h4 className="text-corps font-semibold text-hermes-text-bright">Pour quoi l&apos;utiliser</h4>
      {lignes.length ? <ul className={`${nuees.usages} text-corps text-hermes-text`}>{lignes.map(([t, moins]) => <li key={t} data-moins={moins}>{t}</li>)}</ul> : null}
      {!Object.keys(essaim.notes).length && <p className="text-corps text-hermes-muted">{mesurable ? "Pas encore mesuré au banc." : "Le banc ne le mesure pas : il a un usage à part."}</p>}
      {mesurable && essaim.vieux && <p className="text-corps text-hermes-muted">Notes à refaire : son réglage a changé depuis.</p>}
      {mesurable && essaim.avis ? <p role="note" className="text-corps text-hermes-muted">{essaim.avis}</p> : null}
      {mesurable && !aPart && banc.agent?.[tag] == null && (
        <p className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">
          Jamais essayé avec les outils de l&apos;agent. Une mission confiée à ce modèle peut être refusée ou passer à un autre. L&apos;essai se fait avec les bancs de cette nuit.
        </p>
      )}
      {mesurable && banc.agent?.[tag] === false && <p className="border-l-2 border-hermes-alarm pl-3 text-corps text-hermes-text">Il a raté l&apos;essai des outils de l&apos;agent : à ne pas mettre sur les missions.</p>}
    </div>
  );
}

/* ── fiche ──────────────────────────────────────────────────────────────── */

export function FicheModele({ ligne, essaim, banc }: { ligne: LigneModele | null; essaim: EssaimModele | null; banc: BancVueDTO | undefined }) {
  const [confier, setConfier] = useState(false);
  const decharger = useUnloadModel();
  const dansLeCanevas = useAllerAuTableau();
  const ouvrir = useCockpitStore((s) => s.setActiveView);
  if (!ligne) return <p className="text-corps text-hermes-muted">Aucun modèle à afficher.</p>;
  const m = ligne.modele;
  // Pas le débit des tâches (`/models`) : il divise les jetons par la durée entière, outils et attente compris, et disait 46 pour
  // LFM3 qui écrit à 150 (2026-12-27).
  const vitesse = m?.vitesse ?? null;
  const debit = (n: number | undefined) => (n == null ? "non mesurée" : `${n.toLocaleString("fr-FR")} jetons/s`);
  const cases: { l: string; v: string }[] = [
    { l: "Mémoire", v: ligne.processeur ? "aucune sur la carte" : ligne.gio == null ? "non mesurée" : `${gioFr(ligne.gio)} Gio` },
    { l: "Lecture", v: debit(vitesse?.lecture) },
    { l: "Écriture", v: debit(vitesse?.code) },
    { l: "Contexte", v: ligne.fenetre == null ? "non lu" : `${fenetre(ligne.fenetre)} jetons` },
    { l: "Images", v: ligne.vision ? "il les lit" : "non" },
  ];
  return (
    <section className={`${nuees.carte} space-y-4`} data-testid="fiche-modele" aria-label={`Fiche de ${nomDe(ligne)}`}>
      <div>
        <h3 className="break-words text-titre font-medium text-hermes-text-bright" title={ligne.tag}>{nomDe(ligne)}</h3>
        <p className={`text-corps ${ligne.loaded ? "text-hermes-sodium" : "text-hermes-muted"}`}>{ligne.processeur ? (ligne.loaded ? "En service, sur le processeur" : "Endormi, il tourne sur le processeur") : ligne.loaded ? "Chargé sur la carte" : "Rangé sur le disque"}</p>
      </div>
      {essaim && Object.keys(essaim.notes).length ? <Empreinte modele={essaim} /> : null}
      <dl className="grid grid-cols-2 gap-x-6 gap-y-3">
        {cases.map((c) => (
          <div key={c.l}><dt className="text-petit text-hermes-muted">{c.l}</dt><dd className="text-lu font-medium text-hermes-text-bright">{c.v}</dd></div>
        ))}
      </dl>
      {vitesse && (
        <p className="text-petit text-hermes-muted">
          {`Vitesses mesurées le ${new Date(`${vitesse.le}T12:00:00`).toLocaleDateString("fr-FR")}, le modèle seul sur la carte.`}
          {vitesse.texte != null && ` En texte simple : ${debit(vitesse.texte)}.`}
        </p>
      )}
      <Usages tag={ligne.tag} essaim={essaim} banc={banc} images={ligne.vision} aPart={m?.reserve_a != null} />
      <p className="text-corps text-hermes-text" title={ligne.roles.join(", ")}>
        {ligne.roles.length ? `Il sert : ${ligne.roles.map(nomRole).join(", ")}.` : "Aucun rôle ne lui est confié."}
      </p>
      <div className="flex flex-wrap gap-2">
        {m && !ligne.processeur && <Bouton petit variante="p" onClick={() => setConfier(true)}>Lui confier un rôle</Bouton>}
        {ligne.loaded && !ligne.processeur && (
          <Bouton petit disabled={decharger.isPending} onClick={() => decharger.mutate(ligne.tag)}>
            {decharger.isPending ? "Déchargement…" : "Décharger"}
          </Bouton>
        )}
        <Bouton petit onClick={() => (dansLeCanevas ? dansLeCanevas("bancs") : ouvrir("bancs"))}>Voir ses mesures</Bouton>
      </div>
      {decharger.isError && <p role="alert" className="text-corps text-hermes-alarm">Le déchargement a échoué : {decharger.error instanceof Error ? decharger.error.message : "erreur inconnue"}</p>}
      {decharger.data && !decharger.data.success && <p role="alert" className="text-corps text-hermes-alarm">Déchargement refusé : {decharger.data.error ?? "raison inconnue"}</p>}
      {!ligne.loaded && !ligne.processeur && <p className="text-corps text-hermes-muted">Il se charge tout seul à la première demande.</p>}
      {m && <ReglagesModele m={m} />}
      <Repli titre="Détails techniques">
        {m?.note && <p className="mb-3 text-corps text-hermes-text">{m.note}</p>}
        <dl className="space-y-1.5 text-corps">
          {[["Identifiant", ligne.tag], ["Fichier", m?.gguf ?? "non lu"], ["Moteur", ligne.moteur], ["Contexte maximal", m?.context_native ? m.context_native.toLocaleString("fr-FR") : "non lu"],
            ["Cache KV", ligne.kv?.replace("/", " / ") ?? "non lu"], ["Raisonnement", ligne.raisonnement]].map(([l, v]) => (
            <div key={l} className="flex flex-wrap gap-x-3"><dt className="w-36 flex-none text-hermes-muted">{l}</dt><dd className="min-w-0 break-all font-mono text-petit text-hermes-text">{v}</dd></div>
          ))}
        </dl>
      </Repli>
      {confier && <ConfierUnRole tag={ligne.tag} banc={banc} onFermer={() => setConfier(false)} />}
    </section>
  );
}
