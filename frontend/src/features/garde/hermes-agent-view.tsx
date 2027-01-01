"use client";

/** Garde › Hermes Agent : ses routines d'abord, puis sa version, sa sauvegarde et son arrêt d'urgence. Ce qui sert rarement
 *  (processus, sessions, contrôles, pont) est replié. Hermes Agent est le cerveau ; Hermes OS n'exécute aucune boucle
 *  d'outils à sa place. */
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bouton, EnTete } from "@/components/braise";
import { useApprovals, useBriefing, useGesteRoutine, useRoutines } from "@/hooks/use-api";
import { bridgeClient, type RoutineDTO, type RoutineGesteDTO } from "@/services/client";
import { outilsAgentClient } from "@/services/outils-agent-client";
import { BridgeCapabilities } from "@/features/runtime/bridge-capabilities";
import { Audit, ApprobationsSuggerees, ArretUrgence, CePorteLAgent, RecetteProjet, Sauvegarde, Version } from "./agent-outils";
import { EchecsOutils } from "./echecs-outils";
import { PoidsDuDepart } from "./poids-du-depart";
import { MODELES_ROUTINE, type ModeleRoutine } from "./modeles-routine";
import { Cerveau } from "./agent-cerveau";
import { Processus } from "./agent-processus";
import {
  empreinteDeRoutine, empreinteLisible, friseDeVie, positionMaintenant, type RepereFrise,
} from "./garde-logique";
import { CHOIX_JOURS, cronDe, horaireLisible, nomResultat } from "./garde-noms";
import { CLASSE_CHAMP, Chargement, Erreur, Puce, Replie, Vide, messageErreur, quand, useEtroit } from "./garde-ui";

export function HermesAgentView() {
  const routines = useRoutines();
  const t = routines.data?.ticker;
  return (
    <div className="grid min-w-0 gap-10 xl:grid-cols-[minmax(0,1fr)_400px]">
      <div className="min-w-0">
        <EnTete titre="Routines" />
        <p className="mt-2 text-corps text-hermes-muted" data-testid="ticker">
          {routines.isPending ? "Lecture des routines…" : routines.isError || !t ? "Routines illisibles." : (
            <>
              <span className={t.actif ? "" : "text-[var(--alarm)]"}>{t.actif ? "Les routines partent à l'heure prévue" : "Les routines ne partent plus"}</span>
              {t.dernier_passage ? `, dernier contrôle le ${quand(t.dernier_passage)}.` : "."}
              {t.erreur ? <span className="text-[var(--alarm)]"> {t.erreur}</span> : null}
            </>
          )}
        </p>
        <Routines />
        <CeQuiSEstPasse />
        <div className="mt-6">
          <Replie titre="Fenêtres et processus" auTelephone><Processus /></Replie>
          <Cerveau />
          <Replie titre="Ce que le pont sait faire" resume="détail technique"><BridgeCapabilities /></Replie>
        </div>
      </div>

      <div className="min-w-0 pb-6 xl:border-l xl:border-[var(--line)] xl:pl-8">
        <Version />
        <Sauvegarde />
        <ArretUrgence />
        <EchecsOutils />
        <PoidsDuDepart />
        <Replie titre="Contrôles de l'agent" auTelephone resume="audit, suggestions, recette">
          <Audit />
          <ApprobationsSuggerees />
          <RecetteProjet />
          <CePorteLAgent />
        </Replie>
      </div>
    </div>
  );
}

/* ── Ce qui s'est passé : hier 00:00 → demain 12:00 ─────────────────── */

/** Une frise à l'écran large ; une liste au téléphone, où soixante heures sur 350 px empilaient les étiquettes. */
function CeQuiSEstPasse() {
  const etroit = useEtroit();
  return (
    <section className="mt-8">
      <h3 className="text-[17px] font-semibold text-hermes-text-bright">Hier, aujourd&apos;hui, demain</h3>
      {etroit ? <ListeDeVie /> : <Frise />}
    </section>
  );
}

const PISTES: { id: RepereFrise["piste"]; nom: string; haut: number }[] = [
  { id: "passages", nom: "Passages", haut: 24 },
  { id: "accords", nom: "Accords", haut: 50 },
  { id: "entretien", nom: "Entretien", haut: 76 },
];

function useReperes() {
  const routines = useRoutines();
  const approbations = useApprovals();
  const sauvegarde = useQuery({ queryKey: ["agent", "sauvegarde"], queryFn: outilsAgentClient.sauvegardeEtat });
  const maintenant = useMemo(() => new Date(), [routines.dataUpdatedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const reperes = useMemo(() => {
    const prochains = (routines.data?.elements ?? []).map((r) => (r.prochain ? new Date(r.prochain) : null)).filter((d): d is Date => !!d && !Number.isNaN(d.getTime()) && d > maintenant).sort((a, b) => a.getTime() - b.getTime());
    const accords = (approbations.data ?? [])
      .filter((a) => a.action_type === "routine_agent" && a.decided_at)
      .map((a) => {
        const s = String(a.status).toLowerCase();
        const refus = s === "refused";
        return { a: new Date(a.decided_at as string), ton: (refus ? "a" : "ok") as "a" | "ok", libelle: refus ? "refusée" : "approuvée" };
      });
    const d = sauvegarde.data?.derniere;
    return friseDeVie({
      maintenant, passages: routines.data?.ticker.passages ?? [], accords,
      sauvegarde: d ? { a: d.a, octets: d.octets, ok: d.ok } : null, prochain: prochains[0] ?? null,
    });
  }, [routines.data, approbations.data, sauvegarde.data, maintenant]);

  return { reperes, maintenant, erreur: routines.isError ? routines.error : null };
}

function ListeDeVie() {
  const { reperes, erreur } = useReperes();
  if (erreur) return <Erreur quoi="Passages illisibles" erreur={erreur} />;
  if (!reperes.length) return <Vide>Rien depuis hier, rien de prévu d&apos;ici demain midi.</Vide>;
  return (
    <ul className="mt-2" data-testid="liste-de-vie">
      {[...reperes].sort((a, b) => b.x - a.x).map((r) => (
        <li key={r.id} className="garde-ligne">
          <span className={r.ton === "a" ? "text-[var(--alarm)]" : r.futur ? "text-[var(--hot)]" : "text-hermes-text-bright"}>{r.x < 40 ? "Hier" : r.x < 80 ? "Aujourd'hui" : "Demain"}, {r.libelle}</span>
          <span className="text-hermes-muted">{r.detail}</span>
        </li>
      ))}
    </ul>
  );
}

function Frise() {
  const { reperes, maintenant, erreur } = useReperes();
  const xNow = positionMaintenant(maintenant);
  const jours = [{ x: 0, l: "hier" }, { x: 40, l: "aujourd'hui" }, { x: 80, l: "demain" }];
  const fmtJour = (decalage: number) => { const d = new Date(maintenant); d.setDate(d.getDate() + decalage); return d.toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" }); };

  return (
    <div className="relative mt-3 h-[240px] border-y border-[var(--line)]" role="img" aria-label="Frise de vie de l'agent" data-testid="frise">
      {jours.map((j, i) => (
        <div key={j.l} className="absolute inset-y-0 border-l border-[var(--line-2)]" style={{ left: `${j.x}%` }}>
          <span className="absolute left-2 top-2.5 text-petit libelle text-hermes-muted">{j.l} {fmtJour(i - 1)}</span>
        </div>
      ))}
      {Array.from({ length: 19 }, (_, k) => (k + 1) * 3).filter((h) => h % 24 !== 0 && h < 60).map((h) => (
        <span key={h} className="absolute bottom-1 -translate-x-1/2 text-mini text-hermes-muted" style={{ left: `${(h / 60) * 100}%` }}>{String(h % 24).padStart(2, "0")}h</span>
      ))}
      <div className="absolute inset-x-0 bottom-[26px] border-t border-[var(--line-2)]" />
      {PISTES.map((p) => (
        <span key={p.id} className="absolute right-2 text-petit text-hermes-muted" style={{ top: `calc(${p.haut}% + 12px)` }}>{p.nom}</span>
      ))}
      {reperes.map((r) => {
        const piste = PISTES.find((p) => p.id === r.piste)!;
        // L'étiquette passe à gauche du repère en fin de fenêtre, et aussi
        // quand le trait « maintenant » la traverserait.
        const gauche = r.x > 55 || (r.x < xNow && xNow - r.x < 10);
        const couleur = r.ton === "a" ? "var(--alarm)" : r.ton === "ok" ? "var(--hermes-text-bright)" : "var(--hermes-muted)";
        return (
          <div key={r.id} className="absolute" style={{ left: `${r.x}%`, top: `${piste.haut}%` }} data-repere={r.piste}>
            <span className="absolute block h-4 -translate-y-1/2"
              style={{
                width: `max(${r.largeur}%, ${r.piste === "passages" ? 10 : 10}px)`, left: 0, background: r.futur ? "transparent" : couleur,
                border: r.futur || r.piste !== "passages" ? `1.5px ${r.futur ? "dashed" : "solid"} ${couleur}` : undefined,
                opacity: r.piste === "passages" && !r.futur ? 0.85 : 1,
              }} />
            <span className={`absolute whitespace-nowrap text-petit ${gauche ? "right-3" : "left-5"}`} style={{ top: -10, color: couleur === "var(--hermes-muted)" ? "var(--hermes-text)" : couleur }}>
              {r.libelle}<small className="block text-mini text-hermes-muted">{r.detail}</small>
            </span>
          </div>
        );
      })}
      {reperes.length === 0 ? <p className="absolute left-4 top-1/2 text-corps text-hermes-muted">Rien depuis hier, rien de prévu d&apos;ici demain midi.</p> : null}
      <div className="absolute z-10" style={{ left: `${xNow}%`, top: 26, bottom: 26 }}>
        <span className="absolute inset-y-0 w-[2px] -translate-x-1/2 bg-[var(--ember)]" />
        <span className="absolute -top-1 left-2 whitespace-nowrap text-petit text-[var(--ember)]">maintenant {maintenant.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" })}</span>
      </div>
      {erreur ? <div className="absolute inset-x-4 bottom-8"><Erreur quoi="Passages illisibles" erreur={erreur} /></div> : null}
    </div>
  );
}

/* ── Les routines : briefing quotidien et autres ────────────────────── */

const APPROBATION: Record<RoutineDTO["approbation"], { texte: string; ton: "ok" | "v" | "a" }> = {
  approuvee: { texte: "approuvée", ton: "ok" }, non_approuvee: { texte: "à approuver", ton: "v" },
  modifiee: { texte: "modifiée depuis ton accord", ton: "v" }, hors_politique: { texte: "interdite par Aegis", ton: "a" },
};
const FAIT: Record<string, string> = { approuver: "Routine approuvée.", suspendre: "Routine en pause.", reprendre: "Routine reprise.", supprimer: "Routine supprimée." };

/** Ce que le serveur a répondu à un geste, en clair. */
function issueDuGeste(r: RoutineGesteDTO | undefined, e: unknown, geste?: string): { ton: "ok" | "a" | "info"; texte: string } | null {
  if (e) return { ton: "a", texte: messageErreur(e) };
  if (!r) return null;
  if (r.statut === "approbation_requise") return { ton: "info", texte: "Aegis te demande ton accord : réponds dans « À décider », puis recommence. Rien n'a été écrit." };
  if (r.statut === "refusee") return { ton: "a", texte: `Refusé : ${r.raison ?? ""}` };
  if (r.statut === "declenchee") return { ton: "ok", texte: "C'est noté : la routine part dans la minute." };
  return { ton: "ok", texte: FAIT[geste ?? ""] ?? "C'est fait." };
}
const Issue = ({ issue }: { issue: ReturnType<typeof issueDuGeste> }) => (issue
  ? <p role={issue.ton === "a" ? "alert" : "status"} className={`mt-2 break-words text-corps ${issue.ton === "a" ? "text-[var(--alarm)]" : issue.ton === "ok" ? "text-[var(--ok)]" : "text-[var(--hot)]"}`}>{issue.texte}</p> : null);

function Routines() {
  const routines = useRoutines();
  const approbations = useApprovals();
  const geste = useGesteRoutine();
  const [dernier, setDernier] = useState<string>("");
  const issue = issueDuGeste(geste.data, geste.error, dernier);
  const lancer = (g: "approuver" | "suspendre" | "reprendre" | "lancer" | "supprimer", id: string) => { setDernier(g); geste.mutate({ geste: g, id }); };

  return (
    <section className="mt-5" data-testid="routines">
      {routines.isPending ? <div className="py-4"><Chargement quoi="Lecture des routines" /></div>
        : routines.isError ? <div className="py-4"><Erreur quoi="Routines illisibles" erreur={routines.error} /></div>
        : !routines.data?.disponible ? <p className="py-4 text-corps text-[var(--hot)]">L&apos;agent n&apos;a pas répondu : {routines.data?.erreur ?? "cause inconnue"}. Tes routines existent toujours.</p>
        : routines.data.elements.length === 0 ? <Vide>Aucune routine. Crée la première juste en dessous.</Vide>
        : routines.data.elements.map((r) => {
          const a = APPROBATION[r.approbation];
          const emp = empreinteDeRoutine(approbations.data, r.id);
          const peutLancer = r.approbation === "approuvee";
          return (
            <div key={r.id} className="border-t border-[var(--line)] py-4 first-of-type:border-t-0">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <b className="text-[17px] font-medium text-hermes-text-bright">{r.nom}</b>
                <span title={emp ? `empreinte ${empreinteLisible(emp.empreinte)}, approuvée le ${quand(emp.decideLe)}` : "empreinte non lue"}><Puce ton={a.ton}>{a.texte}</Puce></span>
                {r.active ? null : <Puce>en pause</Puce>}
              </div>
              <p className="mt-1 text-corps text-hermes-muted" title={r.horaire ?? undefined}>
                <span className="libelle inline-block text-hermes-text">{horaireLisible(r.horaire)}</span>. {r.prochain && r.active ? `Prochaine fois le ${quand(r.prochain)}. ` : ""}
                {r.dernier ? `Dernière fois le ${quand(r.dernier)}${r.dernier_statut ? ` (${r.dernier_statut === "ok" ? "réussie" : nomResultat(r.dernier_statut)})` : ""}.` : "Jamais lancée."}
              </p>
              {r.ecart || r.suspendue_pour || r.derniere_erreur ? <p className="mt-1 break-words text-corps text-[var(--hot)]">{r.ecart || r.suspendue_pour || r.derniere_erreur}</p> : null}
              <div className="mt-3 flex flex-wrap gap-2">
                {r.approbation !== "approuvee" && r.approbation !== "hors_politique" ? <Bouton variante="p" disabled={geste.isPending} onClick={() => lancer("approuver", r.id)}>Approuver</Bouton> : null}
                <Bouton disabled={geste.isPending || !peutLancer || !r.active} title={peutLancer ? undefined : "Approuve-la d'abord"} onClick={() => lancer("lancer", r.id)}>Lancer maintenant</Bouton>
                {r.active ? <Bouton variante="f" disabled={geste.isPending} onClick={() => lancer("suspendre", r.id)}>Mettre en pause</Bouton>
                  : r.approbation === "approuvee" ? <Bouton disabled={geste.isPending} onClick={() => lancer("reprendre", r.id)}>Reprendre</Bouton> : null}
                <Bouton variante="a" disabled={geste.isPending} aria-label={`Supprimer la routine ${r.nom}`} onClick={() => { if (window.confirm(`Supprimer la routine « ${r.nom} » ?`)) lancer("supprimer", r.id); }}>Supprimer</Bouton>
              </div>
            </div>
          );
        })}
      <Issue issue={issue} />
      <div className="mt-4">
        <Replie titre="Dernier briefing"><DernierBriefing /></Replie>
        <Replie titre="Nouvelle routine" resume="Aegis te demandera ton accord"><NouvelleRoutine /></Replie>
      </div>
    </section>
  );
}

const Champ = ({ nom, children }: { nom: string; children: React.ReactNode }) => <label className="grid gap-1.5 text-corps text-hermes-text-bright">{nom}{children}</label>;

function NouvelleRoutine() {
  const geste = useGesteRoutine();
  const [nom, setNom] = useState("");
  const [heure, setHeure] = useState("07:00");
  const [jours, setJours] = useState<string>("*");
  const [cron, setCron] = useState("");
  const [consigne, setConsigne] = useState("");
  const [briefing, setBriefing] = useState("05:00");
  const [modele, setModele] = useState<ModeleRoutine | null>(null);
  const [sujet, setSujet] = useState("");
  const remplir = (m: ModeleRoutine, x: string) => {
    setSujet(x);
    setNom(x.trim() ? m.nom(x.trim()).slice(0, 80) : "");
    setConsigne(x.trim() ? m.consigne(x.trim()) : "");
  };
  const horaire = jours === "cron" ? cron.trim() : heure ? cronDe(heure, jours) : "";
  return (
    <div className="grid max-w-[620px] gap-4">
      <div role="group" aria-label="Partir d'un modèle" className="flex flex-wrap gap-2">
        {MODELES_ROUTINE.map((m) => <Bouton key={m.id} petit aria-pressed={modele?.id === m.id} variante={modele?.id === m.id ? "a" : undefined}
          onClick={() => { setModele(m); setHeure(m.heure); setJours(m.jours); remplir(m, ""); }}>{m.titre}</Bouton>)}
      </div>
      {modele ? <Champ nom={modele.question}><input value={sujet} onChange={(e) => remplir(modele, e.target.value)} placeholder={modele.exemple} className={CLASSE_CHAMP} /></Champ> : null}
      <Champ nom="Nom"><input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="Résumé de la semaine" className={CLASSE_CHAMP} /></Champ>
      <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(190px,1fr))]">
        <Champ nom="Jours">
          <select value={jours} onChange={(e) => setJours(e.target.value)} className={CLASSE_CHAMP}>
            {CHOIX_JOURS.map((j) => <option key={j.id} value={j.id}>{j.label}</option>)}
            <option value="cron">Horaire avancé (cron)</option>
          </select>
        </Champ>
        {jours === "cron" ? <Champ nom="Horaire cron"><input value={cron} onChange={(e) => setCron(e.target.value)} placeholder="0 7 * * 1-5" className={`${CLASSE_CHAMP} b-mono`} /></Champ>
          : <Champ nom="Heure"><input type="time" value={heure} onChange={(e) => setHeure(e.target.value)} className={CLASSE_CHAMP} /></Champ>}
      </div>
      <Champ nom="Ce que l'agent doit faire"><textarea value={consigne} onChange={(e) => setConsigne(e.target.value)} rows={4} placeholder="Résume ce que j'ai terminé cette semaine, projet par projet." className={`${CLASSE_CHAMP} h-auto py-2`} /></Champ>
      <div><Bouton variante="p" disabled={!nom.trim() || !horaire || !consigne.trim() || geste.isPending} onClick={() => geste.mutate({ geste: "creer", nom, horaire, consigne })}>Créer la routine</Bouton></div>
      <div className="flex flex-wrap items-end gap-3 border-t border-[var(--line)] pt-4">
        <Champ nom="Heure du briefing quotidien"><input type="time" value={briefing} onChange={(e) => setBriefing(e.target.value)} className={CLASSE_CHAMP} /></Champ>
        <Bouton disabled={!briefing || geste.isPending} onClick={() => geste.mutate({ geste: "briefing", heure: briefing })}>Planifier le briefing</Bouton>
      </div>
      <Issue issue={issueDuGeste(geste.data, geste.error)} />
    </div>
  );
}

function DernierBriefing() {
  const { data, isError, error } = useBriefing();
  const b = data?.briefing;
  if (isError) return <Erreur quoi="Briefing illisible" erreur={error} />;
  if (!b) return <Vide>Aucun briefing produit pour l&apos;instant.</Vide>;
  return (
    <div className="space-y-2">
      <p className="text-corps text-hermes-muted" title={b.voix ? `voix ${b.voix}` : undefined}>{quand(b.a)}</p>
      {b.erreur ? <p className="text-corps text-[var(--hot)]">{b.erreur}</p> : (
        <>
          {b.wav ? <audio controls preload="none" aria-label="Écouter le briefing" src={`${bridgeClient.audioBriefing}?a=${b.a}`} className="h-11 w-full" /> : null}
          <div className="max-w-[70ch] whitespace-pre-wrap text-lu leading-relaxed text-hermes-text">{b.texte}</div>
        </>
      )}
    </div>
  );
}
