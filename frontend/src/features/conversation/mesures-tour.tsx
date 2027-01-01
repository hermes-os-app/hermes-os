"use client";

/**
 * Les mesures d'un tour, telles que le backend les qualifie
 * (`backend/conversation/metriques_tour.py`).
 *
 * Règle d'affichage, la même partout : une valeur `mesuree` s'écrit telle
 * quelle, une `estimee` porte « ≈ » et sa méthode au survol, une
 * `indisponible` s'écrit « — ». Aucune valeur n'est calculée ici : un
 * chiffre que le backend n'a pas pu établir ne s'invente pas au rendu.
 */
import { useState } from "react";
import type { Forme } from "@/components/braise/essaim-formes";
import { MesureEnNuee } from "@/components/braise/nuees-saisie";
import type { MetriquesFinales, MetriquesVives, SeuilCompaction, StatutTour, ValeurMesure } from "@/services/conversation-stream";

/** Seuils de la jauge : au-delà de 70 % l'agent approche de sa
 *  compression ; au-delà de 85 %, les schémas d'outils risquent d'être
 *  tronqués (CLAUDE.md, « Contexte Ollama »). */
export const SEUIL_ATTENTION = 70;
export const SEUIL_CRITIQUE = 85;

/** Le seuil qui compte : celui où la compaction se fera d'elle-même quand
 *  on le connaît (75 % chez Hermes Agent sous 512k — l'alerte à 85 %
 *  arrivait après la compaction), sinon le seuil fixe. */
export function seuilEffectif(fenetre?: number | null, seuil?: SeuilCompaction | null): { pct: number; auto: boolean } {
  if (seuil && fenetre) return { pct: Math.min(100, (seuil.jetons / fenetre) * 100), auto: true };
  return { pct: SEUIL_CRITIQUE, auto: false };
}

export function texteValeur(v: ValeurMesure | null | undefined, unite = "", decimales = 0): string {
  if (!v || v.valeur === null || v.nature === "indisponible") return "—";
  const n = v.valeur.toLocaleString("fr-FR", { maximumFractionDigits: decimales, minimumFractionDigits: decimales });
  return `${v.nature === "estimee" ? "≈" : ""}${n}${unite ? ` ${unite}` : ""}`;
}

export function titreValeur(v: ValeurMesure | null | undefined): string {
  if (!v || v.valeur === null || v.nature === "indisponible") return "indisponible : aucune source fiable";
  return v.nature === "mesuree"
    ? `mesuré${v.source ? ` — ${v.source}` : ""}`
    : `estimé${v.source ? ` — ${v.source}` : ""}`;
}

/** Ce que l'agent a retiré de son contexte depuis la fin du tour précédent. Au changement de modèle il résume ses anciens
 *  résultats d'outils : 48 k jetons devenaient 26 k, la baisse était vraie et rien ne le disait (essai réel, 2026-12-26). */
export function allegement(avant?: ValeurMesure | null, courant?: ValeurMesure | null): string | null {
  if (avant?.valeur == null || courant?.valeur == null || avant.nature !== "mesuree" || courant.nature !== "mesuree") return null;
  if (courant.valeur >= avant.valeur * 0.8) return null;
  const k = (v: number) => `${Math.round(v / 1000)} k`;
  return `L'agent a résumé d'anciens échanges ou résultats d'outils : ${k(avant.valeur)} → ${k(courant.valeur)} jetons.`;
}

/** La jauge de contexte, toujours visible : elle dit ce qu'elle sait, et
 *  qu'elle ne sait pas encore, plutôt que de disparaître. */
export function JaugeContexte({ courant, avant, pic, fenetre, enDirect, seuil }: {
  courant?: ValeurMesure | null;
  /** L'occupation à la fin du tour précédent. */
  avant?: ValeurMesure | null;
  pic?: ValeurMesure | null;
  fenetre?: number | null;
  enDirect?: boolean;
  seuil?: SeuilCompaction | null;
}) {
  const critique = seuilEffectif(fenetre, seuil);
  const attention = critique.auto ? critique.pct - 10 : SEUIL_ATTENTION;
  const connu = courant && courant.valeur !== null && courant.nature !== "indisponible";
  const pct = connu && fenetre ? Math.min(100, ((courant.valeur as number) / fenetre) * 100) : null;
  const pctPic = pic && pic.valeur !== null && fenetre ? Math.min(100, (pic.valeur / fenetre) * 100) : null;
  const niveau = pct === null ? "inconnu" : pct >= critique.pct ? "critique" : pct >= attention ? "attention" : "normal";
  const texte = niveau === "critique" ? "text-hermes-red" : niveau === "attention" ? "text-hermes-amber" : "text-hermes-dim";
  const allege = allegement(avant, courant);
  const titre = [
    !fenetre ? "Fenêtre inconnue : elle sera connue au premier tour routé."
      : `Fenêtre servie : ${fenetre.toLocaleString("fr-FR")} jetons.`,
    connu ? `Occupation ${enDirect ? "en cours" : "du dernier appel"} : ${texteValeur(courant)} (${titreValeur(courant)}).`
      : "Occupation : pas encore mesurée.",
    allege ?? "",
    pic && pic.valeur !== null ? `Pic du tour : ${texteValeur(pic)} (${titreValeur(pic)}).` : "",
    critique.auto && seuil && fenetre
      ? `Compaction automatique à ${seuil.jetons.toLocaleString("fr-FR")} jetons (${critique.pct.toFixed(0)} %) — ${seuil.source}.`
      : niveau === "critique" ? "Au-delà de 85 % : pense à /compact ou à un résumé." : "",
  ].filter(Boolean).join("\n");
  return (
    <div className="flex items-center gap-1.5" title={titre} data-testid="jauge-contexte" data-niveau={niveau}
      aria-label={pct === null ? titre : "Occupation du contexte"}
      {...(pct === null ? { role: "img" } : { role: "meter", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(pct) })}>
      <MesureEnNuee valeur={pct} pic={pctPic} repere={critique.auto ? critique.pct : null} vive={enDirect} className={niveau} />
      {critique.auto && <span className="sr-only" data-testid="repere-compaction">Résumé automatique à {critique.pct.toFixed(0)} %</span>}
      <span className={`font-mono text-mini tabular-nums ${texte}`}>
        {pct === null ? "—" : `${courant?.nature === "estimee" ? "≈" : ""}${pct.toFixed(0)}%`}
      </span>
      {allege && <span className="text-mini text-hermes-dim max-sm:sr-only" data-testid="contexte-allege">allégé</span>}
    </div>
  );
}

const LIBELLES: Record<StatutTour, string> = {
  en_cours: "en cours", termine: "terminé", erreur: "erreur", annule: "annulé", interrompu: "interrompu",
};

/** Une attente que rien d'autre à l'écran n'explique : l'agent relit la conversation, la résume, ou écrit un long appel. */
export function attenteDuTour(vives: MetriquesVives | undefined): { forme: Forme; verbe: string; cible: string } | null {
  if (vives?.compaction_en_cours_s != null) {
    return { forme: "memoire", verbe: "Résume la conversation", cible: "pour libérer de la place" };
  }
  if (vives?.relecture?.[1]) {
    const [lus, total] = vives.relecture;
    return { forme: "lit", verbe: "Relit la conversation", cible: `${Math.floor((lus / total) * 100)} % de ${Math.round(total / 1000)} k jetons` };
  }
  if (vives?.ecriture_outil_octets) {
    return { forme: "modifie", verbe: "Écrit ce qu'il va faire", cible: `${Math.ceil(vives.ecriture_outil_octets / 1024)} Ko` };
  }
  return null;
}

/** Le statut d'un tour, lu des événements observés — jamais déduit du
 *  silence du flux. */
export function statutUnifie(m: {
  statutTour?: StatutTour; metriquesVives?: MetriquesVives; approbationEnAttente?: boolean; error?: string;
}): { libelle: string; ton: "actif" | "ok" | "alerte" | "erreur" } | null {
  if (!m.statutTour) return null;
  if (m.statutTour === "en_cours") {
    if (m.approbationEnAttente) return { libelle: "attend ton accord", ton: "alerte" };
    if (m.metriquesVives?.compaction_en_cours_s != null) return { libelle: "compacte le contexte", ton: "actif" };
    if (m.metriquesVives?.relecture?.[1]) {
      const [lus, total] = m.metriquesVives.relecture;
      return { libelle: `relit le contexte · ${Math.floor((lus / total) * 100)} % de ${Math.round(total / 1000)} k jetons`, ton: "actif" };
    }
    if (m.metriquesVives?.ecriture_outil_octets) {
      return { libelle: `écrit un appel d'outil · ${Math.ceil(m.metriquesVives.ecriture_outil_octets / 1024)} Ko`, ton: "actif" };
    }
    if (m.metriquesVives?.outils_en_cours) return { libelle: "outil en cours", ton: "actif" };
    return { libelle: "génère", ton: "actif" };
  }
  if (m.statutTour === "termine") return m.error ? { libelle: "terminé avec erreur", ton: "erreur" } : { libelle: "terminé", ton: "ok" };
  return { libelle: LIBELLES[m.statutTour], ton: m.statutTour === "erreur" ? "erreur" : "alerte" };
}

/** Une durée qui se lit : 2 111,9 s disait mal 35 minutes. */
function duree(v: ValeurMesure | null | undefined): string {
  if (v?.valeur == null) return "—";
  const s = v.valeur < 10 ? v.valeur : Math.round(v.valeur);
  const dite = s < 10 ? `${s.toFixed(1).replace(".", ",")} s` : s < 60 ? `${s} s`
    : s < 3600 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  return v.nature === "estimee" ? `≈${dite}` : dite;
}

/** Les mesures d'un tour, en une ligne compacte et un détail au clic. */
export function InspecteurTour({ metriques, vives, statut, modele, runtime, raisonFin }: {
  metriques?: MetriquesFinales | null;
  vives?: MetriquesVives;
  statut?: StatutTour;
  modele?: string;
  runtime?: string;
  raisonFin?: string;
}) {
  const [ouvert, setOuvert] = useState(false);
  if (!metriques && !vives) return null;
  if (!metriques && vives) {
    return (
      <div className="mt-1 font-mono text-mini text-hermes-dim" data-testid="mesures-vives">
        <span title={titreValeur(vives.debit_generation)}>{texteValeur(vives.debit_generation, "jet/s", 1)}</span>
        {" · "}
        <span title={titreValeur(vives.contexte)}>contexte {texteValeur(vives.contexte)}</span>
        {vives.outils_en_cours ? " · outil en cours (le débit ne se mesure pas pendant l'attente)" : ""}
        {vives.compaction_en_cours_s != null
          ? ` · l'agent compacte son contexte depuis ${Math.round(vives.compaction_en_cours_s)} s` : ""}
      </div>
    );
  }
  const f = metriques as MetriquesFinales;
  const ligne = (libelle: string, v: ValeurMesure | null | undefined, unite = "", d = 0) => (
    <div className="flex justify-between gap-3" key={libelle}>
      <span>{libelle}</span>
      <span title={titreValeur(v)} className={v?.nature === "mesuree" ? "text-hermes-text" : ""}>{texteValeur(v, unite, d)}</span>
    </div>
  );
  return (
    <div className="mt-1 font-mono text-mini text-hermes-dim" data-testid="inspecteur-tour">
      <button onClick={() => setOuvert((o) => !o)} className="hover:text-hermes-cyan" aria-expanded={ouvert}>
        {[
          `Réponse en ${duree(f.duree_tour_s)}`,
          `premier mot après ${duree(f.ttft_s)}`,
          texteValeur(f.debit_generation, "jetons/s", 0),
        ].join(" · ")} {ouvert ? "▾" : "▸"}
      </button>
      {ouvert && (
        <div className="mt-1 max-w-sm space-y-0.5 rounded-md border border-hermes-border/50 bg-hermes-bg-deep/60 p-2">
          {modele && <div className="flex justify-between gap-3"><span>modèle</span><span>{modele}{runtime ? ` · ${runtime === "direct" ? "direct" : "Hermes Agent"}` : ""}</span></div>}
          {statut && <div className="flex justify-between gap-3"><span>statut</span><span>{LIBELLES[statut]}{raisonFin && statut !== "termine" ? ` — ${raisonFin}` : ""}</span></div>}
          {ligne("entrée (dernier appel)", f.entree)}
          {f.entree_cumulee && ligne("entrée cumulée des appels", f.entree_cumulee)}
          {ligne("sortie", f.sortie)}
          {ligne("premier jeton (TTFT)", f.ttft_s, "s", 2)}
          {f.premier_raisonnement_s && ligne("premier raisonnement", f.premier_raisonnement_s, "s", 2)}
          {ligne("débit de génération", f.debit_generation, "jet/s", 1)}
          {ligne("débit global du tour", f.debit_global, "jet/s", 1)}
          {ligne("durée du tour", f.duree_tour_s, "s", 1)}
          {f.temps_outils_s && ligne("attente des outils", f.temps_outils_s, "s", 1)}
          {ligne("contexte (dernier appel)", f.contexte)}
          {f.contexte_pic && ligne("pic de contexte", f.contexte_pic)}
          <div className="flex justify-between gap-3"><span>appels de modèle</span><span>{f.appels_modele}</span></div>
          {(f.compactions ?? []).map((c, i) => (
            <div className="flex justify-between gap-3 text-hermes-amber" key={`compaction-${i}`} data-testid="compaction-du-tour">
              <span>contexte compacté</span>
              <span>{c.entree != null ? `${c.entree.toLocaleString("fr-FR")} → ` : ""}résumé {c.sortie != null ? c.sortie.toLocaleString("fr-FR") : "—"} jetons{c.duree_s != null ? ` · ${c.duree_s.toFixed(0)} s` : ""}</span>
            </div>
          ))}
          <div className="pt-1 text-mini leading-snug">
            mesuré = compté par le moteur · ≈ = estimé par Hermes OS · — = indisponible.
            Le débit de génération exclut outils et attentes ; le débit global les inclut.
          </div>
        </div>
      )}
    </div>
  );
}
