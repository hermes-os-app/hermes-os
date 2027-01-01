"use client";

/** Garde › Sécurité : tout ce qui entre et sort de cette machine, une ligne par porte, avec son régime (ouverte, sur accord,
 *  filtrée, fermée). À droite, les téléphones et les dossiers ouverts à l'agent.
 *  Mutations inchangées : appariement et révocation (`mobileClient`), clés d'API (`clesClient`, écriture seule). */
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bouton, EnTete, Fissure } from "@/components/braise";
import { useAgents, useApprovals, useSecurityPolicies, useSecurityStatus, useSecurityThreats, useSecurityTrust } from "@/hooks/use-api";
import { mobileClient, type AppareilMobileDTO, type AppariementDTO } from "@/services/client";
import { clesClient, type EtatCleDTO, type VerdictCle } from "@/services/cles-client";
import { pluriel } from "@/lib/noms";
import { porteesVivantes } from "./garde-logique";
import { nomAction } from "./garde-noms";
import { CLASSE_CHAMP, Chargement, Erreur, KV, Puce, Replie, Tableau, Vide, messageErreur, quand } from "./garde-ui";
import { EtapesDuQr, RelierTelephone } from "./relier-telephone";
import { ChoixActions } from "./choix-actions";
import { Historique } from "./historique-view";
import { MesAutorisations } from "./mes-autorisations";
import { PorteTerminal } from "./porte-terminal";

const ESSAIS: Record<string, string> = { liaison: "la liaison", micro: "le micro", son: "le son", notification: "la notification écran verrouillé", reseau: "le passage à la 4G" };

/** Le téléphone est seul à savoir si sa notification a sonné : ses essais se lisent ici, pas l'envoi. */
export function phraseEssais(e: AppareilMobileDTO["essais"]): string {
  if (!e) return "Jamais essayé. Sur le téléphone : Options, Essayer ce téléphone.";
  const rates = Object.entries(e.resultats).filter(([, r]) => !r.ok);
  const jour = new Date(e.le * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });
  return rates.length ? `Essayé le ${jour}, à revoir : ${rates.map(([id, r]) => `${ESSAIS[id] ?? id} (${r.detail})`).join(", ")}.` : `Essayé le ${jour} : tout fonctionne.`;
}

const LIBELLES: Record<string, string> = {
  chat: "Dialogue et voix", missions: "Missions", autonomous: "Objectifs",
  benchmarks: "Bancs d'essai", runtime_read: "État de la machine", approvals: "Accords", complet: "Hermes OS complet", foyer: "Agenda, repas et courses",
};
const Titre = ({ children }: { children: React.ReactNode }) => <h3 className="text-[17px] font-semibold text-hermes-text-bright">{children}</h3>;
const depuis = (s: number | null) => (s ? quand(s) : "jamais");

export function SecuriteView() {
  const cles = useQuery({ queryKey: ["cles-api"], queryFn: clesClient.lister });
  const cloud = useQuery({ queryKey: ["modeles-cloud"], queryFn: clesClient.modelesCloud, staleTime: 60_000 });
  const appareils = useQuery({ queryKey: ["mobile-devices"], queryFn: mobileClient.devices, refetchInterval: 15_000 });
  const claude = cloud.data?.services.find((s) => s.service === "claude-subscription-directsdk-experimental");
  const etatsCles = cles.data?.services ?? [];
  const actifs = (appareils.data?.devices ?? []).filter((d) => d.actif && !d.expire).length;

  return (
    <div className="grid min-w-0 gap-8 xl:grid-cols-[minmax(0,1fr)_420px]">
      <div className="min-w-0 pb-8">
        <EnTete titre="Ce qui entre et ce qui sort" />
        <p className="mt-2 text-corps text-hermes-muted">Rien ne coûte d&apos;argent par défaut, et tout envoi vers l&apos;extérieur te demande.</p>

        <div className="mt-4">
          <Porte entree="Téléphones" regime="entrant · Tailscale" ouverte={actifs > 0}>
            <b className="text-lu font-medium text-hermes-text-bright">{appareils.isError ? "État illisible" : appareils.isLoading ? "Lecture…" : pluriel(actifs, "téléphone apparié", "téléphones appariés")}</b>
          </Porte>

          <Porte entree="Claude" regime={claude?.ouvert ? "sortant · sur accord" : "fermé"} ouverte={!!claude?.ouvert} ferme={!!claude && !claude.ouvert}>
            <div className="flex flex-wrap items-center gap-3">
              <b className="text-lu font-medium text-hermes-text-bright">
                {cloud.isError ? "État illisible" : !claude ? "Lecture du compte…" : claude.configuree ? "Compte connecté" : "Indisponible"}
              </b>
              <Bouton petit variante="f" className="ml-auto" onClick={() => void cloud.refetch()}>Actualiser</Bouton>
            </div>
            {claude?.raison ? <p className="mt-1 text-corps text-hermes-muted">{claude.raison}</p> : null}
            {cloud.isError ? <Erreur quoi="Statut du compte" erreur={cloud.error} /> : null}
            {claude?.ouvert && claude.modeles.length > 0 ? (
              <p className="mt-1 text-corps text-hermes-muted">
                {pluriel(claude.modeles.length, "modèle")} : {claude.modeles.map((m) => m.nom).join(", ")}. Leur quota se lit dans Arsenal › Modèles.
              </p>
            ) : null}
          </Porte>

          {cles.isLoading ? <Chargement quoi="Lecture des clés" /> : cles.isError ? <Erreur quoi="Clés illisibles" erreur={cles.error} /> : null}
          {etatsCles.map((c) => <PorteCle key={c.service} etat={c} />)}

          <Porte entree="Ce que Hermes a changé" regime="avec retour en arrière">
            <Historique />
          </Porte>

          <Porte entree="Toujours, demander ou jamais" regime="action par action">
            <ChoixActions />
          </Porte>

          <Porte entree="Mes autorisations" regime="ce que l'assistant fait sans demander">
            <MesAutorisations />
          </Porte>

          <Porte entree="Terminal isolé" regime="filtré · liste blanche">
            <PorteTerminal />
          </Porte>
        </div>
        {cles.data?.fichier ? <p className="mt-3 text-petit text-hermes-muted">Les clés sont rangées dans {cles.data.fichier}. Elles ne sont jamais réaffichées.</p> : null}

        <div className="mt-6">
          <Replie titre="Confiance, menaces et politiques" resume="détail technique">
            <ConfianceMenaces />
          </Replie>
        </div>
      </div>
      <Colonne />
    </div>
  );
}

/* ── Une porte de la frontière ──────────────────────────────────────── */

function Porte({ entree, regime, children, ouverte, ferme }: {
  entree: string; regime: string; children: React.ReactNode; ouverte?: boolean; ferme?: boolean;
}) {
  return (
    <section className="border-t border-[var(--line)] py-4">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <Titre>{entree}</Titre>
        <Puce ton={ferme ? undefined : ouverte ? "v" : "ok"}>{regime}</Puce>
      </div>
      {children}
    </section>
  );
}

const VERDICT_CLE: Record<VerdictCle, string> = {
  absente: "Aucune clé", non_verifiee: "Clé non vérifiée", valide: "Clé acceptée", invalide: "Clé refusée", injoignable: "Fournisseur injoignable",
};

/** Une clé d'API : écriture seule. Le champ se vide à l'envoi ; l'écran montre
 *  le verdict du fournisseur et une empreinte, de quoi savoir *quelle* clé a
 *  été vérifiée sans pouvoir la recopier. Un payant se range mais reste fermé
 *  tant qu'aucun plafond de dépense n'existe. */
function PorteCle({ etat }: { etat: EtatCleDTO }) {
  const qc = useQueryClient();
  const [saisie, setSaisie] = useState("");
  const rafraichir = () => { void qc.invalidateQueries({ queryKey: ["cles-api"] }); void qc.invalidateQueries({ queryKey: ["modeles-cloud"] }); };
  const enregistrer = useMutation({ mutationFn: (cle: string) => clesClient.enregistrer(etat.service, cle), onSuccess: () => { setSaisie(""); rafraichir(); } });
  const verifier = useMutation({ mutationFn: () => clesClient.verifier(etat.service), onSuccess: rafraichir });
  const retirer = useMutation({ mutationFn: () => clesClient.retirer(etat.service), onSuccess: rafraichir });
  const erreur = enregistrer.error ?? verifier.error ?? retirer.error;
  const ferme = etat.payant || !etat.configuree;
  const regime = etat.payant ? "fermé · payant sans plafond" : etat.configuree ? "sortant · sur accord, modèles gratuits" : "fermé · aucune clé";

  return (
    <Porte entree={etat.nom} regime={regime} ferme={ferme} ouverte={!ferme}>
      <div className="flex flex-wrap items-center gap-3">
        <b className="text-lu font-medium text-hermes-text-bright">{VERDICT_CLE[etat.verdict] ?? etat.verdict}</b>
        {etat.configuree ? (
          <span className="text-petit text-hermes-muted" title="De quoi reconnaître la clé sans la montrer : 12 premiers caractères de son SHA-256">
            {`empreinte ${etat.empreinte}${etat.verifiee_le ? `, vérifiée le ${quand(etat.verifiee_le)}` : ""}`}
          </span>
        ) : null}
        {etat.configuree ? (
          <span className="ml-auto flex gap-2">
            <Bouton petit variante="f" disabled={verifier.isPending} onClick={() => verifier.mutate()}>Vérifier</Bouton>
            <Bouton petit variante="a" disabled={retirer.isPending} onClick={() => retirer.mutate()}>Retirer</Bouton>
          </span>
        ) : null}
      </div>
      <form className="mt-2.5 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (saisie.trim()) enregistrer.mutate(saisie.trim()); }}>
        <input type="password" autoComplete="off" spellCheck={false} value={saisie} onChange={(e) => setSaisie(e.target.value)}
          placeholder={etat.configuree ? "Remplacer la clé…" : "Ajouter une clé…"} aria-label={`Clé ${etat.nom}`} className={`${CLASSE_CHAMP} min-w-[180px] flex-1`} />
        <Bouton type="submit" disabled={!saisie.trim() || enregistrer.isPending}>{enregistrer.isPending ? "Vérification…" : "Enregistrer"}</Bouton>
      </form>
      {erreur ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(erreur)}</p> : null}
    </Porte>
  );
}

/* ── Colonne : appareils mobiles, portées vivantes, posture ─────────── */

function Colonne() {
  return (
    <div className="min-w-0 pb-8 xl:border-l xl:border-[var(--line)] xl:pl-8">
      <Appareils />
      <PorteesVivantes />
      <Posture />
    </div>
  );
}

function Appareils() {
  const qc = useQueryClient();
  const { data, error } = useQuery({ queryKey: ["mobile-devices"], queryFn: mobileClient.devices, refetchInterval: 15_000 });
  const [portees, setPortees] = useState<string[] | null>(null);
  const [code, setCode] = useState<AppariementDTO | null>(null);
  const [reste, setReste] = useState(0);
  const [parAdresse, setParAdresse] = useState(false);
  const qr = code ? (!parAdresse && code.liaison_qr_svg) || code.qr_svg : "";
  // `foyer` est le téléphone d'un proche : il a son propre bouton, et cette portée reste seule.
  // `complet` ne s'accorde jamais à l'appariement : seulement par le bouton de l'appareil, après coup.
  const toutes = (data?.scopes ?? Object.keys(LIBELLES)).filter((p) => p !== "complet" && p !== "foyer");
  const choisies = portees ?? toutes;
  const apparier = useMutation({ mutationFn: (scopes: string[]) => mobileClient.pairing(scopes), onSuccess: (c) => setCode(c) });
  const portee = useMutation({
    mutationFn: (a: { id: string; scope: string; granted: boolean }) => mobileClient.setScope(a.id, a.scope, a.granted),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["mobile-devices"] }),
  });
  const revoquer = useMutation({ mutationFn: (id: string) => mobileClient.revoke(id), onSuccess: () => void qc.invalidateQueries({ queryKey: ["mobile-devices"] }) });

  // Le code vit cinq minutes : on l'efface avec lui, et on relit la liste —
  // l'appareil apparié y apparaît sans recharger.
  useEffect(() => {
    if (!code) return;
    const tic = () => {
      const r = Math.max(0, Math.round(code.expires_at - Date.now() / 1000));
      setReste(r);
      if (r === 0) setCode(null);
    };
    tic();
    const id = setInterval(() => { tic(); void qc.invalidateQueries({ queryKey: ["mobile-devices"] }); }, 3000);
    return () => clearInterval(id);
  }, [code, qc]);

  // 2026-12-23 : l'écran comptait six téléphones appariés, un seul marchait encore. Un appareil expiré se montre à
  // part, avec le geste qui le remet en route.
  const actifs: AppareilMobileDTO[] = (data?.devices ?? []).filter((d) => d.actif && !d.expire);
  const expires: AppareilMobileDTO[] = (data?.devices ?? []).filter((d) => d.actif && d.expire);
  const revoques = (data?.devices ?? []).filter((d) => !d.actif).length;

  return (
    <section>
      <EnTete titre="Téléphones" />
      {error ? <Erreur quoi="Téléphones illisibles" erreur={error} /> : null}
      <RelierTelephone scopes={choisies} onCode={(c) => { setParAdresse(false); setCode(c); }} />
      <p className="mt-1 text-corps text-hermes-muted">Un proche invité voit ton agenda Hermes, les repas et les courses, et peut y ajouter. Ni tes conversations, ni tes rappels, ni la machine.</p>
      {apparier.error ? <p role="alert" className="mt-1 text-corps text-[var(--alarm)]">{messageErreur(apparier.error)}</p> : null}
      {parAdresse && data && !data.remote_url ? (
        <p className="mt-3 text-corps text-[var(--hot)]">
          Le QR ne portera que le code : il manque l&apos;adresse de cette machine. Renseigne <code className="b-mono">HERMES_MOBILE_URL</code>
          {" "}avec l&apos;adresse https://…ts.net que donne <code className="b-mono">tailscale serve</code>.
        </p>
      ) : null}

      {code ? (
        <div className="mt-4 flex flex-wrap items-center gap-4" data-testid="code-appariement">
          {qr ? (
            // Une image, pas du HTML injecté : un SVG en <img> n'exécute rien.
            // eslint-disable-next-line @next/next/no-img-element
            <img alt="QR d'appariement" width={160} height={160} className="bg-white" src={`data:image/svg+xml;utf8,${encodeURIComponent(qr)}`} />
          ) : null}
          <div>
            <div className="b-mono text-2xl text-hermes-text-bright">{code.code}</div>
            <div className="text-corps text-hermes-muted">Il sert une fois et expire dans {Math.floor(reste / 60)}:{String(reste % 60).padStart(2, "0")}</div>
            <div className="text-corps text-hermes-muted">Il pourra : {code.scopes.map((s) => LIBELLES[s] ?? s).join(", ")}</div>
            {!parAdresse && code.liaison_url ? <EtapesDuQr envoi={code.envoi} /> : null}
          </div>
        </div>
      ) : null}
      <p className="mt-3 text-corps text-hermes-muted">
        Tu utilises déjà Tailscale, ou un navigateur ?{" "}
        <button type="button" className="underline" disabled={!choisies.length || apparier.isPending} onClick={() => { setParAdresse(true); apparier.mutate(choisies); }}>Apparier par une adresse</button>
      </p>

      <ul className="mt-4">
        {data && actifs.length === 0 ? <li><Vide>Aucun téléphone apparié.</Vide></li> : null}
        {actifs.map((d) => (
          <li key={d.id} className="border-t border-[var(--line)] py-3">
            <b className="text-lu font-medium text-hermes-text-bright">{d.nom}</b>
            <p className="text-corps text-hermes-muted">
              Vu {depuis(d.vu_a)}. {d.portees.includes("complet") ? "Il peut tout faire." : `Il peut : ${d.portees.map((p) => LIBELLES[p] ?? p).join(", ")}.`}
              {d.expire_a ? ` Relié jusqu'au ${new Date(d.expire_a * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" })}, prolongé à chaque visite.` : ""}
            </p>
            <p className="text-corps text-hermes-muted">{phraseEssais(d.essais)}</p>
            <div className="mt-2 flex flex-wrap gap-2">
              {d.portees.includes("foyer") ? null : <Bouton petit disabled={portee.isPending} onClick={() => {
                const accorde = !d.portees.includes("complet");
                if (!accorde || window.confirm(`Donner à « ${d.nom} » l'accès complet à Hermes OS ? Il pourra tout faire depuis ce téléphone.`))
                  portee.mutate({ id: d.id, scope: "complet", granted: accorde });
              }}>{d.portees.includes("complet") ? "Retirer l'accès complet" : "Donner l'accès complet"}</Bouton>}
              <Bouton petit variante="a" onClick={() => {
                if (window.confirm(`Révoquer « ${d.nom} » ? Il ne pourra plus se connecter, tout de suite.`)) revoquer.mutate(d.id);
              }}>Révoquer</Bouton>
            </div>
          </li>
        ))}
        {expires.map((d) => (
          <li key={d.id} className="border-t border-[var(--line)] py-3" data-testid="telephone-expire">
            <p className="text-corps text-hermes-muted"><b className="font-medium text-hermes-text">{d.nom}</b> ne se connecte plus : vu {depuis(d.vu_a)}.</p>
            <div className="mt-2 flex flex-wrap gap-2">
              <Bouton petit disabled={apparier.isPending} onClick={() => apparier.mutate(d.portees.includes("foyer") ? ["foyer"] : choisies)}>Relier à nouveau</Bouton>
              <Bouton petit variante="a" onClick={() => revoquer.mutate(d.id)}>Oublier</Bouton>
            </div>
          </li>
        ))}
      </ul>
      <Replie titre="Ce qu'il aura le droit de faire" resume={choisies.length === toutes.length ? "tout, sauf l'accès complet" : `${choisies.length} sur ${toutes.length}`}>
        <fieldset className="grid gap-1">
          <legend className="sr-only">Droits du prochain téléphone</legend>
          {toutes.map((p) => (
            <label key={p} className="flex min-h-8 items-center gap-2.5 text-corps text-hermes-text max-[899px]:min-h-11">
              <input type="checkbox" className="accent-[var(--ember)]" checked={choisies.includes(p)}
                onChange={(e) => setPortees(e.target.checked ? [...choisies, p] : choisies.filter((x) => x !== p))} />
              {LIBELLES[p] ?? p}
            </label>
          ))}
        </fieldset>
        {data?.remote_url ? <p className="mt-2 break-all text-petit text-hermes-muted">Adresse : {data.remote_url}/mobile/</p> : null}
      </Replie>
      {revoques > 0 ? <p className="mt-2 text-petit text-hermes-muted">{pluriel(revoques, "téléphone retiré", "téléphones retirés")}</p> : null}
      {portee.error ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(portee.error)}</p> : null}
      {revoquer.error ? <p role="alert" className="text-corps text-[var(--alarm)]">{messageErreur(revoquer.error)}</p> : null}
    </section>
  );
}

/** Portées vivantes (ex-Audit & runs) : un accord d'arborescence ouvre un
 *  dossier entier le temps de sa tentative ; il se lit à part d'un accord
 *  d'action unique (HOS-224). */
function PorteesVivantes() {
  const approbations = useApprovals();
  const vivantes = porteesVivantes(approbations.data);
  return (
    <section className="pt-8">
      <Titre>Dossiers ouverts à l&apos;agent</Titre>
      {approbations.isError ? <Erreur quoi="Dossiers illisibles" erreur={approbations.error} /> : vivantes.length === 0 ? (
        <p className="mt-1 text-corps text-hermes-muted">Aucun. Un accord sur un dossier entier s&apos;affiche ici tant qu&apos;il dure.</p>
      ) : (
        <ul className="mt-2" data-testid="portees-vivantes">
          {vivantes.map((p) => (
            <li key={p.id} className="border-t border-[var(--line)] py-2.5 text-corps">
              <b className="break-all font-medium text-hermes-text-bright">{p.portee_racine ?? "Dossier non déclaré"}</b>
              <p className="text-hermes-muted">{nomAction(p.action_type)}, {p.usages_restants == null ? "nombre d'utilisations inconnu" : pluriel(p.usages_restants, "utilisation restante", "utilisations restantes")}{p.expires_at ? `, jusqu'au ${quand(p.expires_at)}` : ""}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Deux agrégats de `/security/status`. La moyenne de confiance inclut l'a priori de 50 donné à tout agent sans tâche :
 *  elle ne s'affiche que si tous sont notés (2026-09-27). */
function Posture() {
  const { data: s, isLoading, isError, error } = useSecurityStatus();
  if (isLoading) return <section className="pt-6"><Chargement quoi="Lecture de la confiance" /></section>;
  if (isError || !s) return <section className="pt-6"><Erreur quoi="Confiance illisible" erreur={error} /></section>;
  const notes = s.trust.total_agents - (s.trust.by_level?.unknown ?? 0);
  const menaces = (s.threats ?? {}) as { unmitigated?: number };
  return (
    <section className="relative mt-6 border-t border-[var(--line)]">
      <KV k="Confiance des agents" v={notes === 0 ? `non notée · 0 sur ${s.trust.total_agents}` : notes === s.trust.total_agents ? `${s.trust.average_score} %` : `${notes} sur ${s.trust.total_agents} notés`} />
      <KV k="Menaces non traitées" v={menaces.unmitigated ?? "non mesuré"} terne={menaces.unmitigated === undefined} />
      {(menaces.unmitigated ?? 0) > 0 ? <Fissure /> : null}
    </section>
  );
}

/* ── Section repliée : confiance par agent, menaces, politiques ─────── */

function LigneConfiance({ id, nom }: { id: string; nom: string }) {
  const { data: t, isLoading } = useSecurityTrust(id);
  // Un agent sans tâche n'a pas de score mesuré : le backend part de 50
  // (UNKNOWN) et l'afficher comme une note ferait passer un défaut pour une mesure.
  const note = t && t.total_tasks > 0;
  return (
    <tr>
      <th scope="row">{nom}</th>
      <td>{isLoading || !t ? "lecture…" : note ? t.score.toFixed(1).replace(".", ",") : "pas encore noté"}</td>
      <td>{note ? `${t.success_rate.toFixed(0)} % sur ${pluriel(t.total_tasks, "tâche")}` : "aucune tâche"}</td>
      <td className="n" data-mot={t ? "règles enfreintes" : undefined}>{t ? t.policy_violations : "…"}</td>
    </tr>
  );
}

function ConfianceMenaces() {
  const agents = useAgents();
  const menaces = useSecurityThreats();
  const politiques = useSecurityPolicies();
  const threats = Array.isArray(menaces.data) ? (menaces.data as { type?: string; level?: string; source?: string; count?: number }[]) : [];
  const policies = Array.isArray(politiques.data) ? politiques.data : [];
  return (
    <div className="grid gap-8">
      <div>
        <Titre>Confiance par agent</Titre>
        {agents.isError ? <Erreur quoi="Agents illisibles" erreur={agents.error} /> : (agents.data ?? []).length === 0 ? <Vide>Aucun agent enregistré.</Vide>
          : <Tableau legende="Confiance par agent" colonnes={["Agent", "Note", "Réussite", { t: "Règles enfreintes", n: true }]}>
              {(agents.data ?? []).map((a) => <LigneConfiance key={a.id} id={a.id} nom={a.name || a.id} />)}
            </Tableau>}
      </div>
      <div>
        <Titre>Menaces</Titre>
        {threats.length === 0 ? <Vide>Aucune détection. Rien ne les cherche encore sur cette machine : ce n&apos;est pas la preuve qu&apos;il n&apos;y en a pas.</Vide>
          : <Tableau legende="Menaces détectées" colonnes={["Menace", "Origine", "Gravité", { t: "Nombre", n: true }]}>
              {threats.map((m, i) => <tr key={i}><th scope="row">{m.type}</th><td>{m.source}</td><td>{m.level}</td><td className="n">{m.count}</td></tr>)}
            </Tableau>}
      </div>
      <div>
        <Titre>Politiques</Titre>
        {policies.length === 0 ? <Vide>Aucune en plus des règles d&apos;Aegis, qui se lisent dans « Décisions et règles ».</Vide>
          : <Tableau legende="Politiques de sécurité" colonnes={["Cible", "Action", "Effet"]}>
              {policies.map((p, i) => <tr key={String(p.id ?? i)}><th scope="row">{String(p.resource_type ?? p.name ?? "politique")}</th><td>{String(p.action ?? "action")}</td><td>{String(p.effect ?? "effet inconnu")}</td></tr>)}
            </Tableau>}
      </div>
    </div>
  );
}
