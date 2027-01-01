"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton } from "@/components/braise";
import { quotidienClient as client, type ReunionDTO } from "@/services/client";
import { quand, useVolet } from "./relies";
import st from "./quotidien.module.css";

/** 24 kbit/s en Opus : la parole reste nette, et une heure pèse 11 Mo au lieu de 58. */
const DEBIT = 24_000;
const duree = (s: number) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}` : `${Math.floor(s / 60)} min ${String(Math.floor(s % 60)).padStart(2, "0")}`);

function useMagnetophone(onFini: (audio: Blob) => void) {
  const [depuis, setDepuis] = useState<number | null>(null);
  const [erreur, setErreur] = useState("");
  const machine = useRef<MediaRecorder | null>(null);
  const [, battre] = useState(0);
  useEffect(() => {
    if (depuis === null) return;
    const t = setInterval(() => battre((n) => n + 1), 1000);
    // Fermer l'onglet perdrait la réunion : le navigateur le demande.
    const garde = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", garde);
    return () => { clearInterval(t); window.removeEventListener("beforeunload", garde); };
  }, [depuis]);
  const demarrer = async () => {
    setErreur("");
    try {
      const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
      const m = new MediaRecorder(flux, { audioBitsPerSecond: DEBIT });
      const morceaux: Blob[] = [];
      m.ondataavailable = (e) => { if (e.data.size) morceaux.push(e.data); };
      m.onstop = () => {
        flux.getTracks().forEach((t) => t.stop());
        machine.current = null;
        setDepuis(null);
        onFini(new Blob(morceaux, { type: m.mimeType }));
      };
      m.start(5000);
      machine.current = m;
      setDepuis(Date.now());
    } catch {
      setErreur("Le micro n'est pas accessible : autorise-le pour Hermes OS dans le navigateur.");
    }
  };
  return { depuis, erreur, demarrer, arreter: () => machine.current?.stop() };
}

function Compte({ r, faire }: { r: ReunionDTO; faire: (f: () => Promise<unknown>) => void }) {
  const [poses, setPoses] = useState<Set<number>>(new Set());
  const [complet, setComplet] = useState(false);
  const texte = useQuery({ queryKey: ["reunion", r.id], queryFn: () => client.ouvrirReunion(r.id), enabled: complet, staleTime: Infinity });
  const c = r.compte_rendu;
  const etat = r.etat === "transcription" ? (r.part ? `Transcription, ${Math.round(r.part * 100)} %` : "Transcription en attente")
    : r.etat === "resume" ? "Le modèle rédige le compte rendu" : r.etat === "arrete" ? r.erreur : "";
  return (
    <li className={st.papier}>
      <div className={st.evenement}>
        <span className="min-w-0 flex-1">{r.titre || "Réunion"}<small className={st.note}> · {quand(r.le)}{r.duree ? ` · ${duree(r.duree)}` : ""}</small></span>
        <button className={st.croix} aria-label={`Supprimer ${r.titre || "la réunion"}`} onClick={() => {
          if (window.confirm("Supprimer ce compte rendu et sa transcription ? C'est définitif.")) faire(() => client.retirerReunion(r.id));
        }}>×</button>
      </div>
      {etat ? <p role="status" className={st.note} style={r.etat === "arrete" ? { color: "var(--alarm)" } : undefined}>{etat}</p> : null}
      {r.etat === "arrete" ? <div className={st.ajout}><Bouton onClick={() => faire(() => client.relancerReunion(r.id))}>Relancer</Bouton></div> : null}
      {c ? (
        <div className={st.relie}>
          <p>{c.resume}</p>
          {([["Points abordés", c.points], ["Décisions", c.decisions]] as const).map(([titre, liste]) => (liste.length ? (
            <section key={titre} aria-label={titre}><h3 className={st.note}>{titre}</h3><ul className="list-disc pl-5">{liste.map((x) => <li key={x}>{x}</li>)}</ul></section>
          ) : null))}
          {c.actions.length ? (
            <section aria-label="Actions">
              <h3 className={st.note}>Actions</h3>
              <ul>{c.actions.map((a, i) => (
                <li key={`${i}${a.quoi}`} className={st.appareil}>
                  <span>{a.quoi}<small className={st.note}>{a.qui ? ` · ${a.qui}` : ""}{a.quand ? ` · ${a.quand}` : ""}</small></span>
                  {a.echeance ? (
                    <Bouton disabled={poses.has(i)} onClick={() => faire(async () => { await client.rappel({ texte: a.quoi, echeance: a.echeance! }); setPoses((p) => new Set(p).add(i)); })}>
                      {poses.has(i) ? "Rappel posé" : `Me le rappeler ${quand(a.echeance)}`}
                    </Bouton>
                  ) : null}
                </li>
              ))}</ul>
            </section>
          ) : null}
        </div>
      ) : null}
      {r.duree ? (
        <div>
          <button type="button" className={`${st.note} underline-offset-4 hover:underline`} aria-expanded={complet} onClick={() => setComplet((x) => !x)}>
            {complet ? "Replier la transcription" : "Lire la transcription"}
          </button>
          {complet ? <p className={st.corps}>{texte.error ? texte.error.message : texte.data?.texte ?? "Lecture…"}</p> : null}
        </div>
      ) : null}
    </li>
  );
}

export function Reunions() {
  const { d, faire, occupe, alerte } = useVolet("reunions", client.reunions, "",
    (x) => (x?.reunions.some((r) => r.etat === "transcription" || r.etat === "resume") ? 2500 : false));
  const [titre, setTitre] = useState("");
  const [perdu, setPerdu] = useState<Blob | null>(null);
  const envoyer = (audio: Blob, nom: string) => faire(async () => {
    try { await client.deposerReunion(audio, nom, titre); setTitre(""); setPerdu(null); } catch (e) { setPerdu(audio); throw e; }
  });
  const m = useMagnetophone((audio) => envoyer(audio, audio.type.includes("mp4") ? "reunion.mp4" : audio.type.includes("ogg") ? "reunion.ogg" : "reunion.webm"));
  return (
    <div className={st.relie}>
      <p className={st.note}>Préviens les participants avant d&apos;enregistrer. Tout se passe sur cet ordinateur, et le son est effacé dès qu&apos;il est transcrit.</p>
      <div className={st.ajout}>
        <input className="b-champ" aria-label="Titre de la réunion" placeholder="Titre (facultatif)" value={titre} onChange={(e) => setTitre(e.target.value)} style={{ flex: "1 1 180px" }} />
        {m.depuis === null ? <Bouton variante="p" disabled={occupe} onClick={() => void m.demarrer()}>Enregistrer</Bouton>
          : <Bouton variante="p" onClick={m.arreter}>Arrêter, {duree((Date.now() - m.depuis) / 1000)}</Bouton>}
        <label className="b-bouton" style={{ cursor: "pointer" }}>
          {occupe ? "Envoi…" : "Choisir un fichier"}
          <input type="file" accept="audio/*,video/mp4,video/webm" className="sr-only" disabled={occupe || m.depuis !== null}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) envoyer(f, f.name); e.target.value = ""; }} />
        </label>
      </div>
      {m.erreur ? <p role="alert" className="text-sm" style={{ color: "var(--alarm)" }}>{m.erreur}</p> : null}
      {alerte}
      {perdu ? <div className={st.ajout}><Bouton onClick={() => envoyer(perdu, "reunion.webm")}>Renvoyer l&apos;enregistrement</Bouton></div> : null}
      <ul>{d?.reunions.map((r) => <Compte key={r.id} r={r} faire={faire} />)}</ul>
    </div>
  );
}

export function Dossiers() {
  const { d, faire, faireAsync, occupe, alerte } = useVolet("dossiers", client.dossiers, "", () => 20_000);
  const [chemin, setChemin] = useState("");
  const [factures, setFactures] = useState(true);
  const [dejaLa, setDejaLa] = useState(false);
  return (
    <div className={st.relie}>
      <p className={st.note}>Un PDF, une photo ou un texte déposé là est lu dans la minute : tu peux ensuite poser une question dessus dans le chat. Hermes n&apos;y déplace et n&apos;y efface rien.</p>
      {d?.dossiers.map((x) => (
        <div key={x.id}>
          <div className={st.evenement}>
            <span className="min-w-0 flex-1 break-all">{x.chemin}<small className={st.note}> · {x.present ? `${x.lus} lus` : "introuvable"}{x.factures ? " · factures rangées" : ""}</small></span>
            <button className={st.croix} aria-label={`Ne plus surveiller ${x.chemin}`} onClick={() => faire(() => client.cesserDeSurveiller(x.id))}>×</button>
          </div>
          {x.rates.map((r) => <p key={r.nom} className={st.note} style={{ color: "var(--alarm)" }}>{r.nom} : {r.raison}</p>)}
        </div>
      ))}
      {alerte}
      <form aria-label="Surveiller un dossier" className={st.relier} onSubmit={(e) => {
        e.preventDefault();
        if (chemin.trim()) void faireAsync(() => client.surveiller({ chemin, factures, deja_la: dejaLa })).then(() => setChemin("")).catch(() => undefined);
      }}>
        <label className={st.champ}><span>Dossier</span>
          <input className="b-champ" placeholder="Chemin complet du dossier" value={chemin} onChange={(e) => setChemin(e.target.value)} /></label>
        <label className={st.article}><input type="checkbox" checked={factures} onChange={(e) => setFactures(e.target.checked)} /><span>Ranger les factures dans Papiers</span></label>
        <label className={st.article}><input type="checkbox" checked={dejaLa} onChange={(e) => setDejaLa(e.target.checked)} /><span>Lire aussi ce qui s&apos;y trouve déjà</span></label>
        <Bouton type="submit" disabled={!chemin.trim() || occupe}>Surveiller ce dossier</Bouton>
      </form>
    </div>
  );
}
