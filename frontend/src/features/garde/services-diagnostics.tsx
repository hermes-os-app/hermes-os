"use client";

/** Diagnostics : ce qui sert rarement, replié. Chaque vue reprend un ancien écran sans en perdre la fonction : le direct,
 *  les événements, les copies de l'état (`features/system/instantanes.tsx`), les routes et économies
 *  (`features/runtime/routes-economies-panel.tsx`), les moteurs. Les mises à jour ont leur propre section (services-view). */
import { useMemo, useState } from "react";
import { Bouton, Champ, Segment } from "@/components/braise";
import { useResourceAllocations, useRuntimeEventLog, useRuntimeIntelligence, useRuntimes } from "@/hooks/use-api";
import { useCockpitStore } from "@/hooks/use-store";
import { useWebSocket } from "@/hooks/use-websocket";
import { pluriel } from "@/lib/noms";
import type { EventSeverity, SystemEvent } from "@/types/hermes";
import { Instantanes } from "@/features/system/instantanes";
import { RoutesEconomiesPanel } from "@/features/runtime/routes-economies-panel";
import { ExecutionLeasesPanel } from "@/features/runtime/execution-leases-panel";
import { ModelRuntimePlan } from "@/features/runtime/model-runtime-plan";
import { SpecializedCapabilitiesPanel } from "@/features/runtime/specialized-capabilities-panel";
import { nomEtatMoteur } from "./garde-noms";
import { Chargement, Erreur, Puce, Replie, Tableau, Vide } from "./garde-ui";

export type VueDiagnostic = "flux" | "evenements" | "instantanes" | "routes" | "runtimes";
export const VUES_DIAGNOSTIC: readonly VueDiagnostic[] = ["flux", "evenements", "instantanes", "routes", "runtimes"];

const Titre = ({ children }: { children: React.ReactNode }) => <h4 className="mb-1 text-lu font-medium text-hermes-text-bright">{children}</h4>;

export function Diagnostics({ vue, onVue, ouvert }: { vue: VueDiagnostic; onVue: (v: VueDiagnostic) => void; ouvert?: boolean }) {
  return (
    <Replie titre="Diagnostics" id="garde-diagnostics" ouvertParDefaut={ouvert} resume="pour chercher une panne">
      <div className="mb-4 overflow-x-auto">
        <Segment<VueDiagnostic> label="Diagnostics" valeur={vue} onChange={onVue}
          options={[
            { id: "flux", label: "En direct" }, { id: "evenements", label: "Événements" },
            { id: "instantanes", label: "Copies de l'état" },
            { id: "routes", label: "Routes & économies" }, { id: "runtimes", label: "Moteurs" },
          ]} />
      </div>
      {vue === "flux" && <Flux />}
      {vue === "evenements" && <Evenements />}
      {vue === "instantanes" && <Instantanes />}
      {vue === "routes" && <div id="runtime-routes" className="scroll-mt-4"><RoutesEconomiesPanel /></div>}
      {vue === "runtimes" && <Runtimes />}
    </Replie>
  );
}

/* ── Flux temps réel ────────────────────────────────────────────────── */

const FAMILLES = [
  { id: "tous", label: "Tout" }, { id: "execution", label: "Exécutions" }, { id: "mission", label: "Missions" },
  { id: "runtime", label: "Modèles" }, { id: "system", label: "Système" },
] as const;

function Flux() {
  const { events, connected } = useWebSocket({ maxEvents: 40 });
  const journal = useRuntimeEventLog(100);
  const allocations = useResourceAllocations();
  const intelligence = useRuntimeIntelligence();
  const [recherche, setRecherche] = useState("");
  const [famille, setFamille] = useState<(typeof FAMILLES)[number]["id"]>("tous");

  const lignes = useMemo(() => {
    const t = recherche.toLowerCase();
    return events.filter((e) => {
      const type = String((e as { type?: string }).type ?? "");
      if (famille !== "tous" && !type.startsWith(famille)) return false;
      return !t || JSON.stringify(e).toLowerCase().includes(t);
    }).slice(0, 40);
  }, [events, recherche, famille]);

  return (
    <div className="grid gap-8 lg:grid-cols-2">
      <div className="min-w-0">
        <Titre>{connected ? pluriel(lignes.length, "événement reçu", "événements reçus") : "Connexion en direct coupée"}</Titre>
        <div className="flex flex-wrap items-center gap-3 pb-2">
          <Segment label="Famille" valeur={famille} onChange={setFamille} options={FAMILLES} />
        </div>
        <Champ><input value={recherche} onChange={(e) => setRecherche(e.target.value)} placeholder="Chercher un événement…" aria-label="Chercher dans le direct" /></Champ>
        <div className="mt-2 max-h-80 overflow-y-auto b-liste">
          {lignes.length === 0 ? <Vide>{connected ? "Aucun événement reçu depuis l'ouverture de cet écran." : "Reconnexion en cours."}</Vide>
            : lignes.map((e, i) => (
              <div key={`${(e as { type?: string }).type}-${i}`} className="b-mono truncate py-1 text-petit">
                <span className="text-[var(--ember)]">{String((e as { type?: string }).type ?? "événement")}</span>{" "}
                <span className="text-hermes-muted">{JSON.stringify(e).slice(0, 140)}</span>
              </div>
            ))}
        </div>
      </div>
      <div className="min-w-0">
        <Titre>Journal des modèles</Titre>
        <div className="mt-2 max-h-40 overflow-y-auto b-liste">
          {journal.isLoading ? <Chargement quoi="Lecture du journal" /> : journal.isError ? <Erreur quoi="Journal illisible" erreur={journal.error} />
            : (journal.data ?? []).length === 0 ? <Vide>Le journal est vide.</Vide>
            : (journal.data ?? []).slice(0, 50).map((e, i) => <div key={i} className="b-mono truncate py-1 text-petit text-hermes-muted">{JSON.stringify(e).slice(0, 150)}</div>)}
        </div>
        <div className="mt-5"><Titre>Places réservées sur la carte</Titre></div>
        <div className="mt-2 max-h-28 overflow-y-auto b-liste">
          {allocations.isError ? <Erreur quoi="Places illisibles" erreur={allocations.error} />
            : (allocations.data ?? []).length === 0 ? <Vide>Aucune place réservée.</Vide>
            : (allocations.data ?? []).map((a, i) => <div key={i} className="b-mono truncate py-1 text-petit text-hermes-muted">{JSON.stringify(a).slice(0, 150)}</div>)}
        </div>
        <div className="mt-5"><Titre>Notes des moteurs</Titre></div>
        {intelligence.isError ? <Erreur quoi="Notes illisibles" erreur={intelligence.error} />
          : !intelligence.data || Object.keys(intelligence.data).length === 0 ? <Vide>Aucune note publiée.</Vide>
          : <pre className="b-mono mt-2 max-h-40 overflow-y-auto whitespace-pre-wrap text-petit text-hermes-muted">{JSON.stringify(intelligence.data, null, 1)}</pre>}
      </div>
    </div>
  );
}

/* ── Événements ─────────────────────────────────────────────────────── */

const SEVERITES: { id: EventSeverity; label: string; ton?: "a" | "v" }[] = [
  { id: "INFO", label: "Information" }, { id: "WARNING", label: "Alerte", ton: "v" }, { id: "ERROR", label: "Erreur", ton: "a" }, { id: "CRITICAL", label: "Critique", ton: "a" },
];
const gravite = (id: EventSeverity) => SEVERITES.find((x) => x.id === id) ?? { id, label: String(id) };

function Filtre({ actif, onClick, children }: { actif: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button type="button" aria-pressed={actif} onClick={onClick} className={`border px-3 text-corps ${actif ? "border-[var(--ember)] text-hermes-text-bright" : "border-[var(--line-2)] text-hermes-muted"}`}>{children}</button>;
}

function Evenements() {
  const { events, connected, clearEvents } = useWebSocket({});
  const sev = useCockpitStore((s) => s.eventSeverityFilter);
  const setSev = useCockpitStore((s) => s.setEventSeverityFilter);
  const src = useCockpitStore((s) => s.eventSourceFilter);
  const setSrc = useCockpitStore((s) => s.setEventSourceFilter);
  const filtres = events.filter((e) => (sev.length === 0 || sev.includes(e.severity)) && (src.length === 0 || src.includes(e.source)));
  // Un événement sans source donnait une clé React indéfinie.
  const sources = [...new Set(events.map((e) => e.source).filter(Boolean))];
  const bascule = <T,>(liste: T[], v: T) => (liste.includes(v) ? liste.filter((x) => x !== v) : [...liste, v]);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 pb-3">
        <span role="group" aria-label="Gravité" className="flex flex-wrap gap-2">
          {SEVERITES.map((s) => <Filtre key={s.id} actif={sev.includes(s.id)} onClick={() => setSev(bascule(sev, s.id))}>{s.label}</Filtre>)}
        </span>
        {sources.length > 0 ? (
          <span role="group" aria-label="Origine" className="flex flex-wrap gap-2">
            {sources.slice(0, 6).map((s) => <Filtre key={s} actif={src.includes(s)} onClick={() => setSrc(bascule(src, s))}>{s}</Filtre>)}
          </span>
        ) : null}
        <Bouton petit variante="f" className="ml-auto" onClick={clearEvents}>Vider la liste</Bouton>
      </div>
      <div className="max-h-[420px] overflow-y-auto">
        {filtres.length === 0 ? <Vide>{connected ? "Aucun événement pour l'instant : ils arrivent ici en direct." : "Connexion en direct coupée, reconnexion en cours."}</Vide>
          : <Tableau legende="Événements" colonnes={["Événement", "Gravité", "Origine", "Heure"]}>{filtres.map((e, i) => <LigneEvenement key={e.id || i} e={e} />)}</Tableau>}
      </div>
    </div>
  );
}

function LigneEvenement({ e }: { e: SystemEvent }) {
  const g = gravite(e.severity);
  return (
    <tr>
      <th scope="row"><span title={e.correlation_id ?? undefined}>{e.type}</span>
        <span className="b-mono block break-all text-petit font-normal text-hermes-muted">{JSON.stringify(e.payload).slice(0, 120)}</span></th>
      <td><Puce ton={g.ton}>{g.label}</Puce></td>
      <td>{e.source}</td>
      <td className="whitespace-nowrap"><time>{new Date(e.timestamp).toLocaleTimeString("fr-FR")}</time></td>
    </tr>
  );
}

/* ── Runtimes ───────────────────────────────────────────────────────── */

function Runtimes() {
  const runtimes = useRuntimes();
  return (
    <div className="space-y-6">
      <div>
        {runtimes.isLoading ? <Chargement quoi="Lecture des moteurs" /> : runtimes.isError ? <Erreur quoi="Moteurs illisibles" erreur={runtimes.error} />
          : (runtimes.data ?? []).length === 0 ? <Vide>Aucun moteur enregistré.</Vide>
          : (
            <Tableau testid="runtimes" legende="Moteurs enregistrés" colonnes={["Moteur", "État", { t: "Fiabilité", n: true }, { t: "Temps moyen", n: true }, { t: "Exécutions", n: true }]}>
              {(runtimes.data ?? []).map((r) => {
                const e = nomEtatMoteur(r.status);
                return (
                  <tr key={r.name} title={[r.type, r.version ? `version ${r.version}` : "", r.capabilities?.join(", ")].filter(Boolean).join(" · ")}>
                    <th scope="row">{r.runtime_name ?? r.name}</th>
                    <td><Puce ton={e.ton}>{e.mot}</Puce></td>
                    <td className="n" data-mot={r.metrics ? "de réussite" : undefined}>{r.metrics ? `${(r.metrics.reliability * 100).toFixed(0)} %` : "non mesurée"}</td>
                    <td className="n">{r.metrics ? `${r.metrics.avg_latency_ms.toFixed(0)} ms` : "non mesuré"}</td>
                    <td className="n" data-mot="passages">{r.metrics?.total_executions ?? 0}</td>
                  </tr>
                );
              })}
            </Tableau>
          )}
      </div>
      <ExecutionLeasesPanel />
      <ModelRuntimePlan />
      <SpecializedCapabilitiesPanel />
    </div>
  );
}
