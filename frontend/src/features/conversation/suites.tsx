"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, FileText, Repeat, X } from "lucide-react";
import {
  assistantClient, raisonDuRefus,
  type CapturePreuve, type LigneAbsence, type TravailDuChat,
} from "@/services/api/assistant";
import { MarkdownMessage } from "./markdown-message";
import { PropositionsDeCorrection } from "./propositions-correction";
import { RailPanel } from "./rail-primitives";
import { statutDe } from "@/services/erreur-api";

/** Ce que le chat fait à côté du fil : ses travaux, son document, ses corrections, ses preuves. */

const NOMS: Record<LigneAbsence["genre"], string> = {
  fond: "En arrière-plan", objectif: "Objectif", repete: "Répété", surveille: "Surveillé", relecture: "Relecture",
  reponse: "Réponse", atelier: "Atelier",
};

const heureCourte = (s: number) => new Date(s * 1000).toLocaleString("fr-FR",
  new Date(s * 1000).toDateString() === new Date().toDateString() ? { hour: "2-digit", minute: "2-digit" }
    : { weekday: "short", hour: "2-digit", minute: "2-digit" });

export function direTravail(t: TravailDuChat, attendLaCarte: boolean): string {
  if (t.statut === "en_cours") return t.genre === "objectif" ? `en cours, tour ${(t.essais ?? 0) + 1} sur ${t.essais_max}` : "en cours";
  if (t.statut === "en_attente") return attendLaCarte ? "attend que la carte soit libre" : "part dès que le chat a fini de répondre";
  if (t.statut === "planifie") {
    if (t.genre === "surveille") return t.raison ? `nouvel essai prévu : ${t.raison}` : "surveille";
    return t.prochain ? `prochain passage ${heureCourte(t.prochain)}` : "programmé";
  }
  if (t.statut === "arrete") return t.raison || "arrêté";
  return t.raison || (t.statut === "fini" ? "fini" : "en échec");
}

const OUVERTS = new Set(["en_attente", "en_cours", "planifie"]);

export function useTravaux(sessionId: string) {
  return useQuery({
    queryKey: ["assistant", "travaux", sessionId],
    queryFn: () => assistantClient.travaux(sessionId),
    enabled: !!sessionId,
    refetchInterval: (q) => (q.state.data?.travaux.some((t) => OUVERTS.has(t.statut)) ? 5000 : 30000),
  });
}

export function PanneauTravaux({ sessionId, onOuvrir }: { sessionId: string; onOuvrir: (id: string) => void }) {
  const { data } = useTravaux(sessionId);
  const client = useQueryClient();
  const [erreur, setErreur] = useState("");
  const vus = (data?.travaux ?? []).filter((t) => OUVERTS.has(t.statut) || Date.now() / 1000 - t.modifie < 86400).slice(0, 6);
  if (!vus.length) return null;
  const arreter = (id: string) => {
    setErreur("");
    assistantClient.arreter(id).catch((e) => setErreur(raisonDuRefus(e)))
      .finally(() => void client.invalidateQueries({ queryKey: ["assistant", "travaux"] }));
  };
  return (
    <RailPanel title="Ce qui continue à côté" icon={<Repeat size={14} />}>
      <ul className="space-y-3">
        {vus.map((t) => (
          <li key={t.id} className="text-petit">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-hermes-muted">{NOMS[t.genre]}</span>
              {OUVERTS.has(t.statut) && (
                <button type="button" onClick={() => arreter(t.id)} className="text-hermes-dim hover:text-hermes-red">Arrêter</button>
              )}
            </div>
            <p className="line-clamp-2 text-corps text-hermes-text">{t.genre === "relecture" ? "Relire la dernière réponse sans la croire" : t.texte}</p>
            <p className={t.statut === "echec" ? "text-hermes-amber" : "text-hermes-dim"}>
              {direTravail(t, !!data?.attend_la_carte)}
              {t.fille && t.fille !== sessionId && (
                <button type="button" onClick={() => onOuvrir(t.fille!)} className="ml-2 text-hermes-cyan hover:underline">Ouvrir</button>
              )}
            </p>
          </li>
        ))}
      </ul>
      {erreur && <p className="mt-2 text-petit text-hermes-red">{erreur}</p>}
    </RailPanel>
  );
}

const CLE_VISITE = "hermes:chat:derniere-visite";
const ABSENCE_MIN_S = 30 * 60;

/** Lu une fois à l'ouverture. La visite se note tant que la page est visible : un onglet oublié n'est pas une présence. */
export function PendantTonAbsence({ onOuvrir }: { onOuvrir: (id: string) => void }) {
  const [lignes, setLignes] = useState<LigneAbsence[]>([]);
  useEffect(() => {
    const noter = () => { if (document.visibilityState === "visible") localStorage.setItem(CLE_VISITE, String(Math.floor(Date.now() / 1000))); };
    const relever = () => {
      const avant = Number(localStorage.getItem(CLE_VISITE) || 0);
      noter();
      if (avant && Date.now() / 1000 - avant > ABSENCE_MIN_S) {
        assistantClient.absence(avant).then((r) => setLignes(r.lignes)).catch(() => {});
      }
    };
    relever();
    const minuteur = window.setInterval(noter, 60_000);
    const retour = () => { if (document.visibilityState === "visible") relever(); };
    document.addEventListener("visibilitychange", retour);
    return () => { window.clearInterval(minuteur); document.removeEventListener("visibilitychange", retour); };
  }, []);
  if (!lignes.length) return null;
  return (
    <section aria-label="Pendant ton absence" className="mx-auto mt-3 w-full max-w-5xl rounded-xl border border-hermes-border bg-hermes-surface p-4">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="text-corps font-semibold text-hermes-text-bright">Pendant ton absence</h2>
        <button type="button" onClick={() => setLignes([])} className="text-petit text-hermes-dim hover:text-hermes-text">J&apos;ai vu</button>
      </div>
      <ul className="space-y-2">
        {lignes.slice(0, 5).map((l, i) => (
          <li key={i} className="flex items-baseline gap-3 text-corps">
            <span className="w-28 shrink-0 text-petit text-hermes-muted">{NOMS[l.genre]}</span>
            <span className="min-w-0 flex-1">
              {l.session_id
                ? <button type="button" onClick={() => onOuvrir(l.session_id!)} className="text-left text-hermes-text hover:text-hermes-cyan">{l.titre}</button>
                : <a href="#factory" className="text-hermes-text hover:text-hermes-cyan">{l.titre}</a>}
              {l.statut !== "fini" && l.detail && <span className="block text-petit text-hermes-amber">{l.detail}</span>}
            </span>
            <span className="shrink-0 text-petit text-hermes-dim">{l.statut === "fini" ? "fini" : l.statut === "attend" ? "t'attend" : "arrêté"} · {heureCourte(l.a)}</span>
          </li>
        ))}
      </ul>
      {lignes.length > 5 && <p className="mt-2 text-petit text-hermes-dim">et {lignes.length - 5} autre{lignes.length > 6 ? "s" : ""}</p>}
    </section>
  );
}

/** Retenir une correction : la phrase se relit et se reformule avant d'être gardée. */
export function RetenirCorrection({ sessionId, texte, onFermer }: { sessionId: string; texte: string; onFermer: () => void }) {
  const [valeur, setValeur] = useState(texte.slice(0, 300));
  const [portee, setPortee] = useState<"partout" | "projet">("partout");
  const [erreur, setErreur] = useState("");
  const client = useQueryClient();
  const garder = () => {
    assistantClient.retenir(valeur, portee, sessionId)
      .then(() => { void client.invalidateQueries({ queryKey: ["assistant", "corrections"] }); onFermer(); })
      .catch((e) => setErreur(raisonDuRefus(e)));
  };
  return (
    <form aria-label="Retenir une correction" className="mb-2 rounded-lg border border-hermes-border bg-hermes-surface px-4 py-3"
      onSubmit={(e) => { e.preventDefault(); garder(); }}>
      <label className="block text-petit text-hermes-muted" htmlFor="correction">Ce qu&apos;il ne faut plus avoir à redire</label>
      <input id="correction" autoFocus value={valeur} maxLength={300} onChange={(e) => setValeur(e.target.value)}
        placeholder="Réponds toujours avec l'action en premier" className="mt-1 w-full border-b border-hermes-border bg-transparent py-1 text-corps text-hermes-text outline-none focus:border-hermes-cyan" />
      <div className="mt-3 flex flex-wrap items-center gap-3 text-petit">
        <select value={portee} onChange={(e) => setPortee(e.target.value as "partout" | "projet")} aria-label="Où elle s'applique"
          className="border border-hermes-border bg-hermes-bg-deep px-2 py-1 text-hermes-text">
          <option value="partout">Dans toutes les conversations</option>
          <option value="projet">Dans ce projet</option>
        </select>
        <button type="submit" disabled={!valeur.trim()} className="b-bouton p">Retenir</button>
        <button type="button" onClick={onFermer} className="text-hermes-dim hover:text-hermes-text">Annuler</button>
      </div>
      {erreur && <p className="mt-2 text-petit text-hermes-red">{erreur}</p>}
    </form>
  );
}

export function PanneauCorrections({ sessionId }: { sessionId: string }) {
  const client = useQueryClient();
  const cle = ["assistant", "corrections", sessionId];
  const { data } = useQuery({ queryKey: cle, queryFn: () => assistantClient.corrections(sessionId), enabled: !!sessionId });
  return (
    <>
      <PropositionsDeCorrection propositions={data?.propositions ?? []} />
      {data?.corrections.length ? (
        <ul className="space-y-2 text-petit">
          {data.corrections.map((c) => (
            <li key={c.id} className="flex items-start gap-2">
              <span className="min-w-0 flex-1 text-hermes-text">{c.texte}{c.projet_id && <span className="text-hermes-dim"> · ce projet</span>}</span>
              <button type="button" className="text-hermes-dim hover:text-hermes-red" aria-label={`Oublier : ${c.texte}`}
                onClick={() => void assistantClient.oublier(c.id).finally(() => client.invalidateQueries({ queryKey: ["assistant", "corrections"] }))}>Oublier</button>
            </li>
          ))}
        </ul>
      ) : <p className="text-petit text-hermes-dim">Aucune. Tape /corrige pour en retenir une.</p>}
    </>
  );
}

const DELAI_ECRITURE_MS = 900;

/** Le document tenu à deux. L'agent l'a changé pendant qu'on tapait : on montre les deux, on n'écrase personne. */
export function DocumentVivant({ sessionId, onFermer }: { sessionId: string; onFermer: () => void }) {
  const [contenu, setContenu] = useState("");
  const [version, setVersion] = useState("");
  const [etat, setEtat] = useState<"lecture" | "a_jour" | "ecriture" | "conflit" | "erreur">("lecture");
  const [autre, setAutre] = useState<{ contenu: string; version: string } | null>(null);
  const [apercu, setApercu] = useState(false);
  const [erreur, setErreur] = useState("");
  const sale = useRef(false);

  const relire = useCallback(async () => {
    const d = await assistantClient.document(sessionId);
    if (sale.current) return;
    setContenu(d.contenu); setVersion(d.version); setEtat("a_jour");
  }, [sessionId]);

  useEffect(() => {
    const lire = () => void relire().catch((e) => { setErreur(raisonDuRefus(e)); setEtat("erreur"); });
    lire();
    const minuteur = window.setInterval(lire, 4000);
    return () => window.clearInterval(minuteur);
  }, [relire]);

  useEffect(() => {
    if (!sale.current || autre) return;
    const minuteur = window.setTimeout(() => {
      const envoye = contenu;
      assistantClient.ecrireDocument(sessionId, envoye, version).then((d) => {
        setVersion(d.version);
        setContenu((c) => { if (c === envoye) { sale.current = false; setEtat("a_jour"); } return c; });
      }).catch(async (e) => {
        if (statutDe(e) !== 409) { setErreur(raisonDuRefus(e)); setEtat("erreur"); return; }
        setAutre(await assistantClient.document(sessionId)); setEtat("conflit");
      });
    }, DELAI_ECRITURE_MS);
    return () => window.clearTimeout(minuteur);
  }, [contenu, version, sessionId, autre]);

  const trancher = (garderLeMien: boolean) => {
    if (!autre) return;
    setVersion(autre.version);
    if (!garderLeMien) { sale.current = false; setContenu(autre.contenu); setEtat("a_jour"); } else setEtat("ecriture");
    setAutre(null);
  };

  return (
    <aside aria-label="Document" className="fixed inset-0 z-40 flex flex-col border-l border-hermes-border bg-hermes-bg-deep p-4 lg:static lg:z-auto lg:w-[min(44vw,680px)]">
      <div className="mb-3 flex items-center gap-3">
        <FileText size={15} className="text-hermes-muted" aria-hidden />
        <h2 className="flex-1 text-corps font-semibold text-hermes-text-bright">Document</h2>
        <span className="text-petit text-hermes-dim" aria-live="polite">
          {etat === "a_jour" ? "enregistré" : etat === "ecriture" ? "enregistrement…" : etat === "lecture" ? "ouverture…" : etat === "conflit" ? "deux versions" : erreur}
        </span>
        <button type="button" onClick={() => setApercu((v) => !v)} className="text-petit text-hermes-cyan hover:underline">{apercu ? "Écrire" : "Lire"}</button>
        <button type="button" onClick={onFermer} aria-label="Fermer le document" className="text-hermes-dim hover:text-hermes-text"><X size={15} /></button>
      </div>
      {autre && (
        <div role="alert" className="mb-3 rounded-lg border border-hermes-amber/40 px-3 py-2 text-petit text-hermes-text">
          Hermes a changé le document pendant que tu écrivais.
          <div className="mt-2 flex gap-3">
            <button type="button" onClick={() => trancher(true)} className="text-hermes-cyan hover:underline">Garder ma version</button>
            <button type="button" onClick={() => trancher(false)} className="text-hermes-cyan hover:underline">Prendre la sienne</button>
          </div>
          <details className="mt-2"><summary className="cursor-pointer text-hermes-muted">Voir la sienne</summary>
            <pre className="mt-1 max-h-60 overflow-auto whitespace-pre-wrap">{autre.contenu}</pre></details>
        </div>
      )}
      {apercu ? <div className="min-h-0 flex-1 overflow-y-auto"><MarkdownMessage content={contenu || "*Document vide.*"} /></div> : (
        <textarea aria-label="Contenu du document" value={contenu} disabled={etat === "lecture"}
          onChange={(e) => { sale.current = true; setEtat("ecriture"); setContenu(e.target.value); }}
          placeholder="Écris ici, ou demande à Hermes de rédiger : vous travaillez sur le même texte."
          className="min-h-0 flex-1 resize-none rounded-lg border border-hermes-border bg-transparent p-3 text-corps leading-relaxed text-hermes-text outline-none focus:border-hermes-cyan" />
      )}
    </aside>
  );
}

/** Les pages touchées, photographiées sur le disque : ce que l'agent dit avoir fait, tel qu'on le verrait. */
export function PreuveEnImage({ sessionId }: { sessionId: string }) {
  const [etat, setEtat] = useState<"repos" | "prise" | "faite" | "erreur">("repos");
  const [captures, setCaptures] = useState<CapturePreuve[]>([]);
  const [erreur, setErreur] = useState("");
  const prendre = () => {
    setEtat("prise");
    assistantClient.photographier(sessionId).then((r) => { setCaptures(r.captures); setEtat("faite"); })
      .catch((e) => { setErreur(raisonDuRefus(e)); setEtat("erreur"); });
  };
  return (
    <div className="mt-2">
      <button type="button" onClick={prendre} disabled={etat === "prise"} className="flex items-center gap-1.5 text-petit text-hermes-cyan hover:underline disabled:text-hermes-dim">
        <Camera size={13} aria-hidden />{etat === "prise" ? "Ouverture des pages…" : etat === "faite" ? "Reprendre les images" : "Voir en image"}
      </button>
      {etat === "erreur" && <p className="mt-1 text-petit text-hermes-amber">{erreur}</p>}
      {captures.length > 0 && (
        <div className="mt-2 flex gap-3 overflow-x-auto pb-2">
          {captures.map((c) => (
            <a key={c.nom} href={assistantClient.urlPreuve(sessionId, c)} target="_blank" rel="noopener noreferrer" className="shrink-0">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={assistantClient.urlPreuve(sessionId, c)} alt={`${c.page}, vue ${c.vue}`} className="h-56 rounded-lg border border-hermes-border" />
              <span className="mt-1 block text-petit text-hermes-dim">{c.page} · {c.vue}</span>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

const EXTENSION_WEB = /\.(html?|css|js|mjs)$/i;
export const toucheUnePage = (l?: { crees: unknown[]; modifies: unknown[] } | null) =>
  !!l && [...l.crees, ...l.modifies].some((f) => EXTENSION_WEB.test(String(f)));
