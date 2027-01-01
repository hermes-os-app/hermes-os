"use client";

/** Les processus de l'agent : pont ACP (sessions vivantes, interruption),
 *  gateway des routines, application native, tableau de bord web.
 *
 *  Hermes Agent possède la surface interactive ; Hermes OS n'exécute aucune
 *  seconde boucle d'outils par-dessus. L'application native est mono-instance :
 *  si une fenêtre est déjà ouverte, « Démarrer » lui transmet la demande et se
 *  termine aussitôt — l'unité repasse à « inactive » en quelques centaines de
 *  ms. Ce n'est pas un échec. */
import { useCallback, useEffect, useState } from "react";
import { Bouton } from "@/components/braise";
import { useRuntimeServiceAction, useRuntimeServices } from "@/hooks/use-runtime-services";
import { interruptAgentSession, listLiveAgentSessions, type LiveAgentSession } from "@/services/agent-control-client";
import type { RuntimeServiceAction, RuntimeServiceDTO } from "@/services/runtime-services-client";
import { pluriel } from "@/lib/noms";
import { CLASSE_CHAMP, Replie, messageErreur } from "./garde-ui";

const URL_DASHBOARD = process.env.NEXT_PUBLIC_HERMES_AGENT_DASHBOARD_URL ?? "http://127.0.0.1:9119";
const URL_CHAT = `${URL_DASHBOARD.replace(/\/$/, "")}/chat`;

export function Processus() {
  return (
    <div>
      <CycleDeVie id="hermes_agent_desktop" titre="Application Hermes Agent" texte="Sa fenêtre sur ce bureau. Si elle est déjà ouverte, elle passe devant." />
      <CycleDeVie id="hermes_agent" titre="Page web de l'agent" texte="Une fois démarrée, elle s'affiche ici." ouvrir={URL_CHAT} />
      <PontAcp />
      <CadreDashboard />
    </div>
  );
}

function Ligne({ titre, etat, vif, texte, droite, sousTexte }: { titre: string; etat: string; vif?: boolean; texte: React.ReactNode; droite?: React.ReactNode; sousTexte?: string }) {
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-[var(--line)] py-3 first:border-t-0" title={sousTexte}>
      <div className="min-w-[220px] flex-1">
        <b className="text-lu font-medium text-hermes-text-bright">{titre}</b>{" "}
        <span className={`text-corps ${vif ? "text-[var(--ember)]" : "text-hermes-muted"}`}>{etat}</span>
        <p className="text-corps text-hermes-muted">{texte}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">{droite}</div>
    </div>
  );
}

/** Le pont ACP : les sessions vivantes du registre de Hermes OS, et l'interruption
 *  par clé. Un succès signifie que `session/cancel` a été envoyé, pas que le tour est terminé. */
function PontAcp() {
  const [sessions, setSessions] = useState<LiveAgentSession[]>([]);
  const [disponible, setDisponible] = useState(true);
  const [erreurSessions, setErreurSessions] = useState("");
  const [chargement, setChargement] = useState(false);
  const [cle, setCle] = useState("");
  const [issue, setIssue] = useState<{ ton: "ok" | "info" | "a"; texte: string } | null>(null);
  const [envoi, setEnvoi] = useState(false);

  const rafraichir = useCallback(async () => {
    setChargement(true);
    try {
      const r = await listLiveAgentSessions();
      setDisponible(r.disponible); setErreurSessions(r.erreur ?? ""); setSessions(r.sessions);
    } catch (e) {
      setDisponible(false); setErreurSessions(messageErreur(e)); setSessions([]);
    } finally { setChargement(false); }
  }, []);

  useEffect(() => {
    void rafraichir();
    const t = window.setInterval(() => { void rafraichir(); }, 3000);
    return () => window.clearInterval(t);
  }, [rafraichir]);

  async function interrompre(k?: string) {
    const cible = (k ?? cle).trim();
    if (!cible) { setIssue({ ton: "info", texte: "Il manque l'identifiant : projet:<id> ou mission:<id>." }); return; }
    setCle(cible); setEnvoi(true); setIssue(null);
    try {
      const r = await interruptAgentSession(cible);
      setIssue(r.applique ? { ton: "ok", texte: "L'agent a reçu la demande d'arrêt." } : { ton: "info", texte: r.erreur ?? "Rien ne tourne sous cet identifiant." });
      void rafraichir();
    } catch (e) {
      setIssue({ ton: "a", texte: messageErreur(e) });
    } finally { setEnvoi(false); }
  }

  return (
    <div className="border-t border-[var(--line)] py-3">
      <b className="text-lu font-medium text-hermes-text-bright">Travail en cours de l&apos;agent</b>{" "}
      <span className={`text-corps ${sessions.length > 0 ? "text-[var(--ember)]" : "text-hermes-muted"}`}>{disponible ? (sessions.length ? pluriel(sessions.length, "travail", "travaux") : "aucun") : "illisible"}</span>
      {!disponible ? <p className="mt-1 text-corps text-[var(--alarm)]">Travaux illisibles : {erreurSessions}</p> : null}
      <ul>
        {sessions.map((s) => (
          <li key={s.cle} className="flex flex-wrap items-center gap-3 py-2 text-corps">
            <span className="min-w-0 flex-1 break-all text-hermes-text">{s.cle}</span>
            <span className="text-hermes-muted">{pluriel(s.tours, "échange")}, silencieux depuis {Math.round(s.inactivite_s)} s</span>
            <Bouton petit variante="a" disabled={envoi} aria-label={`Interrompre ${s.cle}`} onClick={() => void interrompre(s.cle)}>Interrompre</Bouton>
          </li>
        ))}
      </ul>
      {issue ? <p role="status" className={`mt-1.5 text-corps ${issue.ton === "a" ? "text-[var(--alarm)]" : issue.ton === "ok" ? "text-[var(--ok)]" : "text-hermes-muted"}`}>{issue.texte}</p> : null}
      <Replie titre="Interrompre par identifiant" resume="si le travail n'apparaît pas">
        <div className="flex flex-wrap gap-2">
          <input value={cle} onChange={(e) => { setCle(e.target.value); setIssue(null); }} placeholder="projet:<id> ou mission:<id>"
            aria-label="Identifiant du travail à interrompre" className={`${CLASSE_CHAMP} min-w-[200px] flex-1`} />
          <Bouton disabled={envoi} onClick={() => void interrompre()}>{envoi ? "Envoi…" : "Interrompre"}</Bouton>
          <Bouton variante="f" onClick={() => void rafraichir()} disabled={chargement}>Relire</Bouton>
        </div>
      </Replie>
    </div>
  );
}

function useService(id: RuntimeServiceDTO["id"]) {
  const { data, isLoading, isError } = useRuntimeServices();
  return { service: data?.services.find((s) => s.id === id), isLoading, isError };
}

function CycleDeVie({ id, titre, texte, ouvrir }: { id: RuntimeServiceDTO["id"]; titre: string; texte: string; ouvrir?: string }) {
  const { service, isLoading, isError } = useService(id);
  const action = useRuntimeServiceAction();
  const [message, setMessage] = useState<string | null>(null);
  const actif = service?.active ?? false;
  // Rien à démarrer sur ce PC : un bouton gris sans un mot laissait chercher la panne (2026-12-28).
  const absente = service?.load_state === "not-found";
  const lancer = (a: RuntimeServiceAction) => {
    setMessage(null);
    action.mutate({ serviceId: id, action: a }, {
      onSuccess: (r) => setMessage(r.ok ? "C'est parti." : r.service.error ?? "Demande envoyée, mais l'état n'a pas encore changé."),
      onError: (e) => setMessage(messageErreur(e)),
    });
  };
  const etat = isLoading ? "lecture…" : isError || !service ? "état illisible"
    : actif ? "ouverte" : absente ? "pas installée" : service.active_state === "inactive" ? "fermée" : service.active_state === "failed" ? "en panne" : "un instant…";
  const bloque = action.isPending || !service?.controllable;
  return (
    <Ligne titre={titre} etat={etat} vif={actif} sousTexte={service ? `${service.unit}${service.main_pid ? ` · processus ${service.main_pid}` : ""}` : undefined}
      texte={<>{absente ? "Facultative. Le Dialogue et l'Atelier parlent déjà au même agent." : texte}{message ? <span role="status" className="mt-1 block text-hermes-text-bright">{message}</span> : null}</>}
      droite={actif ? (
        <>
          {ouvrir ? <a href={ouvrir} target="_blank" rel="noreferrer" className="b-bouton">Ouvrir à part</a> : null}
          <Bouton variante="f" disabled={bloque} aria-label={`Redémarrer ${titre}`} onClick={() => lancer("restart")}>Redémarrer</Bouton>
          <Bouton variante="f" disabled={bloque} aria-label={`Arrêter ${titre}`} onClick={() => lancer("stop")}>Arrêter</Bouton>
        </>
      ) : absente ? null : <Bouton disabled={bloque} aria-label={`Démarrer ${titre}`} onClick={() => lancer("start")}>Démarrer</Bouton>} />
  );
}

/** Le tableau de bord de l'agent, intégré quand il tourne. Fond du thème, pas de noir pur. */
function CadreDashboard() {
  const { service } = useService("hermes_agent");
  const [chargee, setChargee] = useState(false);
  if (!service?.active) return null;
  return (
    <div className="relative mt-4 h-[70vh] min-h-[360px] border border-[var(--line)] bg-hermes-bg-deep" data-testid="cadre-dashboard">
      {!chargee ? <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-hermes-bg-deep text-corps text-hermes-muted">Ouverture de la page de l&apos;agent…</div> : null}
      <iframe title="Page web de Hermes Agent" src={URL_CHAT} onLoad={() => setChargee(true)} className="h-full w-full border-0"
        referrerPolicy="no-referrer" allow="clipboard-read; clipboard-write" />
    </div>
  );
}
