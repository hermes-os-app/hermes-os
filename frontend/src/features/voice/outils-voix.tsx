"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, Etiquette } from "@/components/braise";
import { Repli } from "@/features/atelier/pieces";
import { nomDeVoix } from "./noms-voix";
import st from "./voice.module.css";
import { studioClient, voiceClient, type DiagnosticMoteurDTO, type EtatMoteur, type RegleProDTO, type ReglagesContexteDTO, type VoixServeur } from "@/services/client";
import { ReglagesMoteur } from "./reglages-moteur";
import { analyserEchantillons, LIBELLE_VERDICT, type MesureMicro } from "./analyse-micro";

const message = (e: unknown) => (e instanceof Error ? e.message : "échec");
const champ = "b-champ w-full min-w-0";

/** Les outils avancés, chacun dans son repli : dictionnaire, contextes, réglages du moteur, comparaison A/B. Toute valeur absente s'affiche « non mesuré » — jamais un
 *  zéro ni un « OK » par défaut. */
export function OutilsVoix({ voix, moteurs }: { voix: VoixServeur[]; moteurs: EtatMoteur[] }) {
  return (
    <>
      <Dictionnaire />
      <Contextes voix={voix} />
      <ReglagesMoteur moteurs={moteurs} />
      <Labo voix={voix} />
    </>
  );
}

function Dictionnaire() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["voice", "prononciation"], queryFn: voiceClient.prononciation });
  const [regles, setRegles] = useState<RegleProDTO[] | null>(null);
  const courant = regles ?? q.data?.regles ?? [];
  const enregistrer = useMutation({
    mutationFn: () => voiceClient.enregistrerPrononciation(courant, q.data?.revision),
    onSuccess: () => { setRegles(null); void qc.invalidateQueries({ queryKey: ["voice", "prononciation"] }); },
  });
  const maj = (i: number, p: Partial<RegleProDTO>) => setRegles(courant.map((r, k) => (k === i ? { ...r, ...p } : r)));
  return (
    <Repli titre="Prononciation" note={courant.length ? `${courant.length} règle${courant.length > 1 ? "s" : ""}` : "aucune règle"}>
      <p className="mb-3 text-petit text-hermes-muted">Change ce qui est lu, jamais ce qui est affiché.</p>
      {q.data?.erreur && <p className="text-petit text-hermes-alarm">{q.data.erreur}</p>}
      <ul className="flex flex-col gap-2">
        {courant.map((r, i) => (
          <li key={r.id ?? i} className={st.regle}>
            <input aria-label={`motif ${i + 1}`} className={champ} placeholder="Mot écrit" value={r.motif} onChange={(e) => maj(i, { motif: e.target.value })} />
            <input aria-label={`lecture ${i + 1}`} className={champ} placeholder="Se dit" value={r.remplacement} onChange={(e) => maj(i, { remplacement: e.target.value })} />
            <select aria-label={`langue ${i + 1}`} className={champ} value={r.langue} onChange={(e) => maj(i, { langue: e.target.value as RegleProDTO["langue"] })}>
              <option value="*">toutes</option><option value="fr">français</option><option value="en">anglais</option>
            </select>
            <Bouton petit onClick={() => setRegles(courant.filter((_, k) => k !== i))} aria-label={`retirer ${i + 1}`}>×</Bouton>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex gap-2">
        <Bouton petit onClick={() => setRegles([...courant, { langue: "*", motif: "", remplacement: "", mot_entier: true, sensible_casse: false }])}>Ajouter une règle</Bouton>
        <Bouton petit variante="p" disabled={regles === null || enregistrer.isPending} onClick={() => enregistrer.mutate()}>Enregistrer</Bouton>
      </div>
      {enregistrer.isError && <p className="mt-1 text-petit text-hermes-alarm">{message(enregistrer.error)}</p>}
    </Repli>
  );
}

const SITUATION: Record<string, string> = { quotidien: "Quotidien", briefing: "Briefing", alerte: "Alerte", lecture: "Lecture", nuit: "Nuit" };

function Contextes({ voix }: { voix: VoixServeur[] }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["voice", "contextes"], queryFn: voiceClient.contextes });
  const studio = useQuery({ queryKey: ["studio", "voices"], queryFn: studioClient.voix });
  const [local, setLocal] = useState<Record<string, ReglagesContexteDTO> | null>(null);
  const valeurs = local ?? q.data?.contextes ?? {};
  const enregistrer = useMutation({
    mutationFn: () => voiceClient.enregistrerContextes(valeurs),
    onSuccess: () => { setLocal(null); void qc.invalidateQueries({ queryKey: ["voice", "contextes"] }); },
  });
  const reglees = Object.values(valeurs).filter((v) => v?.voix_serveur || v?.profil_id || v?.debit).length;
  const poser = (nom: string, p: Partial<ReglagesContexteDTO>) =>
    setLocal({ ...valeurs, [nom]: { ...(valeurs[nom] ?? { voix_serveur: null, debit: null, profil_id: null }), ...p } });
  return (
    <Repli titre="Une voix par situation" note={reglees ? `${reglees} choisie${reglees > 1 ? "s" : ""}` : "la même partout"}>
      <ul className="flex flex-col gap-2">
        {(q.data?.noms ?? []).map((nom) => {
          const v = valeurs[nom];
          return (
            <li key={nom} className={st.ligne}>
              <span className="text-corps text-hermes-text">{SITUATION[nom] ?? nom}</span>
              {/* Une voix créée (`profil/<id>`) se cite par son profil : le serveur refuse l'identifiant en voix préréglée. */}
              <select aria-label={`voix ${nom}`} className={champ}
                value={v?.voix_serveur?.startsWith("drama/") ? v.voix_serveur : v?.profil_id ? `profil/${v.profil_id}` : v?.voix_serveur ?? ""}
                onChange={(e) => {
                  const choix = e.target.value;
                  poser(nom, choix.startsWith("profil/")
                    ? { profil_id: choix.slice(7), voix_serveur: null }
                    // Le profil déjà choisi reste : il parle si la carte est prise au moment du briefing.
                    : choix.startsWith("drama/") ? { voix_serveur: choix }
                    : { profil_id: null, voix_serveur: choix || null });
                }}>
                <option value="">Voix habituelle</option>
                {voix.map((x) => <option key={x.id} value={x.id}>{nomDeVoix(x.id, voix)}</option>)}
                {/* Une voix du Studio prend la carte plusieurs minutes : seul le briefing, préparé à l'avance, peut l'attendre. */}
                {nom === "briefing" && (studio.data?.voix ?? []).filter((x) => x.langue === "fr" && x.id.startsWith("drama/")).map((x) =>
                  <option key={x.id} value={x.id}>Studio : {x.nom}</option>)}
              </select>
              <input aria-label={`débit ${nom}`} type="number" step="0.1" min="0.5" max="2" className={champ}
                value={v?.debit ?? ""} placeholder="débit"
                onChange={(e) => poser(nom, { debit: e.target.value === "" ? null : Number(e.target.value) })} />
            </li>
          );
        })}
      </ul>
      <Bouton petit variante="p" className="mt-3" disabled={local === null || enregistrer.isPending} onClick={() => enregistrer.mutate()}>Enregistrer</Bouton>
      {enregistrer.isError && <p className="mt-1 text-petit text-hermes-alarm">{message(enregistrer.error)}</p>}
    </Repli>
  );
}

function Labo({ voix }: { voix: VoixServeur[] }) {
  const [a, setA] = useState(""), [b, setB] = useState("");
  const [texte, setTexte] = useState("Mission lancée. Trois sections vérifiées, une signalée.");
  const comparer = useMutation({ mutationFn: () => voiceClient.labo(texte, { voix: a, debit: 1 }, { voix: b, debit: 1 }) });
  const r = comparer.data;
  return (
    <Repli titre="Comparer deux voix">
      <div className="flex flex-col gap-3 text-corps">
        <input aria-label="texte du labo" className={champ} value={texte} onChange={(e) => setTexte(e.target.value)} />
        <div className="flex gap-2">
          {([["voix A", a, setA], ["voix B", b, setB]] as const).map(([label, val, set]) => (
            <select key={label} aria-label={label} className={champ} value={val} onChange={(e) => set(e.target.value)}>
              <option value="">{label === "voix A" ? "Première voix" : "Seconde voix"}</option>
              {voix.map((x) => <option key={x.id} value={x.id}>{nomDeVoix(x.id, voix)}</option>)}
            </select>
          ))}
        </div>
        <Bouton petit className="self-start" disabled={!a || !b || !texte.trim() || comparer.isPending} onClick={() => comparer.mutate()}>{comparer.isPending ? "Lecture des deux voix…" : "Comparer"}</Bouton>
        {comparer.isError && <p className="text-petit text-hermes-alarm">{message(comparer.error)}</p>}
        {r && (["a", "b"] as const).map((k) => (
          <div key={k} className="border-t border-hermes-border pt-2" data-testid={`labo-${k}`}>
            <p title={`RTF ${r[k].rtf ?? "non mesuré"}${r[k].charge_inclus ? ", chargement inclus" : ""}`}>{nomDeVoix(r[k].voix, voix)}
              <small className="ml-2 text-petit text-hermes-muted">{r[k].duree_audio_s} s de son, préparées en {r[k].generation_s} s</small></p>
            <audio controls src={`data:audio/wav;base64,${r[k].audio_base64}`} className="mt-1 h-9 w-full" />
          </div>
        ))}
      </div>
    </Repli>
  );
}

export function TestMicro() {
  const [etat, setEtat] = useState<"repos" | "ecoute" | "refuse">("repos");
  const [mesure, setMesure] = useState<MesureMicro | null>(null);
  const [transcription, setTranscription] = useState<string | null>(null);
  const [erreur, setErreur] = useState("");
  const arret = useRef<(() => void) | null>(null);
  useEffect(() => () => arret.current?.(), []);

  const lancer = async () => {
    setErreur(""); setMesure(null); setTranscription(null);
    let flux: MediaStream;
    try { flux = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch (e) { setEtat("refuse"); setErreur(message(e)); return; }
    setEtat("ecoute");
    const ctx = new AudioContext();
    const source = ctx.createMediaStreamSource(flux);
    const analyseur = ctx.createAnalyser();
    analyseur.fftSize = 2048;
    source.connect(analyseur);
    const blocs: Float32Array[] = [];
    const enregistreur = new MediaRecorder(flux);
    const morceaux: Blob[] = [];
    enregistreur.ondataavailable = (ev) => morceaux.push(ev.data);
    enregistreur.start();
    const tampon = new Float32Array(analyseur.fftSize);
    const minuteur = setInterval(() => { analyseur.getFloatTimeDomainData(tampon); blocs.push(tampon.slice()); }, 100);
    let fini = false;
    const terminer = () => {
      if (fini) return;
      fini = true;
      clearInterval(minuteur);
      flux.getTracks().forEach((t) => t.stop());   // pistes arrêtées dans tous les cas
      void ctx.close();
      arret.current = null;
      setMesure(analyserEchantillons(blocs));
      setEtat("repos");
      enregistreur.onstop = () => {
        const audio = new Blob(morceaux, { type: enregistreur.mimeType });
        void voiceClient.transcribe(audio, "test-micro.webm")
          .then((t) => setTranscription(t.texte || "(rien d'intelligible)"))
          .catch((e) => setTranscription(`transcription impossible : ${message(e)}`));
      };
      if (enregistreur.state !== "inactive") enregistreur.stop();
    };
    arret.current = terminer;
    setTimeout(terminer, 4000);
  };

  return (
    <section aria-label="Tester le micro" className="space-y-3">
      <Etiquette>Tester le micro</Etiquette>
      <p className="text-corps text-hermes-muted">Parle quatre secondes : tu verras si le niveau est bon et ce qui a été compris. Rien n&apos;est gardé.</p>
      <Bouton disabled={etat === "ecoute"} onClick={() => void lancer()}>{etat === "ecoute" ? "Parle… (4 s)" : "Tester le micro"}</Bouton>
      {etat === "refuse" && <p className="text-petit text-hermes-alarm">Micro refusé ou introuvable : {erreur}</p>}
      {mesure && (
        <div data-testid="mesure-micro">
          <p className="text-corps text-hermes-text">{LIBELLE_VERDICT[mesure.verdict]}</p>
          <p className="text-petit text-hermes-dim">
            niveau {mesure.rmsDb === null ? "non mesuré" : `${mesure.rmsDb.toFixed(1)} dBFS`} · crête {mesure.creteDb === null ? "non mesurée" : `${mesure.creteDb.toFixed(1)} dBFS`} · saturation {(mesure.saturation * 100).toFixed(1)} %
          </p>
        </div>
      )}
      {transcription !== null && <p className="text-corps text-hermes-text">Compris : « {transcription} »</p>}
    </section>
  );
}

/** Joue l'essai complet d'un moteur : présence, chargement, phrase, temps. */
export function Diagnostics({ moteurs }: { moteurs: EtatMoteur[] }) {
  const [resultats, setResultats] = useState<Record<string, DiagnosticMoteurDTO>>({});
  const lancer = useMutation({
    mutationFn: (id: string) => voiceClient.diagnostic(id),
    onSuccess: (d) => setResultats((r) => ({ ...r, [d.moteur]: d })),
  });
  return (
    <div className="mt-4 border-t border-hermes-border pt-3">
      <p className="mb-2 text-petit text-hermes-muted">Un doute ? L&apos;essai charge le moteur et lui fait dire une phrase.</p>
      <ul className="flex flex-col gap-2 text-corps">
        {moteurs.map((m) => {
          const d = resultats[m.id];
          return (
            <li key={m.id}>
              <div className="flex items-center justify-between gap-3">
                <span className="text-hermes-text">{m.nom}</span>
                <Bouton petit disabled={lancer.isPending} aria-label={`Essayer ${m.nom}`} onClick={() => lancer.mutate(m.id)}>{lancer.isPending && lancer.variables === m.id ? "Essai…" : "Essayer"}</Bouton>
              </div>
              {d && (
                <dl className="mt-1 grid grid-cols-[8rem_1fr] gap-x-2 text-petit text-hermes-dim" data-testid={`diag-${m.id}`}>
                  {Object.entries(d.etapes).map(([nom, v]) => (
                    <div key={nom} className="contents">
                      <dt>{nom.replaceAll("_", " ")}</dt>
                      <dd>{typeof v === "object" ? `${String(v.resultat).replaceAll("_", " ")}${v.detail ? ` : ${v.detail}` : ""}` : String(v)}</dd>
                    </div>
                  ))}
                </dl>
              )}
            </li>
          );
        })}
      </ul>
      {lancer.isError && <p className="mt-1 text-petit text-hermes-alarm">{message(lancer.error)}</p>}
    </div>
  );
}
