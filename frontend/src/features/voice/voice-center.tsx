"use client";

import { useEffect, useState } from "react";
import {
  Volume2, VolumeX, Radio, Check, X, Loader2, AlertTriangle,
} from "lucide-react";
import { Bouton, Etiquette } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { nomDePiece, nomDeVoix, ROLE_DE_PIECE } from "./noms-voix";
import { useSynthese, useVoixFiltrees, LANGUES } from "./use-voice";
import { CatalogueVoix } from "./catalogue-voix";
import { StudioVoix } from "./studio-voix";
import { Diagnostics, OutilsVoix, TestMicro } from "./outils-voix";
import { useVoicePrefs, type EtatPrefs } from "./voice-prefs-store";
import { useCockpitStore } from "@/hooks/use-store";
import st from "./voice.module.css";
import type {
  EtatMoteur, ModeVocal, VoiceCapability, VoicePreferences, VoixServeur,
} from "@/services/client";

/**
 * Voice Center (HOS-173).
 *
 * Hermes savait déjà dicter — `voice-input.tsx` le fait dans l'Assistant —
 * mais la capacité n'avait ni écran, ni réglage, ni moyen d'être éprouvée.
 * Elle était réelle et invisible.
 *
 * Cet écran fait trois choses, dans cet ordre d'importance :
 *
 *  1. **dire ce qui est disponible**, mesuré et non déclaré : le serveur
 *     interroge ses moteurs, le navigateur est interrogé **dans** le
 *     navigateur (le serveur ne peut pas le voir) ;
 *  2. **laisser éprouver la voix** avant de s'en servir en mission — une
 *     synthèse qu'on n'a jamais entendue n'est pas un réglage, c'est un
 *     pari ;
 *  3. **régler**, avec des contrôles qui suivent ce que le moteur actif
 *     applique réellement.
 *
 * Les préférences vivent dans `voice-prefs-store` : la même copie que
 * l'Assistant, des écritures ordonnées, et un échec qui se voit.
 */

type Capacite = VoiceCapability;
type Preferences = VoicePreferences;

const MODES: { id: ModeVocal; titre: string; detail: string }[] = [
  { id: "silencieux", titre: "Silencieux", detail: "Aucune réponse n'est lue. Le micro reste utilisable." },
  { id: "reponses", titre: "Réponses vocales", detail: "Hermes lit ses réponses ; le micro ne s'ouvre pas tout seul." },
  { id: "mains_libres", titre: "Mains libres", detail: "Le micro s'ouvre au premier geste ; chaque silence envoie la phrase." },
];

/** Ce que **ce navigateur** sait faire — mesuré ici, pas déclaré par le serveur. */
function useCapacitesNavigateur(): Capacite[] {
  const [liste, setListe] = useState<Capacite[]>([]);
  useEffect(() => {
    const w = window as unknown as Record<string, unknown>;
    const synthese = "speechSynthesis" in window;
    const dictee = Boolean(w.SpeechRecognition || w.webkitSpeechRecognition);
    setListe([
      {
        nom: "SpeechSynthesis", genre: "synthese", ou: "navigateur", disponible: synthese,
        detail: synthese ? "Voix installées sur le système, exposées par ce navigateur."
          : "Ce navigateur n'expose pas `speechSynthesis`.",
      },
      {
        nom: "Web Speech API", genre: "transcription", ou: "navigateur", disponible: dictee,
        detail: dictee ? "Reconnaissance fournie par ce navigateur."
          : "Ce navigateur n'a pas de reconnaissance vocale (Firefox, par exemple) : la dictée passe par le serveur.",
      },
    ]);
  }, []);
  return liste;
}

/** Le moteur du serveur dont la voix est sélectionnée. */
function moteurActif(prefs: Preferences, moteurs: EtatMoteur[]): EtatMoteur | undefined {
  // Les voix créées et la voix toute faite parlent toutes par Pocket TTS.
  const famille = prefs.voix_serveur.split("/")[0];
  return moteurs.find((m) => m.id === (famille === "profil" || famille === "pocket" ? "pocket_tts" : famille));
}

export function VoiceCenter() {
  const etat = useVoicePrefs();
  const navigateur = useCapacitesNavigateur();
  const { prefs, chargement } = etat;

  // Sans état serveur, aucun contrôle n'invente de valeur : un défaut local
  // envoyé écraserait des réglages que l'écran n'a jamais vus.
  const synthese = useSynthese(
    prefs?.voix ?? "", prefs?.debit ?? 1, prefs?.hauteur ?? 1, prefs?.moteur ?? "serveur",
  );

  // La posture de l'opérateur pendant l'essai (HOS-182). La conversation
  // vocale, elle, la déclare depuis l'Assistant.
  const signalerOperateur = useCockpitStore((s) => s.signalerOperateur);
  const tairelOperateur = useCockpitStore((s) => s.tairelOperateur);
  useEffect(() => {
    if (synthese.parle) signalerOperateur("parole", "essai de synthese", 3600_000);
    else tairelOperateur();
    return () => tairelOperateur();
  }, [synthese.parle, signalerOperateur, tairelOperateur]);
  const voixListe = useVoixFiltrees(synthese.voix, prefs?.langue_synthese ?? "fr-FR");

  const eveilDispo = etat.ecoute.some((c) => c.genre === "eveil" && c.disponible);
  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-6">
        <div>
          <h2 className="b-titre !text-[24px]">Voix</h2>
          <p className="mt-2 max-w-xl text-corps text-hermes-muted">
            Pour parler à Hermes, ouvre une conversation. Ici se règlent la voix, le micro et le mot d&apos;éveil.
          </p>
        </div>
        {prefs && <ModeVocalChoix prefs={prefs} enregistrement={etat.enregistrement} onChange={etat.modifier} />}
      </div>

      {chargement === "erreur" && (
        <Alerte
          texte={`Les réglages vocaux n'ont pas pu être lus (${etat.erreurChargement}). Rien n'est modifiable tant que le serveur ne répond pas.`}
          onReessayer={() => void etat.reessayer()}
        />
      )}
      {etat.enregistrement === "echec" && (
        <Alerte texte={etat.erreurEnregistrement} onReessayer={() => void etat.reessayer()} />
      )}

      {prefs ? (
        <Chaine
          prefs={prefs}
          capacites={[...etat.capacites, ...etat.ecoute]}
          voixServeur={etat.voixServeur}
          moteurs={etat.moteurs}
          voixNavigateur={voixListe}
          eveilDispo={eveilDispo}
          onChange={etat.modifier}
        />
      ) : (
        <p className="b-mono text-petit text-hermes-muted">
          {chargement === "chargement" ? "Lecture des réglages…" : "Réglages indisponibles."}
        </p>
      )}

      <div className={`${st.deux} border-t border-hermes-border pt-6`}>
        <Essai synthese={synthese} langue={prefs?.langue_synthese ?? "fr-FR"} />
        <TestMicro />
      </div>
      <div className={`${st.deux} border-t border-hermes-border pt-6`}>
        <div className="space-y-6">
          <CatalogueVoix actuelle={prefs?.voix_serveur} onChoisir={(id) => etat.modifier({ voix_serveur: id, moteur: "serveur" })} onChange={() => void etat.recharger()} />
          <StudioVoix actuelle={prefs?.voix_serveur} onChoisir={(id) => etat.modifier({ voix_serveur: id, moteur: "serveur" })} />
        </div>
        <section aria-label="Réglages avancés">
          <Etiquette>Réglages avancés</Etiquette>
          <div className="mt-2 divide-y divide-hermes-border">
            <OutilsVoix voix={etat.voixServeur} moteurs={[...etat.moteurs, ...etat.moteursCreation]} />
            <Repli titre="État des moteurs" note={resumeMoteurs([...etat.capacites, ...etat.ecoute, ...navigateur], etat.moteurs, chargement === "chargement")}>
              <Capacites
                capacites={[...etat.capacites, ...etat.ecoute, ...navigateur]}
                moteurs={etat.moteurs}
                voix={etat.voixServeur}
                chargement={chargement === "chargement"}
              />
              <Diagnostics moteurs={[...etat.moteurs, ...etat.moteursCreation]} />
            </Repli>
          </div>
        </section>
      </div>
    </div>
  );
}

/** « tout répond », ou combien de pièces manquent : le détail attend dans le repli. */
function resumeMoteurs(capacites: Capacite[], moteurs: EtatMoteur[], chargement: boolean): string {
  if (chargement) return "lecture…";
  const total = capacites.length + moteurs.length;
  const absents = capacites.filter((c) => !c.disponible).length + moteurs.filter((m) => m.statut !== "disponible").length;
  if (total === 0) return "serveur injoignable";
  return absents === 0 ? `${total} sur ${total} répondent` : `${absents} sur ${total} ne répond${absents > 1 ? "ent" : ""} pas`;
}

function Alerte({ texte, onReessayer }: { texte: string; onReessayer: () => void }) {
  return (
    <div role="alert" className="flex items-center gap-3 border-l-2 border-hermes-gold bg-hermes-gold/5 px-4 py-2.5 text-corps text-hermes-text">
      <AlertTriangle size={15} className="shrink-0 text-hermes-gold" />
      <span className="min-w-0 flex-1">{texte}</span>
      <Bouton petit onClick={onReessayer}>Réessayer</Bouton>
    </div>
  );
}

/** Le mode vocal de l'assistant : trois cases d'un même cadre, une seule active. */
function ModeVocalChoix({ prefs, enregistrement, onChange }: {
  prefs: Preferences; enregistrement: EtatPrefs["enregistrement"]; onChange: (p: Partial<Omit<Preferences, "revision">>) => void;
}) {
  return (
    <div role="group" aria-label="Mode vocal de la conversation">
      <div className="mb-2 flex items-center justify-between">
        <Etiquette>Mode vocal de l&apos;assistant</Etiquette>
        {enregistrement === "en_cours" && <span role="status" className="inline-flex items-center gap-1 b-mono text-mini text-hermes-muted"><Loader2 size={10} className="animate-spin" /> enregistrement</span>}
        {enregistrement === "confirme" && <span role="status" className="inline-flex items-center gap-1 b-mono text-mini text-hermes-arc"><Check size={10} /> enregistré</span>}
        {enregistrement === "echec" && <span role="status" className="inline-flex items-center gap-1 b-mono text-mini text-hermes-gold"><AlertTriangle size={10} /> non enregistré</span>}
      </div>
      <div className={st.mode}>
        {MODES.map((m) => (
          <button key={m.id} type="button" onClick={() => onChange({ mode_vocal: m.id })} aria-pressed={prefs.mode_vocal === m.id}>
            <b>{m.titre}</b><small>{m.detail}</small>
          </button>
        ))}
      </div>
    </div>
  );
}

const sel = "w-full border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50";

/** La chaîne du son, de l'oreille à la parole, d'un seul trait ; une pièce absente ou muette est hachurée. Les choix
 *  qui la changent sont dessous, tous au même endroit. */
function Chaine({ prefs, capacites, voixServeur, moteurs, voixNavigateur, eveilDispo, onChange }: {
  prefs: Preferences; capacites: Capacite[]; voixServeur: VoixServeur[]; moteurs: EtatMoteur[]; eveilDispo: boolean;
  voixNavigateur: { nom: string; langue: string; locale: boolean }[];
  onChange: (p: Partial<Omit<Preferences, "revision">>) => void;
}) {
  const cap = (genre: string) => capacites.find((c) => c.genre === genre);
  const detection = cap("detection");
  const eveil = cap("eveil");
  const transcription = cap("transcription");
  const actif = moteurActif(prefs, moteurs);
  const serveur = prefs.moteur === "serveur";
  const langues = serveur ? actif?.capacites.langues ?? [] : [];
  const langueNonPrise = serveur && langues.length > 0 && !langues.includes(prefs.langue_synthese.slice(0, 2).toLowerCase());
  const muet = prefs.mode_vocal === "silencieux";
  const libres = prefs.mode_vocal === "mains_libres";
  const debitOk = serveur ? Boolean(actif?.capacites.debit) : true;
  const hauteurOk = serveur ? Boolean(actif?.capacites.hauteur) : true;
  const limite = (cle: string, defaut: string) => actif?.limites[cle] ?? defaut;
  const mesure = (c?: Capacite) => (c ? (c.disponible ? nomDePiece(c.nom) : "absent") : "non mesuré");

  const pieces: { titre: string; dit: string; technique?: string; etat?: "vif" | "dort" }[] = [
    { titre: "Micro", dit: libres ? "ouvert au premier geste" : "quand tu appuies" },
    { titre: "Fin de phrase", dit: mesure(detection), technique: detection?.nom, etat: detection?.disponible ? undefined : "dort" },
    { titre: "Mot d'éveil", dit: eveilDispo ? (prefs.mot_eveil ? mesure(eveil) : "éteint") : "absent", technique: eveil?.nom, etat: eveilDispo && prefs.mot_eveil ? "vif" : "dort" },
    { titre: "Transcription", dit: transcription ? mesure(transcription) : serveur ? "non mesuré" : "navigateur", technique: transcription?.nom, etat: transcription?.disponible || !serveur ? undefined : "dort" },
    { titre: "Réponse", dit: "Hermes Agent" },
    { titre: "Voix", dit: muet ? "muette" : serveur ? nomDeVoix(prefs.voix_serveur, voixServeur) : "navigateur", technique: serveur ? prefs.voix_serveur : undefined, etat: muet ? "dort" : "vif" },
    { titre: "Haut-parleur", dit: muet ? "muet" : "sortie du système", etat: muet ? "dort" : undefined },
  ];

  return (
    <section aria-label="Chaîne du son" className="space-y-6">
      <ol className={st.chaine}>
        {pieces.map((p) => (
          <li key={p.titre} className={`${st.piece} ${p.etat ? st[p.etat] : ""}`} title={p.technique}><b>{p.titre}</b><span>{p.dit}</span></li>
        ))}
      </ol>

      <div className={st.reglages}>
        <label className="block space-y-1.5"><Etiquette>Voix</Etiquette>
          {voixServeur.length === 0 ? <p className="text-petit text-hermes-dim">Aucune voix locale installée.</p> : (
            <select value={prefs.voix_serveur} onChange={(e) => onChange({ voix_serveur: e.target.value })} className={sel} aria-label="Voix du serveur" disabled={!serveur}>
              {voixServeur.map((v) => <option key={v.id} value={v.id}>{nomDeVoix(v.id, voixServeur)}{v.famille === "profil" ? " (créée ici)" : ""}</option>)}
            </select>
          )}
        </label>
        <label className="block space-y-1.5"><Etiquette>Langue lue</Etiquette>
          <select value={prefs.langue_synthese} onChange={(e) => onChange({ langue_synthese: e.target.value })} className={sel} aria-label="Langue de synthèse">
            {LANGUES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
          </select>
          {langueNonPrise && <p className="text-petit leading-snug text-hermes-gold">{actif?.nom} ne lit pas cette langue : la voix parlera en français.</p>}
        </label>
        <label className="block space-y-1.5"><Etiquette>Langue que tu parles</Etiquette>
          <select value={prefs.langue_dictee} onChange={(e) => onChange({ langue_dictee: e.target.value })} className={sel} aria-label="Langue de dictée">
            {LANGUES.map((l) => <option key={l.code} value={l.code}>{l.label}</option>)}
          </select>
        </label>
        <div className="space-y-1.5"><Etiquette>Mot d&apos;éveil</Etiquette>
          <label className="flex items-start gap-2.5 text-corps leading-snug text-hermes-text">
            <input type="checkbox" role="switch" aria-label="Mot d'éveil « hey Mycroft »" checked={prefs.mot_eveil && eveilDispo} disabled={!eveilDispo}
              onChange={(e) => onChange({ mot_eveil: e.target.checked })} className="mt-1" />
            <span>{eveilDispo ? "Attendre « Hey Mycroft » avant d'écouter, en mains libres" : "Indisponible : modèle absent."}</span>
          </label>
        </div>
        <Curseur label="Débit" valeur={prefs.debit} actif={debitOk} raison={limite("debit", "Cette voix garde son propre débit.")} onChange={(v) => onChange({ debit: v })} />
        <Curseur label="Hauteur" valeur={prefs.hauteur} actif={hauteurOk} raison={limite("hauteur", "Cette voix garde sa propre hauteur.")} onChange={(v) => onChange({ hauteur: v })} />
        <div className="space-y-1.5"><Etiquette>Où tournent les modèles</Etiquette>
          <div className="b-seg" role="group" aria-label="Moteur">
            {([["serveur", "Sur cette machine"], ["navigateur", "Navigateur"]] as const).map(([id, titre]) => (
              <button key={id} type="button" className={prefs.moteur === id ? "on" : ""} aria-pressed={prefs.moteur === id} onClick={() => onChange({ moteur: id })}>{titre}</button>
            ))}
          </div>
        </div>
        {/* La voix du navigateur ne sert que de secours : sans voix installée, il n'y a rien à choisir. */}
        {(voixNavigateur.length > 0 || !serveur) && (
          <label className="block space-y-1.5"><Etiquette>{serveur ? "Voix de secours" : "Voix du navigateur"}</Etiquette>
            {voixNavigateur.length === 0 ? <p className="text-petit text-hermes-dim">Aucune voix installée sur ce système.</p> : (
              <select value={prefs.voix} onChange={(e) => onChange({ voix: e.target.value })} className={sel}>
                <option value="">Voix par défaut du système</option>
                {voixNavigateur.map((v) => <option key={v.nom} value={v.nom}>{v.nom} ({v.langue}){v.locale ? "" : ", en ligne"}</option>)}
              </select>
            )}
          </label>
        )}
      </div>
    </section>
  );
}

/* ── Essai de synthèse ──────────────────────────────────────────────── */

const PHRASE = "Mission lancée. Trois sections vérifiées, une signalée.";

function Essai({
  synthese, langue,
}: {
  synthese: ReturnType<typeof useSynthese>;
  langue: string;
}) {
  const [phrase, setPhrase] = useState(PHRASE);

  if (!synthese.disponible) {
    return (
      <Absent
        quoi="La lecture à voix haute"
        pourquoi="Aucune voix installée sur cette machine, ni dans ce navigateur."
      />
    );
  }

  return (
    <section className="space-y-3" aria-label="Synthèse d'essai">
      <Etiquette>Essayer la voix</Etiquette>
      <textarea
        value={phrase}
        aria-label="Phrase à dire"
        onChange={(e) => setPhrase(e.target.value)}
        rows={3}
        lang={langue}
        className="border border-hermes-border-bright bg-hermes-bg-deep px-2.5 py-1.5 text-corps text-hermes-text outline-none placeholder:text-hermes-dim focus:border-hermes-sodium disabled:opacity-50 w-full text-[15px]"
      />
      <div className="mt-3 flex items-center gap-2">
        <Bouton variante="p" onClick={() => synthese.dire(phrase)}><Volume2 size={13} /> Écouter</Bouton>
        <Bouton onClick={synthese.taire} disabled={!synthese.parle}><VolumeX size={13} /> Couper</Bouton>
        {synthese.parle && (
          <span className="inline-flex items-center gap-1.5 text-xs text-hermes-arc">
            <Radio size={12} className="animate-pulse" /> en cours
          </span>
        )}
        {/* Le moteur qui a **réellement** parlé : rien tant qu'aucun son n'est
            parti, jamais l'intention. */}
        <span className="ml-auto text-petit text-hermes-muted" title={synthese.voixEffective || undefined} data-testid="moteur-effectif">
          {synthese.moteurEffectif === "serveur"
            ? "lu sur cette machine"
            : synthese.moteurEffectif === "navigateur" ? "lu par le navigateur" : "—"}
        </span>
      </div>

      {/* Un repli silencieux ferait croire que la voix locale a parlé. */}
      {synthese.repli && (
        <p className="mt-2 text-petit text-hermes-gold">{synthese.repli}</p>
      )}
    </section>
  );
}

function Curseur({
  label, valeur, actif, raison, onChange,
}: {
  label: string; valeur: number; actif: boolean; raison: string;
  onChange: (v: number) => void;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="flex items-center justify-between">
        <Etiquette>{label}</Etiquette>
        <span className="text-petit tabular-nums text-hermes-muted">{actif ? `${valeur.toFixed(2)}×` : "non appliqué"}</span>
      </span>
      <input
        type="range" min={0.5} max={2} step={0.05} value={valeur}
        disabled={!actif}
        aria-disabled={!actif}
        aria-label={label}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-7 w-full accent-[var(--hermes-sodium)] disabled:opacity-40"
      />
      {!actif && <span className="text-petit text-hermes-dim">{raison}</span>}
    </label>
  );
}

/* ── Capacités ──────────────────────────────────────────────────────── */

const LIBELLE_STATUT: Record<EtatMoteur["statut"], string> = {
  disponible: "disponible", indisponible: "indisponible",
  dependance_manquante: "dépendance manquante", installation: "installation en cours",
  initialisation: "initialisation", erreur: "erreur", non_verifie: "non vérifié",
};

function Capacites({ capacites, moteurs, voix, chargement }: {
  capacites: Capacite[]; moteurs: EtatMoteur[]; voix: VoixServeur[]; chargement: boolean;
}) {
  if (chargement) return <p className="text-petit text-hermes-dim">Lecture…</p>;
  if (capacites.length === 0 && moteurs.length === 0) return <p className="text-petit text-hermes-dim">Le serveur ne répond pas.</p>;
  const lignes = [
    ...moteurs.map((m) => ({ cle: `moteur-${m.id}`, nom: m.nom, role: "Voix", ok: m.statut === "disponible", etat: LIBELLE_STATUT[m.statut], detail: m.detail, technique: m.id })),
    ...capacites.map((c) => ({
      cle: `${c.ou}-${c.genre}`, role: ROLE_DE_PIECE[c.genre] ?? c.genre, ok: c.disponible, etat: c.disponible ? "disponible" : "absent",
      nom: c.nom.startsWith("profil/") ? nomDeVoix(c.nom, voix) : c.genre === "detection" ? "Détecteur de silence" : nomDePiece(c.nom), detail: c.detail, technique: c.nom,
    })),
  ];
  return (
    <ul className="divide-y divide-hermes-border" aria-label="Moteurs de la voix">
      {lignes.map((l) => (
        <li key={l.cle} className="flex gap-3 py-2.5 first:pt-0">
          <span className="mt-1" aria-hidden>{l.ok ? <Check size={14} className="text-hermes-arc" /> : <X size={14} className="text-hermes-dim" />}</span>
          <div className="min-w-0 flex-1">
            <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-corps text-hermes-text" title={l.technique}>
              {l.nom}<small className="text-petit text-hermes-muted">{l.role} · {l.etat}</small>
            </p>
            {l.detail && <p className="text-petit leading-snug text-hermes-dim">{l.detail}</p>}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Absent({ quoi, pourquoi }: { quoi: string; pourquoi: string }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border border-hermes-border bg-hermes-bg px-3.5 py-3">
      <X size={15} className="mt-0.5 shrink-0 text-hermes-dim" />
      <p className="text-sm text-hermes-muted leading-relaxed">
        <span className="text-hermes-text">{quoi}</span> n’est pas disponible.{" "}
        {pourquoi}
      </p>
    </div>
  );
}

export default VoiceCenter;
