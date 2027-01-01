"use client";

/** La Garde en une page (maquette A « poste de garde », validée le 2026-11-15 ; relue le 2026-12-23 pour un opérateur
 *  seul, à l'écran comme au téléphone).
 *
 *  Dans l'ordre de lecture : ce qui attend une décision, la santé, les services, l'agent, l'autonomie, Athéna, le thème.
 *  Le détail s'ouvre en tiroir : les six anciens écrans, avec toutes leurs mutations, et leurs anciens identifiants
 *  (`governance`, `security`, `validation`, `system`, `cerveau`, `omarchy`) ouvrent le tiroir correspondant.
 *
 *  Rien n'est simulé. Créer une règle Aegis depuis une suggestion n'a pas de route : la suggestion le dit et mène aux
 *  règles, au lieu d'un bouton principal éteint. */
import "@/app/garde.css";
import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePreferences } from "@/hooks/use-preferences";
import { useCockpitStore } from "@/hooks/use-store";
import {
  useApprovals, useApproveAction, useAutonomy, useLoadedModels, useRejectAction, useRoutines, useSetAutonomy, useSubsystemHealth,
} from "@/hooks/use-api";
import { useRuntimeServiceAction, useRuntimeServices } from "@/hooks/use-runtime-services";
import { useOmarchyCurrentTheme, useOmarchyHealth, useOmarchyThemes } from "@/hooks/use-omarchy";
import { mobileClient } from "@/services/client";
import { clesClient } from "@/services/cles-client";
import { sortieReseauClient } from "@/services/sortie-reseau-client";
import { outilsAgentClient } from "@/services/outils-agent-client";
import type { RuntimeServiceDTO } from "@/services/runtime-services-client";
import { Bouton } from "@/components/braise";
import { nomModele, pluriel } from "@/lib/noms";
import { useMaj, aMettreAJour } from "@/features/system/mises-a-jour";
import { AthenaConstellation } from "./athena-constellation";
import type { EtatAthena } from "./athena-moteur";
import { LIBELLE_DECISION, cadrans, cibleDe, classerDecision, phraseDeDecision, enAttente, historique, messageAction, porteesVivantes } from "./garde-logique";
import { bilanRonde, phraseEtat, reglesApprises, rejouer, ronde, urlTiroirFerme, urlTiroirOuvert, type Ton } from "./garde-page-logique";
import { effetNiveau, nomNiveau, roleService } from "./garde-noms";
import { Carte, Tiroir, messageErreur, quand, useEtroit } from "./garde-ui";
import { etatService } from "./services-disjoncteurs";
import { echantillonDe } from "./nuancier-omarchy";
import { RegistreGardeView } from "./registre-garde-view";
import { SecuriteView } from "./securite-view";
import { ValidationView } from "./validation-view";
import { ServicesView } from "./services-view";
import { HermesAgentView } from "./hermes-agent-view";
import { OmarchyView } from "./omarchy-view";
import { AuditEcrans } from "./audit-ecrans";
import { AutomatismesTiroir, CarteAutomatismes } from "./automatismes";
import { LigneCarte, PlanningCarteTiroir } from "./planning-carte";
import { VerificationHermes, bilanVerification, useVerificationHermes } from "./verification-hermes";

const TIROIRS: Record<string, { titre: string; Vue: React.FC }> = {
  governance: { titre: "Décisions et règles d'Aegis", Vue: RegistreGardeView },
  security: { titre: "Sécurité", Vue: SecuriteView },
  validation: { titre: "Autonomie et vérification des projets", Vue: ValidationView },
  system: { titre: "Services et machine", Vue: ServicesView },
  cerveau: { titre: "Hermes Agent", Vue: HermesAgentView },
  omarchy: { titre: "Omarchy", Vue: OmarchyView },
};
export const VUES_TIROIRS_GARDE = Object.keys(TIROIRS);

type Ouvrir = (vue: string, param?: string | null) => void;

const TON_PT: Record<Ton, string> = { ok: "var(--ok)", a: "var(--hot)", r: "var(--alarm)", g: "var(--cendre-2)" };
const Point = ({ ton }: { ton: Ton }) => <span aria-hidden className="inline-block h-2 w-2 flex-none rounded-full" style={{ background: TON_PT[ton] }} />;
const Lien = ({ onClick, children }: { onClick: () => void; children: React.ReactNode }) => (
  <button type="button" onClick={onClick} className="garde-lien">{children}</button>
);

export function GardeView() {
  const activeView = useCockpitStore((s) => s.activeView);
  const setActiveView = useCockpitStore((s) => s.setActiveView);
  /* Le shell remonte la vue à chaque changement d'onglet (HOS-198) : le tiroir naît donc de l'identifiant
   * d'arrivée, puis vit en local. Ouvrir un tiroir change l'identifiant (lien partageable, sous-onglets
   * des anciennes vues) ; le fermer ne remonte rien, seule l'URL revient à `garde`. */
  const [ferme, setFerme] = useState(false);
  const [verifie, setVerifie] = useState(false);
  const [auto, setAuto] = useState(false);
  const [planning, setPlanning] = useState(false);
  const tiroir = ferme ? undefined : TIROIRS[activeView];
  const ouvrir: Ouvrir = (vue, param = null) => { setFerme(false); setActiveView(vue, param); urlTiroirOuvert(vue, param); };
  const fermer = () => { setFerme(true); urlTiroirFerme(); };

  const simple = usePreferences((p) => p.mode === "simple");
  const [deplie, setDeplie] = useState(false);
  const detail = !simple || deplie;
  const approbations = useApprovals();
  const autonomie = useAutonomy();
  const verification = useVerificationHermes();
  const attente = useMemo(() => enAttente(approbations.data), [approbations.data]);
  const phrase = phraseEtat({ attente: approbations.data ? attente.length : null, niveau: autonomie.data?.level ?? null, derogation: autonomie.data?.overridden ?? null });

  return (
    <div className="garde garde-page" data-testid="garde">
      <div className="garde-tete">
        <h1>{phrase.tete} {phrase.accent ? <><em>{phrase.accent}</em>{phrase.queue}</> : null}</h1>
        <div className="garde-gestes">
          <Bouton onClick={() => { setVerifie(true); verification.lancer.mutate(); }}>Vérifier Hermes OS</Bouton>
          <Bunker />
        </div>
      </div>

      <div className="garde-grille">
        <ADecider ouvrir={ouvrir} />
        <Sante ouvrir={ouvrir} bilan={verification.dernier.data ? bilanVerification(verification.dernier.data) : null} revoir={() => setVerifie(true)} />
        {detail ? <Services ouvrir={ouvrir} planning={() => setPlanning(true)} /> : null}
        {detail ? <Agent ouvrir={ouvrir} /> : null}
        <Autonomie ouvrir={ouvrir} />
        {detail ? <><Egide ouvrir={ouvrir} /><Omarchy ouvrir={ouvrir} /></> : null}
        <CarteAutomatismes ouvrir={() => setAuto(true)} />
      </div>
      {simple ? <div className="mt-6"><Bouton petit aria-expanded={deplie} onClick={() => setDeplie((d) => !d)}>{deplie ? "Replier les détails" : "Voir les détails techniques"}</Bouton></div> : null}

      {verifie ? <Tiroir titre="Vérifier Hermes OS" testid="tiroir-verification" onFermer={() => setVerifie(false)}><VerificationHermes {...verification} /><h3 className="mb-3 mt-10 text-lu font-semibold text-hermes-text-bright">Les écrans, ouverts un par un</h3><AuditEcrans /></Tiroir>
        : auto ? <Tiroir titre="Automatismes" testid="tiroir-automatismes" onFermer={() => setAuto(false)}><AutomatismesTiroir /></Tiroir>
        : planning ? <Tiroir titre="Planning de la carte graphique" testid="tiroir-planning" onFermer={() => setPlanning(false)}><PlanningCarteTiroir /></Tiroir>
        : tiroir ? <Tiroir titre={tiroir.titre} testid="tiroir-garde" onFermer={fermer}><tiroir.Vue /></Tiroir> : null}
    </div>
  );
}

// ── À décider ──────────────────────────────────────────────────────────────

function ADecider({ ouvrir }: { ouvrir: Ouvrir }) {
  const approbations = useApprovals();
  const accorder = useApproveAction();
  const refuser = useRejectAction();
  const attente = enAttente(approbations.data);
  const histo = historique(approbations.data);
  const suggestions = reglesApprises(approbations.data);
  const [masquees, setMasquees] = useState<string[]>([]);
  const sug = suggestions.find((s) => !masquees.includes(`${s.categorie}|${s.cible}`));
  const d = attente[0];
  const occupe = accorder.isPending || refuser.isPending;
  const erreur = accorder.error ?? refuser.error;

  return (
    <Carte titre="À décider" zone="aegis" testid="a-decider" ouverte alerte={attente.length > 0}
      resume={approbations.isError ? "illisible" : approbations.data ? (attente.length ? pluriel(attente.length, "demande") : "rien") : "lecture…"}>
      {approbations.isError ? <p role="alert" className="text-corps text-[var(--alarm)]">File d&apos;Aegis illisible : {messageErreur(approbations.error)}</p>
        : !d ? <p className="text-corps text-hermes-muted">{approbations.data ? "L'agent n'attend rien de toi. Sa prochaine demande arrivera ici." : "Lecture des demandes…"}</p>
        : (
          <div className="rounded-xl border border-[color-mix(in_srgb,var(--hot)_60%,transparent)] bg-[color-mix(in_srgb,var(--hot)_8%,transparent)] p-4" data-testid="demande">
            <p className="text-[17px] font-medium leading-snug text-hermes-text-bright">{phraseDeDecision(d)}</p>
            {d.reason ? <p className="mt-1 text-corps text-hermes-text">{d.reason}</p> : null}
            <p className="b-mono mt-2 line-clamp-3 break-all text-petit text-hermes-muted" title={cibleDe(d).slice(0, 600)}>{cibleDe(d).slice(0, 600)}</p>
            <div className="garde-choix">
              <Bouton variante="p" disabled={occupe} onClick={() => accorder.mutate({ id: d.id })}>Accorder une fois</Bouton>
              <Bouton variante="a" disabled={occupe} onClick={() => refuser.mutate({ id: d.id })}>Refuser</Bouton>
            </div>
            <p className="mt-2 text-petit text-hermes-muted">Demandé le {quand(d.created_at)}{attente.length > 1 ? `. Ensuite : ${pluriel(attente.length - 1, "autre demande", "autres demandes")}` : ""}.</p>
            {erreur ? <p role="alert" className="mt-1.5 text-corps text-[var(--alarm)]">{messageErreur(erreur)}</p> : null}
          </div>
        )}

      {histo.length ? (
        <div>
          <h3 className="mb-1 text-petit font-medium text-hermes-muted">Dernières décisions</h3>
          <ul>
            {histo.slice(0, 4).map((a) => {
              const c = classerDecision(a) as Exclude<ReturnType<typeof classerDecision>, "attente">;
              return (
                <li key={a.id} className="garde-ligne !flex-nowrap">
                  <span className="w-11 flex-none text-petit text-hermes-muted">{new Date(a.decided_at ?? a.created_at).toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit" })}</span>
                  <span className="line-clamp-2 min-w-0 flex-1 leading-snug" title={cibleDe(a).slice(0, 300)}>{phraseDeDecision(a)}</span>
                  <span className={`flex-none text-petit ${c === "accordee" ? "text-[var(--ok)]" : c === "refusee" ? "text-[var(--alarm)]" : "text-hermes-muted"}`}>{LIBELLE_DECISION[c]}</span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {sug && !d ? (
        <div className="rounded-xl border border-[var(--line-2)] p-3.5" data-testid="regle-apprise">
          <p className="text-corps text-hermes-text">
            Tu as {sug.decision === "refus" ? "refusé" : "accordé"} <b className="text-hermes-text-bright">{sug.fois} fois</b> la même demande :{" "}
            <span className="text-hermes-text-bright" title={sug.cible}>{phraseDeDecision({ action_type: sug.categorie, requesting_agent: sug.agent, target_path: null, portee_racine: null, description: sug.cible })}</span>.
          </p>
          <div className="mt-2.5 flex flex-wrap gap-2">
            <Bouton onClick={() => ouvrir("governance", "regles")}>Voir les règles</Bouton>
            <Bouton variante="f" onClick={() => setMasquees((m) => [...m, `${sug.categorie}|${sug.cible}`])}>Masquer</Bouton>
          </div>
        </div>
      ) : null}
      <Lien onClick={() => ouvrir("governance")}>Toutes les décisions et les règles</Lien>
    </Carte>
  );
}

// ── Santé : les contrôles datés, ce qui cloche d'abord ─────────────────────

function useRonde() {
  const approbations = useApprovals();
  const autonomie = useAutonomy();
  const sante = useSubsystemHealth();
  const services = useRuntimeServices();
  const maj = useMaj();
  const sauvegarde = useQuery({ queryKey: ["agent", "sauvegarde"], queryFn: outilsAgentClient.sauvegardeEtat });
  const arret = useQuery({ queryKey: ["agent", "arret-urgence"], queryFn: outilsAgentClient.arretUrgenceEtat, refetchInterval: 10_000 });
  const appareils = useQuery({ queryKey: ["mobile-devices"], queryFn: mobileClient.devices, refetchInterval: 15_000 });
  const agent = maj.data?.verification.composants.hermes_agent;
  return ronde({
    maintenant: Date.now(),
    sauvegardeLue: sauvegarde.isSuccess, sauvegarde: sauvegarde.data?.derniere ? { a: sauvegarde.data.derniere.a, ok: sauvegarde.data.derniere.ok } : null,
    versionAJour: agent?.a_jour ?? null,
    arretUrgence: arret.data ? arret.data.engage : null,
    porteesVivantes: approbations.data ? porteesVivantes(approbations.data).length : null,
    appareils: appareils.data ? appareils.data.devices.filter((d) => d.actif && !d.expire).length : null,
    derogation: autonomie.data ? autonomie.data.overridden : null,
    sousSystemesDefaillants: sante.data ? (sante.data.unhealthy ?? []).length : null,
    servicesEnEchec: services.data ? services.data.services.filter((s) => s.active_state === "failed").length : null,
  });
}

/** Le tiroir où un contrôle se règle. */
const vueDuControle = (nom: string): string =>
  /^(Sauvegarde|Version|Arrêt)/.test(nom) ? "cerveau" : /^(Services|Pièces)/.test(nom) ? "system" : nom.startsWith("Autonomie") ? "validation" : "security";
const RANG_TON: Record<Ton, number> = { r: 0, a: 1, g: 2, ok: 3 };

function Sante({ ouvrir, bilan, revoir }: { ouvrir: Ouvrir; bilan: string | null; revoir: () => void }) {
  const c = useRonde(), b = bilanRonde(c);
  const etroit = useEtroit();
  const [tout, setTout] = useState(false);
  const tries = [...c].sort((x, y) => RANG_TON[x.ton] - RANG_TON[y.ton]);
  const bons = tries.filter((x) => x.ton === "ok").length;
  const montres = etroit && !tout && bons < tries.length ? tries.filter((x) => x.ton !== "ok") : tries;
  const aVoir = b.mesures - b.bons;
  return (
    <Carte titre="Santé" zone="sante" testid="sante" ouverte alerte={aVoir > 0}
      resume={!b.mesures ? "lecture…" : aVoir ? pluriel(aVoir, "point à voir", "points à voir") : "tout va bien"}>
      <div>
        {montres.map((x) => (
          <button key={x.nom} type="button" onClick={() => ouvrir(vueDuControle(x.nom))} className="garde-ligne">
            <Point ton={x.ton} /><span>{x.nom}</span>
            <span className={x.ton === "r" ? "text-[var(--alarm)]" : x.ton === "a" ? "text-[var(--hot)]" : "text-hermes-muted"}>{x.valeur}</span>
          </button>
        ))}
      </div>
      {montres.length < tries.length ? <Lien onClick={() => setTout(true)}>{`Voir ${bons === 1 ? "celui qui va" : `les ${bons} qui vont`} bien`}</Lien> : null}
      {bilan ? <Lien onClick={revoir}>{`Dernière vérification : ${bilan}`}</Lien> : null}
    </Carte>
  );
}

// ── Services à interrupteurs ───────────────────────────────────────────────

const CRITIQUES = new Set(["backend", "frontend"]);

function Services({ ouvrir, planning }: { ouvrir: Ouvrir; planning: () => void }) {
  const { data, isError, error } = useRuntimeServices();
  const action = useRuntimeServiceAction();
  const [arme, setArme] = useState<string | null>(null);
  const [enCours, setEnCours] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const minuterie = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (minuterie.current) clearTimeout(minuterie.current); }, []);
  const services = (data?.services ?? []).filter((s) => s.load_state !== "not-found");
  const marche = services.filter((s) => s.active).length;
  const pannes = services.filter((s) => etatService(s).defaut).length;
  const modeles = useModelesCharges();

  const basculer = (s: RuntimeServiceDTO) => {
    const vivant = etatService(s).vivant;
    if (vivant && CRITIQUES.has(s.id) && arme !== s.id) {
      setArme(s.id); setMessage(`Appuie encore une fois pour arrêter « ${s.label} » : cet écran cessera de répondre.`);
      if (minuterie.current) clearTimeout(minuterie.current);
      minuterie.current = setTimeout(() => { setArme(null); setMessage(null); }, 4000);
      return;
    }
    setArme(null); setEnCours(s.id); setMessage(null);
    const a = vivant ? "stop" : "start";
    action.mutate({ serviceId: s.id, action: a }, {
      onSuccess: (r) => setMessage(messageAction({ ok: r.ok, planned: r.service.planned, label: r.service.label, error: r.service.error, action: a })),
      onError: (e) => setMessage(`${s.label} : ${messageErreur(e)}`),
      onSettled: () => setEnCours(null),
    });
  };

  return (
    <Carte titre="Services" zone="services" testid="services" alerte={pannes > 0}
      resume={isError ? "illisibles" : !data ? "lecture…" : pannes ? `${pannes} en panne` : `${marche} sur ${services.length} en marche`}>
      {isError ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(error)}</p> : null}
      <div className="garde-services">
        {services.map((s) => {
          const e = etatService(s), attend = enCours === s.id || s.active_state === "activating" || s.active_state === "deactivating";
          return (
            <div key={s.id} className="garde-service !flex-nowrap" data-service={s.id}>
              <p title={`${s.unit} · ${e.libelle}`}>
                <b>{s.label}</b>
                <small className={e.defaut ? "!text-[var(--alarm)]" : ""}>{e.defaut ? "En panne." : attend ? "Un instant…" : roleService(s.id)}</small>
              </p>
              <button type="button" role="switch" aria-checked={e.vivant} aria-label={`${s.label} : ${e.vivant ? "arrêter" : "démarrer"}`}
                disabled={!s.controllable || attend || action.isPending} onClick={() => basculer(s)}
                data-etat={attend ? "attente" : arme === s.id ? "arme" : undefined} className="garde-bascule"><i aria-hidden /></button>
            </div>
          );
        })}
      </div>
      <p role="status" className="text-corps text-hermes-text-bright empty:hidden">{message}</p>
      <p className="text-corps text-hermes-muted">{modeles}</p>
      <LigneCarte ouvrir={planning} />
      <Lien onClick={() => ouvrir("system")}>Redémarrer, voir le détail et les mises à jour</Lien>
    </Carte>
  );
}

/** Les modèles de la carte, voix de Jarvis comprise : cette route interroge les trois serveurs, la trame de mesures ne
 *  connaît que le port principal (audit A20). */
function useModelesCharges(): string {
  const { data, isPending, isError } = useLoadedModels();
  if (isPending) return "Modèles chargés : lecture…";
  if (isError || !data?.success) return "Modèles chargés : illisible.";
  const noms = data.models.map((m) => nomModele(m.name));
  return noms.length ? `${noms.length > 1 ? "Modèles chargés" : "Modèle chargé"} : ${noms.join(", ")}.` : "Aucun modèle chargé sur la carte.";
}

// ── Hermes Agent ───────────────────────────────────────────────────────────

function Agent({ ouvrir }: { ouvrir: Ouvrir }) {
  const routines = useRoutines();
  const maj = useMaj();
  const agent = maj.data?.verification.composants.hermes_agent;
  const dispo = aMettreAJour(maj.data).some((c) => c.id === "hermes_agent");
  const liste = [...(routines.data?.elements ?? [])].sort((a, b) => Number(b.active) - Number(a.active) || String(a.prochain ?? "9").localeCompare(String(b.prochain ?? "9")));
  const arrete = routines.data && !routines.data.ticker.actif;

  return (
    <Carte titre="Hermes Agent" zone="agent" testid="agent" alerte={dispo || !!arrete}
      resume={arrete ? "routines arrêtées" : dispo ? "mise à jour prête" : agent?.installee ? `version ${String(agent.installee).replace(/^v/, "")}` : null}>
      {routines.isError ? <p role="alert" className="text-corps text-[var(--alarm)]">Routines illisibles : {messageErreur(routines.error)}</p>
        : !routines.data ? <p className="text-corps text-hermes-muted">Lecture des routines…</p>
        : !liste.length ? <p className="text-corps text-hermes-muted">Aucune routine. Demande-en une dans le Dialogue.</p>
        : (
          <ul>
            {liste.slice(0, 5).map((r) => (
              <li key={r.id} className="garde-ligne">
                <Point ton={r.active ? "ok" : "g"} /><span className="min-w-0 text-hermes-text-bright">{r.nom}</span>
                <span className="text-hermes-muted">{r.active && r.prochain ? quandLa(r.prochain) : "en pause"}</span>
              </li>
            ))}
          </ul>
        )}
      <Lien onClick={() => ouvrir("cerveau")}>Routines, sauvegarde et mise à jour</Lien>
    </Carte>
  );
}

/** « demain à 05:00 » : la prochaine routine se lit sans calculer un compte à rebours. */
export function quandLa(iso: string, maintenant = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const jour = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const ecart = Math.round((jour(d) - jour(maintenant)) / 86_400_000);
  const heure = d.toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  return `${ecart === 0 ? "aujourd'hui" : ecart === 1 ? "demain" : d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })} à ${heure}`;
}

// ── Autonomie et simulateur ────────────────────────────────────────────────

function Autonomie({ ouvrir }: { ouvrir: Ouvrir }) {
  const autonomie = useAutonomy();
  const approbations = useApprovals();
  const changer = useSetAutonomy();
  const cad = cadrans(autonomie.data);
  const courant = autonomie.data?.level ?? null;
  const [vise, setVise] = useState<string | null>(null);
  const niveau = vise ?? courant;
  const actuel = cad.find((c) => c.enVigueur);
  const montre = cad.find((c) => c.niveau === niveau);
  const rejeu = rejouer(approbations.data, autonomie.data?.categories).find((r) => r.niveau === niveau);
  const essai = vise !== null && vise !== courant;

  return (
    <Carte titre="Autonomie" zone="autonomie" testid="autonomie" resume={actuel ? `${actuel.seules} sur ${actuel.total} sans toi` : "lecture…"}>
      {autonomie.isError ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(autonomie.error)}</p> : null}
      <div className="garde-niveaux" role="group" aria-label="Niveau d'autonomie">
        {cad.map((c) => (
          <button key={c.niveau} type="button" onClick={() => setVise(c.niveau === courant ? null : c.niveau)} aria-pressed={c.niveau === niveau}
            data-vigueur={c.enVigueur || undefined} title={c.niveau}>{nomNiveau(c.niveau)}</button>
        ))}
      </div>
      {montre ? (
        <p className="text-corps text-hermes-text">
          <b className="font-medium text-hermes-text-bright">{montre.seules > 1 ? `${montre.seules} actions sur ${montre.total} passent sans toi.` : `${montre.seules} action sur ${montre.total} passe sans toi.`}</b> {effetNiveau(montre.niveau, montre.effet)}
        </p>
      ) : null}
      {essai && rejeu ? (
        <div className="rounded-xl border border-[var(--line-2)] p-3.5" data-testid="simulateur">
          <p className="text-corps text-hermes-text">
            Sur tes {pluriel(rejeu.total, "dernière décision", "dernières décisions")}, le mode {nomNiveau(vise).toLowerCase()} en aurait laissé passer {rejeu.seules} et t&apos;en aurait demandé {rejeu.demandees + rejeu.humaines}.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Bouton variante="p" disabled={changer.isPending} onClick={() => changer.mutate(vise, { onSuccess: () => setVise(null) })}>{`Passer en mode ${nomNiveau(vise).toLowerCase()}`}</Bouton>
            <Bouton variante="f" onClick={() => setVise(null)}>Ne rien changer</Bouton>
          </div>
        </div>
      ) : null}
      {changer.isError ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(changer.error)}</p> : null}
      {autonomie.data?.overridden && !essai ? (
        <div>
          <p className="text-corps text-hermes-muted">Tu l&apos;as choisi à la main{autonomie.data.expire_a ? `, jusqu'au ${new Date(autonomie.data.expire_a * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}` : ", sans date de fin"}.</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Bouton disabled={changer.isPending} onClick={() => changer.mutate(null)}>Revenir au réglage de départ</Bouton>
            {autonomie.data.expire_a ? <Bouton variante="f" disabled={changer.isPending} onClick={() => changer.mutate(autonomie.data?.level ?? null)}>Prolonger de 30 jours</Bouton> : null}
          </div>
        </div>
      ) : null}
      <Lien onClick={() => ouvrir("validation")}>Vérifier un projet, voir chaque action</Lien>
    </Carte>
  );
}

// ── Athéna : la frontière d'un coup d'œil ──────────────────────────────────

function Egide({ ouvrir }: { ouvrir: Ouvrir }) {
  const approbations = useApprovals();
  const autonomie = useAutonomy();
  const appareils = useQuery({ queryKey: ["mobile-devices"], queryFn: mobileClient.devices, refetchInterval: 15_000 });
  const cloud = useQuery({ queryKey: ["modeles-cloud"], queryFn: clesClient.modelesCloud, staleTime: 60_000 });
  const journal = useQuery({ queryKey: ["sortie-reseau", "journal"], queryFn: () => sortieReseauClient.journal(30), refetchInterval: 10_000 });
  const actifs = (appareils.data?.devices ?? []).filter((d) => d.actif && !d.expire).length;
  const claude = cloud.data?.services.find((s) => s.service === "claude-subscription-directsdk-experimental");
  const requetes = journal.data?.requetes?.length ?? 0;
  const cats = useMemo(() => autonomie.data?.categories ?? [], [autonomie.data]);
  const seules = cadrans(autonomie.data).find((c) => c.enVigueur)?.seules ?? 0;

  const etat: EtatAthena = useMemo(() => ({
    portes: [
      { nom: "Téléphones", detail: appareils.isError ? "illisible" : pluriel(actifs, "apparié"), regime: actifs > 0 ? "ouverte" : "fermee" },
      { nom: "Claude", detail: cloud.isError ? "illisible" : claude?.ouvert ? "sur accord" : "fermé", regime: claude?.ouvert ? "accord" : "fermee" },
      { nom: "Terminal isolé", detail: journal.isError ? "illisible" : pluriel(requetes, "requête"), regime: requetes > 0 ? "ouverte" : "fermee" },
    ],
    demande: enAttente(approbations.data).length > 0,
    anneaux: { regles: cats.length, humaines: cats.filter((c) => c.mandatory_validation).length, seules },
    niveau: autonomie.data?.level ?? "",
  }), [actifs, appareils.isError, claude?.ouvert, cloud.isError, requetes, journal.isError, approbations.data, cats, seules, autonomie.data?.level]);

  return (
    <Carte titre="Aegis" zone="athena" testid="egide" resume={cats.length ? pluriel(cats.length, "règle") : null}>
      <div className="-mx-5 flex-1"><AthenaConstellation etat={etat} /></div>
      {cats.length ? <p className="text-corps text-hermes-muted">{`${etat.anneaux.humaines} te sont toujours demandées, ${etat.anneaux.seules} passent seules.`}</p> : null}
      <Lien onClick={() => ouvrir("security")}>Clés, accès et téléphones</Lien>
      <Lien onClick={() => ouvrir("security")}>Relier mon téléphone</Lien>
    </Carte>
  );
}

// ── Bunker : l'arrêt d'urgence de l'agent, à tenir ─────────────────────────

function Bunker() {
  const qc = useQueryClient();
  const etat = useQuery({ queryKey: ["agent", "arret-urgence"], queryFn: outilsAgentClient.arretUrgenceEtat, refetchInterval: 10_000 });
  const agir = useMutation({
    mutationFn: (engager: boolean) => outilsAgentClient.arretUrgence(engager, engager ? "Bunker engagé depuis la Garde de Hermes OS" : ""),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["agent", "arret-urgence"] }),
  });
  const engage = etat.data?.engage === true;
  const [tient, setTient] = useState(false);
  const t = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lacher = () => { setTient(false); if (t.current) clearTimeout(t.current); };
  useEffect(() => () => { if (t.current) clearTimeout(t.current); }, []);
  const appuyer = () => {
    if (engage) { agir.mutate(false); return; }
    setTient(true);
    t.current = setTimeout(() => { setTient(false); agir.mutate(true); }, 1500);
  };
  /* Au clavier aussi : l'arrêt d'urgence ne répondait qu'à la souris. Tenir Espace ou Entrée vaut tenir le bouton. */
  const touche = (e: React.KeyboardEvent) => e.key === " " || e.key === "Enter";
  return (
    <Bouton variante="a" onPointerDown={appuyer} onPointerUp={lacher} onPointerLeave={lacher} onPointerCancel={lacher} onBlur={lacher}
      onKeyDown={(e) => { if (touche(e) && !e.repeat) { e.preventDefault(); appuyer(); } }} onKeyUp={(e) => { if (touche(e)) lacher(); }}
      onContextMenu={(e) => e.preventDefault()}
      disabled={agir.isPending || etat.isPending} data-testid="bunker" aria-pressed={engage} data-tient={tient || undefined} className="garde-bunker"
      title={engage ? "L'agent reprend ses routines et ses nouvelles tâches." : "Tiens 1,5 seconde : l'agent ne prend plus de nouveau travail. Ce qui tourne finit."}>
      <i aria-hidden />
      <span>{agir.isError ? "Arrêt impossible, réessaie" : engage ? "Agent arrêté : relancer" : tient ? "Continue d'appuyer…" : "Arrêter l'agent (tenir)"}</span>
    </Bouton>
  );
}

// ── Omarchy ────────────────────────────────────────────────────────────────

function Omarchy({ ouvrir }: { ouvrir: Ouvrir }) {
  const sante = useOmarchyHealth();
  const cli = sante.data?.cli_available === true;
  const themes = useOmarchyThemes(cli);
  const courant = useOmarchyCurrentTheme(cli);
  const actif = courant.data?.theme ?? "";
  if (sante.data && !sante.data.detected) return null; // Omarchy est un bureau Linux : rien à régler ailleurs
  return (
    <Carte titre="Thème du bureau" zone="omarchy" testid="omarchy" resume={actif || (sante.isPending ? "lecture…" : sante.isError ? "illisible" : "non lu")}>
      <div className="flex flex-wrap gap-2">
        {(themes.data?.themes ?? []).map((nom) => (
          <button key={nom} type="button" title={nom} aria-label={`Thème ${nom}${nom === actif ? " (actif)" : ""}`} onClick={() => ouvrir("omarchy")}
            className={`w-8 rounded-md border border-[var(--line-2)] max-[899px]:w-11 ${nom === actif ? "outline outline-2 outline-offset-2 outline-[var(--ember)]" : ""}`}
            style={{ background: echantillonDe(nom)?.fond ?? "transparent" }} />
        ))}
      </div>
      <Lien onClick={() => ouvrir("omarchy")}>Changer de thème</Lien>
    </Carte>
  );
}
